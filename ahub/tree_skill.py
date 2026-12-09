"""Integration bridge between Eden and the standalone Tree Personal Context Skill.

Tree is the single source of truth for the user's personal context vault
(``TREE_HOME`` -> ``~/.config/tree/home`` -> ``~/Desktop/Tree``). Eden bundles
the latest ``tree`` skill under ``ahub/agent_skills/tree`` and auto-installs it
for fresh desktop users without ever overwriting an existing external install.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _meipass_root() -> Optional[Path]:
    raw = getattr(sys, "_MEIPASS", None)
    if raw:
        return Path(raw).resolve()
    return None


def bundled_tree_skill_dir() -> Optional[Path]:
    """Return the bundled ``tree`` skill directory if present."""
    candidates: list[Path] = []
    meipass = _meipass_root()
    if meipass is not None:
        candidates.append(meipass / "ahub" / "agent_skills" / "tree")
    candidates.append(_repo_root() / "ahub" / "agent_skills" / "tree")
    candidates.append(_repo_root() / ".agents" / "skills" / "tree")
    for candidate in candidates:
        if (candidate / "SKILL.md").is_file() and (candidate / "scripts" / "tree").is_file():
            return candidate.resolve()
    return None


def _tree_home_pointer_file() -> Path:
    cfg_home = os.environ.get("TREE_CONFIG_HOME", "").strip()
    if cfg_home:
        return Path(cfg_home).expanduser().resolve() / "home"
    return Path.home().resolve() / ".config" / "tree" / "home"


def resolve_tree_home() -> Path:
    """Resolve the canonical Tree vault root using the exact Tree Skill rules.

    Priority:
    1. ``TREE_HOME`` environment variable
    2. ``~/.config/tree/home`` pointer file (when non-empty)
    3. ``~/Desktop/Tree`` (or ``~/Tree`` when Desktop does not exist)
    """
    env_home = os.environ.get("TREE_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser().resolve()

    pointer = _tree_home_pointer_file()
    if pointer.is_file():
        try:
            raw = pointer.read_text(encoding="utf-8").strip()
            if raw:
                return Path(raw).expanduser().resolve()
        except OSError:
            pass

    home = Path.home().resolve()
    desktop = home / "Desktop"
    if desktop.is_dir():
        return (desktop / "Tree").resolve()
    return (home / "Tree").resolve()


def _candidate_installed_skill_dirs() -> list[Path]:
    home = Path.home().resolve()
    return [
        home / ".agents" / "skills" / "tree",
        home / "Tree" / "skills" / "tree",
        home / ".claude" / "skills" / "tree",
        home / ".codex" / "skills" / "tree",
        home / ".gemini" / "config" / "skills" / "tree",
        home / ".gemini" / "skills" / "tree",
        home / ".cursor" / "skills-cursor" / "tree",
        home / ".trae" / "skills" / "tree",
        home / ".hermes" / "skills" / "tree",
        home / ".minimax" / "skills" / "tree",
    ]


def find_installed_tree_skill() -> Optional[Path]:
    """Locate an already-installed Tree skill on the user's machine."""
    for candidate in _candidate_installed_skill_dirs():
        try:
            if (candidate / "SKILL.md").is_file() and (candidate / "scripts" / "tree").is_file():
                return candidate.resolve()
        except OSError:
            continue
    return None


def _is_valid_tree_vault(root: Path) -> bool:
    if not root.is_dir():
        return False
    return (root / ".tree" / "config.json").is_file() or (root / "README.md").is_file()


def get_tree_skill_status() -> Dict[str, Any]:
    """Return current Tree Skill installation and vault readiness status."""
    installed = find_installed_tree_skill()
    bundled = bundled_tree_skill_dir()
    vault_path = resolve_tree_home()
    vault_exists = vault_path.is_dir()
    initialized = _is_valid_tree_vault(vault_path)

    source = "none"
    active_skill: Optional[Path] = installed
    if installed is not None:
        source = "external"
        if bundled is not None and installed == bundled:
            source = "bundled"
    elif bundled is not None:
        source = "bundled"
        active_skill = bundled

    return {
        "skillInstalled": installed is not None,
        "skillPath": str(active_skill) if active_skill is not None else None,
        "bundledAvailable": bundled is not None,
        "vaultPath": str(vault_path),
        "vaultExists": vault_exists,
        "initialized": initialized,
        "source": source,
    }


def _copy_tree_skill(src: Path, dst: Path) -> None:
    if dst.exists() and not dst.is_dir():
        dst.unlink()
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        src,
        dst,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", ".git"),
    )
    cli_script = dst / "scripts" / "tree"
    if cli_script.is_file():
        try:
            mode = cli_script.stat().st_mode
            cli_script.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        except OSError:
            pass


def _resolve_python_executable() -> Optional[str]:
    """Find a real Python 3 interpreter (avoid frozen PyInstaller self-binary)."""
    if not getattr(sys, "frozen", False):
        return sys.executable
    for name in ("python3", "python"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _run_tree_cli(
    skill_dir: Path,
    args: list[str],
    vault_path: Optional[Path] = None,
    timeout: int = 20,
    stdin_text: Optional[str] = None,
    agent: str = "eden",
) -> tuple[bool, str, str]:
    script = skill_dir / "scripts" / "tree"
    if not script.is_file():
        return False, "", "Tree CLI script not found"
    python_bin = _resolve_python_executable()
    if not python_bin:
        return False, "", "Python interpreter not found"
    env = os.environ.copy()
    if vault_path is not None:
        env["TREE_HOME"] = str(vault_path)
    env["TREE_AGENT"] = agent or "eden"
    try:
        res = subprocess.run(
            [python_bin, str(script), *args],
            input=stdin_text,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return res.returncode == 0, (res.stdout or "").strip(), (res.stderr or "").strip()
    except Exception as exc:
        return False, "", str(exc)


def _active_tree_skill_dir() -> Optional[Path]:
    return find_installed_tree_skill() or bundled_tree_skill_dir()


def _eden_md_needs_tree_sync() -> bool:
    try:
        from ahub.eden_instructions import get_eden_instructions_path

        path = get_eden_instructions_path()
        if not path.is_file():
            return False
        text = path.read_text(encoding="utf-8", errors="ignore")
        return "安装或更新 Tree Skill 后，此处将自动同步" in text or "<!-- TREE-CONTEXT:START -->" not in text
    except Exception:
        return False


def run_tree_write(
    rel_path: str,
    content: str,
    *,
    reason: str = "Eden Agent 更新上下文页面",
    agent: str = "eden",
    vault_path: Optional[Path] = None,
) -> tuple[bool, str]:
    """Write a page via the standalone Tree Skill CLI (rules gate + frontmatter merge + git + sync)."""
    skill_dir = _active_tree_skill_dir()
    if skill_dir is None:
        return False, "Tree Skill 未安装"
    root = (vault_path or resolve_tree_home()).resolve()
    # Complete the README rules gate for this agent identity before writing.
    _run_tree_cli(skill_dir, ["rules", "--agent", agent], vault_path=root, agent=agent)
    ok, out, err = _run_tree_cli(
        skill_dir,
        ["write", rel_path, "--reason", reason, "--agent", agent, "--stdin"],
        vault_path=root,
        stdin_text=content,
        agent=agent,
    )
    return ok, (out if ok else (err or out or "Tree CLI 写入失败"))


def run_tree_delete(
    rel_path: str,
    *,
    reason: str = "Eden Agent 删除过期页面",
    agent: str = "eden",
    vault_path: Optional[Path] = None,
) -> tuple[bool, str]:
    """Delete a page via the standalone Tree Skill CLI."""
    skill_dir = _active_tree_skill_dir()
    if skill_dir is None:
        return False, "Tree Skill 未安装"
    root = (vault_path or resolve_tree_home()).resolve()
    _run_tree_cli(skill_dir, ["rules", "--agent", agent], vault_path=root, agent=agent)
    ok, out, err = _run_tree_cli(
        skill_dir,
        ["delete", rel_path, "--reason", reason, "--agent", agent],
        vault_path=root,
        agent=agent,
    )
    return ok, (out if ok else (err or out or "Tree CLI 删除失败"))


def ensure_tree_skill_installed(
    *,
    init_vault: bool = True,
    mount_clients: bool = True,
) -> Dict[str, Any]:
    """Ensure the standalone Tree Skill is installed for Eden desktop users.

    - Never overwrites a user's existing external Tree Skill installation or symlink.
    - For fresh installs, copies the bundled Tree Skill to ``~/.agents/skills/tree``,
      initializes the canonical vault (``~/Desktop/Tree`` unless ``TREE_HOME`` or
      ``~/.config/tree/home`` is set), and runs ``install-skill`` to wire up
      installed AI clients.
    """
    existing = find_installed_tree_skill()
    skill_dir = existing
    installed_now = False

    if skill_dir is None:
        bundled = bundled_tree_skill_dir()
        if bundled is not None:
            target = Path.home().resolve() / ".agents" / "skills" / "tree"
            if target.is_symlink() and not target.exists():
                target.unlink()
            if not target.exists():
                _copy_tree_skill(bundled, target)
                installed_now = True
            if (target / "SKILL.md").is_file() and (target / "scripts" / "tree").is_file():
                skill_dir = target.resolve()

    vault_path = resolve_tree_home()
    vault_initialized_now = False
    clients_mounted_now = False

    if skill_dir is not None:
        if init_vault and not _is_valid_tree_vault(vault_path):
            vault_initialized_now, _, _ = _run_tree_cli(skill_dir, ["init"], vault_path=vault_path)
        if mount_clients and installed_now:
            clients_mounted_now, _, _ = _run_tree_cli(skill_dir, ["install-skill"], vault_path=vault_path)
        elif mount_clients and _is_valid_tree_vault(vault_path) and _eden_md_needs_tree_sync():
            _run_tree_cli(skill_dir, ["sync-global"], vault_path=vault_path)

    status = get_tree_skill_status()
    status.update(
        {
            "installedNow": installed_now,
            "vaultInitializedNow": vault_initialized_now,
            "clientsMountedNow": clients_mounted_now,
        }
    )
    return status
