"""Helpers for finding local CLI binaries from GUI-launched AHub processes.

macOS GUI apps often start with a minimal PATH that misses Homebrew locations,
even though the same command works in the user's terminal. Keep the discovery
logic in one place so agents can be declarative and runtime repair stays
consistent.
"""

from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional


GUI_SAFE_PATHS = (
    str(Path.home() / ".eden" / "bin"),
    str(Path.home() / ".eden" / "runtime" / "node" / "bin"),
    "/opt/homebrew/bin",
    "/opt/homebrew/sbin",
    "/usr/local/bin",
    "/usr/local/sbin",
    "/usr/bin",
    "/bin",
    "/usr/sbin",
    "/sbin",
)


@functools.lru_cache(maxsize=1)
def _get_interactive_shell_path() -> List[str]:
    """Extract PATH from the user's login/interactive shell (e.g. zsh/bash).
    
    This matches the robust strategy used by OpenDesign, VS Code, and Raycast,
    guaranteeing that private PATH customizations in ~/.zshrc or ~/.bash_profile
    are accurately discovered even when AHub is launched from a desktop GUI.
    """
    if os.name == "nt":
        return []
    shell = os.environ.get("SHELL") or shutil.which("zsh") or shutil.which("bash") or "/bin/zsh"
    if not os.path.isfile(shell):
        return []
    try:
        res = subprocess.run(
            [shell, "-ilc", 'echo -n "__AHUB_PATH_START__${PATH}__AHUB_PATH_END__"'],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=1.5,
            check=False,
        )
        output = res.stdout or ""
        if "__AHUB_PATH_START__" in output and "__AHUB_PATH_END__" in output:
            path_str = output.split("__AHUB_PATH_START__")[1].split("__AHUB_PATH_END__")[0]
            return [p for p in path_str.split(os.pathsep) if p and os.path.isdir(p)]
    except Exception:
        pass
    return []


def _get_manager_paths() -> List[str]:
    """Scan standard developer version managers and toolchain directories."""
    home = Path.home()
    candidates: List[str] = [
        # Homebrew & system
        "/opt/homebrew/bin",
        "/opt/homebrew/sbin",
        "/usr/local/bin",
        "/usr/local/sbin",
        # Pipx & common unix local bins
        str(home / ".local" / "bin"),
        str(home / ".opencode" / "bin"),
        # Rust / Cargo
        str(home / ".cargo" / "bin"),
        # Bun & Deno
        str(home / ".bun" / "bin"),
        str(home / ".deno" / "bin"),
        # Node & package managers
        str(home / ".npm-global" / "bin"),
        str(home / ".npm" / "bin"),
        str(home / "Library" / "pnpm"),
        str(home / ".local" / "share" / "pnpm"),
        str(home / ".pnpm-global" / "bin"),
        str(home / ".yarn" / "bin"),
        str(home / ".config" / "yarn" / "global" / "node_modules" / ".bin"),
        str(home / ".volta" / "bin"),
        str(home / ".asdf" / "shims"),
        str(home / ".asdf" / "bin"),
        str(home / ".local" / "share" / "mise" / "shims"),
        # Conda / Python
        str(home / "miniconda3" / "bin"),
        str(home / "anaconda3" / "bin"),
        str(home / "miniforge3" / "bin"),
        str(home / ".conda" / "bin"),
    ]

    # Dynamically scan NVM installed node versions (reverse sorted for latest first)
    nvm_dir = home / ".nvm" / "versions" / "node"
    if nvm_dir.is_dir():
        try:
            for v_bin in sorted(nvm_dir.glob("v*/bin"), reverse=True):
                if v_bin.is_dir():
                    candidates.append(str(v_bin))
        except OSError:
            pass

    # Dynamically scan FNM current and default node aliases
    for fnm_dir in (
        home / ".local" / "share" / "fnm" / "current" / "bin",
        home / ".fnm" / "current" / "bin",
        home / ".local" / "share" / "fnm" / "aliases" / "default" / "bin",
    ):
        if fnm_dir.is_dir():
            candidates.append(str(fnm_dir))

    # Dynamically scan Python framework user bins (macOS)
    py_lib = home / "Library" / "Python"
    if py_lib.is_dir():
        try:
            for py_bin in sorted(py_lib.glob("*/bin"), reverse=True):
                if py_bin.is_dir():
                    candidates.append(str(py_bin))
        except OSError:
            pass

    return [p for p in candidates if os.path.isdir(p)]


@dataclass
class CliResolution:
    name: str
    path: Optional[str]
    checked: List[str]
    warning: Optional[str] = None

    @property
    def found(self) -> bool:
        return bool(self.path)


def gui_safe_path(base_env: Optional[dict] = None) -> str:
    """Return PATH with full developer toolchain and GUI-missing directories merged."""
    env = base_env or os.environ
    parts: List[str] = []
    seen = set()

    def _add(p: str):
        if not p:
            return
        real = os.path.realpath(p)
        if real not in seen and os.path.isdir(p):
            seen.add(real)
            parts.append(p)

    # 0. Eden-managed bin directory (shim for `eden`, `node`, etc.)
    _add(str(Path.home() / ".eden" / "bin"))

    # 1. Base environment PATH
    for p in (env.get("PATH") or "").split(os.pathsep):
        _add(p)

    # 2. Interactive user shell PATH (from ~/.zshrc / ~/.bashrc)
    for p in _get_interactive_shell_path():
        _add(p)

    # 3. Known package managers & version managers (NVM, FNM, PNPM, Volta, Cargo, etc.)
    for p in _get_manager_paths():
        _add(p)

    # 4. Standard system GUI fallback paths
    for p in GUI_SAFE_PATHS:
        _add(p)

    return os.pathsep.join(parts)


def gui_safe_env(base_env: Optional[dict] = None) -> dict:
    env = dict(base_env or os.environ)
    env["PATH"] = gui_safe_path(env)
    return env


def _expand_candidates(candidates: Iterable[Optional[str]]) -> List[str]:
    expanded: List[str] = []
    seen = set()
    for candidate in candidates:
        if not candidate:
            continue
        c = os.path.expandvars(os.path.expanduser(str(candidate)))
        if c and c not in seen:
            expanded.append(c)
            seen.add(c)
    return expanded


def _path_candidates(name: str, search_path: str) -> List[str]:
    """Return every executable matching ``name`` in PATH order."""
    candidates: List[str] = []
    seen = set()
    suffixes = ("",)
    if os.name == "nt":
        pathext = os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD;.PS1")
        suffixes = ("", *pathext.lower().split(";"))

    for directory in (search_path or "").split(os.pathsep):
        if not directory:
            continue
        for suffix in suffixes:
            target_name = name + suffix if suffix and not name.lower().endswith(suffix) else name
            candidate = os.path.join(directory, target_name)
            if not os.path.isfile(candidate):
                continue
            real_candidate = os.path.realpath(candidate)
            if real_candidate not in seen and os.access(candidate, os.X_OK):
                candidates.append(candidate)
                seen.add(real_candidate)
    return candidates


@functools.lru_cache(maxsize=256)
def _version_key(candidate: str) -> Optional[tuple]:
    """Read a local CLI version without trusting PATH or invoking a shell."""
    env = os.environ.copy()
    # Suppress interactive upgrade checks or telemetry that cause --version to hang
    env["HERMES_CHECK_UPDATE"] = "0"
    env["NO_UPDATE_NOTIFIER"] = "1"
    env["CI"] = "1"
    try:
        result = subprocess.run(
            [candidate, "--version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=3,
            check=False,
            env=env,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    raw_output = result.stdout or ""
    # Strip parenthesized date strings like (2026.9.24) or (2026-09-24) to avoid treating release dates as semver
    cleaned_output = re.sub(r"\(\s*\d{4}[.-]\d{1,2}[.-]\d{1,2}\s*\)", "", raw_output)

    # 1. Prefer explicit semver prefixed with 'v' or 'version' (e.g. "v0.21.5", "version 1.2.3")
    match = re.search(r"(?:^|[\s_v/-])(?:v|version\s+)?(\d+)\.(\d+)\.(\d+)(?:[-+.]([0-9A-Za-z.-]+))?", cleaned_output, re.IGNORECASE)
    if not match:
        match = re.search(r"\b(\d+)\.(\d+)\.(\d+)(?:[-+.]([0-9A-Za-z.-]+))?\b", cleaned_output)
    if not match:
        return None
    major, minor, patch, suffix = match.groups()
    # A stable release sorts after the equivalent prerelease. The text suffix is
    # only a tie-breaker; local version selection should stay deterministic.
    return (
        int(major),
        int(minor),
        int(patch),
        1 if not suffix else 0,
        suffix or "",
    )


def _select_best_local_candidate(candidates: Iterable[str], target_name: Optional[str] = None) -> Optional[str]:
    """Prefer canonical binaries and highest semantic version among locally installed CLIs.

    Canonical match priority: If a target_name is supplied (e.g. 'hermes'), candidates whose
    executable basename matches target_name exactly are prioritized over aliases or fallback
    utilities (e.g. 'hermes-agent').
    """
    valid = [candidate for candidate in candidates if os.path.isfile(candidate) and os.access(candidate, os.X_OK)]
    if not valid:
        return None
    if len(valid) == 1:
        return valid[0]

    def candidate_score(candidate: str):
        exact_match = 0
        if target_name:
            basename = os.path.basename(candidate).lower()
            t_name = target_name.lower()
            if basename == t_name or basename == f"{t_name}.exe":
                exact_match = 1

        version = _version_key(candidate) or (-1, -1, -1, 0, "")
        return (exact_match, version)

    return max(valid, key=candidate_score)


def resolve_cli(
    name: str,
    *,
    configured_path: Optional[str] = None,
    env_var: Optional[str] = None,
    fallback_bins: Iterable[Optional[str]] = (),
    fallback_paths: Iterable[Optional[str]] = (),
) -> CliResolution:
    """Resolve a CLI binary using config, env, PATH, and declared fallbacks.

    ``fallback_bins`` covers drop-in executable names (for example an
    OpenCode-compatible fork), while ``fallback_paths`` covers fixed install
    locations. Both are resolved with the same GUI-safe PATH used for the
    primary binary so detection and launch remain symmetric.
    """
    checked: List[str] = []

    env_path = os.environ.get(env_var) if env_var else None
    direct_candidates = _expand_candidates([configured_path, env_path])
    for candidate in direct_candidates:
        checked.append(candidate)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return CliResolution(name=name, path=candidate, checked=checked)

    search_path = gui_safe_path()
    path_candidates: List[str] = []
    for candidate_name in (name, *fallback_bins):
        path_candidates.extend(_path_candidates(candidate_name, search_path))
    fallback_candidates = _expand_candidates(fallback_paths)
    found = _select_best_local_candidate([*path_candidates, *fallback_candidates], target_name=name)
    checked.append(f"PATH({search_path})")
    if found:
        warning = None
        preferred_path = shutil.which(name, path=search_path)
        if preferred_path and os.path.realpath(preferred_path) != os.path.realpath(found):
            warning = (
                f"检测到多个本地 `{name}`，Eden 已选择版本更高的 {found}，"
                f"而不是 PATH 优先的 {preferred_path}。"
            )
        elif shutil.which(name) != found:
            warning = f"当前后台 PATH 未包含 {Path(found).parent}，Eden 已自动补全并使用 {found}。"
        return CliResolution(name=name, path=found, checked=checked, warning=warning)

    for candidate in fallback_candidates:
        checked.append(candidate)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return CliResolution(name=name, path=candidate, checked=checked)

    return CliResolution(name=name, path=None, checked=checked)


def missing_cli_message(display_name: str, resolution: CliResolution) -> str:
    checked = "\n".join(f"- `{item}`" for item in resolution.checked[-8:])
    return (
        f"❌ **{display_name} 启动失败：未找到本地 CLI**\n\n"
        f"AHub 已自动检查常见安装位置，但没有找到可执行文件 `{resolution.name}`。\n\n"
        f"**已检查**：\n{checked}\n\n"
        "请先安装对应 CLI，或在 Agent 设置中指定可执行文件的绝对路径。"
    )
