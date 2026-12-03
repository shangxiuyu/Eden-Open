"""Mobile & REST chat session and room listing routes."""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any, Awaitable, Callable
from fastapi import APIRouter, HTTPException, Request

from ahub.core import Message


def create_chat_mobile_router(
    *,
    hub_getter: Callable[[], Any],
    bridge_getter: Callable[[], Any],
    db_manager_getter: Callable[[], Any],
    current_user_id_fn: Callable[[Request], str],
    owns_room_fn: Callable[[Any, str], bool],
    tenant_scope_fn: Callable[[str], str],
    get_room_transcript_fn: Callable[[str, Request], Awaitable[Any]],
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/rooms")
    async def get_rooms(request: Request):
        """List the acting user's rooms (multi-tenant, stage 2)."""
        uid = current_user_id_fn(request)
        hub = hub_getter()
        return [
            {"id": r.id, "name": r.name}
            for r in hub.rooms.values()
            if not getattr(r, "ephemeral", False) and owns_room_fn(r, uid)
        ]

    @router.get("/api/chat/sessions")
    async def get_chat_sessions_for_mobile(request: Request):
        """List complete sessions for mobile client with full metadata."""
        uid = current_user_id_fn(request)
        hub = hub_getter()
        bridge = bridge_getter()
        sessions = []
        for room in hub.rooms.values():
            if getattr(room, "ephemeral", False) or not owns_room_fn(room, uid):
                continue
            bridge_id = getattr(bridge, "id", "ws-bridge") if bridge else "ws-bridge"
            member_ids = [
                aid
                for aid in getattr(room, "agents", {}).keys()
                if aid not in (bridge_id, "ws-bridge", "user_bridge")
            ]
            metadata = getattr(room, "metadata_json", None) or getattr(room, "metadata", {}) or {}
            explicit = str(metadata.get("type") or metadata.get("session_type") or "").lower()
            is_direct = explicit != "group" and len(member_ids) <= 1
            updated_ts = (
                int(room.updated_at.timestamp() * 1000)
                if getattr(room, "updated_at", None)
                else int(time.time() * 1000)
            )
            sessions.append(
                {
                    "id": room.id,
                    "name": room.name,
                    "avatar": getattr(room, "avatar", "") or metadata.get("avatar", ""),
                    "type": "direct" if is_direct else "group",
                    "agentId": member_ids[0] if is_direct and member_ids else None,
                    "memberIds": member_ids,
                    "memberCount": len(member_ids),
                    "updatedAt": updated_ts,
                    "lastMessage": getattr(room, "last_message", None),
                    "metadata": metadata,
                }
            )
        sessions.sort(key=lambda s: s.get("updatedAt", 0), reverse=True)
        return {"sessions": sessions}

    @router.get("/api/chat/messages")
    async def get_chat_messages_for_mobile(sessionId: str, request: Request):
        """Get chat transcript messages for a specific session."""
        try:
            data = await get_room_transcript_fn(sessionId, request)
            if isinstance(data, dict) and "messages" in data:
                return data
            return {"messages": data if isinstance(data, list) else []}
        except Exception:
            return {"messages": []}

    @router.post("/api/chat/message")
    async def send_chat_message_for_mobile(request: Request):
        """Fallback HTTP endpoint for mobile sending messages to PC backend."""
        body = await request.json()
        session_id = body.get("sessionId")
        content = (body.get("content") or "").strip()
        msg_id = body.get("id") or str(uuid.uuid4())
        agent_id = body.get("agentId") or "Pi"
        files = body.get("files") or []

        if not session_id or not content:
            raise HTTPException(status_code=400, detail="Missing sessionId or content")

        hub = hub_getter()
        bridge = bridge_getter()
        db_manager = db_manager_getter()

        room = hub.get_room(session_id)
        if not room:
            user_id = current_user_id_fn(request)
            tenant_id = tenant_scope_fn(user_id)
            room_record = await db_manager.repositories.rooms.get(tenant_id, session_id)
            if room_record:
                room = hub.create_room(room_record.get("name") or "对话", room_id=session_id)
                room.owner_user_id = room_record.get("tenantId") or tenant_id
                if bridge and bridge.id not in room.agents:
                    room.add_agent(bridge)
                meta = dict(room_record.get("metadata") or {})
                room.metadata_json = meta
                room.metadata = meta
            else:
                room = hub.create_room("新对话", room_id=session_id)
                room.owner_user_id = tenant_id
                if bridge and bridge.id not in room.agents:
                    room.add_agent(bridge)
                resolved_agent = hub.get_agent(agent_id) or hub.get_agent(agent_id.split("@")[0])
                if resolved_agent and resolved_agent.id not in room.agents:
                    room.add_agent(resolved_agent)

        if bridge and bridge.id not in room.agents:
            room.add_agent(bridge)

        msg = Message(
            id=msg_id,
            session_id=session_id,
            sender_id="WebUser",
            content=content,
            metadata={"senderName": "User", "attachments": files},
        )
        asyncio.create_task(room.broadcast(msg))

        return {
            "success": True,
            "id": msg_id,
            "sessionId": session_id,
            "timestamp": int(time.time() * 1000),
        }

    return router

