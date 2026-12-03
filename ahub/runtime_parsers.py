"""Small protocol parsers shared by runtime-specific execution loops.

These parsers normalize only the transport envelope.  Tool, permission, and
transcript semantics stay in the owning adapter because those behaviors differ
between Claude Code and OpenCode.  The result is deliberately immutable so a
consumer cannot accidentally mutate the raw event while streaming it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional


@dataclass(frozen=True)
class RuntimeRecord:
    """One normalized record from a runtime's wire protocol."""

    family: str
    kind: str
    data: Mapping[str, Any] = field(default_factory=dict)
    payload: Mapping[str, Any] = field(default_factory=dict)


class ClaudeJsonlParser:
    family = "claude"

    def parse(self, raw: str | bytes | Mapping[str, Any]) -> Optional[RuntimeRecord]:
        data = _as_mapping(raw)
        if data is None:
            return None
        dtype = data.get("type")
        if dtype == "stream_event":
            event = data.get("event")
            return RuntimeRecord(
                family=self.family,
                kind="stream_event",
                data=data,
                payload=event if isinstance(event, dict) else {},
            )
        if dtype in {"assistant", "user", "result"}:
            return RuntimeRecord(self.family, str(dtype), data, data)
        if "error" in data:
            return RuntimeRecord(self.family, "error", data, data)
        if "result" in data:
            return RuntimeRecord(self.family, "result", data, data)
        if dtype:
            return RuntimeRecord(self.family, str(dtype), data, data)
        return RuntimeRecord(self.family, "unknown", data, data)


class OpenCodeSseParser:
    family = "opencode"

    def parse(self, raw: str | bytes | Mapping[str, Any]) -> Optional[RuntimeRecord]:
        data = _as_mapping(raw)
        if data is None:
            return None
        envelope = data.get("payload")
        if isinstance(envelope, dict):
            event_type = envelope.get("type")
            properties = envelope.get("properties", {})
            if not isinstance(properties, dict):
                properties = {}
            return RuntimeRecord(
                family=self.family,
                kind=str(event_type or "unknown"),
                data=data,
                payload=properties,
            )
        event_type = data.get("type")
        properties = data.get("properties", {})
        if not isinstance(properties, dict):
            properties = {}
        return RuntimeRecord(
            family=self.family,
            kind=str(event_type or "unknown"),
            data=data,
            payload=properties,
        )


class AcpEventParser:
    family = "acp"

    def parse(self, event: Any) -> Optional[RuntimeRecord]:
        kind = getattr(event, "kind", None)
        if not kind:
            return None
        payload = getattr(event, "payload", {})
        return RuntimeRecord(
            family=self.family,
            kind=str(kind),
            data=payload if isinstance(payload, dict) else {},
            payload=payload if isinstance(payload, dict) else {},
        )


def _as_mapping(raw: str | bytes | Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
    if isinstance(raw, Mapping):
        return raw
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, Mapping) else None

