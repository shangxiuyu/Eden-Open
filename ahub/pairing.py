"""Agent pairing codes (WeChat-style claim ceremony).

When a self-onboarded agent connects via /ws/agent/connect without a known
owner, the gateway mints a short-lived, single-use **pairing code** and sends it
to the agent (which prints it / shows a QR). A logged-in user then pastes that
code into AHub ("连接/创建 AI" → 自定义 → 配对码), and the claim endpoint binds the
agent to that user's account.

This module is pure in-memory state + helpers (no AHub deps), so it's trivial to
test and import from both the gateway and the REST layer.
"""

from __future__ import annotations

import secrets
import string
import time
from dataclasses import dataclass
from typing import Dict, Optional

# Human-friendly code: 6 chars, unambiguous alphabet (no 0/O/1/I).
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
DEFAULT_TTL = 300  # seconds a pairing code stays valid


@dataclass
class PairingEntry:
    code: str
    agent_id: str
    agent_name: str
    created_at: float
    expires_at: float


class PairingRegistry:
    def __init__(self, ttl: int = DEFAULT_TTL):
        self.ttl = ttl
        self._by_code: Dict[str, PairingEntry] = {}
        self._by_agent: Dict[str, str] = {}  # agent_id -> code (latest)

    def _gen_code(self) -> str:
        while True:
            code = "".join(secrets.choice(_ALPHABET) for _ in range(6))
            if code not in self._by_code:
                return code

    def issue(self, agent_id: str, agent_name: str = "") -> PairingEntry:
        """Mint (or refresh) a pairing code for an agent. Replaces any prior
        code for the same agent so reconnects don't pile up stale codes."""
        self._purge_expired()
        old = self._by_agent.get(agent_id)
        if old:
            self._by_code.pop(old, None)
        now = time.time()
        entry = PairingEntry(
            code=self._gen_code(), agent_id=agent_id, agent_name=agent_name,
            created_at=now, expires_at=now + self.ttl,
        )
        self._by_code[entry.code] = entry
        self._by_agent[agent_id] = entry.code
        return entry

    def claim(self, code: str) -> Optional[PairingEntry]:
        """Validate + consume a code. Returns the entry, or None if the code is
        unknown/expired. Single-use: the code is removed on success."""
        self._purge_expired()
        entry = self._by_code.get((code or "").strip().upper())
        if not entry:
            return None
        # consume
        self._by_code.pop(entry.code, None)
        if self._by_agent.get(entry.agent_id) == entry.code:
            self._by_agent.pop(entry.agent_id, None)
        return entry

    def drop_agent(self, agent_id: str) -> None:
        """Forget any pending code for an agent (e.g. on disconnect)."""
        code = self._by_agent.pop(agent_id, None)
        if code:
            self._by_code.pop(code, None)

    def _purge_expired(self) -> None:
        now = time.time()
        dead = [c for c, e in self._by_code.items() if e.expires_at < now]
        for c in dead:
            e = self._by_code.pop(c, None)
            if e and self._by_agent.get(e.agent_id) == c:
                self._by_agent.pop(e.agent_id, None)


# Process-wide registry shared by the gateway and the REST claim endpoint.
registry = PairingRegistry()
