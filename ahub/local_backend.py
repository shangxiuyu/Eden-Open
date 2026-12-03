"""Resolve the base URL of the local Eden backend.

CLIs like Codex read their provider from a fixed config file, so the address Eden
writes into that file has to be the one this backend is really listening on. A
packaged desktop build is handed a free port at launch (see
``ahub-desktop/backend_port.js``) and publishes it to
``~/.eden/runtime/backend.json``, so ``:8000`` is a last resort for a bare
backend rather than a default -- writing it into a user's config is how a
switched model ends up talking to nothing.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

DESCRIPTOR_PATH = Path.home() / ".eden" / "runtime" / "backend.json"
DEFAULT_BASE = "http://127.0.0.1:8000"

# Where the local Responses/Chat gateway is mounted on this backend.
GATEWAY_PREFIX = "/api/local-model-gateway/v1"


def read_descriptor() -> Optional[dict[str, Any]]:
    """The port the desktop app reserved, or None when there is no usable one."""
    try:
        data = json.loads(DESCRIPTOR_PATH.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def local_backend_base_url() -> str:
    """This backend's own base URL, without a trailing slash.

    ``AHUB_BASE`` is an explicit override (tests, and anything handed the address
    directly). Next comes ``AHUB_PORT``, which is this *backend's* listener and
    therefore more trustworthy than a descriptor another process wrote; the
    descriptor is what answers for callers that are not the backend at all.
    """
    injected = (os.environ.get("AHUB_BASE") or "").strip()
    if injected:
        return injected.rstrip("/")

    port = (os.environ.get("AHUB_PORT") or "").strip()
    if port.isdigit() and int(port) > 0:
        return f"http://127.0.0.1:{int(port)}"

    base = str((read_descriptor() or {}).get("base") or "").strip()
    if base:
        return base.rstrip("/")

    return DEFAULT_BASE


def gateway_base_url() -> str:
    """The base URL a CLI's provider block should point at."""
    return local_backend_base_url() + GATEWAY_PREFIX


def gateway_anthropic_base_url() -> str:
    """The same mount point, minus the `/v1` the Anthropic SDK appends itself.

    Claude Code is handed this and then posts to `<base>/v1/messages`, which is
    the route the gateway serves. Including the `/v1` here would produce
    `/v1/v1/messages`, which is a 404 -- and a 404 looks like a dead backend.
    """
    return local_backend_base_url() + GATEWAY_PREFIX.removesuffix("/v1")
