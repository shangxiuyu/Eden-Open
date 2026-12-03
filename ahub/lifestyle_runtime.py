"""Bundled lifestyle skill distribution and packaged runtime execution bridge.

Ships the lifestyle sub-agent skills inside the desktop bundle without personal
credentials or developer state, installs/updates code into the user-writable
``~/.agents/skills/<name>`` directory on startup while preserving ``.env`` and
``data/``, and provides an in-process ``-m ahub.lifestyle_runtime`` dispatcher so
MCP servers and skill Python CLIs work in frozen builds with no system Python.
"""

from __future__ import annotations

import os
import runpy
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

LIFESTYLE_SKILL_NAMES: tuple[str, ...] = (
    "taobao-ai",
    "dingdong-ai",
    "jd-ai",
    "meituan-ai",
    "keep-ai",
    "wechat-summary",
    "flyai",
)

LIFESTYLE_MCP_SKILL_NAMES: tuple[str, ...] = (
    "taobao-ai",
    "dingdong-ai",
    "jd-ai",
    "meituan-ai",
    "keep-ai",
)

SKILL_MARKER = ".eden-managed"
_EXCLUDED_DIR_NAMES = frozenset({"data", "__pycache__", ".git", ".pytest_cache"})
_EXCLUDED_FILE_NAMES = frozenset({".env", ".DS_Store"})
_EXCLUDED_SUFFIXES = (".pyc", ".pyo")


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def bundled_lifestyle_skills_root() -> Optional[Path]:
    """Locate shipped lifestyle skills in either frozen or source checkouts."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "builtin_lifestyle_skills")
    candidates.append(_repo_root() / ".agents" / "skills")

    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def user_lifestyle_skills_root() -> Path:
    """Return the per-user writable skills directory (~/.agents/skills)."""
    return Path.home() / ".agents" / "skills"


def _copy_skill_tree_preserving_state(src: Path, dst: Path) -> None:
    """Sync skill code and docs from *src* to *dst* without touching ``.env`` or ``data/``."""
    dst.mkdir(parents=True, exist_ok=True)
    for root, dirs, files in os.walk(src, followlinks=False):
        rel_root = Path(root).relative_to(src)
        # Prune excluded directories and symlinked data directories before descending
        kept_dirs: list[str] = []
        for d in dirs:
            if d in _EXCLUDED_DIR_NAMES:
                continue
            if (Path(root) / d).is_symlink():
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs

        target_dir = dst / rel_root
        target_dir.mkdir(parents=True, exist_ok=True)
        for filename in files:
            if filename in _EXCLUDED_FILE_NAMES or filename.endswith(_EXCLUDED_SUFFIXES):
                continue
            src_file = Path(root) / filename
            if src_file.is_symlink():
                continue
            dst_file = target_dir / filename
            shutil.copy2(src_file, dst_file)

    data_dir = dst / "data"
    if data_dir.is_symlink() and not data_dir.exists():
        data_dir.unlink()
    if not data_dir.exists() and not data_dir.is_symlink():
        data_dir.mkdir(parents=True, exist_ok=True)

    (dst / SKILL_MARKER).write_text("managed by Eden\n", encoding="utf-8")


def ensure_lifestyle_skills_installed() -> List[str]:
    """Install/refresh bundled lifestyle skills into ``~/.agents/skills``.

    Preserves existing valid developer symlinks as well as user credentials
    (``.env``) and runtime state (``data/``).
    """
    source_root = bundled_lifestyle_skills_root()
    if source_root is None:
        return []

    target_root = user_lifestyle_skills_root()
    target_root.mkdir(parents=True, exist_ok=True)
    installed: list[str] = []

    for skill_name in LIFESTYLE_SKILL_NAMES:
        src = source_root / skill_name
        if not (src / "SKILL.md").is_file():
            continue

        dst = target_root / skill_name
        if dst.is_symlink():
            if (dst.resolve() / "SKILL.md").is_file():
                installed.append(skill_name)
                continue
            dst.unlink()
        elif dst.exists() and not dst.is_dir():
            continue

        _copy_skill_tree_preserving_state(src, dst)
        installed.append(skill_name)

    return installed


def resolve_lifestyle_skill_dir(skill_name: str) -> Optional[Path]:
    """Resolve the best available directory for *skill_name*.

    Prefers the user-writable ``~/.agents/skills/<name>`` copy when present so
    runtime ``.env`` and ``data/`` writes always land outside read-only app bundles.
    """
    candidates: list[Path] = [user_lifestyle_skills_root() / skill_name]
    bundled_root = bundled_lifestyle_skills_root()
    if bundled_root is not None:
        candidates.append(bundled_root / skill_name)
    candidates.append(_repo_root() / ".agents" / "skills" / skill_name)

    for candidate in candidates:
        try:
            if candidate.is_dir() and (candidate / "SKILL.md").is_file():
                return candidate
        except OSError:
            continue
    return None


def build_lifestyle_mcp_spec(skill_name: str) -> Optional[Dict[str, Any]]:
    """Build an MCP stdio server specification for a lifestyle sub-agent."""
    if skill_name not in LIFESTYLE_MCP_SKILL_NAMES:
        return None
    skill_dir = resolve_lifestyle_skill_dir(skill_name)
    if skill_dir is None:
        return None
    server_script = skill_dir / "server.py"
    if not server_script.is_file():
        return None

    if getattr(sys, "frozen", False):
        return {
            "command": sys.executable,
            "args": ["-m", "ahub.lifestyle_runtime", "mcp", skill_name],
        }
    return {
        "command": sys.executable,
        "args": [str(server_script)],
    }


def _allowed_script_roots() -> tuple[Path, ...]:
    roots: list[Path] = [
        user_lifestyle_skills_root(),
        _repo_root() / ".agents" / "skills",
        _repo_root() / "ahub" / "agent_skills",
    ]
    bundled_root = bundled_lifestyle_skills_root()
    if bundled_root is not None:
        roots.append(bundled_root)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass) / "ahub" / "agent_skills")
    return tuple(roots)


def _is_within_allowed_roots(target: Path) -> bool:
    try:
        resolved = target.resolve(strict=True)
    except OSError:
        return False
    for root in _allowed_script_roots():
        try:
            resolved_root = root.resolve(strict=True)
        except OSError:
            continue
        if resolved == resolved_root or resolved_root in resolved.parents:
            return True
    return False


def run_python_script(script_path: Path, script_args: Sequence[str] = ()) -> int:
    """Execute *script_path* in-process with its directory on ``sys.path``."""
    resolved = script_path.resolve(strict=True)
    parent = str(resolved.parent)
    old_argv = list(sys.argv)
    old_path = list(sys.path)
    try:
        if parent not in sys.path:
            sys.path.insert(0, parent)
        sys.argv = [str(resolved), *[str(a) for a in script_args]]
        try:
            runpy.run_path(str(resolved), run_name="__main__")
        except SystemExit as exc:
            code = exc.code
            if code is None:
                return 0
            if isinstance(code, int):
                return code
            print(code, file=sys.stderr)
            return 1
        return 0
    finally:
        sys.argv = old_argv
        sys.path[:] = old_path


def run_lifestyle_mcp(skill_name: str) -> int:
    """Run the MCP ``server.py`` for a registered lifestyle sub-agent."""
    if skill_name not in LIFESTYLE_MCP_SKILL_NAMES:
        print(f"Unsupported lifestyle MCP skill: {skill_name}", file=sys.stderr)
        return 2
    ensure_lifestyle_skills_installed()
    skill_dir = resolve_lifestyle_skill_dir(skill_name)
    if skill_dir is None or not (skill_dir / "server.py").is_file():
        print(f"Lifestyle MCP server.py missing for: {skill_name}", file=sys.stderr)
        return 2
    return run_python_script(skill_dir / "server.py")


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) >= 2 and args[0] == "mcp":
        return run_lifestyle_mcp(args[1])

    if len(args) >= 2 and args[0] == "exec":
        raw_target = os.path.expanduser(args[1])
        target = Path(raw_target)
        if target.suffix.lower() != ".py" or not _is_within_allowed_roots(target):
            print(f"Refusing to run non-bundled script: {args[1]}", file=sys.stderr)
            return 2
        return run_python_script(target, args[2:])

    print(
        "Usage: python -m ahub.lifestyle_runtime {mcp <skill_name> | exec <script.py> [args...]}",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

