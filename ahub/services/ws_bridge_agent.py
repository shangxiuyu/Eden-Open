"""WebSocket bridge agent that forwards room messages to tenant-scoped WebSocket clients."""

from __future__ import annotations

import os
from typing import Any, Callable, Optional

from ahub.core import Agent, Message, strip_meta_banner


class WebSocketBridgeAgent(Agent):
    """Hidden agent that forwards room messages to WebSocket clients."""

    def __init__(
        self,
        socket_mgr: Any,
        name: str = "ws-bridge",
        *,
        hub_getter: Optional[Callable[[], Any]] = None,
    ):
        super().__init__(name, agent_id="ws-bridge")
        self.socket_mgr = socket_mgr
        self._hub_getter = hub_getter

    def _resolve_hub(self) -> Any:
        if self._hub_getter is not None:
            return self._hub_getter()
        return self.hub

    async def process(self, message: Message, is_streaming: bool = False):
        hub = self._resolve_hub()
        is_user = message.sender_id == "WebUser"
        is_system = (
            message.sender_id == "system"
            or getattr(message, "type", "chat") == "system"
            or bool((message.metadata or {}).get("is_system_notice"))
        )
        sender_type = "user" if is_user else ("system" if is_system else "agent")

        sender_name = None
        if not is_user:
            agent = hub.get_agent(message.sender_id) if hub else None
            if agent:
                sender_name = agent.name
        else:
            sender_name = (message.metadata or {}).get("senderName") or "User"

        content = strip_meta_banner(message.content)
        metadata = dict(message.metadata or {})
        if message.tool_calls and "toolCalls" not in metadata:
            metadata["toolCalls"] = message.tool_calls
        if message.tool_calls and "tool_calls" not in metadata:
            metadata["tool_calls"] = message.tool_calls

        # Internal system triggers or supervisor prompts must not render in the user's chat window
        if (
            (message.metadata or {}).get("hidden_from_ui")
            or (message.metadata or {}).get("is_system_trigger")
        ):
            return

        has_stream_state = bool(
            message.reasoning
            or message.tool_calls
            or metadata.get("toolCalls")
            or metadata.get("toolResults")
            or metadata.get("isUsingTool")
            or metadata.get("currentToolName")
        )
        if is_streaming and not content.strip() and not has_stream_state:
            return

        payload = {
            "type": "message",
            "data": {
                "id": message.id,
                "sessionId": message.session_id,
                "sender": sender_type,
                "senderId": message.sender_id,
                "senderName": sender_name,
                "content": content,
                "reasoning": message.reasoning,
                "toolCalls": metadata.get("toolCalls") or message.tool_calls,
                "tool_calls": metadata.get("tool_calls") or message.tool_calls,
                "timestamp": int(message.timestamp.timestamp() * 1000),
                "isUser": is_user,
                "isStreaming": is_streaming,
                **metadata,
            },
        }

        if os.environ.get("AHUB_WS_TRACE") == "1" and (is_streaming or "delta" in message.content):
            print(
                f"[WS-Trace] Broadcasting MSG ID={message.id} | "
                f"isStream={is_streaming} | content={repr(message.content[:500])}",
                flush=True,
            )

        room = hub.get_room(message.session_id) if (hub and message.session_id) else None
        owner = getattr(room, "owner_user_id", None) if room else None
        await self.socket_mgr.broadcast_to_room_owner(owner, payload)
