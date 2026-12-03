"""Write-side actions for local Agent Skills: share (symlink) a skill to another
agent, remove it from an agent (symlink-aware), read full detail, and translate
descriptions to Chinese.

Borrowed from the Tbox/tree skill-handlers design:
  - sharing = a directory symlink into the target agent's skills dir;
  - removal is symlink-aware: if the entry is a symlink just unlink it; if it is
    the real source directory and other agents still symlink to it, migrate the
    files to a managed store (~/.ahub/skills) and re-point those symlinks so the
    other agents keep working.

Skill↔agent directory knowledge is reused from `local_skills` (single source of
truth): an agent's writable skill dir is the personal base of its first provider.
"""

import os
import io
import re
import json
import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from .local_skills import (
    HOME, PROVIDER_BASES, TYPE_TO_PROVIDERS, _parse_frontmatter,
)
from .llm_config import get_llm_config_manager

# AHub-managed store: where a real skill dir is migrated to when it is removed
# from its owning agent but other agents still depend on it.
MANAGED_DIR = HOME / ".ahub" / "skills"
DESC_CACHE_PATH = HOME / ".ahub" / "skill_desc_cache.json"


def _expand(p: str) -> Path:
    return Path(os.path.expanduser(p.replace("~", str(HOME), 1) if p.startswith("~") else p))


def link_dir_for_type(a_type: str) -> Optional[Path]:
    """The writable skills directory an agent links into — the personal (non
    -plugin) base of its first provider. e.g. claude-code/opencode → ~/.claude
    /skills, codex → ~/.codex/skills."""
    for prov in TYPE_TO_PROVIDERS.get(a_type, []):
        if prov == "claude-plugin":
            continue
        bases = PROVIDER_BASES.get(prov) or []
        if bases:
            return bases[0]
    return None


def all_link_dirs() -> List[Path]:
    """Every known agent skill dir (the personal bases), de-duped."""
    dirs: List[Path] = []
    seen = set()
    for bases in PROVIDER_BASES.values():
        for b in bases:
            if str(b) not in seen:
                seen.add(str(b))
                dirs.append(b)
    return dirs


def find_dependents(real_dir: str, exclude: str) -> List[Path]:
    """Symlinks across all agent skill dirs that resolve to `real_dir` (the real
    skill directory), excluding the path being removed."""
    deps: List[Path] = []
    for base in all_link_dirs():
        if not base.is_dir():
            continue
        for child in base.iterdir():
            cp = str(child)
            if cp == exclude:
                continue
            try:
                if child.is_symlink() and os.path.realpath(child) == real_dir:
                    deps.append(child)
            except OSError:
                continue
    return deps


def link_skill(source_path: str, target_dir: str) -> Dict[str, Any]:
    """Symlink a skill into `target_dir` (an agent's skills dir). The link points
    at the skill's *real* directory to avoid symlink-to-symlink chains."""
    try:
        src = _expand(source_path)
        if not src.exists():
            return {"success": False, "error": "源技能不存在"}
        real = Path(os.path.realpath(src))
        name = os.path.basename(os.path.normpath(str(src)))
        tdir = _expand(target_dir)
        tdir.mkdir(parents=True, exist_ok=True)
        link_path = tdir / name

        if link_path.is_symlink() or link_path.exists():
            # Already there (real dir or an existing link) → treat as shared.
            if os.path.realpath(link_path) == str(real):
                return {"success": True, "path": str(link_path), "alreadyExists": True}
            return {"success": False, "error": f"目标已存在同名技能：{link_path}"}

        os.symlink(str(real), str(link_path), target_is_directory=True)
        return {"success": True, "path": str(link_path)}
    except Exception as e:
        return {"success": False, "error": str(e)}


def unlink_skill(skill_path: str) -> Dict[str, Any]:
    """Remove a skill from one agent (the agent that owns `skill_path`).

    - symlink → just unlink it (other agents & the real source are untouched).
    - real dir with dependents → migrate to the managed store, re-point the
      dependents' symlinks, then delete the original.
    - real dir without dependents → delete it (it lived only in this agent).
    """
    try:
        p = _expand(skill_path)
        if not p.is_symlink() and not p.exists():
            return {"success": False, "error": "技能路径不存在"}

        if p.is_symlink():
            os.unlink(p)
            return {"success": True, "mode": "unlinked"}

        real = os.path.realpath(p)
        deps = find_dependents(real, exclude=str(p))

        if deps:
            MANAGED_DIR.mkdir(parents=True, exist_ok=True)
            name = os.path.basename(os.path.normpath(str(p)))
            managed = MANAGED_DIR / name
            if managed.exists():
                import time
                managed = MANAGED_DIR / f"{name}-{int(time.time())}"
            shutil.copytree(p, managed, symlinks=True)
            for d in deps:
                try:
                    os.unlink(d)
                    os.symlink(str(managed), str(d), target_is_directory=True)
                except OSError:
                    pass
            shutil.rmtree(p, ignore_errors=True)
            return {"success": True, "mode": "migrated",
                    "managed": str(managed), "repointed": len(deps)}

        shutil.rmtree(p, ignore_errors=True)
        return {"success": True, "mode": "deleted"}
    except Exception as e:
        return {"success": False, "error": str(e)}


# A skill is a *folder* of files (SKILL.md + scripts, references, assets…). The
# detail view browses that folder: list files, read one safely.
_FILE_MAX = 400              # cap entries so a runaway tree can't flood the UI
_FILE_DEPTH = 6
_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", ".DS_Store"}
_TEXT_EXT = {
    ".md", ".txt", ".py", ".js", ".ts", ".jsx", ".tsx", ".json", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".sh", ".bash", ".zsh", ".html", ".css", ".xml",
    ".csv", ".sql", ".rb", ".go", ".rs", ".java", ".c", ".h", ".cpp", ".env",
    ".gitignore", ".mjs", ".cjs", "",  # extensionless (README, LICENSE) → try text
}
_READ_MAX = 512 * 1024       # don't ship more than 512KB of a single file


def _is_texty(name: str) -> bool:
    return Path(name).suffix.lower() in _TEXT_EXT


def list_skill_files(skill_path: str) -> List[Dict[str, Any]]:
    """Flat, sorted listing of files inside a skill folder (SKILL.md first),
    following the same symlink-bounded walk used elsewhere. Each entry carries a
    POSIX `rel` path, display `name`, `size`, and a `binary` hint for the UI."""
    base = _expand(skill_path)
    if not base.is_dir():
        return []
    base_real = os.path.realpath(base)
    base_depth = len(Path(base_real).parts)
    out: List[Dict[str, Any]] = []
    seen: set = set()
    for root, dirs, files in os.walk(base, followlinks=True):
        real = os.path.realpath(root)
        if real in seen:
            dirs[:] = []
            continue
        seen.add(real)
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        if len(Path(real).parts) - base_depth >= _FILE_DEPTH:
            dirs[:] = []
        for f in files:
            if f == ".DS_Store":
                continue
            full = Path(root) / f
            try:
                rel = os.path.relpath(full, base)
                size = full.stat().st_size
            except OSError:
                continue
            out.append({
                "rel": Path(rel).as_posix(),
                "name": f,
                "size": size,
                "binary": not _is_texty(f),
            })
            if len(out) >= _FILE_MAX:
                break
        if len(out) >= _FILE_MAX:
            break

    def _key(e):
        # SKILL.md pinned first; then shallow before deep; then alphabetical.
        return (e["rel"] != "SKILL.md", e["rel"].count("/"), e["rel"].lower())

    out.sort(key=_key)
    return out


def read_skill_file(skill_path: str, rel: str) -> Dict[str, Any]:
    """Read one file *inside* a skill folder. Guards against path traversal: the
    resolved target must stay within the skill directory."""
    base = _expand(skill_path)
    base_real = os.path.realpath(base)
    target = os.path.realpath(base / rel)
    if target != base_real and not target.startswith(base_real + os.sep):
        return {"error": "路径越界", "content": ""}
    tp = Path(target)
    if not tp.is_file():
        return {"error": "文件不存在", "content": ""}
    try:
        size = tp.stat().st_size
    except OSError:
        size = 0
    if not _is_texty(tp.name):
        return {"binary": True, "size": size, "content": "", "rel": rel}
    if size > _READ_MAX:
        return {"truncated": True, "size": size, "rel": rel,
                "content": tp.read_text(encoding="utf-8", errors="ignore")[:_READ_MAX]}
    try:
        return {"size": size, "rel": rel,
                "content": tp.read_text(encoding="utf-8", errors="ignore")}
    except Exception as e:
        return {"error": str(e), "content": ""}


def read_skill_detail(skill_path: str) -> Dict[str, Any]:
    """Read a skill's raw SKILL.md + parsed frontmatter and link nature."""
    p = _expand(skill_path)
    md = p / "SKILL.md"
    content = ""
    try:
        content = md.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        pass
    fm = _parse_frontmatter(md)
    return {
        "path": str(p),
        "realPath": os.path.realpath(p),
        "isSymlink": p.is_symlink(),
        "name": str(fm.get("name") or os.path.basename(os.path.normpath(str(p)))),
        "description": str(fm.get("description") or "").strip(),
        "version": str(fm.get("version")) if fm.get("version") not in (None, "") else None,
        "content": content,
    }


# --- Chinese description translation (LLM + cache), borrowed from Tbox --------

def _load_desc_cache() -> Dict[str, str]:
    try:
        return json.loads(DESC_CACHE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_desc_cache(cache: Dict[str, str]) -> None:
    try:
        DESC_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        DESC_CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _has_cjk(s: str) -> bool:
    return any("一" <= ch <= "鿿" for ch in (s or ""))


def _desc_cache_key(name: str, desc: str) -> str:
    # Different skills can share a bare `name` (e.g. every messaging-channel
    # plugin ships its own "access" skill) — keying by name alone collapsed
    # their distinct descriptions onto whichever was translated first. Keying
    # by name+description keeps them apart while still reusing a translation
    # when the text is genuinely identical.
    return f"{name}\x1f{desc}"


async def translate_descriptions(items: List[Dict[str, str]]) -> Dict[str, str]:
    """Return {path: chinese description} for the given skills, using a local
    cache and AHub's default LLM for the rest. Descriptions already in Chinese
    are passed through unchanged. Best-effort: returns whatever it can.

    `path` identifies each skill for the caller (skills can share a `name`);
    falls back to `name` if a caller doesn't supply one."""
    cache = _load_desc_cache()
    result: Dict[str, str] = {}
    todo: List[Dict[str, str]] = []

    for it in items:
        name = it.get("name") or ""
        path = it.get("path") or name
        desc = (it.get("description") or "").strip()
        if not name or not path:
            continue
        cache_key = _desc_cache_key(name, desc)
        if cache_key in cache:
            result[path] = cache[cache_key]
        elif _has_cjk(desc):
            cache[cache_key] = desc      # already Chinese → cache as-is
            result[path] = desc
        else:
            todo.append({"key": cache_key, "path": path, "name": name, "description": desc})

    if todo:
        translated = await _llm_translate(todo)
        for key, cn in translated.items():
            cache[key] = cn
        if translated:
            _save_desc_cache(cache)
        for it in todo:
            cn = translated.get(it["key"])
            if cn:
                result[it["path"]] = cn

    return result


def _usable_llm_config():
    """Pick an LLM config that actually has an API key. AHub's *default* config
    is often keyless (real keys live on individual agents), so fall back to the
    first configured agent that carries a key. Returns None if none has a key."""
    mgr = get_llm_config_manager()
    cfg = mgr.get_config()
    if cfg and cfg.api_key:
        return cfg
    for c in mgr.configs.values():
        if c.api_key:
            return c
    return None


async def _llm_translate(items: List[Dict[str, str]]) -> Dict[str, str]:
    """Batch-translate skill name/description to a ≤30-char Chinese summary via
    the first usable (keyed) AHub LLM config.

    Returns {item["key"]: chinese description}. Items are numbered in the
    prompt (rather than keyed by their skill `name`) because several distinct
    skills can share the same bare name — a JSON object can't hold two values
    under one name, so a name-keyed response would silently drop all but one."""
    try:
        cfg = _usable_llm_config()
        if not cfg or not cfg.api_key:
            return {}
        base_url = (cfg.base_url or "https://api.openai.com/v1").rstrip("/")

        index_to_key = {str(i): it["key"] for i, it in enumerate(items, start=1)}
        listing = "\n".join(
            f'{i}. ' + (
                it["name"] if it["name"] == it["description"] or not it["description"]
                else f'{it["name"]}: {it["description"]}'
            )
            for i, it in enumerate(items, start=1)
        )
        prompt = (
            "根据以下 Agent Skill 的名称和描述，用一句中文（≤30字）说明其功能。"
            "若描述为空或与名称相同，根据名称自行推断。"
            "只返回 JSON 对象，key 为题号（如 \"1\"），value 为中文描述，不要其他内容。\n\n"
            + listing
        )
        async with httpx.AsyncClient(trust_env=True, timeout=40) as client:
            resp = await client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"},
                json={"model": cfg.model, "messages": [{"role": "user", "content": prompt}]},
            )
        if resp.status_code != 200:
            return {}
        content = resp.json().get("choices", [{}])[0].get("message", {}).get("content", "")
        start, end = content.find("{"), content.rfind("}")
        if start == -1 or end == -1:
            return {}
        parsed = json.loads(content[start:end + 1])
        return {
            index_to_key[k]: str(v)
            for k, v in parsed.items()
            if isinstance(v, str) and k in index_to_key
        }
    except Exception as e:
        print(f"[skill_actions] LLM translate failed: {e}", flush=True)
        return {}


def _parse_github_repo_url(repository_url: str) -> Optional[Tuple[str, str]]:
    """Extract owner/repo from a GitHub repository URL."""
    match = re.search(r"github\.com/([^/]+)/([^/]+)", repository_url or "")
    if not match:
        return None
    owner = match.group(1)
    repo = match.group(2).split("/")[0].split(".git")[0]
    return owner, repo


def inject_skill_into_agents_md(
    skill_content: str,
    skill_name: str,
    agents_md_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Inject skill markdown instruction block into AGENTS.md."""
    try:
        target = _expand(agents_md_path) if agents_md_path else (HOME / ".gemini" / "AGENTS.md")
        target.parent.mkdir(parents=True, exist_ok=True)

        body = skill_content.strip()
        if body.startswith("---"):
            m = re.match(r"^---\s*\r?\n[\s\S]*?\r?\n---\s*(?:\r?\n|$)", body)
            if m:
                body = body[m.end():].strip()

        header_tag = f"<!-- SKILL: {skill_name} START -->"
        footer_tag = f"<!-- SKILL: {skill_name} END -->"
        block = f"\n\n{header_tag}\n### Skill: {skill_name}\n\n{body}\n{footer_tag}\n"

        existing = ""
        if target.exists():
            try:
                existing = target.read_text(encoding="utf-8")
            except Exception:
                existing = ""

        pattern = rf"{re.escape(header_tag)}[\s\S]*?{re.escape(footer_tag)}"
        if re.search(pattern, existing):
            new_content = re.sub(pattern, block.strip(), existing)
        else:
            new_content = existing.rstrip() + block

        target.write_text(new_content.strip() + "\n", encoding="utf-8")
        return {"success": True, "mode": "agents_md", "path": str(target)}
    except Exception as e:
        return {"success": False, "error": f"写入 AGENTS.md 失败: {str(e)}"}


async def install_store_skill(
    repository_url: str,
    skill_slug: Optional[str] = None,
    skill_name: Optional[str] = None,
    skill_id: Optional[str] = None,
    destination_mode: str = "global",  # "global" | "agents" | "agents_md"
    target_agent_ids: Optional[List[str]] = None,
    target_dir: Optional[str] = None,
    agents_md_path: Optional[str] = None,
    agent_roster: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Download and extract a skill from GitHub into local storage or inject into AGENTS.md.
    Uses in-memory ZIP processing with strict path and whitelist filtering to ensure zero junk files.
    """
    parsed = _parse_github_repo_url(repository_url)
    if not parsed:
        return {"success": False, "error": f"无法解析 GitHub 仓库地址：{repository_url}"}

    owner, repo = parsed
    zip_bytes = None
    last_err = None

    # Fetch zip from GitHub main or master with generous read timeout and mirror fallback
    timeout_cfg = httpx.Timeout(180.0, connect=15.0, read=180.0, write=30.0)
    async with httpx.AsyncClient(trust_env=True, timeout=timeout_cfg, follow_redirects=True) as client:
        # First attempt: direct GitHub download
        for branch in ("main", "master"):
            zip_url = f"https://github.com/{owner}/{repo}/archive/refs/heads/{branch}.zip"
            try:
                resp = await client.get(zip_url)
                if resp.status_code == 200 and resp.content:
                    zip_bytes = resp.content
                    break
            except Exception as e:
                last_err = e

        # Fallback attempt: public mirror proxy if direct download had network/timeout errors
        if not zip_bytes:
            for branch in ("main", "master"):
                zip_url = f"https://ghfast.top/https://github.com/{owner}/{repo}/archive/refs/heads/{branch}.zip"
                try:
                    resp = await client.get(zip_url)
                    if resp.status_code == 200 and resp.content:
                        zip_bytes = resp.content
                        break
                except Exception as e:
                    last_err = e

    if not zip_bytes:
        return {
            "success": False,
            "error": f"从 GitHub 下载仓库压缩包失败: {last_err or '未找到 main/master 分支'}",
        }

    try:
        z = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except Exception as e:
        return {"success": False, "error": f"解压 ZIP 失败: {str(e)}"}

    namelist = z.namelist()
    if not namelist:
        return {"success": False, "error": "ZIP 归档内容为空"}

    # Find SKILL.md files
    skill_mds = [n for n in namelist if os.path.basename(n).lower() == "skill.md"]

    # Choose primary skill prefix
    chosen_skill_md = None
    target_slug = (skill_slug or skill_id or "").lower()

    if skill_mds:
        if len(skill_mds) == 1:
            chosen_skill_md = skill_mds[0]
        else:
            # Monorepo: match folder name with target_slug
            for sm in skill_mds:
                parent_name = os.path.basename(os.path.dirname(sm)).lower()
                if target_slug and (parent_name == target_slug or target_slug in parent_name or parent_name in target_slug):
                    chosen_skill_md = sm
                    break
            if not chosen_skill_md:
                # Fallback to first under a 'skills/' directory or first overall
                chosen_skill_md = next((s for s in skill_mds if "/skills/" in s), skill_mds[0])
    else:
        # Fallback to README.md
        readmes = [n for n in namelist if os.path.basename(n).lower() in ("readme.md", "prompt.md")]
        if readmes:
            chosen_skill_md = readmes[0]

    if destination_mode == "agents_md":
        if not chosen_skill_md:
            return {"success": False, "error": "在仓库中未找到 SKILL.md 或 README.md"}
        try:
            content = z.read(chosen_skill_md).decode("utf-8", errors="replace")
            return inject_skill_into_agents_md(
                skill_content=content,
                skill_name=skill_name or skill_slug or repo,
                agents_md_path=agents_md_path,
            )
        except Exception as e:
            return {"success": False, "error": f"读取技能内容并注入失败: {str(e)}"}

    # Destination folder name
    folder_name = skill_slug or skill_id or repo
    # Sanitization
    folder_name = re.sub(r"[^\w\-.]", "_", folder_name)

    # Base directory
    if target_dir:
        dest_base = _expand(target_dir)
    else:
        # Default to standard global ~/.agents/skills
        dest_base = HOME / ".agents" / "skills"

    dest_dir = dest_base / folder_name
    dest_dir.mkdir(parents=True, exist_ok=True)

    # Whitelist & blacklists for file extraction
    # If chosen_skill_md exists, extract everything in its directory
    if chosen_skill_md:
        prefix = os.path.dirname(chosen_skill_md)
        if prefix and not prefix.endswith("/"):
            prefix += "/"
    else:
        prefix = namelist[0].split("/")[0] + "/"

    skip_names = {".git", ".github", "__pycache__", "node_modules", ".venv", ".DS_Store"}
    extracted_count = 0

    for name in namelist:
        if name.endswith("/") or not name.startswith(prefix):
            continue
        rel = name[len(prefix):]
        if not rel:
            continue
        # Check skipped path parts
        parts = rel.split("/")
        if any(p in skip_names for p in parts):
            continue
        if any(p.endswith(".test.js") or p.endswith(".test.ts") or p.endswith(".test.py") or p.endswith(".spec.ts") for p in parts):
            continue

        target_file = dest_dir / rel
        target_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            target_file.write_bytes(z.read(name))
            extracted_count += 1
        except Exception:
            pass

    # Ensure SKILL.md exists
    skill_md_dest = dest_dir / "SKILL.md"
    if not skill_md_dest.exists():
        # If readme exists, synthesize SKILL.md
        readme_dest = dest_dir / "README.md"
        readme_text = readme_dest.read_text(encoding="utf-8", errors="replace") if readme_dest.exists() else ""
        s_name = skill_name or folder_name
        fm_header = f"---\nname: {s_name}\ndescription: {s_name}\n---\n\n"
        skill_md_dest.write_text(fm_header + readme_text, encoding="utf-8")

    # Link to selected agents if requested
    linked_agents = []
    if target_agent_ids and agent_roster:
        for agent_id in target_agent_ids:
            agent = next((a for a in agent_roster if a.get("id") == agent_id), None)
            if not agent:
                continue
            link_dir = link_dir_for_type(agent.get("type", ""))
            if link_dir:
                res = link_skill(str(dest_dir), str(link_dir))
                if res.get("success"):
                    linked_agents.append(agent.get("name") or agent_id)

    return {
        "success": True,
        "mode": destination_mode,
        "path": str(dest_dir),
        "filesExtracted": extracted_count,
        "linkedAgents": linked_agents,
    }

