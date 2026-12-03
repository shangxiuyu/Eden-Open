"""Shared turn-to-UI-message response id handling.

External AI runtimes often expose their own event ids, message ids, part ids,
or transcript ids. Those are useful for diagnostics, but they are not stable UI
message boundaries in Eden. A single user turn should normally update one Eden
message id until the adapter explicitly starts another turn.
"""

from __future__ import annotations

import uuid
from typing import Dict, Optional


class TurnResponseTracker:
    """Map an AHub session turn to one stable Eden response message id."""

    def __init__(self, prefix: str = ""):
        self.prefix = prefix
        self._active: Dict[str, str] = {}

    def _new_id(self) -> str:
        raw = str(uuid.uuid4())
        return f"{self.prefix}{raw}" if self.prefix else raw

    def begin(self, session_id: Optional[str]) -> str:
        key = session_id or ""
        response_id = self._new_id()
        self._active[key] = response_id
        return response_id

    def get(self, session_id: Optional[str], *, create: bool = True) -> Optional[str]:
        key = session_id or ""
        existing = self._active.get(key)
        if existing or not create:
            return existing
        return self.begin(session_id)

    def finish(self, session_id: Optional[str], response_id: Optional[str] = None) -> None:
        key = session_id or ""
        if response_id is not None and self._active.get(key) != response_id:
            return
        self._active.pop(key, None)

    def clear(self) -> None:
        self._active.clear()
