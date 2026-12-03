"""Typed validation for the browser chat WebSocket protocol."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping


MAX_FRAME_BYTES = 1_048_576

# Kept explicit so an accidentally misspelled command cannot silently fall
# through the large legacy handler. Resource authorization still happens in
# the command implementation after this structural check.
COMMAND_NAMES = frozenset(
    {
        "ping", "auth", "authenticate", "session_list", "get_sessions", "get_agents",
        "get_agent_moment_setting", "set_agent_moment_setting", "get_agent_moments",
        "terminal_start", "terminal_input", "terminal_resize", "terminal_close",
        "refresh_agents", "get_skills", "get_llm_configs", "add_llm_config",
        "update_llm_config", "delete_llm_config", "scan_local_models",
        "probe_llm_configs", "update_agent_config", "update_agent_model",
        "create_session", "update_session", "delete_session", "delete_message",
        "cancel_generation", "shadow_ask_result", "message", "red_packet",
        "claim_red_packet",
        "message_history", "get_mini_programs", "delete_mini_program",
        "get_mp_state", "sync_mp_state", "emit_mp_action", "start_mini_program",
        "stop_mini_program", "get_mp_runtime_status", "get_mp_logs", "get_articles",
        "generate_ai_daily", "approve_article", "reject_article",
        "upsert_account", "delete_account", "get_moments", "create_user_moment", "like_moment",
        "add_comment",
        "get_subscriptions", "subscribe", "unsubscribe",
    }
)


@dataclass(frozen=True)
class CommandPolicy:
    """Static command contract used before a legacy handler is entered."""

    resource: str
    requires_auth: bool = True


_PUBLIC_COMMANDS = frozenset({"ping", "auth", "authenticate"})
_RESOURCE_GROUPS = {
    "room": frozenset({
        "create_session", "update_session", "delete_session", "delete_message",
        "cancel_generation", "message", "red_packet", "claim_red_packet", "message_history",
        "get_mp_state", "sync_mp_state", "emit_mp_action", "terminal_start",
        "terminal_input", "terminal_resize", "terminal_close",
    }),
    "agent": frozenset({
        "get_agents", "get_agent_moment_setting",
        "set_agent_moment_setting", "get_agent_moments", "refresh_agents",
        "get_skills", "update_agent_config", "update_agent_model",
    }),
    "file": frozenset({
        "get_articles", "generate_ai_daily", "approve_article", "reject_article",
        "upsert_account", "delete_account",
    }),
    "wallet": frozenset({"red_packet", "claim_red_packet"}),
    "mini_program": frozenset({
        "get_mini_programs", "delete_mini_program", "get_mp_state", "sync_mp_state",
        "emit_mp_action", "start_mini_program", "stop_mini_program",
        "get_mp_runtime_status", "get_mp_logs",
    }),
    "moment": frozenset({
        "get_moments", "create_user_moment", "like_moment", "add_comment",
    }),
    "subscription": frozenset({"get_subscriptions", "subscribe", "unsubscribe"}),
    "configuration": frozenset({
        "get_llm_configs", "add_llm_config", "update_llm_config", "delete_llm_config",
        "scan_local_models", "probe_llm_configs",
    }),
}

COMMAND_POLICIES = {
    name: CommandPolicy(
        resource=(next((resource for resource, names in _RESOURCE_GROUPS.items() if name in names), "session")),
        requires_auth=name not in _PUBLIC_COMMANDS,
    )
    for name in COMMAND_NAMES
}


class ProtocolError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class Command:
    name: str
    data: Mapping[str, Any]
    raw: Mapping[str, Any]
    policy: CommandPolicy


def parse_command(raw: Any) -> Command:
    if not isinstance(raw, Mapping):
        raise ProtocolError("invalid_frame", "WebSocket frame must be an object")
    try:
        frame_size = len(json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode())
    except (TypeError, ValueError) as exc:
        raise ProtocolError("invalid_frame", "WebSocket frame is not JSON serializable") from exc
    if frame_size > MAX_FRAME_BYTES:
        raise ProtocolError("frame_too_large", "WebSocket frame exceeds the size limit")
    name = raw.get("type")
    if not isinstance(name, str) or not name.strip():
        raise ProtocolError("invalid_command", "WebSocket command type is required")
    name = name.strip()
    if name not in COMMAND_NAMES:
        raise ProtocolError("unknown_command", f"Unsupported WebSocket command: {name}")
    data = raw.get("data", {})
    if data is None:
        data = {}
    if not isinstance(data, Mapping):
        raise ProtocolError("invalid_payload", "WebSocket command data must be an object")
    return Command(name=name, data=data, raw=raw, policy=COMMAND_POLICIES[name])
