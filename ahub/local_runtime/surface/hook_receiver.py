"""Loopback agent hook receiver & Chat/Terminal status store (L3).

Mirrors Orca's `agent-hooks/` precedence model:
  - Managed CLI hooks POST structured events (session_id, state, tool_name,
    tool_input) to `/api/local-runtime/hooks/event`.
  - OSC 7501 terminal reports act as an automatic fallback when hooks are
    absent or silent for `hook_silence_fallback_s` (120s).
  - For Claude Code POSIX `PreToolUse` hooks that request a synchronous
    decision (`blocking: true`), routes through `InteractionGate` with a bounded
    timeout (default 6s) and returns `hookSpecificOutput` (`allow` / `deny`).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from fastapi import APIRouter
from pydantic import BaseModel

from ..events import DecisionOutcome, PermissionOption, PermissionRequest
from ..interaction_gate import InteractionGate, classify_tool_read_only, get_interaction_gate
from .osc7501_parser import ProgramStatusReport


@dataclass
class PaneStatusRecord:
    pane_id: str
    room_id: str = ""
    runtime_id: str = ""
    provider_session_id: str = ""
    state: str = "idle"  # idle | working | blocked | done | error
    blocked_kind: str = ""
    message: str = ""
    source: str = "none"  # hook | osc7501 | none
    last_hook_at: float = 0.0
    updated_at: float = field(default_factory=time.time)

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "paneId": self.pane_id,
            "roomId": self.room_id,
            "runtimeId": self.runtime_id,
            "providerSessionId": self.provider_session_id,
            "state": self.state,
            "blockedKind": self.blocked_kind,
            "message": self.message,
            "source": self.source,
            "updatedAt": self.updated_at,
        }


class SurfaceStatusStore:
    """Arbitrates hook events and OSC 7501 reports per terminal/chat pane."""

    def __init__(self, *, hook_silence_fallback_s: float = 120.0) -> None:
        self._hook_silence_fallback_s = hook_silence_fallback_s
        self._panes: Dict[str, PaneStatusRecord] = {}

    def get(self, pane_id: str) -> Optional[PaneStatusRecord]:
        return self._panes.get(pane_id)

    def session_id_for_room(self, room_id: str) -> Optional[str]:
        candidates = [
            rec
            for rec in self._panes.values()
            if rec.room_id == room_id and rec.provider_session_id
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda r: r.updated_at, reverse=True)
        return candidates[0].provider_session_id

    def record_hook(
        self,
        *,
        pane_id: str,
        room_id: str = "",
        runtime_id: str = "",
        provider_session_id: str = "",
        state: str = "",
        blocked_kind: str = "",
        message: str = "",
        now: Optional[float] = None,
    ) -> PaneStatusRecord:
        ts = time.time() if now is None else now
        rec = self._panes.get(pane_id) or PaneStatusRecord(pane_id=pane_id)
        if room_id:
            rec.room_id = room_id
        if runtime_id:
            rec.runtime_id = runtime_id
        if provider_session_id:
            rec.provider_session_id = provider_session_id
        if state:
            rec.state = state
        rec.blocked_kind = blocked_kind
        if message:
            rec.message = message
        rec.source = "hook"
        rec.last_hook_at = ts
        rec.updated_at = ts
        self._panes[pane_id] = rec
        return rec

    def record_osc7501(
        self,
        *,
        pane_id: str,
        report: ProgramStatusReport,
        room_id: str = "",
        now: Optional[float] = None,
    ) -> PaneStatusRecord:
        ts = time.time() if now is None else now
        rec = self._panes.get(pane_id) or PaneStatusRecord(pane_id=pane_id)
        if room_id and not rec.room_id:
            rec.room_id = room_id
        if report.runtime_id and not rec.runtime_id:
            rec.runtime_id = report.runtime_id

        # Precedence invariant: hooks win unless silent for `hook_silence_fallback_s`.
        hook_active = rec.source == "hook" and (ts - rec.last_hook_at) < self._hook_silence_fallback_s
        if not hook_active:
            if report.state:
                rec.state = report.state
            rec.blocked_kind = report.blocked_kind
            if report.message:
                rec.message = report.message
            rec.source = "osc7501"
            rec.updated_at = ts

        self._panes[pane_id] = rec
        return rec


class HookEventBody(BaseModel):
    pane_id: str
    room_id: str = ""
    runtime_id: str = ""
    provider_session_id: str = ""
    event: str = ""           # PreToolUse | PostToolUse | Stop | Notification | Status
    state: str = ""
    tool_name: str = ""
    tool_input: Dict[str, Any] = {}
    message: str = ""
    blocking: bool = False
    decision_timeout_s: float = 6.0


_GLOBAL_SURFACE_STORE = SurfaceStatusStore()


def get_surface_status_store() -> SurfaceStatusStore:
    return _GLOBAL_SURFACE_STORE


def create_local_runtime_surface_router(
    *,
    store: Optional[SurfaceStatusStore] = None,
    gate: Optional[InteractionGate] = None,
) -> APIRouter:
    active_store = store or get_surface_status_store()
    active_gate = gate or get_interaction_gate()
    router = APIRouter(prefix="/api/local-runtime/hooks", tags=["local-runtime-hooks"])

    @router.post("/event")
    async def ingest_hook_event(body: HookEventBody):
        mapped_state = body.state
        ev = body.event.lower()
        is_blocking_pre_tool = body.blocking and ev == "pretooluse" and bool(body.tool_name)
        if not mapped_state:
            if is_blocking_pre_tool:
                mapped_state = "blocked"
            elif ev in ("pretooluse", "posttooluse"):
                mapped_state = "working"
            elif ev == "stop":
                mapped_state = "done"

        rec = active_store.record_hook(
            pane_id=body.pane_id,
            room_id=body.room_id,
            runtime_id=body.runtime_id,
            provider_session_id=body.provider_session_id,
            state=mapped_state,
            blocked_kind="permission" if is_blocking_pre_tool else "",
            message=body.message or body.tool_name,
        )

        # Synchronous PreToolUse gate (mirrors Orca's 6s Claude POSIX hook contract).
        if is_blocking_pre_tool:
            summary = str(
                body.tool_input.get("command")
                or body.tool_input.get("file_path")
                or body.tool_name
            )
            req = PermissionRequest(
                request_id=f"hook_{uuid.uuid4().hex[:10]}",
                room_id=body.room_id or body.pane_id,
                agent_id=body.runtime_id or "cli",
                runtime_id=body.runtime_id or "cli",
                tool_name=body.tool_name,
                summary=summary,
                raw_input=body.tool_input,
                options=(
                    PermissionOption("allow", "Allow", "allow_once"),
                    PermissionOption("deny", "Deny", "reject_once"),
                ),
                is_read_only=classify_tool_read_only(body.tool_name, summary),
            )
            decision = await active_gate.request_permission(
                req, timeout_s=max(0.1, min(body.decision_timeout_s, 30.0))
            )
            if decision.outcome is DecisionOutcome.SELECTED and decision.option_id == "allow":
                return {"ok": True, "hookSpecificOutput": {"permissionDecision": "allow"}}
            if decision.outcome is DecisionOutcome.TIMED_OUT:
                # Fail-open or neutral `{}` only when configured; here return explicit empty
                # hookSpecificOutput on timeout so CLI falls back to its own prompt.
                return {"ok": True, "hookSpecificOutput": {}}
            return {
                "ok": True,
                "hookSpecificOutput": {
                    "permissionDecision": "deny",
                    "permissionDecisionReason": decision.reason or "Denied in Eden",
                },
            }

        return {"ok": True, "pane": rec.to_public_dict()}

    @router.get("/panes/{pane_id}")
    async def get_pane_status(pane_id: str):
        rec = active_store.get(pane_id)
        return {"pane": rec.to_public_dict() if rec else None}

    @router.get("/rooms/{room_id}/session")
    async def get_room_terminal_session(room_id: str):
        return {"roomId": room_id, "providerSessionId": active_store.session_id_for_room(room_id)}

    return router
