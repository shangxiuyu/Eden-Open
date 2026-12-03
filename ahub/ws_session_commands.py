"""Tenant-aware session commands for chat WebSocket clients."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Optional

import os
import uuid
from datetime import datetime, timedelta

from ahub import deepseek_harness
from ahub.agent_address import default_agent_domain
from ahub.core import Message


Send = Callable[[Any, dict[str, Any]], Awaitable[None]]
OwnsRoom = Callable[[Any, Optional[str]], bool]
Scope = Callable[[Optional[str]], str]
Audit = Callable[..., Awaitable[None]]
Publish = Callable[[str, dict[str, Any]], Awaitable[int]]
PublishTenant = Callable[[Optional[str], dict[str, Any]], Awaitable[int]]


class SessionListPresenter:
    """Build the connection-scoped session list through tenant repositories."""

    def __init__(
        self,
        *,
        hub: Any,
        repositories: Any,
        bridge: Any,
        send: Send,
        user_id_of: Callable[[Any], Optional[str]],
        owns_room: OwnsRoom,
        scope_for_user: Scope,
        favorite_setting: Callable[[Optional[str]], Awaitable[dict[str, Any]]],
        sync_room_agents: Callable[[Any, dict[str, Any]], None],
        favorite_id: str,
        favorite_kind: str,
        favorite_avatar: str,
    ):
        self._hub = hub
        self._repositories = repositories
        self._bridge = bridge
        self._send = send
        self._user_id_of = user_id_of
        self._owns_room = owns_room
        self._scope = scope_for_user
        self._favorite_setting = favorite_setting
        self._sync_room_agents = sync_room_agents
        self._favorite_id = favorite_id
        self._favorite_kind = favorite_kind
        self._favorite_avatar = favorite_avatar
        self._seeded_tenants: set[str] = set()

    async def _ensure_seed_sessions(
        self, user_id: Optional[str], tenant_id: str, records: list[dict[str, Any]]
    ) -> bool:
        """Ensure default seed direct sessions (Adam & Eve) exist for a fresh user."""
        if tenant_id in self._seeded_tenants:
            return False

        # If user already has any regular room records, consider seed already initialized
        has_any_rooms = any(
            record.get("metadata", {}).get("kind") != self._favorite_kind
            for record in records
        )
        if has_any_rooms:
            self._seeded_tenants.add(tenant_id)
            return False

        self._seeded_tenants.add(tenant_id)

        domain = default_agent_domain()
        seed_configs = [
            {
                "key": "eve",
                "name": "Eve",
                "agent_id": f"eve@{domain}",
                "avatar": "/avatars/eve.png",
                "welcome": "嗨，我是 Eve。我是一个不断自我学习与进化的 AI 密友兼心智导师。当你思路卡壳、需要梳理复杂逻辑或想聊聊思维模型时，随时找我，我们一起推演、一起成长。",
            },
            {
                "key": "adam",
                "name": "Adam",
                "agent_id": f"adam@{domain}",
                "avatar": "/avatars/adam.png",
                "welcome": "你好！我是 Adam，你的全栈开发工程师。我可以帮你编写代码、研判架构、调试工程并操控沙盒完成端到端任务。有什么我可以帮你的？",
            },
        ]

        created = False
        base_time = datetime.now()
        for idx, item in enumerate(seed_configs):
            agent = self._hub.get_agent(item["agent_id"])
            if not agent:
                resolved_id = self._hub.resolve_agent_id(item["key"])
                if resolved_id:
                    agent = self._hub.get_agent(resolved_id)
            if not agent:
                continue

            room_id = f"room_{item['key']}_{uuid.uuid4().hex[:8]}"
            room = self._hub.create_room(item["name"], room_id=room_id)
            room.owner_user_id = tenant_id
            avatar_url = getattr(agent, "avatar", None) or item["avatar"]
            room.avatar = avatar_url
            room.add_agent(self._bridge)
            room.add_agent(agent)

            msg_time = base_time + timedelta(seconds=idx * 2)
            room.updated_at = msg_time

            meta = {
                "type": "direct",
                "session_type": "direct",
                "agent_ids": [agent.id],
                "is_seed": True,
            }
            room.metadata_json = dict(meta)
            room.metadata = room.metadata_json

            msg_id = f"msg_seed_{item['key']}_{uuid.uuid4().hex[:8]}"
            last_msg = {
                "id": msg_id,
                "content": item["welcome"],
                "sender": getattr(agent, "name", item["name"]),
                "sender_id": agent.id,
                "role": "assistant",
                "timestamp": int(msg_time.timestamp() * 1000),
            }
            room.last_message = last_msg

            seed_message = Message(
                id=msg_id,
                sender_id=agent.id,
                session_id=room.id,
                type="chat",
                content=item["welcome"],
                timestamp=msg_time,
                metadata={"is_seed_welcome": True},
            )
            if hasattr(room, "history"):
                room.history.append(seed_message)

            await self._repositories.rooms.save(tenant_id, room.id, room.name, meta)
            try:
                await self._repositories.messages.save(
                    tenant_id=tenant_id,
                    message_id=msg_id,
                    room_id=room.id,
                    sender_id=agent.id,
                    content=item["welcome"],
                    sender_name=getattr(agent, "name", item["name"]),
                    message_type="chat",
                    metadata={"is_seed_welcome": True},
                    timestamp=msg_time,
                )
            except Exception as e:
                print(f"[SeedSession] Failed to persist seed message for {item['key']}: {e}", flush=True)

            created = True

        return created

    async def send(self, websocket: Any, client_addr: str = "") -> None:
        user_id = self._user_id_of(websocket)
        tenant_id = self._scope(user_id)
        records = await self._repositories.rooms.list(tenant_id)
        if await self._ensure_seed_sessions(user_id, tenant_id, records):
            records = await self._repositories.rooms.list(tenant_id)
        records_by_id = {record["id"]: record for record in records}
        favorite = await self._favorite_setting(user_id)
        web_captures = await self._load_latest_web_captures()
        sessions = []
        for room in self._hub.rooms.values():
            if getattr(room, "ephemeral", False) or not self._owns_room(room, user_id):
                continue
            record = records_by_id.get(room.id)
            metadata = dict(record.get("metadata", {}) if record else {})
            is_favorite = metadata.get("kind") == self._favorite_kind
            if is_favorite and not favorite.get("enabled"):
                continue
            if not is_favorite:
                self._sync_room_agents(room, metadata)
            bridge_id = getattr(self._bridge, "id", "ws-bridge") if self._bridge else "ws-bridge"
            room_agents = [agent_id for agent_id in room.agents if agent_id not in (bridge_id, "ws-bridge", "user_bridge")]
            meta_agents = [aid for aid in (metadata.get("agent_ids") or []) if aid and aid not in (bridge_id, "ws-bridge", "user_bridge")]
            member_ids = (
                [self._favorite_id]
                if is_favorite
                else (room_agents if room_agents else meta_agents)
            )
            if getattr(room, "working_dir", None) and not metadata.get("working_dir"):
                metadata["working_dir"] = room.working_dir
            if deepseek_harness.has_agent(member_ids):
                metadata[deepseek_harness.METADATA_KEY] = deepseek_harness.configured(
                    metadata.get(deepseek_harness.METADATA_KEY)
                )
                room.deepseek_harness = metadata[deepseek_harness.METADATA_KEY]
            explicit = str(metadata.get("type") or metadata.get("session_type") or "").lower()
            is_direct = is_favorite or (explicit != "group" and len(member_ids) <= 1)
            last_message = self._resolve_last_message(room) or (record.get("lastMessage") if record else None)

            # Web AI capture link: if room has captured conversations from web AI, link the latest
            web_capture = self._match_web_capture(room, metadata, web_captures)
            if web_capture:
                cap_ts = web_capture.get("timestamp")
                cap_content = web_capture.get("content") or web_capture.get("title")
                if not last_message or (cap_ts and cap_ts > (last_message.get("timestamp") or 0)):
                    last_message = {
                        "content": cap_content or "",
                        "senderName": room.name,
                        "timestamp": cap_ts,
                    }

            db_updated_at = record.get("updatedAt") if record else None
            db_created_at = record.get("createdAt") if record else None
            last_msg_ts = last_message.get("timestamp") if (last_message and isinstance(last_message, dict)) else None

            effective_updated_at = (
                last_msg_ts
                or db_updated_at
                or (int(room.updated_at.timestamp() * 1000) if getattr(room, "updated_at", None) else None)
                or db_created_at
                or (int(getattr(room, "created_at", room.updated_at).timestamp() * 1000) if getattr(room, "created_at", None) else None)
                or 0
            )
            effective_created_at = (
                db_created_at
                or (int(getattr(room, "created_at", room.updated_at).timestamp() * 1000) if getattr(room, "created_at", None) or getattr(room, "updated_at", None) else None)
                or effective_updated_at
            )

            sessions.append({
                "id": room.id,
                "name": favorite.get("name") if is_favorite else room.name,
                "avatar": self._favorite_avatar if is_favorite else getattr(room, "avatar", ""),
                "type": "direct" if is_direct else "group",
                "agentId": member_ids[0] if is_direct and member_ids else None,
                "memberIds": member_ids,
                "memberCount": len(member_ids),
                "executionMode": metadata.get("execution_mode", "local"),
                "createdAt": effective_created_at,
                "updatedAt": effective_updated_at,
                "lastMessage": last_message,
                "metadata": metadata,
            })
        await self._send(websocket, {
            "type": "session_list", "data": {"sessions": sessions},
        })

    @staticmethod
    def _resolve_last_message(room: Any) -> Optional[dict[str, Any]]:
        if room.last_message:
            return room.last_message
        history = getattr(room, "history", None)
        if not history:
            return None
        latest = history[-1]
        ts = getattr(latest, "timestamp", None)
        ts_ms = (
            int(ts.timestamp() * 1000)
            if isinstance(ts, datetime)
            else (int(ts) if ts else int(room.updated_at.timestamp() * 1000))
        )
        sender_id = getattr(latest, "sender_id", "") or ""
        agent = room.agents.get(sender_id) if hasattr(room, "agents") and isinstance(room.agents, dict) else None
        sender_name = getattr(agent, "name", None) or getattr(latest, "sender_name", None) or sender_id
        resolved = {
            "content": getattr(latest, "content", "") or "",
            "senderName": sender_name,
            "timestamp": ts_ms,
        }
        room.last_message = resolved
        return resolved

    async def _load_latest_web_captures(self) -> dict[str, dict[str, Any]]:
        """Load latest captured conversations and messages for web agents."""
        try:
            from sqlalchemy import select, func
            from ahub.models.capture import CapturedConversationRecord, CapturedMessageRecord

            session_factory = getattr(self._repositories, "_session", None)
            if not callable(session_factory):
                return {}

            async with session_factory() as session:
                subq = (
                    select(
                        CapturedConversationRecord.capture_key,
                        func.max(CapturedConversationRecord.source_updated_at).label("max_ts"),
                    )
                    .where(CapturedConversationRecord.capture_key.like("web-agent:%"))
                    .group_by(CapturedConversationRecord.capture_key)
                    .subquery()
                )
                stmt = (
                    select(
                        CapturedConversationRecord.id,
                        CapturedConversationRecord.capture_key,
                        CapturedConversationRecord.title,
                        CapturedConversationRecord.source_updated_at,
                    )
                    .join(
                        subq,
                        (CapturedConversationRecord.capture_key == subq.c.capture_key)
                        & (CapturedConversationRecord.source_updated_at == subq.c.max_ts),
                    )
                )
                convs = (await session.execute(stmt)).all()
                if not convs:
                    return {}

                conv_ids = [c[0] for c in convs]
                msg_stmt = (
                    select(
                        CapturedMessageRecord.conversation_pk,
                        CapturedMessageRecord.content,
                        CapturedMessageRecord.role,
                        CapturedMessageRecord.seq,
                    )
                    .where(
                        CapturedMessageRecord.conversation_pk.in_(conv_ids),
                        CapturedMessageRecord.superseded_at.is_(None),
                        CapturedMessageRecord.is_canary.is_(False),
                    )
                    .order_by(CapturedMessageRecord.seq.desc())
                )
                msg_rows = (await session.execute(msg_stmt)).all()
                latest_msgs_by_conv: dict[str, str] = {}
                for pk, content, role, seq in msg_rows:
                    if pk not in latest_msgs_by_conv and content:
                        latest_msgs_by_conv[pk] = content

                results: dict[str, dict[str, Any]] = {}
                for conv_id, key, title, updated_at in convs:
                    content = latest_msgs_by_conv.get(conv_id) or title or ""
                    ts = int(updated_at.timestamp() * 1000) if updated_at else None
                    results[key] = {
                        "title": title or "",
                        "content": content,
                        "timestamp": ts,
                    }
                return results
        except Exception:
            return {}

    @staticmethod
    def _match_web_capture(
        room: Any, metadata: dict[str, Any], web_captures: dict[str, dict[str, Any]]
    ) -> Optional[dict[str, Any]]:
        if not web_captures:
            return None
        candidates: list[str] = []
        meta_agents = metadata.get("agent_ids") or []
        for aid in meta_agents:
            if aid:
                candidates.append(f"web-agent:{aid}")
                candidates.append(f"web-agent:{aid.split('@')[0]}")
        room_agents = list(getattr(room, "agents", {}).keys())
        for aid in room_agents:
            if aid:
                candidates.append(f"web-agent:{aid}")
                candidates.append(f"web-agent:{aid.split('@')[0]}")

        room_name_low = (getattr(room, "name", "") or "").strip().lower()
        alias_map = {
            "chatgpt": "chatgpt",
            "deepseek": "deepseek",
            "claude": "claude",
            "kimi": "kimi",
            "元宝": "yuanbao",
            "通义千问": "qwen",
            "qwen": "qwen",
            "小红书点点": "agent",
            "点点": "agent",
        }
        for alias, prefix in alias_map.items():
            if alias in room_name_low:
                for k in web_captures:
                    if prefix in k.lower():
                        candidates.append(k)

        for c in candidates:
            if c in web_captures:
                return web_captures[c]
            for k, val in web_captures.items():
                if k.lower() == c.lower() or k.lower().startswith(c.lower()):
                    return val
        return None


class SessionCommandHandler:
    """Own session mutations so the WebSocket endpoint stays an adapter."""

    command_names = frozenset({
        "create_session",
        "update_session",
        "delete_session",
        "delete_message",
        "cancel_generation",
    })

    def __init__(
        self,
        *,
        hub: Any,
        repositories: Any,
        bridge: Any,
        send: Send,
        owns_room: OwnsRoom,
        scope_for_user: Scope,
        audit: Audit,
        publish_room: Publish,
        publish_tenant: PublishTenant,
        favorite_setting: Callable[[Optional[str]], Awaitable[dict[str, Any]]],
        remove_legacy_link: Callable[[str], None],
        favorite_id: str,
        favorite_kind: str,
        favorite_name: str,
        favorite_avatar: str,
        harness_profiles: Any | None = None,
    ):
        self._hub = hub
        self._repositories = repositories
        self._bridge = bridge
        self._send = send
        self._owns_room = owns_room
        self._scope = scope_for_user
        self._audit = audit
        self._publish_room = publish_room
        self._publish_tenant = publish_tenant
        self._favorite_setting = favorite_setting
        self._remove_legacy_link = remove_legacy_link
        self._favorite_id = favorite_id
        self._favorite_kind = favorite_kind
        self._favorite_name = favorite_name
        self._favorite_avatar = favorite_avatar
        self._harness_profiles = harness_profiles

    async def _resolve_harness_profile(
        self,
        tenant_id: str,
        requested: dict[str, Any],
        *,
        use_default: bool = False,
    ) -> dict[str, Any]:
        profile_id = requested.get("profileId")
        profile_revision = requested.get("profileRevision")
        if profile_id is None and profile_revision is None:
            if use_default and self._harness_profiles is not None:
                default_profile = await self._harness_profiles.ensure_default_profile(tenant_id)
                profile_id = default_profile["id"]
                profile_revision = default_profile["currentRevision"]
            else:
                return requested
        if self._harness_profiles is None:
            raise ValueError("Harness Profiles are unavailable")
        try:
            binding = await self._harness_profiles.resolve_binding(
                tenant_id,
                str(profile_id),
                profile_revision,
            )
        except (LookupError, ValueError) as error:
            try:
                default_profile = await self._harness_profiles.ensure_default_profile(tenant_id)
                binding = await self._harness_profiles.resolve_binding(
                    tenant_id,
                    default_profile["id"],
                    default_profile["currentRevision"],
                )
                return {**requested, **binding}
            except Exception:
                raise ValueError(str(error)) from error
        return {**requested, **binding}

    async def handle(
        self,
        websocket: Any,
        user_id: Optional[str],
        name: str,
        raw: dict[str, Any],
    ) -> bool:
        if name not in self.command_names:
            return False
        payload = raw.get("data") or {}
        if name == "create_session":
            await self._create(websocket, user_id, payload)
        elif name == "update_session":
            await self._update(user_id, payload)
        elif name == "delete_session":
            await self._delete(user_id, payload)
        elif name == "delete_message":
            await self._delete_message(user_id, payload)
        else:
            await self._cancel(websocket, user_id, payload)
        return True

    def _canonical_agent_ids(self, raw_ids: Any) -> list[str]:
        if not isinstance(raw_ids, list):
            return []
        canonical: list[str] = []
        seen: set[str] = set()
        for raw_id in raw_ids:
            resolved = self._hub.resolve_agent_id(str(raw_id or "").strip())
            if not resolved or resolved == self._bridge.id or resolved in seen:
                continue
            canonical.append(resolved)
            seen.add(resolved)
        return canonical

    def _is_direct(self, member_ids: list[str], metadata: dict[str, Any]) -> bool:
        if metadata.get("kind") == self._favorite_kind:
            return True
        explicit = str(metadata.get("type") or metadata.get("session_type") or "").lower()
        return explicit != "group" and len(member_ids) == 1

    async def _room_records(self, tenant_id: str) -> list[dict[str, Any]]:
        return await self._repositories.rooms.list(tenant_id)

    async def _room_record(
        self, tenant_id: str, room_id: str
    ) -> Optional[dict[str, Any]]:
        return await self._repositories.rooms.get(tenant_id, room_id)

    async def _save_room(self, tenant_id: str, room: Any, metadata: dict[str, Any]) -> None:
        room.metadata = dict(metadata or {})
        room.metadata_json = room.metadata
        await self._repositories.rooms.save(tenant_id, room.id, room.name, metadata)

    async def _inheritable_metadata(
        self, source_id: Optional[str], user_id: Optional[str]
    ) -> dict[str, Any]:
        if not source_id:
            return {}
        source_room = self._hub.get_room(source_id)
        if source_room and not self._owns_room(source_room, user_id):
            return {}
        record = await self._room_record(self._scope(user_id), source_id)
        if not source_room and not record:
            return {}
        metadata = dict(record.get("metadata", {}) if record else {})
        description = (
            metadata.get("description")
            or metadata.get("announcement")
            or (getattr(source_room, "description", "") if source_room else "")
        )
        working_dir = (
            metadata.get("working_dir")
            or metadata.get("workingDir")
            or (getattr(source_room, "working_dir", "") if source_room else "")
        )
        inherited: dict[str, Any] = {}
        if description:
            inherited["description"] = description
        if working_dir:
            inherited["working_dir"] = working_dir
        return inherited

    async def _reject_foreign(self, user_id: Optional[str], room_id: str, operation: str) -> None:
        await self._audit(
            "tenant.resource_access",
            "rejected",
            actor_id=user_id,
            tenant_id=self._scope(user_id),
            resource_type="room",
            resource_id=room_id,
            metadata={"operation": operation},
        )

    async def _create(self, websocket: Any, user_id: Optional[str], payload: dict[str, Any]) -> None:
        requested_ids = payload.get("agentIds") if payload.get("agentIds") is not None else payload.get("memberIds", [])
        incoming = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
        client_request_id = payload.get("clientRequestId")
        if not isinstance(client_request_id, str) or not client_request_id:
            client_request_id = None
        is_favorite = (
            any(str(agent_id or "").strip() == self._favorite_id for agent_id in requested_ids)
            if isinstance(requested_ids, list)
            else False
        ) or incoming.get("kind") == self._favorite_kind
        favorite = await self._favorite_setting(user_id)
        if is_favorite and not favorite.get("enabled"):
            await self._send(websocket, {
                "type": "favorite_contact_disabled",
                "data": {"error": "请先在收藏页启用收藏联系人"},
            })
            return

        tenant_id = self._scope(user_id)
        records = await self._room_records(tenant_id)
        agent_ids = [] if is_favorite else self._canonical_agent_ids(requested_ids)
        source_id = payload.get("sourceSessionId") or payload.get("source_session_id")
        metadata = {**await self._inheritable_metadata(source_id, user_id), **incoming}
        if is_favorite:
            metadata.update({"kind": self._favorite_kind, "type": "direct"})
        if metadata.get("workingDir") and not metadata.get("working_dir"):
            metadata["working_dir"] = metadata.pop("workingDir")
        if isinstance(metadata.get("working_dir"), str) and metadata["working_dir"].strip():
            metadata["working_dir"] = os.path.expanduser(metadata["working_dir"].strip())
        if metadata.get("announcement") and not metadata.get("description"):
            metadata["description"] = metadata.pop("announcement")

        room_name = payload.get("name")
        if is_favorite:
            room_name = favorite.get("name") or self._favorite_name
            for existing in self._hub.rooms.values():
                if not self._owns_room(existing, user_id):
                    continue
                record = next((item for item in records if item.get("id") == existing.id), None)
                existing_metadata = dict(record.get("metadata", {}) if record else {})
                if existing_metadata.get("kind") != self._favorite_kind:
                    continue
                await self._send(websocket, {
                    "type": "session_created",
                    "data": {
                        "id": existing.id,
                        "name": room_name,
                        "avatar": self._favorite_avatar,
                        "type": "direct",
                        "agentId": self._favorite_id,
                        "memberIds": [self._favorite_id],
                        "memberCount": 1,
                        "createdAt": int(existing.updated_at.timestamp() * 1000),
                        "updatedAt": int(existing.updated_at.timestamp() * 1000),
                        "lastMessage": existing.last_message,
                        "metadata": existing_metadata,
                        "silent": incoming.get("silent"),
                        "activate": incoming.get("activate"),
                        "clientRequestId": client_request_id,
                    },
                })
                return
        elif not room_name or room_name in {"AI 团队", "Group Chat", "New Discussion"}:
            names = [agent.name for agent_id in agent_ids if (agent := self._hub.get_agent(agent_id))]
            if len(agent_ids) == 1:
                room_name = names[0] if names else "Direct Chat"
            elif names:
                room_name = ", ".join(names[:3]) + ("..." if len(names) > 3 else "")
            else:
                room_name = f"Group ({len(agent_ids)} agents)"

        room = self._hub.create_room(room_name)
        room.owner_user_id = tenant_id
        room.working_dir = metadata.get("working_dir") or ""
        if metadata.get("description"):
            room.description = metadata["description"]
        room.add_agent(self._bridge)
        for agent_id in agent_ids:
            agent = self._hub.get_agent(agent_id)
            if agent:
                room.add_agent(agent)

        display_ids = [self._favorite_id] if is_favorite else agent_ids
        metadata["agent_ids"] = display_ids
        if deepseek_harness.has_agent(display_ids):
            try:
                requested_harness = deepseek_harness.configured(
                    metadata.get(deepseek_harness.METADATA_KEY)
                )
                metadata[deepseek_harness.METADATA_KEY] = await self._resolve_harness_profile(
                    tenant_id, requested_harness, use_default=True
                )
            except ValueError as error:
                await self._send(websocket, {
                    "type": "session_create_rejected",
                    "data": {"error": str(error), "clientRequestId": client_request_id},
                })
                await room.shutdown()
                self._hub.rooms.pop(room.id, None)
                return
            room.deepseek_harness = metadata[deepseek_harness.METADATA_KEY]
        else:
            metadata.pop(deepseek_harness.METADATA_KEY, None)
        if payload.get("type") == "group" and not is_favorite:
            metadata["type"] = "group"
        if room.working_dir:
            metadata["working_dir"] = room.working_dir
        if payload.get("kind") == "search":
            metadata["kind"] = "search"
            if payload.get("query"):
                metadata["query"] = payload["query"]
            summarizers = self._canonical_agent_ids([payload.get("summarizerId")])
            if summarizers and summarizers[0] in agent_ids:
                metadata["summarizer_id"] = summarizers[0]

        await self._save_room(tenant_id, room, metadata)
        if (payload.get("type") == "group" or len(display_ids) > 1) and not is_favorite:
            added_agents = [agent for agent_id in display_ids if (agent := self._hub.get_agent(agent_id))]
            if added_agents:
                names_str = "、".join([f'"{agent.name}"' for agent in added_agents])
                invite_msg = Message(
                    sender_id="system",
                    content=f"你邀请{names_str}加入了群聊",
                    type="system",
                    session_id=room.id,
                    metadata={
                        "system": True,
                        "ahub_channel": {
                            "kind": "system_event",
                            "durable": True,
                            "promptable": False,
                        },
                    },
                )
                if hasattr(room, "broadcast"):
                    await room.broadcast(invite_msg)
        is_direct = self._is_direct(display_ids, metadata)
        session_created_payload = {
            "type": "session_created",
            "data": {
                "id": room.id,
                "name": room.name,
                "avatar": self._favorite_avatar if is_favorite else "",
                "type": "direct" if is_direct else "group",
                "agentId": display_ids[0] if is_direct and display_ids else None,
                "memberIds": display_ids,
                "memberCount": len(display_ids),
                "createdAt": int(room.updated_at.timestamp() * 1000),
                "updatedAt": int(room.updated_at.timestamp() * 1000),
                "lastMessage": room.last_message,
                "metadata": metadata,
                "clientRequestId": client_request_id,
            },
        }
        await self._send(websocket, session_created_payload)
        if self._publish_tenant:
            await self._publish_tenant(tenant_id, session_created_payload)

    async def _update(self, user_id: Optional[str], payload: dict[str, Any]) -> None:
        room_id = payload.get("sessionId")
        updates = payload.get("updates") if isinstance(payload.get("updates"), dict) else {}
        room = self._hub.get_room(room_id) if room_id else None
        if not room:
            # 云端群聊或外部会话：若配置了双端镜像发布，广播 session_updated 保持多端对齐
            if room_id and updates and self._publish_tenant:
                await self._publish_tenant(self._scope(user_id), {
                    "type": "session_updated",
                    "data": {"id": room_id, **updates},
                })
            return
        if not self._owns_room(room, user_id):
            await self._reject_foreign(user_id, room_id, "update")
            return
        tenant_id = self._scope(user_id)
        record = await self._room_record(tenant_id, room_id)
        if record is None:
            return
        metadata = dict(record.get("metadata", {}) if record else {})
        if "name" in updates:
            room.name = updates["name"]
        if "tabTitle" in updates:
            tab_title = updates.get("tabTitle")
            if isinstance(tab_title, str) and tab_title.strip():
                metadata["tabTitle"] = tab_title.strip()[:32]
            else:
                metadata.pop("tabTitle", None)
        if "description" in updates or "announcement" in updates:
            description = updates.get("description") or updates.get("announcement")
            if description is not None:
                room.description = description
                metadata["description"] = description
        if "workingDir" in updates or "working_dir" in updates:
            working_dir = updates.get("workingDir") if "workingDir" in updates else updates.get("working_dir")
            if working_dir is not None:
                if isinstance(working_dir, str) and working_dir.strip():
                    working_dir = os.path.expanduser(working_dir.strip())
                previous = room.working_dir
                room.working_dir = working_dir
                metadata["working_dir"] = working_dir
                self._remove_legacy_link(previous)
                if working_dir != previous:
                    self._remove_legacy_link(working_dir)
        added_agents = []
        if "memberIds" in updates:
            new_ids = self._canonical_agent_ids(updates["memberIds"])
            current_ids = [agent_id for agent_id in room.agents if agent_id != self._bridge.id]
            for agent_id in new_ids:
                if agent_id not in room.agents and (agent := self._hub.get_agent(agent_id)):
                    room.add_agent(agent)
                    added_agents.append(agent)
            for agent_id in current_ids:
                if agent_id not in new_ids:
                    room.remove_agent(agent_id)
            metadata["agent_ids"] = new_ids
            if added_agents:
                names_str = "、".join([f'"{agent.name}"' for agent in added_agents])
                invite_msg = Message(
                    sender_id="system",
                    content=f"你邀请{names_str}加入了群聊",
                    type="system",
                    session_id=room.id,
                    metadata={
                        "system": True,
                        "ahub_channel": {
                            "kind": "system_event",
                            "durable": True,
                            "promptable": False,
                        },
                    },
                )
                if hasattr(room, "broadcast"):
                    await room.broadcast(invite_msg)


        member_ids = [agent_id for agent_id in room.agents if agent_id != self._bridge.id]
        if not member_ids and metadata.get("agent_ids"):
            member_ids = [aid for aid in metadata["agent_ids"] if aid != self._bridge.id]
        if "deepseekHarness" in updates:
            if not deepseek_harness.has_agent(member_ids):
                await self._publish_room(room_id, {
                    "type": "session_update_rejected",
                    "data": {
                        "sessionId": room_id,
                        "field": "deepseekHarness",
                        "error": "This room does not include the DeepSeek Harness agent.",
                    },
                })
                return
            current_harness = deepseek_harness.configured(
                metadata.get(deepseek_harness.METADATA_KEY)
            )
            try:
                patch = updates["deepseekHarness"]
                if not isinstance(patch, dict):
                    raise ValueError("DeepSeek Harness mode must be an object")
                requested_input = {
                    **current_harness,
                    **patch,
                }
                if (
                    "preset" in patch
                    and "profileId" not in patch
                    and "profileRevision" not in patch
                ):
                    requested_input.pop("profileId", None)
                    requested_input.pop("profileRevision", None)
                requested_harness = deepseek_harness.configured({
                    **requested_input,
                })
                needs_profile_resolution = (
                    "profileId" in patch
                    or "profileRevision" in patch
                    or "preset" in patch
                    or current_harness.get("profileId") is None
                )
                if needs_profile_resolution:
                    requested_harness = await self._resolve_harness_profile(
                        tenant_id, requested_harness
                    )
            except ValueError as error:
                await self._publish_room(room_id, {
                    "type": "session_update_rejected",
                    "data": {
                        "sessionId": room_id,
                        "field": "deepseekHarness",
                        "error": str(error),
                    },
                })
                return
            preset_changed = (
                "preset" in patch and requested_harness["preset"] != current_harness["preset"]
            )
            profile_changed = (
                ("profileId" in patch and requested_harness.get("profileId") != current_harness.get("profileId"))
                or ("profileRevision" in patch and requested_harness.get("profileRevision") != current_harness.get("profileRevision"))
            )
            if (preset_changed or profile_changed) and deepseek_harness.has_substantive_history(room):
                await self._publish_room(room_id, {
                    "type": "deepseek_harness_preset_locked",
                    "data": {
                        "sessionId": room_id,
                        "preset": current_harness["preset"],
                        "error": "DeepSeek Harness mode is fixed after the first chat turn. Create a new session to switch modes.",
                    },
                })
                return
            metadata[deepseek_harness.METADATA_KEY] = requested_harness
            room.deepseek_harness = requested_harness
        elif deepseek_harness.has_agent(member_ids):
            effective_harness = deepseek_harness.configured(
                metadata.get(deepseek_harness.METADATA_KEY)
            )
            metadata[deepseek_harness.METADATA_KEY] = effective_harness
            room.deepseek_harness = effective_harness
        else:
            metadata.pop(deepseek_harness.METADATA_KEY, None)
            room.deepseek_harness = None

        if "chatBackground" in updates:
            chat_background = updates.get("chatBackground")
            if isinstance(chat_background, str) and chat_background.strip():
                metadata["chatBackground"] = chat_background
            else:
                metadata.pop("chatBackground", None)

        if "mountedExtensions" in updates or "mounted_extensions" in updates:
            m_exts = updates.get("mountedExtensions") if "mountedExtensions" in updates else updates.get("mounted_extensions")
            if isinstance(m_exts, list):
                metadata["mounted_extensions"] = [str(x).strip() for x in m_exts if str(x).strip()]
            elif isinstance(m_exts, dict):
                metadata["mounted_extensions"] = [str(k).strip() for k, v in m_exts.items() if v and str(k).strip()]
            elif m_exts is None:
                metadata.pop("mounted_extensions", None)

        if "executionMode" in updates or "execution_mode" in updates or "adamMode" in updates:
            exec_mode = updates.get("executionMode") or updates.get("execution_mode") or updates.get("adamMode")
            if exec_mode in ("cloud", "local", "auto"):
                metadata["execution_mode"] = exec_mode
                metadata["executionMode"] = exec_mode
                if exec_mode == "cloud":
                    from pathlib import Path
                    raw_cloud_dir = (
                        updates.get("cloudWorkspaceDir")
                        or updates.get("cloud_workspace_dir")
                        or str(Path.home() / ".eden" / "cloud-sandboxes" / "Adam的云端工作空间" / room_id)
                    )
                    cloud_dir = os.path.expanduser(str(raw_cloud_dir).strip())
                    metadata["cloud_workspace_dir"] = cloud_dir
                    metadata["cloudWorkspaceDir"] = cloud_dir
                    try:
                        os.makedirs(cloud_dir, exist_ok=True)
                    except Exception:
                        pass
            elif exec_mode is None:
                metadata.pop("execution_mode", None)
                metadata.pop("executionMode", None)
                metadata.pop("cloud_workspace_dir", None)
                metadata.pop("cloudWorkspaceDir", None)

        await self._save_room(tenant_id, room, metadata)
        await room.broadcast_context(reason="session_updated")
        is_direct = self._is_direct(member_ids, metadata)
        session_updated_event = {
            "type": "session_updated",
            "data": {
                "id": room.id,
                "name": room.name,
                "type": "direct" if is_direct else "group",
                "agentId": member_ids[0] if is_direct and member_ids else None,
                "memberIds": member_ids,
                "memberCount": len(member_ids),
                "executionMode": metadata.get("execution_mode", "local"),
                "updatedAt": int(room.updated_at.timestamp() * 1000),
                "lastMessage": room.last_message,
                "metadata": metadata,
            },
        }
        await self._publish_room(room_id, session_updated_event)
        if self._publish_tenant:
            await self._publish_tenant(getattr(room, "owner_user_id", None) or tenant_id, session_updated_event)

    async def _delete(self, user_id: Optional[str], payload: dict[str, Any]) -> None:
        room_id = payload.get("sessionId")
        room = self._hub.get_room(room_id) if room_id else None
        if not room:
            return
        if not self._owns_room(room, user_id):
            await self._reject_foreign(user_id, room_id, "delete")
            return
        tenant_id = self._scope(user_id)
        if await self._repositories.rooms.get(tenant_id, room_id) is None:
            return

        for agent in list(room.agents.values()):
            close_session = getattr(agent, "close_session", None)
            if callable(close_session):
                await close_session(room_id)
        await room.shutdown()
        del self._hub.rooms[room_id]
        await self._publish_tenant(getattr(room, "owner_user_id", None) or tenant_id, {
            "type": "session_deleted",
            "data": {"id": room_id},
        })
        await self._repositories.rooms.delete(tenant_id, room_id)

    async def _delete_message(self, user_id: Optional[str], payload: dict[str, Any]) -> None:
        room_id = payload.get("sessionId")
        message_id = payload.get("messageId")
        room = self._hub.get_room(room_id) if room_id else None
        if not room_id or not message_id or not room:
            return
        if not self._owns_room(room, user_id):
            await self._reject_foreign(user_id, room_id, "delete_message")
            return
        tenant_id = self._scope(user_id)
        record = await self._repositories.messages.get(tenant_id, message_id)
        if not record or record.get("roomId") != room_id:
            return
        deleted = await self._repositories.messages.delete(tenant_id, message_id)
        if not deleted:
            return
        if getattr(room, "history", None):
            room.history = [message for message in room.history if getattr(message, "id", None) != message_id]
        await self._publish_room(room_id, {
            "type": "message_deleted",
            "data": {"sessionId": room_id, "messageId": message_id},
        })

    async def _cancel(self, websocket: Any, user_id: Optional[str], payload: dict[str, Any]) -> None:
        room_id = payload.get("sessionId")
        agent_id = payload.get("agentId")
        room = self._hub.get_room(room_id) if room_id else None
        if not room_id:
            return
        if room and not self._owns_room(room, user_id):
            await self._reject_foreign(user_id, room_id, "cancel_generation")
            return
        result = await room.cancel_active_generation(agent_id) if room else {"cancelled": 0, "message_ids": []}
        message_ids = result.get("message_ids", [])
        event = {
            "type": "generation_cancelled",
            "data": {
                "sessionId": room_id,
                "agentId": agent_id,
                "cancelled": result.get("cancelled", 0),
                "messageId": message_ids[0] if message_ids else None,
                "messageIds": message_ids,
            },
        }
        delivered = 0
        if room:
            delivered = await self._publish_room(room_id, event)
        if not delivered:
            await self._send(websocket, event)
