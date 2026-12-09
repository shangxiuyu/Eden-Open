"""Domain persistence mixin for DatabaseManager."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, and_, func, or_, text, update
from sqlalchemy.future import select
from sqlalchemy.orm import aliased

from ahub.models import *


class ChatPersistenceMixin:
    async def save_room(self, room_id: str, name: str, metadata: Dict[str, Any] = None,
                        owner_user_id: Optional[str] = None):
        owner_user_id = owner_user_id or "local-default"
        async with self.async_session() as session:
            async with session.begin():
                room = await session.get(RoomRecord, room_id)
                if not room:
                    room = RoomRecord(id=room_id, name=name, metadata_json=metadata or {},
                                      owner_user_id=owner_user_id)
                    session.add(room)
                else:
                    room.name = name
                    room.metadata_json = metadata or {}
                    # Only set ownership if provided and not already owned, so a
                    # plain metadata update never clobbers an existing owner.
                    if owner_user_id and not room.owner_user_id:
                        room.owner_user_id = owner_user_id

    async def delete_room(self, room_id: str):
        async with self.async_session() as session:
            async with session.begin():
                room = await session.get(RoomRecord, room_id)
                if room:
                    await session.delete(room)

    async def save_message(self, msg_id: str, room_id: str, sender_id: str, content: str, 
                           type: str = "chat", stream: str = None, reasoning: str = None,
                           metadata: Dict[str, Any] = None, timestamp: datetime = None,
                           sender_name: str = None):
        inserted = False
        async with self.async_session() as session:
            async with session.begin():
                room_tenant = await session.scalar(
                    select(RoomRecord.tenant_id).where(RoomRecord.id == room_id)
                )
                if not room_tenant:
                    room_tenant = "local-default"
                existing = await session.get(MessageRecord, msg_id)
                if existing:
                    same_payload = (
                        existing.room_id == room_id
                        and existing.sender_id == sender_id
                        and existing.sender_name == sender_name
                        and existing.content == content
                        and existing.type == type
                        and existing.stream == stream
                        and existing.reasoning == reasoning
                        and (existing.metadata_json or {}) == (metadata or {})
                        and (timestamp is None or existing.timestamp == timestamp)
                    )
                    if not same_payload:
                        raise ValueError("Message id already exists with different payload")
                else:
                    db_msg = MessageRecord(
                        id=msg_id,
                        room_id=room_id,
                        sender_id=sender_id,
                        sender_name=sender_name,
                        content=content,
                        type=type,
                        stream=stream,
                        reasoning=reasoning,
                        metadata_json=metadata or {},
                        timestamp=timestamp or datetime.now(),
                        tenant_id=room_tenant,
                    )
                    session.add(db_msg)
                    inserted = True
        if inserted and sender_id == "WebUser" and type == "chat" and content.strip():
            try:
                await self.capture_heartbeat_response(
                    room_id=room_id,
                    response_message_id=msg_id,
                    response_content=content,
                    responded_at=timestamp or datetime.now(),
                )
            except Exception as e:
                print(f"[Database] heartbeat response capture failed: {e}", flush=True)
        return inserted

    async def delete_message(self, msg_id: str) -> bool:
        """Delete a single chat message by id. Returns True if a row was removed."""
        async with self.async_session() as session:
            async with session.begin():
                record = await session.get(MessageRecord, msg_id)
                if not record:
                    return False
                await session.delete(record)
                return True

    async def get_all_rooms(self) -> List[Dict[str, Any]]:
        async with self.async_session() as session:
            # Rank messages once across the table rather than running a
            # correlated scalar subquery per room (which turns into N scans
            # when messages.room_id is unindexed).
            ranked = (
                select(
                    MessageRecord,
                    func.row_number()
                    .over(
                        partition_by=MessageRecord.room_id,
                        order_by=(
                            MessageRecord.timestamp.desc(),
                            MessageRecord.id.desc(),
                        ),
                    )
                    .label("rn"),
                )
                .subquery()
            )
            latest_msg = aliased(MessageRecord, ranked)
            stmt = (
                select(RoomRecord, latest_msg)
                .outerjoin(
                    latest_msg,
                    and_(
                        latest_msg.room_id == RoomRecord.id,
                        ranked.c.rn == 1,
                    ),
                )
            )
            rows = (await session.execute(stmt)).all()

            rooms_data = []
            for room, last_msg in rows:
                last_msg_data = None
                if last_msg:
                    last_msg_data = {
                        "content": last_msg.content,
                        "senderName": last_msg.sender_name,
                        "timestamp": int(last_msg.timestamp.timestamp() * 1000) if last_msg.timestamp else None
                    }
                
                rooms_data.append({
                    "id": room.id,
                    "name": room.name,
                    "createdAt": int(room.created_at.timestamp() * 1000) if room.created_at else None,
                    "updatedAt": int(room.updated_at.timestamp() * 1000) if room.updated_at else None,
                    "lastMessage": last_msg_data,
                    "metadata": room.metadata_json,
                    "ownerUserId": room.owner_user_id,
                })
            return rooms_data

    @staticmethod
    def _room_record_to_dict(room: RoomRecord) -> Dict[str, Any]:
        return {
            "id": room.id,
            "name": room.name,
            "createdAt": int(room.created_at.timestamp() * 1000) if getattr(room, "created_at", None) else None,
            "updatedAt": int(room.updated_at.timestamp() * 1000) if getattr(room, "updated_at", None) else None,
            "metadata": room.metadata_json or {},
            "ownerUserId": room.owner_user_id,
        }

    async def get_room_record(
        self, room_id: str, *, owner_user_id: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        async with self.async_session() as session:
            stmt = select(RoomRecord).where(RoomRecord.id == room_id)
            if owner_user_id is not None:
                stmt = stmt.where(RoomRecord.owner_user_id == owner_user_id)
            room = (await session.execute(stmt)).scalar_one_or_none()
            return self._room_record_to_dict(room) if room else None

    async def get_room_record_index(
        self, *, owner_user_id: Optional[str] = None
    ) -> Dict[str, Dict[str, Any]]:
        async with self.async_session() as session:
            stmt = select(RoomRecord)
            if owner_user_id is not None:
                stmt = stmt.where(RoomRecord.owner_user_id == owner_user_id)
            rooms = (await session.execute(stmt)).scalars().all()
            return {room.id: self._room_record_to_dict(room) for room in rooms}


    @staticmethod
    def _message_record_to_dict(m: MessageRecord) -> Dict[str, Any]:
        return {
            "id": m.id,
            "sender_id": m.sender_id,
            "sender_name": m.sender_name,
            "content": m.content,
            "reasoning": m.reasoning,
            "type": m.type,
            "stream": m.stream,
            "timestamp": m.timestamp,
            "metadata": m.metadata_json,
        }

    async def get_room_history(self, room_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        async with self.async_session() as session:
            # Query the latest `limit` messages in descending order of timestamp
            stmt = select(MessageRecord).where(MessageRecord.room_id == room_id).order_by(MessageRecord.timestamp.desc()).limit(limit)
            result = await session.execute(stmt)
            messages = list(result.scalars().all())
            # Reverse back to ascending order for chronological display in frontend
            messages.reverse()
            return [self._message_record_to_dict(m) for m in messages]

    async def get_recent_room_histories_bulk(
        self, room_ids: List[str], limit: int = 50
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Fetch up to `limit` latest messages per room using bounded SQLite-safe chunks."""
        grouped: Dict[str, List[Dict[str, Any]]] = {rid: [] for rid in room_ids}
        if not room_ids or limit <= 0:
            return grouped

        chunk_size = 400
        async with self.async_session() as session:
            for offset in range(0, len(room_ids), chunk_size):
                batch_ids = room_ids[offset : offset + chunk_size]
                ranked = (
                    select(
                        MessageRecord,
                        func.row_number()
                        .over(
                            partition_by=MessageRecord.room_id,
                            order_by=MessageRecord.timestamp.desc(),
                        )
                        .label("rn"),
                    )
                    .where(MessageRecord.room_id.in_(batch_ids))
                    .subquery()
                )
                aliased_msg = aliased(MessageRecord, ranked)
                stmt = (
                    select(aliased_msg)
                    .where(ranked.c.rn <= limit)
                    .order_by(aliased_msg.room_id.asc(), aliased_msg.timestamp.asc())
                )
                result = await session.execute(stmt)
                for m in result.scalars().all():
                    grouped.setdefault(m.room_id, []).append(
                        self._message_record_to_dict(m)
                    )
        return grouped

    async def get_agent_recent_activity(
        self,
        agent_id: str,
        days: int = 2,
        limit: int = 40,
        owner_user_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Return recent *real* conversation the agent took part in, as raw
        material for "did anything worth sharing actually happen?".

        We find rooms where this agent has spoken, then pull the latest chat
        messages (from anyone) in those rooms within the last `days` days. We
        skip streaming fragments and the schedulers' own out-of-band prompts
        (see INTERNAL_SCHEDULER_SENDERS). Each row carries its room so the
        caller can tell separate conversations apart.
        """
        since = datetime.now() - timedelta(days=days)
        resolved_tenant = None
        if owner_user_id is not None:
            clean = str(owner_user_id).strip()
            resolved_tenant = "local-default" if (not clean or clean in ("WebUser", "guest", "local")) else clean
        async with self.async_session() as session:
            # Rooms this agent has spoken in recently (scoped to tenant when provided).
            room_stmt = (
                select(MessageRecord.room_id)
                .join(RoomRecord, RoomRecord.id == MessageRecord.room_id)
                .where(MessageRecord.sender_id == agent_id)
                .where(MessageRecord.timestamp >= since)
            )
            if resolved_tenant is not None:
                room_stmt = room_stmt.where(RoomRecord.tenant_id == resolved_tenant)
            room_stmt = room_stmt.distinct()
            room_result = await session.execute(room_stmt)
            room_ids = [r for (r,) in room_result.all()]
            if not room_ids:
                return []

            stmt = (
                select(MessageRecord, RoomRecord.name)
                .join(RoomRecord, RoomRecord.id == MessageRecord.room_id)
                .where(MessageRecord.room_id.in_(room_ids))
                .where(MessageRecord.timestamp >= since)
                .where(MessageRecord.type == "chat")
                .where(MessageRecord.stream.is_(None))
                .where(MessageRecord.sender_id.notin_(INTERNAL_SCHEDULER_SENDERS))
                .order_by(MessageRecord.timestamp.desc())
                .limit(limit)
            )
            if resolved_tenant is not None:
                stmt = stmt.where(RoomRecord.tenant_id == resolved_tenant)
            result = await session.execute(stmt)
            rows = list(result.all())
            rows.reverse()
            return [
                {
                    "room_id": m.room_id,
                    "room_name": room_name,
                    "sender_id": m.sender_id,
                    "sender_name": m.sender_name,
                    "content": m.content,
                    "timestamp": m.timestamp,
                }
                for m, room_name in rows
            ]

    async def save_mp_state(self, session_id: str, app_id: str, state: Dict[str, Any]):
        rec_id = f"{session_id}:{app_id}"
        async with self.async_session() as session:
            async with session.begin():
                tenant_id = await session.scalar(
                    select(RoomRecord.tenant_id).where(RoomRecord.id == session_id)
                ) or "local-default"
                record = await session.get(SessionMiniProgramStateRecord, rec_id)
                if not record:
                    record = SessionMiniProgramStateRecord(
                        id=rec_id,
                        session_id=session_id,
                        app_id=app_id,
                        tenant_id=tenant_id,
                        state_json=state
                    )
                    session.add(record)
                else:
                    record.state_json = state

    async def get_mp_state(self, session_id: str, app_id: str) -> Dict[str, Any]:
        rec_id = f"{session_id}:{app_id}"
        async with self.async_session() as session:
            record = await session.get(SessionMiniProgramStateRecord, rec_id)
            if record:
                return record.state_json
            return {}

    # ── 公众号主题（agent_accounts） ───────────────────────────────────────
    @staticmethod

    async def get_favorite_contact_setting(self, owner_user_id: Optional[str] = None) -> Dict[str, Any]:
        key = owner_user_id or "WebUser"
        async with self.async_session() as session:
            record = await session.get(FavoriteContactSettingRecord, key)
            return {
                "enabled": bool(record.enabled) if record else False,
                "name": (record.name if record and record.name else "收藏")[:40],
            }

    async def set_favorite_contact_setting(
        self,
        owner_user_id: Optional[str],
        enabled: bool,
        name: str,
    ) -> Dict[str, Any]:
        key = owner_user_id or "WebUser"
        clean_name = str(name or "").strip()[:40] or "收藏"
        async with self.async_session() as session:
            async with session.begin():
                record = await session.get(FavoriteContactSettingRecord, key)
                if record:
                    record.enabled = bool(enabled)
                    record.name = clean_name
                    record.updated_at = datetime.now()
                else:
                    session.add(FavoriteContactSettingRecord(
                        owner_user_id=key,
                        enabled=bool(enabled),
                        name=clean_name,
                    ))
        return {"enabled": bool(enabled), "name": clean_name}


    async def save_favorite(
        self,
        fav_id: str,
        title: str,
        items: List[Dict[str, Any]],
        session_id: str = None,
        owner_user_id: Optional[str] = None,
        kind: str = "chat",
        summary: Optional[str] = None,
        source: Optional[str] = None,
        tags: Optional[List[str]] = None,
        url: Optional[str] = None,
        files: Optional[List[Dict[str, Any]]] = None,
    ):
        # In local/dev mode requests may legitimately arrive without a bearer
        # token. Once the machine has an owner account, keep those captures in
        # that owner's collection instead of creating rows that later disappear
        # when the authenticated ownership filter is applied.
        if owner_user_id is None:
            owner_user_id = await self.get_platform_owner_id()
        async with self.async_session() as session:
            async with session.begin():
                session.add(FavoriteRecord(
                    id=fav_id,
                    session_id=session_id,
                    title=title,
                    kind=kind,
                    summary=summary,
                    source=source,
                    tags_json=tags or [],
                    url=url,
                    files_json=files or [],
                    items_json=items,
                    owner_user_id=owner_user_id))

    async def get_platform_owner_id(self) -> Optional[str]:
        """Return the local platform owner's id, when this database has one.

        A missing value is intentional for a fresh, pre-registration install.
        """
        async with self.async_session() as session:
            stmt = (
                select(UserRecord.id)
                .where(UserRecord.is_owner == True)
                .order_by(UserRecord.created_at.asc())
                .limit(1)
            )
            result = await session.execute(stmt)
            return result.scalar_one_or_none()

    async def get_favorites(self, limit: int = 100,
                            owner_user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List favorites newest-first. A real owner scope sees only its rows;
        None (single-user/dev) returns all rows."""
        async with self.async_session() as session:
            stmt = select(FavoriteRecord)
            if owner_user_id is not None:
                # Real user sees only their own (legacy rows are migrated to the
                # owner on first registration, so None rows don't leak across).
                stmt = stmt.where(FavoriteRecord.owner_user_id == owner_user_id)
            stmt = stmt.order_by(FavoriteRecord.created_at.desc()).limit(limit)
            result = await session.execute(stmt)
            return [{
                "id": f.id,
                "sessionId": f.session_id,
                "title": f.title,
                "kind": f.kind or "chat",
                "summary": f.summary,
                "source": f.source,
                "tags": f.tags_json or [],
                "url": f.url,
                "files": f.files_json or [],
                "items": f.items_json or [],
                "createdAt": f.created_at.timestamp() * 1000 if f.created_at else None,
            } for f in result.scalars().all()]


    async def delete_favorite(self, fav_id: str, owner_user_id: Optional[str] = None) -> bool:
        async with self.async_session() as session:
            async with session.begin():
                record = await session.get(FavoriteRecord, fav_id)
                if not record:
                    return False
                # Multi-tenant: a real user may only delete their own rows.
                if owner_user_id is not None and record.owner_user_id != owner_user_id:
                    return False
                await session.delete(record)
                return True

    async def update_favorite_summary(
        self,
        fav_id: str,
        summary: Optional[str] = None,
        title: Optional[str] = None,
        owner_user_id: Optional[str] = None,
    ) -> bool:
        """Update a favorite's summary (and optionally title) after enrichment.

        A real user may only update their own rows. Both fields are capped to
        the same lengths used in create_favorite.
        """
        async with self.async_session() as session:
            async with session.begin():
                record = await session.get(FavoriteRecord, fav_id)
                if not record:
                    return False
                if owner_user_id is not None and record.owner_user_id != owner_user_id:
                    return False
                if summary is not None:
                    record.summary = summary[:10000]
                if title is not None:
                    record.title = title[:160]
                record.updated_at = datetime.now()
                return True

    async def update_favorite(
        self,
        fav_id: str,
        title: Optional[str] = None,
        items: Optional[List[Dict[str, Any]]] = None,
        summary: Optional[str] = None,
        kind: Optional[str] = None,
        source: Optional[str] = None,
        tags: Optional[List[str]] = None,
        url: Optional[str] = None,
        files: Optional[List[Dict[str, Any]]] = None,
        owner_user_id: Optional[str] = None,
    ) -> bool:
        """Update editable fields of a favorite in place.

        A real user may only update their own rows. Title, summary and source
        are capped to the same lengths used when the favorite was created.
        """
        async with self.async_session() as session:
            async with session.begin():
                record = await session.get(FavoriteRecord, fav_id)
                if not record:
                    return False
                if owner_user_id is not None and record.owner_user_id != owner_user_id:
                    return False
                if title is not None:
                    record.title = title[:160]
                if items is not None:
                    record.items_json = items
                if summary is not None:
                    record.summary = summary[:10000]
                if kind is not None:
                    record.kind = kind
                if source is not None:
                    record.source = source[:1024]
                if tags is not None:
                    record.tags_json = tags
                if url is not None:
                    record.url = url[:2048]
                if files is not None:
                    record.files_json = files
                return True

