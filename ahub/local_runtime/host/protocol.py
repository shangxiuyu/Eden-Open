"""Wire protocol frames for `eden-agentd` (L1 process relay host)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional


def encode_frame(payload: Mapping[str, Any]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def decode_frame(raw: bytes) -> Optional[Dict[str, Any]]:
    line = raw.decode("utf-8", errors="replace").strip()
    if not line:
        return None
    try:
        parsed = json.loads(line)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


@dataclass(frozen=True)
class RelayDataChunk:
    relay_id: str
    stream: str  # stdout | stderr
    seq: int
    data: str


@dataclass(frozen=True)
class RelayExitInfo:
    relay_id: str
    returncode: int
    last_seq: int
