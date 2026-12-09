"""Tenant-scoped message history command for chat WebSocket clients."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Optional


Send = Callable[[Any, dict[str, Any]], Awaitable[None]]
OwnsRoom = Callable[[Any, Optional[str]], bool]
Scope = Callable[[Optional[str]], str]
SendSessions = Callable[[Any, str], Awaitable[None]]
Audit = Callable[..., Awaitable[None]]


class MessageHistoryCommandHandler:
    command_name = "message_history"

    def __init__(self, *, hub: Any, repositories: Any, send: Send, owns_room: OwnsRoom,
                 scope_for_user: Scope, send_sessions: SendSessions, audit: Audit):
        self._hub = hub
        self._repositories = repositories
        self._send = send
        self._owns_room = owns_room
        self._scope_for_user = scope_for_user
        self._send_sessions = send_sessions
        self._audit = audit

    async def handle(self, websocket: Any, user_id: Optional[str], client_addr: str,
                     name: str, raw: dict[str, Any]) -> bool:
        if name != self.command_name:
            return False
        session_id = (raw.get("data") or {}).get("sessionId")
        if not session_id:
            return True
        room = self._hub.get_room(session_id)
        tenant_id = self._scope_for_user(user_id)
        if room and not self._owns_room(room, user_id):
            await self._audit("tenant.resource_access", "rejected", actor_id=user_id,
                              tenant_id=tenant_id, resource_type="room", resource_id=session_id,
                              metadata={"operation": "history"})
            return True
        if not room:
            await self._send(websocket, {"type": "session_missing", "data": {"sessionId": session_id}})
            await self._send_sessions(websocket, client_addr)
            return True
        history = await self._repositories.messages.list_for_room(tenant_id, session_id)
        messages = []
        for item in history:
            item = {
                "id": item["id"], "sender_id": item["senderId"],
                "sender_name": item["senderName"], "content": item["content"],
                "reasoning": item["reasoning"], "type": item["type"],
                "stream": item["stream"], "timestamp": item["timestamp"],
                "metadata": item["metadata"],
            }
            is_user = item["sender_id"] == "WebUser"
            item_meta = item["metadata"] or {}
            is_system = (
                item["sender_id"] == "system"
                or item.get("type") == "system"
                or bool(item_meta.get("is_system_notice"))
            )
            sender_name = item.get("sender_name")
            if not sender_name and not is_user and not is_system:
                agent = self._hub.get_agent(item["sender_id"])
                sender_name = agent.name if agent else None
            messages.append({
                "id": item["id"], "sessionId": session_id,
                "sender": "user" if is_user else ("system" if is_system else "agent"), "senderId": item["sender_id"],
                "senderName": sender_name, "content": item["content"],
                "reasoning": item["reasoning"],
                "timestamp": int(item["timestamp"].timestamp() * 1000),
                "isUser": is_user, "isStreaming": False, **item_meta,
            })
        await self._send(websocket, {"type": "message_history", "data": {
            "sessionId": session_id, "messages": messages,
        }})
        return True
