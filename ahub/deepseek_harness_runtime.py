"""DeepSeek Harness discovery and ACP launch via official desktop bundle or CLI.

Prefers the standalone ``dsh`` binary shipped inside the official DeepSeek
Harness desktop installer (macOS ``DeepSeek Harness.app``, Windows/Linux
desktop installs) or a globally installed ``dsh`` CLI, avoiding any GitHub
source checkout or 1.3 GB pnpm build for end users.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from ahub.cli_resolver import CliResolution, gui_safe_path

DSH_COMMAND_ENV = "AHUB_DSH_BIN"
DSH_ROOT_ENV = "AHUB_DEEPSEEK_HARNESS_PATH"
DSH_MACOS_APP_NAMES = ("DeepSeek Harness.app", "DeepSeekHarness.app")
DSH_WINDOWS_DIR_NAMES = ("DeepSeek Harness", "DeepSeekHarness")
DSH_LINUX_ROOTS = (
    "/opt/DeepSeek Harness",
    "/opt/DeepSeekHarness",
    "~/.local/share/DeepSeek Harness",
)


@dataclass(frozen=True)
class DeepSeekHarnessLaunchSpec:
    """Resolved ACP subprocess command and environment for DeepSeek Harness."""

    executable: str
    command: tuple[str, ...]
    env: dict[str, str]
    source: str  # "desktop_bundle" | "cli"


def _default_is_executable(path: str, platform_name: str) -> bool:
    if not path:
        return False
    p = Path(path)
    if not p.is_file():
        return False
    if platform_name == "win32":
        return True
    return os.access(path, os.X_OK)


def _dsh_from_app_dir(
    directory: str,
    platform_name: str,
    is_executable: Callable[[str], bool],
) -> Optional[str]:
    root = Path(directory)
    if platform_name == "darwin":
        candidates = [root / "Contents" / "Resources" / "runtime" / "cli" / "bin" / "dsh"]
    elif platform_name == "win32":
        candidates = [
            root / "resources" / "runtime" / "cli" / "bin" / "dsh.cmd",
            root / "resources" / "runtime" / "cli" / "bin" / "dsh.exe",
            root / "resources" / "runtime" / "cli" / "bin" / "dsh",
        ]
    elif platform_name == "linux":
        candidates = [root / "resources" / "runtime" / "cli" / "bin" / "dsh"]
    else:
        return None
    for cand in candidates:
        if is_executable(str(cand)):
            return str(cand)
    return None


def _bundle_dsh_candidates(env: Mapping[str, str], platform_name: str) -> list[str]:
    candidates: list[str] = []
    if platform_name == "darwin":
        home = Path(env.get("HOME") or str(Path.home()))
        for app_name in DSH_MACOS_APP_NAMES:
            candidates.append(
                str(Path("/Applications") / app_name / "Contents" / "Resources" / "runtime" / "cli" / "bin" / "dsh")
            )
            candidates.append(
                str(home / "Applications" / app_name / "Contents" / "Resources" / "runtime" / "cli" / "bin" / "dsh")
            )
    elif platform_name == "win32":
        roots: list[Path] = []
        for base_var in ("LOCALAPPDATA", "ProgramFiles", "PROGRAMFILES"):
            base_val = env.get(base_var)
            if not base_val:
                continue
            base_path = Path(base_val)
            parent = base_path / "Programs" if base_var == "LOCALAPPDATA" else base_path
            for dir_name in DSH_WINDOWS_DIR_NAMES:
                roots.append(parent / dir_name)
        for root in roots:
            for bin_name in ("dsh.cmd", "dsh.exe", "dsh"):
                candidates.append(str(root / "resources" / "runtime" / "cli" / "bin" / bin_name))
    elif platform_name == "linux":
        for raw_root in DSH_LINUX_ROOTS:
            root = Path(os.path.expanduser(raw_root))
            candidates.append(str(root / "resources" / "runtime" / "cli" / "bin" / "dsh"))
    return candidates


def resolve_dsh_executable(
    *,
    configured_path: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    platform_name: Optional[str] = None,
    is_executable: Optional[Callable[[str], bool]] = None,
    is_dir: Optional[Callable[[str], bool]] = None,
) -> tuple[Optional[str], str, list[str]]:
    """Resolve ``dsh`` from desktop app bundle or PATH.

    Returns ``(executable_path, source_kind, checked_candidates)``.
    """
    active_env = env or os.environ
    plat = platform_name or sys.platform
    exe_check = is_executable or (lambda cand: _default_is_executable(cand, plat))
    dir_check = is_dir or os.path.isdir
    checked: list[str] = []

    raw_configured = (
        configured_path
        if configured_path is not None
        else (active_env.get(DSH_COMMAND_ENV) or "")
    )
    configured = str(raw_configured).strip()
    if configured:
        expanded = os.path.expandvars(os.path.expanduser(configured))
        checked.append(expanded)
        if dir_check(expanded):
            bundled = _dsh_from_app_dir(expanded, plat, exe_check)
            if bundled:
                return bundled, "desktop_bundle", checked
            return None, "desktop_bundle", checked
        if exe_check(expanded):
            source = "desktop_bundle" if "DeepSeek" in expanded else "cli"
            return expanded, source, checked
        resolved_cmd = shutil.which(expanded, path=gui_safe_path(dict(active_env)))
        if resolved_cmd and exe_check(resolved_cmd):
            checked.append(resolved_cmd)
            return resolved_cmd, "cli", checked
        return None, "cli", checked

    # 1. Official DeepSeek Harness desktop app bundle
    for candidate in _bundle_dsh_candidates(active_env, plat):
        checked.append(candidate)
        if exe_check(candidate):
            return candidate, "desktop_bundle", checked

    # 2. Global `dsh` binary on GUI-safe PATH
    search_path = gui_safe_path(dict(active_env))
    checked.append(f"PATH({search_path})")
    for bin_name in (("dsh.cmd", "dsh.exe", "dsh") if plat == "win32" else ("dsh",)):
        found = shutil.which(bin_name, path=search_path)
        if found and exe_check(found):
            return found, "cli", checked

    return None, "cli", checked


def resolve_dsh_cli_resolution(
    configured_path: Optional[str] = None,
    *,
    env: Optional[Mapping[str, str]] = None,
    platform_name: Optional[str] = None,
) -> CliResolution:
    """Return a ``CliResolution`` compatible with ``ahub.cli_runtime_registry``."""
    executable, _source, checked = resolve_dsh_executable(
        configured_path=configured_path,
        env=env,
        platform_name=platform_name,
    )
    return CliResolution(name="dsh", path=executable, checked=checked)


def build_dsh_acp_launch(
    *,
    configured_path: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    extra_args: Sequence[str] = (),
    platform_name: Optional[str] = None,
    is_executable: Optional[Callable[[str], bool]] = None,
    is_dir: Optional[Callable[[str], bool]] = None,
) -> DeepSeekHarnessLaunchSpec:
    """Build ACP launch command and environment for DeepSeek Harness ``dsh``."""
    plat = platform_name or sys.platform
    base_env = dict(env or os.environ)
    executable, source, checked = resolve_dsh_executable(
        configured_path=configured_path,
        env=base_env,
        platform_name=plat,
        is_executable=is_executable,
        is_dir=is_dir,
    )
    if not executable:
        checked_str = ", ".join(checked[-5:]) or "standard install directories"
        raise FileNotFoundError(
            f"DeepSeek Harness app or dsh CLI was not found (checked: {checked_str})"
        )

    child_env = dict(base_env)
    exe_path = Path(executable).resolve()
    extra_path_dirs: list[str] = [str(exe_path.parent)]
    # When launching from DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh,
    # also expose runtime/bin (bundled node) on PATH.
    runtime_bin = exe_path.parent.parent.parent / "bin"
    if runtime_bin.is_dir():
        extra_path_dirs.append(str(runtime_bin))
    existing_path = child_env.get("PATH", "")
    child_env["PATH"] = os.pathsep.join(
        [*extra_path_dirs, *([existing_path] if existing_path else [])]
    )

    command: tuple[str, ...] = (
        executable,
        "--profile",
        "acp",
        *[str(arg) for arg in extra_args if str(arg)],
    )
    return DeepSeekHarnessLaunchSpec(
        executable=executable,
        command=command,
        env=child_env,
        source=source,
    )


def build_dsh_web_launch(
    *,
    port: int = 3080,
    host: str = "127.0.0.1",
    trusted_hosts: Sequence[str] = (),
    configured_path: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    platform_name: Optional[str] = None,
    is_executable: Optional[Callable[[str], bool]] = None,
    is_dir: Optional[Callable[[str], bool]] = None,
) -> DeepSeekHarnessLaunchSpec:
    """Build Web UI launch command and environment for DeepSeek Harness ``dsh``."""
    base_spec = build_dsh_acp_launch(
        configured_path=configured_path,
        env=env,
        platform_name=platform_name,
        is_executable=is_executable,
        is_dir=is_dir,
    )
    command: list[str] = [
        base_spec.executable,
        "--profile",
        "web",
        "--no-open",
        "--host",
        host,
        "--port",
        str(port),
    ]
    for authority in trusted_hosts:
        if authority:
            command.extend(("--trusted-host", str(authority)))
    return DeepSeekHarnessLaunchSpec(
        executable=base_spec.executable,
        command=tuple(command),
        env=base_spec.env,
        source=base_spec.source,
    )


def probe_dsh_version(
    configured_path: Optional[str] = None,
    *,
    timeout_seconds: float = 5.0,
    env: Optional[Mapping[str, str]] = None,
) -> tuple[bool, Optional[str]]:
    """Run ``dsh --version`` safely and return ``(ok, version_or_error)``."""
    executable, _source, _checked = resolve_dsh_executable(
        configured_path=configured_path,
        env=env,
    )
    if not executable:
        return False, "DeepSeek Harness executable was not found"

    probe_env = dict(env or os.environ)
    probe_env["NO_UPDATE_NOTIFIER"] = "1"
    probe_env["CI"] = "1"
    try:
        res = subprocess.run(
            [executable, "--version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout_seconds,
            env=probe_env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, f"Version probe timed out after {timeout_seconds:g}s"
    except OSError as exc:
        return False, str(exc)

    output = (res.stdout or "").strip()
    if res.returncode == 0 and output:
        match = re.search(r"\b(\d+\.\d+\.\d+(?:[-+.][0-9A-Za-z.-]+)?)\b", output)
        return True, (match.group(1) if match else output[:500])
    return False, output[:500] or f"Probe exited with {res.returncode}"
