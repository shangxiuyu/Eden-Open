"""Normalized event and interaction contracts for Eden's local agent runtime.

This module sits at the core boundary between protocol transports (L2) and
session/UI orchestration (L3/L4). It deliberately has zero imports from
FastAPI, Room, Message, or any specific CLI provider.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping, Optional, Tuple


class EventKind(str, Enum):
    """Canonical lifecycle and streaming events emitted by any local transport."""

    TURN_START = "turn_start"
    TEXT_DELTA = "text_delta"
    THINKING_DELTA = "thinking_delta"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    PERMISSION_REQUEST = "permission_request"
    USER_QUESTION = "user_question"
    SESSION_BOUND = "session_bound"
    STATUS_NOTICE = "status_notice"
    TURN_END = "turn_end"
    ERROR = "error"


@dataclass(frozen=True)
class PermissionOption:
    """One selectable decision offered by an underlying agent permission prompt."""

    option_id: str
    label: str
    kind: str = "allow_once"  # allow_once | allow_always | reject_once | reject_always | other


@dataclass(frozen=True)
class PermissionRequest:
    """Structured approval request intercepted from ACP, SDK, or CLI hooks."""

    request_id: str
    room_id: str
    agent_id: str
    runtime_id: str
    tool_name: str
    tool_call_id: str = ""
    summary: str = ""
    raw_input: Mapping[str, Any] = field(default_factory=dict)
    options: Tuple[PermissionOption, ...] = ()
    is_read_only: bool = False


class DecisionOutcome(str, Enum):
    """Final settlement of a pending interaction gate request."""

    SELECTED = "selected"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


@dataclass(frozen=True)
class PermissionDecision:
    """Settlement returned to the transport layer after gate resolution."""

    outcome: DecisionOutcome
    option_id: Optional[str] = None
    is_allow: bool = False
    reason: Optional[str] = None
    resolved_by: str = "user"  # user | policy | timeout | cancelled

    @property
    def approved(self) -> bool:
        return self.outcome is DecisionOutcome.SELECTED and bool(self.option_id) and self.is_allow


@dataclass(frozen=True)
class NormalizedAgentEvent:
    """Single transport-agnostic event flowing upward to Eden."""

    kind: EventKind
    room_id: str
    session_id: str = ""
    text: str = ""
    tool_call_id: str = ""
    tool_name: str = ""
    tool_status: str = ""
    payload: Mapping[str, Any] = field(default_factory=dict)
    permission: Optional[PermissionRequest] = None
