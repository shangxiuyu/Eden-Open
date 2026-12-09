"""Eden next-generation local agent runtime package."""

from .events import (
    DecisionOutcome,
    EventKind,
    NormalizedAgentEvent,
    PermissionDecision,
    PermissionOption,
    PermissionRequest,
)
from .interaction_gate import (
    InteractionGate,
    PendingGateEntry,
    classify_tool_read_only,
    get_interaction_gate,
)
from .spec import (
    AccountIsolationSpec,
    LocalRuntimeSpecRegistry,
    PermissionPolicyMode,
    RuntimeSpec,
    TransportKind,
    get_local_runtime_registry,
    get_runtime_spec,
)

__all__ = [
    "AccountIsolationSpec",
    "DecisionOutcome",
    "EventKind",
    "InteractionGate",
    "LocalRuntimeSpecRegistry",
    "NormalizedAgentEvent",
    "PendingGateEntry",
    "PermissionDecision",
    "PermissionOption",
    "PermissionPolicyMode",
    "PermissionRequest",
    "RuntimeSpec",
    "TransportKind",
    "classify_tool_read_only",
    "get_interaction_gate",
    "get_local_runtime_registry",
    "get_runtime_spec",
]
