"""OSC 7501 (Program Status Protocol) incremental parser for PTY streams.

Mirrors Orca's `src/shared/program-status/` parser:
  - Extracts `ESC ] 7501 ; <payload> (BEL | ESC \\)` frames from raw PTY output,
    even when frames are split across arbitrary read chunk boundaries.
  - Recognizes probe queries (`OSC 7501 ; ?`) so the terminal host can answer
    and unlock live status reporting from Claude Code, Grok, Codex, Pi, Kimi, etc.
  - Emits normalized `ProgramStatusReport` records without corrupting visible
    terminal bytes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple


ESC = "\x1b"
BEL = "\x07"
OSC_PREFIX = "\x1b]7501;"

# Map upstream program app IDs to Eden's canonical runtime_id.
APP_TO_RUNTIME_ID: Dict[str, str] = {
    "claude-code": "claude",
    "claude": "claude",
    "codex": "codex",
    "grok-build": "grok",
    "grok": "grok",
    "kimi-code": "kimi",
    "kiro-cli": "kiro",
    "pi": "pi",
    "omp": "omp",
    "opencode": "opencode",
    "hermes": "hermes",
    "antigravity": "antigravity",
}


@dataclass(frozen=True)
class ProgramStatusReport:
    """One parsed OSC 7501 status record emitted by a CLI agent in a PTY."""

    is_probe: bool = False
    state: str = ""          # idle | working | blocked | done | error
    blocked_kind: str = ""   # permission | question | auth
    message: str = ""
    app: str = ""
    runtime_id: str = ""
    raw_fields: Dict[str, str] = field(default_factory=dict)


def parse_osc7501_payload(payload: str) -> ProgramStatusReport:
    trimmed = payload.strip()
    if trimmed == "?":
        return ProgramStatusReport(is_probe=True)

    fields: Dict[str, str] = {}
    for segment in trimmed.split(";"):
        part = segment.strip()
        if not part:
            continue
        if "=" in part:
            key, val = part.split("=", 1)
            fields[key.strip().lower()] = val.strip()
        elif "state" not in fields:
            fields["state"] = part.lower()

    app = fields.get("app", "")
    runtime_id = APP_TO_RUNTIME_ID.get(app.lower(), app.lower()) if app else ""
    return ProgramStatusReport(
        is_probe=False,
        state=fields.get("state", "").lower(),
        blocked_kind=fields.get("kind", "").lower(),
        message=fields.get("msg", "") or fields.get("message", ""),
        app=app,
        runtime_id=runtime_id,
        raw_fields=fields,
    )


class Osc7501StreamParser:
    """Stateful incremental parser handling OSC 7501 frames split across chunks."""

    def __init__(self, *, max_pending_bytes: int = 8192) -> None:
        self._pending = ""
        self._max_pending_bytes = max_pending_bytes

    def feed(self, chunk: str) -> Tuple[str, List[ProgramStatusReport]]:
        """Feed raw terminal text; return `(clean_visible_text, reports)`."""
        data = self._pending + chunk
        self._pending = ""
        visible: List[str] = []
        reports: List[ProgramStatusReport] = []

        idx = 0
        length = len(data)
        while idx < length:
            start = data.find(OSC_PREFIX, idx)
            if start == -1:
                # Preserve trailing partial prefix (e.g., chunk ends with "\x1b]750").
                tail_keep = self._partial_prefix_len(data[idx:])
                if tail_keep > 0:
                    visible.append(data[idx : length - tail_keep])
                    self._pending = data[length - tail_keep :]
                else:
                    visible.append(data[idx:])
                break

            if start > idx:
                visible.append(data[idx:start])

            body_start = start + len(OSC_PREFIX)
            end_pos, next_idx = self._find_terminator(data, body_start)
            if end_pos == -1:
                if length - start > self._max_pending_bytes:
                    # Malformed/unterminated sequence: flush as visible to avoid stalling.
                    visible.append(data[start:])
                    break
                self._pending = data[start:]
                break

            payload = data[body_start:end_pos]
            reports.append(parse_osc7501_payload(payload))
            idx = next_idx

        return "".join(visible), reports

    @staticmethod
    def _find_terminator(data: str, start: int) -> Tuple[int, int]:
        bel = data.find(BEL, start)
        st = data.find(ESC + "\\", start)
        if bel == -1 and st == -1:
            return -1, -1
        if bel != -1 and (st == -1 or bel < st):
            return bel, bel + 1
        return st, st + 2

    @staticmethod
    def _partial_prefix_len(tail: str) -> int:
        max_len = min(len(tail), len(OSC_PREFIX) - 1)
        for size in range(max_len, 0, -1):
            if OSC_PREFIX.startswith(tail[-size:]):
                return size
        return 0
