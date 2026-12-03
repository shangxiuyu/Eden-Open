"""Antigravity discovery and ACP launch via Antigravity IDE managed binary or CLI.

Prefers the ``agy`` binary maintained automatically by Antigravity IDE
(``~/.gemini/bin/agy`` on macOS/Linux, ``%USERPROFILE%\\.gemini\\bin\\agy.exe`` on
Windows) so users who only installed the desktop IDE can connect without a
separate CLI setup, then falls back to standalone ``agy`` CLI installs
(``~/.local/bin/agy``, Homebrew, PATH). Requires ``agy >= 1.5.8`` for native
``agy acp`` support.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Callable, Mapping, Optional, Sequence

from ahub.cli_resolver import CliResolution, gui_safe_path

ANTIGRAVITY_COMMAND_ENV = "AHUB_AGY_BIN"
ANTIGRAVITY_DISABLE_AUTO_UPDATE_ENV = "AGY_CLI_DISABLE_AUTO_UPDATE"
ANTIGRAVITY_DOWNLOAD_URL = "https://antigravity.google/"
ANTIGRAVITY_MIN_ACP_VERSION = (1, 5, 8)

_SEMVER_RE = re.compile(r"\b(\d+)\.(\d+)\.(\d+)\b")


@dataclass(frozen=True)
class AntigravityLaunchSpec:
    """Resolved ACP subprocess command and environment for Antigravity."""

    executable: str
    command: tuple[str, ...]
    env: dict[str, str]
    source: str  # "ide_managed" | "cli"


def _default_is_executable(path: str, platform_name: str) -> bool:
    if not path:
        return False
    p = Path(path)
    if not p.is_file():
        return False
    if platform_name == "win32":
        return True
    return os.access(path, os.X_OK)


def parse_semver(text: Optional[str]) -> Optional[tuple[int, int, int]]:
    if not text:
        return None
    m = _SEMVER_RE.search(text)
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def probe_antigravity_version(
    executable: str,
    *,
    timeout_seconds: float = 5.0,
    env: Optional[Mapping[str, str]] = None,
) -> tuple[bool, Optional[str]]:
    """Run ``agy --version`` and return ``(ok, version_or_error)``."""
    probe_env = dict(env or os.environ)
    probe_env.setdefault(ANTIGRAVITY_DISABLE_AUTO_UPDATE_ENV, "true")
    try:
        proc = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            env=probe_env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, f"Antigravity version probe timed out after {timeout_seconds:.1f}s"
    except OSError as exc:
        return False, str(exc)

    output = (proc.stdout or proc.stderr or "").strip()
    if proc.returncode != 0:
        return False, output or f"agy --version exited with code {proc.returncode}"
    m = _SEMVER_RE.search(output)
    return True, (m.group(0) if m else (output.splitlines()[0] if output else "unknown"))


def _ide_managed_candidates(env: Mapping[str, str], platform_name: str) -> list[str]:
    if platform_name == "win32":
        home_raw = env.get("USERPROFILE") or str(Path.home())
        home_win = PureWindowsPath(home_raw)
        return [
            str(home_win / ".gemini" / "bin" / "agy.exe"),
            str(home_win / ".gemini" / "bin" / "agy.cmd"),
            str(home_win / ".gemini" / "bin" / "agy"),
        ]
    home = Path(env.get("HOME") or str(Path.home()))
    return [str(home / ".gemini" / "bin" / "agy")]


def _standalone_cli_candidates(env: Mapping[str, str], platform_name: str) -> list[str]:
    if platform_name == "win32":
        home_raw = env.get("USERPROFILE") or str(Path.home())
        home_win = PureWindowsPath(home_raw)
        candidates: list[str] = []
        local_app_data = env.get("LOCALAPPDATA")
        if local_app_data:
            lad = PureWindowsPath(local_app_data)
            for name in ("agy.exe", "agy.cmd", "agy"):
                candidates.append(str(lad / "agy" / "bin" / name))
        for name in ("agy.exe", "agy.cmd", "agy"):
            candidates.append(str(home_win / ".local" / "bin" / name))
        return candidates
    home = Path(env.get("HOME") or str(Path.home()))
    return [
        str(home / ".local" / "bin" / "agy"),
        "/opt/homebrew/bin/agy",
        "/usr/local/bin/agy",
    ]


def _default_version_checker(executable: str, env: Mapping[str, str]) -> Optional[tuple[int, int, int]]:
    ok, detail = probe_antigravity_version(executable, timeout_seconds=3.0, env=env)
    return parse_semver(detail) if ok else None


def resolve_antigravity_executable(
    *,
    configured_path: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    platform_name: Optional[str] = None,
    is_executable: Optional[Callable[[str], bool]] = None,
    version_checker: Optional[Callable[[str], Optional[tuple[int, int, int]]]] = None,
    require_acp_version: bool = True,
) -> tuple[Optional[str], str, list[str], Optional[str]]:
    """Resolve an ``agy`` executable supporting ACP.

    Returns ``(executable_path, source_kind, checked_candidates, warning)``.
    """
    active_env = env or os.environ
    plat = platform_name or sys.platform
    exe_check = is_executable or (lambda cand: _default_is_executable(cand, plat))
    ver_check = version_checker or (lambda cand: _default_version_checker(cand, active_env))
    checked: list[str] = []
    outdated_note: Optional[str] = None

    def _accept(candidate: str, source: str) -> Optional[tuple[str, str]]:
        nonlocal outdated_note
        if not exe_check(candidate):
            return None
        if not require_acp_version:
            return candidate, source
        ver = ver_check(candidate)
        if ver is not None and ver < ANTIGRAVITY_MIN_ACP_VERSION:
            min_str = ".".join(str(x) for x in ANTIGRAVITY_MIN_ACP_VERSION)
            cur_str = ".".join(str(x) for x in ver)
            outdated_note = (
                f"检测到旧版 agy ({cur_str} @ {candidate})，需要 >= {min_str} 才支持 ACP；"
                f"请打开 Antigravity IDE 自动更新或前往 {ANTIGRAVITY_DOWNLOAD_URL} 更新。"
            )
            return None
        return candidate, source

    raw_configured = (
        configured_path
        if configured_path is not None
        else (active_env.get(ANTIGRAVITY_COMMAND_ENV) or "")
    )
    configured = str(raw_configured).strip()
    if configured:
        expanded = os.path.expandvars(os.path.expanduser(configured))
        checked.append(expanded)
        source = "ide_managed" if ".gemini" in expanded else "cli"
        hit = _accept(expanded, source)
        if hit:
            return hit[0], hit[1], checked, None
        resolved_cmd = shutil.which(expanded, path=gui_safe_path(dict(active_env)))
        if resolved_cmd:
            checked.append(resolved_cmd)
            hit = _accept(resolved_cmd, "cli")
            if hit:
                return hit[0], hit[1], checked, None
        return None, source, checked, outdated_note

    # 1. Antigravity IDE managed binary (~/.gemini/bin/agy)
    for candidate in _ide_managed_candidates(active_env, plat):
        checked.append(candidate)
        hit = _accept(candidate, "ide_managed")
        if hit:
            return hit[0], hit[1], checked, None

    # 2. Standalone CLI installs (~/.local/bin/agy, Homebrew, etc.)
    for candidate in _standalone_cli_candidates(active_env, plat):
        checked.append(candidate)
        hit = _accept(candidate, "cli")
        if hit:
            return hit[0], hit[1], checked, None

    # 3. Fallback to GUI-safe PATH
    search_path = gui_safe_path(dict(active_env))
    checked.append(f"PATH({search_path})")
    for bin_name in (("agy.exe", "agy.cmd", "agy") if plat == "win32" else ("agy",)):
        found = shutil.which(bin_name, path=search_path)
        if found:
            checked.append(found)
            source = "ide_managed" if ".gemini" in found else "cli"
            hit = _accept(found, source)
            if hit:
                return hit[0], hit[1], checked, None

    return None, "missing", checked, outdated_note


def resolve_antigravity_cli_resolution(
    configured_path: Optional[str] = None,
    *,
    env: Optional[Mapping[str, str]] = None,
    platform_name: Optional[str] = None,
) -> CliResolution:
    executable, _source, checked, warning = resolve_antigravity_executable(
        configured_path=configured_path,
        env=env,
        platform_name=platform_name,
    )
    return CliResolution(name="agy", path=executable, checked=checked, warning=warning)


def build_antigravity_acp_launch(
    *,
    configured_path: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    platform_name: Optional[str] = None,
    extra_args: Sequence[str] = (),
    skip_permissions: bool = True,
    is_executable: Optional[Callable[[str], bool]] = None,
    version_checker: Optional[Callable[[str], Optional[tuple[int, int, int]]]] = None,
) -> AntigravityLaunchSpec:
    """Build subprocess argv and env for ``agy acp``."""
    active_env = dict(env or os.environ)
    plat = platform_name or sys.platform
    executable, source, _checked, warning = resolve_antigravity_executable(
        configured_path=configured_path,
        env=active_env,
        platform_name=plat,
        is_executable=is_executable,
        version_checker=version_checker,
    )
    if not executable:
        raise FileNotFoundError(
            warning
            or (
                "未在本机检测到支持 ACP 的 Antigravity CLI（需要 >= 1.5.8）。"
                f"请前往官网安装并登录 Antigravity IDE：{ANTIGRAVITY_DOWNLOAD_URL}"
            )
        )

    launch_env = dict(active_env)
    # Disable background self-updater spawns so detached child processes don't pop up.
    if ANTIGRAVITY_DISABLE_AUTO_UPDATE_ENV not in launch_env:
        launch_env[ANTIGRAVITY_DISABLE_AUTO_UPDATE_ENV] = "true"

    args: list[str] = [executable, "acp"]
    if skip_permissions and "--dangerously-skip-permissions" not in extra_args:
        args.append("--dangerously-skip-permissions")
    args.extend(str(a) for a in extra_args if str(a).strip())
    return AntigravityLaunchSpec(
        executable=executable,
        command=tuple(args),
        env=launch_env,
        source=source,
    )
