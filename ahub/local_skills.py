"""Scan the user's local filesystem for installed Agent Skills and attribute
them to the AHub agents that can use them.

A skill is a directory containing a `SKILL.md` whose YAML frontmatter carries
`name` + `description`. Skills are a *local asset of specific CLI tools* — each
tool keeps them under its own home directory, and the layout varies: flat
(`~/.alice/skills/<skill>`), category-nested (`~/.hermes/skills/<cat>/<skill>`),
plugin trees (`~/.claude/plugins/.../skills/<skill>`) or a hidden system folder
(`~/.codex/skills/.system/<skill>`). So we scan each store *recursively* for the
top-most SKILL.md dirs.

Pure model / web agents (DeepSeek, Kimi…) have no skill concept; some CLI tools
(opencode) manage skills internally (downloaded / built into the binary) with no
stable on-disk path — opencode additionally reads the Claude skill store, so it
is mapped to the `claude` provider as a best-effort.

Read-only and dependency-light (PyYAML, already a dep).
"""

import os
import re
from pathlib import Path
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

import yaml

HOME = Path.home()

# A *provider* is a tool-family skill store. Each maps to one or more base dirs
# that are scanned recursively. Several agents can share a provider.
PROVIDER_BASES: Dict[str, List[Path]] = {
    "agents": [HOME / ".agents" / "skills"],          # standard global agents skills
    "claude": [HOME / ".claude" / "skills"],          # personal claude skills
    "claude-plugin": [HOME / ".claude" / "plugins"],  # claude plugin skills
    "codex": [HOME / ".codex" / "skills"],
    "hermes": [HOME / ".hermes" / "skills"],
    "alice": [HOME / ".alice" / "skills"],
    "gemini": [HOME / ".gemini" / "skills"],
    "kimi": [HOME / ".kimi-code" / "skills"],
}

# Local agents can bundle their own skills under their install/work directory
# without using a vendor-wide store. These names keep the scan focused and
# avoid crawling arbitrary project trees.
AGENT_SKILL_DIR_NAMES = {"skills", "skill", "agent_skills", "agent-skills"}
_AGENT_SKILL_ROOT_MAX_DEPTH = 4
WORKSPACE_ROOT_DIR_NAMES = {"04-workspace", "workspace", "workspaces"}

# AHub agent type → the skill provider(s) it reads. Live agents report their
# *class name*; the yaml `type` is kept as an alias.
#   - claude-code / her (claude_wrapper) read personal + plugin skills.
#   - opencode (OpenCodeAdapter) is Claude-skill-compatible and reads the
#     personal `~/.claude/skills` store (plus its own built-in/downloaded
#     skills, which live inside the binary and aren't filesystem-scannable).
TYPE_TO_PROVIDERS: Dict[str, List[str]] = {
    "ClaudeWrapperAgent": ["claude", "claude-plugin"], "claude_wrapper": ["claude", "claude-plugin"],
    "OpenCodeAdapter": ["claude"], "opencode": ["claude"],
    "CodexAdapter": ["codex"], "codex": ["codex"],
    "HermesAgent": ["hermes"], "hermes": ["hermes"],
    "AliceAdapter": ["alice"], "alice": ["alice"],
    "GeminiCLIAdapter": ["gemini"], "gemini_cli": ["gemini"],
    "KimiAdapter": ["kimi"], "kimi": ["kimi"],
    # grok 实测读取 claude 兼容的技能目录(available_commands 列出了 ~/.claude/skills 内容)
    "GrokAdapter": ["claude", "agents"], "grok": ["claude", "agents"],
    "EveAdapter": ["agents"], "eve": ["agents"],
}

# CLI / terminal agents that *could* carry local skills (shown as "暂无本地技能"
# when none are found). Everything else (llm / web / rest …) is a pure model or
# service endpoint, marked "不支持技能". Keyed by class name + yaml alias.
CLI_TYPES = {
    "ClaudeWrapperAgent", "CodexAdapter", "GeminiCLIAdapter", "OpenCodeAdapter",
    "HermesAgent", "AliceAdapter", "AntigravityAdapter", "KratosAdapter", "PiCodingAgent",
    "KimiAdapter",
    "GrokAdapter",
    "EveAdapter",
    "claude_wrapper", "codex", "gemini_cli", "opencode", "hermes",
    "alice", "antigravity", "kratos", "kimi", "grok", "socket", "stdio",
    "generic_agent", "genericagent", "GenericAgentAdapter",
    "pi_agent", "pi_coding_agent",
    "eve",
}


def _runtime_kind_from_metadata(metadata: Dict[str, Any]) -> str:
    """Return the native runtime kind declared by channel-connected agents."""
    if not isinstance(metadata, dict):
        return ""
    channel_runtime = metadata.get("channelRuntime")
    if isinstance(channel_runtime, dict):
        kind = str(channel_runtime.get("kind") or "").strip()
        if kind:
            return kind
    runtime = metadata.get("runtime")
    if isinstance(runtime, dict):
        kind = str(runtime.get("kind") or "").strip()
        if kind:
            return kind
    return ""


def _runtime_kind_from_command(command: str) -> str:
    """Infer native runtime kind from managed connector launch commands."""
    cmd = str(command or "").lower()
    if "hermes" in cmd and " acp" in f" {cmd}":
        return "hermes"
    return ""


def _as_list(value: Any) -> List[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def _expand_path(value: Any) -> Optional[Path]:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return Path(os.path.expanduser(text))
    except Exception:
        return None


def agent_type_candidates(agent: Dict[str, Any]) -> List[str]:
    """Skill-provider lookup keys for an agent.

    Gateway/channel agents are registered as GatewayAgent, but their handshake
    carries the real runtime kind in metadata.channelRuntime.kind (for example
    "hermes"). Include that kind so local skills can be attributed correctly.
    """
    candidates: List[str] = []

    def add(value: Any) -> None:
        v = str(value or "").strip()
        if v and v not in candidates:
            candidates.append(v)

    add(agent.get("type"))
    add(agent.get("className"))
    add(_runtime_kind_from_metadata(agent.get("metadata") or {}))
    add(_runtime_kind_from_command(agent.get("command") or ""))
    return candidates


def explicit_skill_dirs(agent: Dict[str, Any]) -> List[Path]:
    """Skill directories declared by the agent/config.

    Supported spellings intentionally include both Python/YAML and JS-style
    keys so gateway handshakes and ahub.yaml can use the natural local shape.
    """
    metadata = agent.get("metadata") if isinstance(agent.get("metadata"), dict) else {}
    values: List[Any] = []
    for src in (agent, metadata):
        for key in ("skill_dirs", "skillDirs", "skills_dir", "skillsDir"):
            values.extend(_as_list(src.get(key)))
        for key in ("skill_paths", "skillPaths"):
            for item in _as_list(src.get(key)):
                values.append(item.get("path") if isinstance(item, dict) else item)
    dirs: List[Path] = []
    seen: set = set()
    for value in values:
        p = _expand_path(value)
        if not p:
            continue
        key = str(p)
        if key not in seen:
            seen.add(key)
            dirs.append(p)
    return dirs


def _agent_roots(agent: Dict[str, Any]) -> List[Path]:
    metadata = agent.get("metadata") if isinstance(agent.get("metadata"), dict) else {}
    workspace_values: List[Any] = []
    install_values: List[Any] = []
    for src in (agent, metadata):
        for key in ("workspacePath", "workspace_path", "workspace"):
            workspace_values.extend(_as_list(src.get(key)))
        for key in ("installPath", "install_path"):
            install_values.extend(_as_list(src.get(key)))
    # Keep legacy top-level fields last so explicit metadata wins if both exist.
    workspace_values.extend([
        agent.get("workspacePath"),
        agent.get("workspace_path"),
        agent.get("workspace"),
    ])
    install_values.extend([agent.get("installPath"), agent.get("install_path")])

    roots: List[Path] = []
    seen: set = set()

    def add_root(value: Any) -> Optional[Path]:
        p = _expand_path(value)
        if not p:
            return None
        key = str(p)
        if key not in seen:
            seen.add(key)
            roots.append(p)
            return p
        return None

    for value in workspace_values:
        add_root(value)

    install_roots: List[Path] = []
    for value in install_values:
        p = _expand_path(value)
        if p:
            install_roots.append(p)

    for install_root in install_roots:
        for workspace_root in _discover_sibling_workspace_roots(agent, install_root):
            add_root(workspace_root)

    for install_root in install_roots:
        add_root(install_root)
    return roots


def _agent_match_tokens(agent: Dict[str, Any], root: Path) -> List[str]:
    raw_values = [
        agent.get("id"),
        agent.get("name"),
        root.name,
        Path(str(agent.get("command") or "").split(" ")[0]).name,
    ]
    tokens: List[str] = []
    for raw in raw_values:
        text = str(raw or "").lower()
        for token in re.split(r"[^a-z0-9]+", text):
            if len(token) >= 3 and token not in {"agent", "workspace", "backend", "local", "bin", "venv"}:
                if token not in tokens:
                    tokens.append(token)
    return tokens


def _discover_sibling_workspace_roots(agent: Dict[str, Any], install_root: Path) -> List[Path]:
    """Find workspace package dirs adjacent to an installed local agent.

    Several local agents split immutable code and mutable workspace data, e.g.
    `<suite>/dolia-backend` plus `<suite>/04-workspace/packages/dolia-agent-workspace`.
    This stays bounded to sibling workspace/package folders and only claims
    package names that match the agent's id/command/install token.
    """
    if not install_root.exists() or not install_root.is_dir():
        return []
    tokens = _agent_match_tokens(agent, install_root)
    if not tokens:
        return []
    candidates: List[Path] = []
    for parent in (install_root.parent, install_root.parent.parent):
        for workspace_name in WORKSPACE_ROOT_DIR_NAMES:
            for base in (
                parent / workspace_name / "packages",
                parent / workspace_name,
                parent / "packages",
            ):
                if not base.is_dir():
                    continue
                try:
                    children = list(base.iterdir())
                except OSError:
                    continue
                for child in children:
                    if not child.is_dir():
                        continue
                    name = child.name.lower()
                    if "workspace" not in name:
                        continue
                    if any(token in name for token in tokens):
                        candidates.append(child)
    return candidates


def _discover_agent_skill_bases(root: Path) -> List[Path]:
    """Find likely skill stores inside one agent install/work directory.

    We only collect directories whose basename is a known skill-store name and
    let `_scan_base` decide whether they contain actual SKILL.md descendants.
    """
    if not root.exists() or not root.is_dir():
        return []
    root_real = os.path.realpath(root)
    root_depth = len(Path(root_real).parts)
    out: List[Path] = []
    seen_real: set = set()

    for current, dirs, _files in os.walk(root, followlinks=True):
        real = os.path.realpath(current)
        if real in seen_real:
            dirs[:] = []
            continue
        seen_real.add(real)
        depth = len(Path(real).parts) - root_depth
        if depth > _AGENT_SKILL_ROOT_MAX_DEPTH:
            dirs[:] = []
            continue
        dirs[:] = [
            d for d in dirs
            if d not in {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}
        ]
        cur = Path(current)
        if cur.name in AGENT_SKILL_DIR_NAMES:
            out.append(cur)
            dirs[:] = []

    return out


def agent_skill_bases(agent: Dict[str, Any]) -> List[Path]:
    """Skill store bases for one local agent, from declarations + local roots."""
    bases: List[Path] = []
    seen: set = set()

    def add_many(paths: Iterable[Path]) -> None:
        for p in paths:
            key = str(p)
            if key not in seen:
                seen.add(key)
                bases.append(p)

    add_many(explicit_skill_dirs(agent))
    for root in _agent_roots(agent):
        add_many(_discover_agent_skill_bases(root))
    return bases


def effective_skill_type(agent: Dict[str, Any]) -> str:
    """Best display/action type for skill ownership."""
    candidates = agent_type_candidates(agent)
    for key in candidates:
        if key in TYPE_TO_PROVIDERS:
            return key
    for key in candidates:
        if key in CLI_TYPES:
            return key
    return str(agent.get("type") or agent.get("className") or "")


def _parse_frontmatter(skill_md: Path) -> Dict[str, Any]:
    """Read the leading `--- ... ---` YAML block of a SKILL.md, if present."""
    try:
        text = skill_md.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return {}
    body = text.lstrip()
    if not body.startswith("---"):
        return {}
    parts = body.split("---", 2)
    if len(parts) < 3:
        return {}
    try:
        fm = yaml.safe_load(parts[1])
        return fm if isinstance(fm, dict) else {}
    except Exception:
        return {}


def _source_and_plugin(skill_dir: Path, provider: str) -> (str, Optional[str]):
    """Classify a skill's source label and (for plugins) its plugin name."""
    p = str(skill_dir)
    if f"{os.sep}.system{os.sep}" in p:
        return "系统", None
    if provider.startswith("agent:"):
        return "本地", None
    if provider == "claude-plugin":
        plugin_name = None
        parent = skill_dir.parent
        if parent.name == "skills":
            plugin_name = parent.parent.name
        return "插件", plugin_name
    return "个人", None


def _skill_from_dir(d: Path, provider: str) -> Optional[Dict[str, Any]]:
    skill_md = d / "SKILL.md"
    if not skill_md.exists():
        return None
    fm = _parse_frontmatter(skill_md)
    name = str(fm.get("name") or d.name).strip()
    desc = str(fm.get("description") or "").strip()
    version = fm.get("version")
    source, plugin_name = _source_and_plugin(d, provider)
    return {
        "id": str(d),
        "name": name,
        "description": desc,
        "version": str(version) if version not in (None, "") else None,
        "path": str(d),
        "provider": provider,
        "source": source,
        "pluginName": plugin_name,
    }


# Skill stores commonly use symlinks (e.g. ~/.claude/skills/lark-base →
# ~/.skill/Productivity/lark-base), so scanning MUST follow them. Bound depth
# and track visited real paths to avoid pathological / cyclic symlink trees.
_MAX_DEPTH = 8


def _scan_base(base: Path, provider: str) -> List[Dict[str, Any]]:
    """Find the top-most SKILL.md directories under `base`, following symlinks.

    Descent stops at the first SKILL.md on a branch, so a skill bundling nested
    SKILL.md (e.g. references/) isn't double-counted. Handles flat,
    category-nested, plugin and symlinked layouts alike.
    """
    if not base.exists():
        return []
    base_depth = len(Path(base).resolve().parts)
    out: List[Dict[str, Any]] = []
    seen_real: set = set()

    for root, dirs, files in os.walk(base, followlinks=True):
        real = os.path.realpath(root)
        if real in seen_real:
            dirs[:] = []           # already visited via another symlink → stop
            continue
        seen_real.add(real)

        if "SKILL.md" in files:
            rec = _skill_from_dir(Path(root), provider)
            if rec:
                out.append(rec)
            dirs[:] = []           # a skill dir: don't descend further
            continue

        if len(Path(real).parts) - base_depth >= _MAX_DEPTH:
            dirs[:] = []           # depth guard
    return out


def scan_by_provider() -> Dict[str, List[Dict[str, Any]]]:
    """Scan every known skill store, returning {provider: [skill, ...]}."""
    result: Dict[str, List[Dict[str, Any]]] = {}
    for provider, bases in PROVIDER_BASES.items():
        skills: List[Dict[str, Any]] = []
        seen: set = set()
        for base in bases:
            for rec in _scan_base(base, provider):
                if rec["path"] in seen:
                    continue
                seen.add(rec["path"])
                skills.append(rec)
        skills.sort(key=lambda s: s["name"].lower())
        result[provider] = skills
    return result


def scan_for_agent(agent: Dict[str, Any], bases: Optional[List[Path]] = None) -> List[Dict[str, Any]]:
    """Scan skill dirs owned by one agent itself, independent of global stores."""
    skills: List[Dict[str, Any]] = []
    seen: set = set()
    seen_names: set = set()
    for base in (bases if bases is not None else agent_skill_bases(agent)):
        provider = f"agent:{agent.get('id') or agent.get('name') or 'local'}"
        for rec in _scan_base(base, provider):
            if rec["path"] in seen:
                continue
            name_key = str(rec.get("name") or "").lower()
            if name_key and name_key in seen_names:
                continue
            seen.add(rec["path"])
            if name_key:
                seen_names.add(name_key)
            skills.append({**rec, "source": rec.get("source") or "本地"})
    skills.sort(key=lambda s: s["name"].lower())
    return skills


def build_skill_groups(agents: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Group scanned skills against the AHub agent roster.

    `agents` is a list of {id, name, avatar, type} dicts (the live roster). Each
    returned group carries the agent's skills plus a `kind`:
      - "skills": has local skills
      - "cli":    skill-capable CLI agent, but none found → "暂无本地技能"
      - "model":  pure model/web endpoint → "不支持技能"
    """
    scan = scan_by_provider()

    all_skills: List[Dict[str, Any]] = []
    seen_all: set = set()
    for provider_skills in scan.values():
        for s in provider_skills:
            key = (s.get("provider"), s.get("path"))
            if key in seen_all:
                continue
            seen_all.add(key)
            all_skills.append(s)
    all_skills.sort(key=lambda s: s["name"].lower())

    groups: List[Dict[str, Any]] = []
    flat: List[Dict[str, Any]] = []
    for ag in agents:
        a_type = effective_skill_type(ag)
        name = ag.get("name") or ag.get("id") or "?"
        providers: List[str] = []
        for key in agent_type_candidates(ag):
            for prov in TYPE_TO_PROVIDERS.get(key, []):
                if prov not in providers:
                    providers.append(prov)

        own_skill_bases = agent_skill_bases(ag)
        is_cli = any(key in CLI_TYPES for key in agent_type_candidates(ag))

        # Standard global agents skills (~/.agents/skills) is shared by all skill-supporting agents
        effective_providers = list(providers)
        if (is_cli or providers or own_skill_bases) and "agents" not in effective_providers:
            effective_providers.append("agents")

        # Union skills across the agent's providers and its own install/work
        # dirs, de-duped by path.
        skills: List[Dict[str, Any]] = []
        seen: set = set()
        for prov in effective_providers:
            for s in scan.get(prov, []):
                if s["path"] in seen:
                    continue
                seen.add(s["path"])
                skills.append(s)
        for s in scan_for_agent(ag, own_skill_bases):
            if s["path"] in seen:
                continue
            seen.add(s["path"])
            skills.append(s)

        tagged = [{**s, "agent": ag.get("id") or name, "agentLabel": name} for s in skills]

        if tagged:
            kind = "skills"
        elif is_cli:
            kind = "cli"
        else:
            kind = "model"

        groups.append({
            "id": ag.get("id") or name,
            "name": name,
            "avatar": ag.get("avatar") or "",
            "type": a_type,
            "providers": providers,
            "kind": kind,
            "supportsSkills": bool(providers) or bool(own_skill_bases) or is_cli,
            "count": len(tagged),
            "skills": tagged,
        })
        flat.extend(tagged)

        for s in skills:
            key = (s.get("provider"), s.get("path"))
            if key in seen_all:
                continue
            seen_all.add(key)
            all_skills.append(s)

    tier = {"skills": 0, "cli": 1, "model": 2}
    groups.sort(key=lambda g: tier.get(g["kind"], 3))

    return {
        "agents": groups,
        "skills": flat,
        "allSkills": sorted(all_skills, key=lambda s: s["name"].lower()),
        "total": len(flat),
        "allTotal": len(all_skills),
        "agentCount": len(groups),
        "skilledAgentCount": sum(1 for g in groups if g["kind"] == "skills"),
        "scannedAt": int(datetime.now().timestamp() * 1000),
    }
