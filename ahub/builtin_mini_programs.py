"""Locate immutable mini-program resources shipped with AHub.

The desktop backend runs with the user's data directory as its working
directory.  Built-in mini-program code therefore cannot be discovered relative
to ``cwd``: doing so makes an old copied app implementation silently win over
the version that was actually shipped with the application.
"""

from __future__ import annotations

import os
from pathlib import Path


def resource_root() -> Path | None:
    """Return the packaged built-in mini-program directory when available.

    Development uses the repository's ``mini_programs`` directory.  PyInstaller
    releases place the same resource at ``builtin_mini_programs`` beside the
    bundled ``ahub`` package.  An explicit environment override keeps local
    integration tests and custom desktop launchers deterministic.
    """
    override = os.environ.get("AHUB_BUILTIN_MINI_PROGRAMS_DIR")
    candidates = [
        Path(override).expanduser() if override else None,
        Path(__file__).resolve().parents[1] / "builtin_mini_programs",
        Path(__file__).resolve().parents[1] / "mini_programs",
    ]
    for candidate in candidates:
        if candidate and candidate.is_dir():
            return candidate.resolve()
    return None
