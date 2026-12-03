"""Universal environment and PATH sanitation helpers for Eden/AHub.

Ensures that child processes, agent connectors, CLI engines, and runtime adapters
receive a clean, valid, and robust execution environment across all operating
systems and user environments without hardcoded developer paths.
"""

from __future__ import annotations

import os
import re
import site
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence


def sanitize_path_string(raw_path: Optional[str] = None, extra_dirs: Optional[Sequence[str]] = None) -> str:
    """Clean and normalize a PATH string.

    1. Splits multi-line text (e.g. from broken shell exports or invalid subcommands).
    2. Strips whitespace, quotes, and invalid/non-directory garbage tokens.
    3. Guarantees essential system and user binary locations are included in priority order.
    4. Deduplicates while preserving order.
    """
    if raw_path is None:
        raw_path = os.environ.get("PATH", "")

    # Split by standard path separator as well as newlines / carriage returns
    raw_tokens: List[str] = []
    for line in str(raw_path).replace("\r", "\n").split("\n"):
        line = line.strip()
        if not line:
            continue
        for chunk in line.split(os.pathsep):
            chunk = chunk.strip().strip("'\"")
            if chunk:
                raw_tokens.append(chunk)

    if extra_dirs:
        # Prepend explicit extra directories
        for ed in reversed(extra_dirs):
            if ed and isinstance(ed, str):
                ed_clean = ed.strip().strip("'\"")
                if ed_clean and ed_clean not in raw_tokens:
                    raw_tokens.insert(0, ed_clean)

    # Standard fallback candidate directories for macOS / Linux
    home = str(Path.home())
    standard_fallbacks = [
        "/opt/homebrew/bin",
        "/opt/homebrew/sbin",
        "/usr/local/bin",
        "/usr/local/sbin",
        "/usr/bin",
        "/bin",
        "/usr/sbin",
        "/sbin",
        os.path.join(home, ".local", "bin"),
        os.path.join(home, ".cargo", "bin"),
        os.path.join(home, ".npm-global", "bin"),
        os.path.join(home, ".bun", "bin"),
        os.path.join(home, ".pyenv", "shims"),
        os.path.join(home, ".pyenv", "bin"),
    ]

    # Combine tokens and fallbacks
    all_candidates = list(raw_tokens)
    for fb in standard_fallbacks:
        if fb not in all_candidates and os.path.isdir(fb):
            all_candidates.append(fb)

    cleaned_paths: List[str] = []
    seen = set()

    for item in all_candidates:
        # Filter out obvious non-path strings, shell error messages, or multiline noise
        if not item:
            continue
        if any(bad_marker in item for bad_marker in (
            "Unknown command",
            "To see a list",
            "npm help",
            "command not found",
            "error:",
            "Error:",
            "\n",
            "\t",
        )):
            continue
        # Check basic path sanity (starts with / on Unix, or driver letter on Windows)
        if os.name == "posix" and not item.startswith("/"):
            continue
        if item in seen:
            continue

        seen.add(item)
        cleaned_paths.append(item)

    return os.pathsep.join(cleaned_paths)


def get_clean_subprocess_env(
    custom_env: Optional[Dict[str, str]] = None,
    extra_paths: Optional[Sequence[str]] = None,
) -> Dict[str, str]:
    """Return a sanitized copy of os.environ merged with custom_env."""
    env = os.environ.copy()
    if custom_env:
        for k, v in custom_env.items():
            if v is not None:
                env[str(k)] = str(v)

    env["PATH"] = sanitize_path_string(env.get("PATH"), extra_dirs=extra_paths)
    return env


def get_dynamic_site_packages() -> List[str]:
    """Discover Python site-packages dynamically across current user and system interpreters."""
    candidates: List[str] = []

    # 1. Current runtime site-packages
    try:
        if hasattr(site, "getsitepackages"):
            for p in site.getsitepackages():
                if p and os.path.isdir(p) and p not in candidates:
                    candidates.append(p)
    except Exception:
        pass

    # 2. User-specific site-packages
    try:
        if hasattr(site, "getusersitepackages"):
            user_site = site.getusersitepackages()
            if user_site and os.path.isdir(user_site) and user_site not in candidates:
                candidates.append(user_site)
    except Exception:
        pass

    # 3. Standard macOS framework site-packages for common Python 3 versions
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}"
    home = Path.home()
    framework_dirs = [
        f"/Library/Frameworks/Python.framework/Versions/{py_ver}/lib/python{py_ver}/site-packages",
        f"/Library/Frameworks/Python.framework/Versions/3.13/lib/python3.13/site-packages",
        f"/Library/Frameworks/Python.framework/Versions/3.12/lib/python3.12/site-packages",
        str(home / "Library" / "Python" / py_ver / "lib" / "python" / "site-packages"),
        str(home / "Library" / "Python" / "3.13" / "lib" / "python" / "site-packages"),
        str(home / "Library" / "Python" / "3.12" / "lib" / "python" / "site-packages"),
    ]

    for fd in framework_dirs:
        if os.path.isdir(fd) and fd not in candidates:
            candidates.append(fd)

    return candidates
