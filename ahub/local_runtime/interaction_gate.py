"""Unified permission approval & user-question gate (L3).

Inspired by Orca's `acp-permission-requests.ts` and `Needs you` inbox, adapted
to Eden's room/memo architecture:
  - Evaluates policy (safe_default / ask_all / allow_all) + per-room overrides.
  - Auto-approves read-only tools under `safe_default` so daily flow stays fast.
  - Suspends the underlying transport coroutine for write/exec permissions and
    publishes a structured pending entry so Eden's approval memo & Needs You
    inbox can resolve it from desktop or mobile.
  - Never silently approves on timeout, error, or invalid option_id: always
    settles safely as CANCELLED or TIMED_OUT.
"""

from __future__ import annotations

import asyncio
import inspect
import re
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from .events import (
    DecisionOutcome,
    PermissionDecision,
    PermissionOption,
    PermissionRequest,
)
from .spec import PermissionPolicyMode


_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9]+")

READ_ONLY_TOKENS = frozenset({
    "read",
    "view",
    "list",
    "ls",
    "glob",
    "grep",
    "search",
    "find",
    "cat",
    "head",
    "tail",
    "stat",
    "inspect",
    "get",
    "fetch",
    "query",
    "show",
    "describe",
    "diff",
    "log",
})

WRITE_OR_EXEC_TOKENS = frozenset({
    "write",
    "edit",
    "delete",
    "remove",
    "rm",
    "bash",
    "shell",
    "exec",
    "execute",
    "run",
    "command",
    "terminal",
    "patch",
    "mkdir",
    "move",
    "mv",
    "chmod",
    "chown",
    "install",
    "uninstall",
    "push",
    "commit",
    "publish",
    "create",
    "update",
    "set",
    "drop",
    "truncate",
    "kill",
    "deploy",
    "apply",
    "reset",
    "post",
    "put",
    "merge",
    "eval",
})


def classify_tool_read_only(tool_name: str, summary: str = "") -> bool:
    """Conservative token-boundary heuristic: never auto-allow ambiguous or write tools."""
    raw = f"{tool_name} {summary}".strip().lower()
    if not raw:
        return False
    tokens = [tok for tok in _TOKEN_SPLIT_RE.split(raw) if tok]
    if not tokens:
        return False
    if any(tok in WRITE_OR_EXEC_TOKENS for tok in tokens):
        return False
    return any(tok in READ_ONLY_TOKENS for tok in tokens)


def pick_option_id(
    options: Tuple[PermissionOption, ...],
    preferred_kinds: Tuple[str, ...],
) -> Optional[str]:
    for kind in preferred_kinds:
        for opt in options:
            if opt.kind == kind:
                return opt.option_id
    return None


@dataclass
class PendingGateEntry:
    request: PermissionRequest
    created_at: float
    future: asyncio.Future[PermissionDecision]
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_public_dict(self) -> Dict[str, Any]:
        req = self.request
        return {
            "requestId": req.request_id,
            "roomId": req.room_id,
            "agentId": req.agent_id,
            "runtimeId": req.runtime_id,
            "toolName": req.tool_name,
            "toolCallId": req.tool_call_id,
            "summary": req.summary,
            "isReadOnly": req.is_read_only,
            "createdAt": self.created_at,
            "options": [
                {"optionId": opt.option_id, "label": opt.label, "kind": opt.kind}
                for opt in req.options
            ],
        }


GateNotificationHook = Callable[[PendingGateEntry], Awaitable[None] | None]


class InteractionGate:
    """Coordinates interactive permission approvals across all local runtimes."""

    def __init__(
        self,
        *,
        default_mode: PermissionPolicyMode = PermissionPolicyMode.SAFE_DEFAULT,
        default_timeout_s: float = 300.0,
    ) -> None:
        self._default_mode = default_mode
        self._default_timeout_s = default_timeout_s
        self._room_modes: Dict[str, PermissionPolicyMode] = {}
        self._pending: Dict[str, PendingGateEntry] = {}
        self._on_pending_hooks: List[GateNotificationHook] = []
        self._on_resolved_hooks: List[Callable[[str, PermissionDecision], Awaitable[None] | None]] = []

    @property
    def default_mode(self) -> PermissionPolicyMode:
        return self._default_mode

    def set_default_mode(self, mode: PermissionPolicyMode) -> None:
        self._default_mode = mode

    def set_room_mode(self, room_id: str, mode: Optional[PermissionPolicyMode]) -> None:
        if mode is None:
            self._room_modes.pop(room_id, None)
        else:
            self._room_modes[room_id] = mode

    def effective_mode(self, room_id: str) -> PermissionPolicyMode:
        return self._room_modes.get(room_id, self._default_mode)

    def add_pending_listener(self, hook: GateNotificationHook) -> Callable[[], None]:
        self._on_pending_hooks.append(hook)

        def _unsubscribe() -> None:
            if hook in self._on_pending_hooks:
                self._on_pending_hooks.remove(hook)

        return _unsubscribe

    def add_resolved_listener(
        self,
        hook: Callable[[str, PermissionDecision], Awaitable[None] | None],
    ) -> Callable[[], None]:
        self._on_resolved_hooks.append(hook)

        def _unsubscribe() -> None:
            if hook in self._on_resolved_hooks:
                self._on_resolved_hooks.remove(hook)

        return _unsubscribe

    def list_pending(self, room_id: Optional[str] = None) -> List[Dict[str, Any]]:
        entries = list(self._pending.values())
        if room_id is not None:
            entries = [e for e in entries if e.request.room_id == room_id]
        entries.sort(key=lambda e: e.created_at)
        return [e.to_public_dict() for e in entries]

    async def request_permission(
        self,
        request: PermissionRequest,
        *,
        timeout_s: Optional[float] = None,
        on_pending: Optional[Callable[[PermissionRequest], Awaitable[None] | None]] = None,
    ) -> PermissionDecision:
        mode = self.effective_mode(request.room_id)
        is_read_only = request.is_read_only or classify_tool_read_only(
            request.tool_name, request.summary
        )

        # Fast-path policy evaluation (no pending UI card emitted).
        if mode is PermissionPolicyMode.ALLOW_ALL or (
            mode is PermissionPolicyMode.SAFE_DEFAULT and is_read_only
        ):
            chosen = pick_option_id(request.options, ("allow_once", "allow_always"))
            if chosen is None and request.options:
                chosen = request.options[0].option_id
            if chosen:
                return PermissionDecision(
                    outcome=DecisionOutcome.SELECTED,
                    option_id=chosen,
                    is_allow=True,
                    resolved_by="policy",
                )
            return PermissionDecision(
                outcome=DecisionOutcome.CANCELLED,
                is_allow=False,
                reason="No selectable option offered",
                resolved_by="policy",
            )

        loop = asyncio.get_running_loop()
        future: asyncio.Future[PermissionDecision] = loop.create_future()
        entry = PendingGateEntry(
            request=request,
            created_at=time.time(),
            future=future,
        )
        self._pending[request.request_id] = entry

        try:
            if on_pending is not None:
                try:
                    res = on_pending(request)
                    if inspect.isawaitable(res):
                        await res
                except Exception:
                    pass
            for hook in list(self._on_pending_hooks):
                try:
                    res = hook(entry)
                    if inspect.isawaitable(res):
                        await res
                except Exception:
                    pass

            effective_timeout = self._default_timeout_s if timeout_s is None else timeout_s
            decision = await asyncio.wait_for(future, timeout=effective_timeout)
        except asyncio.TimeoutError:
            decision = PermissionDecision(
                outcome=DecisionOutcome.TIMED_OUT,
                is_allow=False,
                reason="Permission approval timed out",
                resolved_by="timeout",
            )
        except asyncio.CancelledError:
            decision = PermissionDecision(
                outcome=DecisionOutcome.CANCELLED,
                is_allow=False,
                reason="Turn cancelled while awaiting approval",
                resolved_by="cancelled",
            )
            self._pending.pop(request.request_id, None)
            await self._notify_resolved(request.request_id, decision)
            raise
        finally:
            self._pending.pop(request.request_id, None)

        await self._notify_resolved(request.request_id, decision)
        return decision

    def resolve(
        self,
        request_id: str,
        *,
        option_id: Optional[str] = None,
        approve: Optional[bool] = None,
        allow_all_for_room: bool = False,
        reason: Optional[str] = None,
        resolved_by: str = "user",
    ) -> bool:
        """Resolve a pending permission request from UI, memo, or API."""
        entry = self._pending.get(request_id)
        if entry is None or entry.future.done():
            return False

        options_by_id = {opt.option_id: opt for opt in entry.request.options}
        chosen_id = option_id

        if chosen_id is None and approve is not None:
            preferred = (
                ("allow_always", "allow_once")
                if (approve and allow_all_for_room)
                else ("allow_once", "allow_always")
                if approve
                else ("reject_once", "reject_always")
            )
            chosen_id = pick_option_id(entry.request.options, preferred)

        if chosen_id is not None and options_by_id and chosen_id not in options_by_id:
            # Mirror Orca's strict invariant: never accept an unoffered option_id.
            entry.future.set_result(
                PermissionDecision(
                    outcome=DecisionOutcome.CANCELLED,
                    is_allow=False,
                    reason=f"Unoffered option_id: {chosen_id}",
                    resolved_by=resolved_by,
                )
            )
            return True

        chosen_opt = options_by_id.get(chosen_id) if chosen_id else None
        is_allow = (
            chosen_opt.kind in ("allow_once", "allow_always")
            if chosen_opt is not None
            else bool(approve)
        )

        if allow_all_for_room and is_allow and chosen_id is not None:
            self.set_room_mode(entry.request.room_id, PermissionPolicyMode.ALLOW_ALL)

        if chosen_id:
            decision = PermissionDecision(
                outcome=DecisionOutcome.SELECTED,
                option_id=chosen_id,
                is_allow=is_allow,
                reason=reason,
                resolved_by=resolved_by,
            )
        else:
            decision = PermissionDecision(
                outcome=DecisionOutcome.CANCELLED,
                is_allow=False,
                reason=reason or "Rejected by user",
                resolved_by=resolved_by,
            )

        entry.future.set_result(decision)
        return True

    def cancel_room(self, room_id: str, reason: str = "Room turn cancelled") -> int:
        cancelled = 0
        for req_id, entry in list(self._pending.items()):
            if entry.request.room_id == room_id and not entry.future.done():
                entry.future.set_result(
                    PermissionDecision(
                        outcome=DecisionOutcome.CANCELLED,
                        reason=reason,
                        resolved_by="cancelled",
                    )
                )
                cancelled += 1
        return cancelled

    async def _notify_resolved(self, request_id: str, decision: PermissionDecision) -> None:
        for hook in list(self._on_resolved_hooks):
            try:
                res = hook(request_id, decision)
                if inspect.isawaitable(res):
                    await res
            except Exception:
                pass


_GLOBAL_GATE = InteractionGate()


def get_interaction_gate() -> InteractionGate:
    return _GLOBAL_GATE
