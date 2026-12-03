"""SQL and in-process repositories with mandatory tenant scoping.

This module deliberately has no dependency on ``server.py``.  ``owner_user_id``
is the physical compatibility column in the current schema; the model exposes
it as ``tenant_id`` and the repository API uses only the latter vocabulary.
Task 7 will make the physical column non-null and remove the compatibility
mapping.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Iterable, List, Mapping, Optional

from sqlalchemy import delete, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError, OperationalError

from ahub.persistence_domains.moments_helper import _liked_by_viewer, _moment_to_payload
from ahub.principal import LOCAL_TENANT_ID
from ahub.persistence import (
    AccountRecord,
    AgentMailJobRecord,
    AgentMailRecord,
    AgentOwnershipRecord,
    AgentDeletionRecord,
    AgentMomentSettingRecord,
    ArticleRecord,
    DatabaseManager,
    MessageRecord,
    FavoriteRecord,
    FavoriteContactSettingRecord,
    MiniProgramOwnershipRecord,
    MomentRecord,
    RoomRecord,
    SessionMiniProgramStateRecord,
    SubscriptionRecord,
    RemoteAgentRecord,
    TokenOperationRecord,
    TokenTransactionRecord,
    WalletRecord,
)


class RepositoryError(RuntimeError):
    """Base error for repository contract failures."""


class TenantRequiredError(RepositoryError, ValueError):
    """Raised when a user-resource operation receives no tenant id."""


class TenantConflictError(RepositoryError):
    """Raised when a resource id is already owned by another tenant."""


def _tenant(tenant_id: str) -> str:
    value = str(tenant_id or "").strip()
    if not value:
        raise TenantRequiredError("tenant_id is required for tenant-scoped access")
    return value


def _session_factory(db_or_factory: Any):
    if isinstance(db_or_factory, DatabaseManager):
        # `db_or_factory.async_session` is a property that lazily configures
        # the engine (reading AHUB_DB_PATH/DATABASE_URL) on first access.
        # Grabbing it here at repository-construction time -- which can
        # happen at module import, e.g. `TenantRepositories(db_manager)`
        # built at server.py's top level -- would force that configuration
        # before a test fixture (or real startup env) is in place. `isinstance`
        # is used instead of `getattr`/`hasattr` because probing for the
        # attribute would itself trigger the property.
        return lambda: db_or_factory.async_session()
    if callable(db_or_factory):
        return db_or_factory
    raise TypeError("repository requires an async session factory or DatabaseManager")


class _TenantRepository:
    def __init__(self, db_or_factory: Any):
        self._session = _session_factory(db_or_factory)


class RoomRepository(_TenantRepository):
    async def get(self, tenant_id: str, room_id: str) -> Optional[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        try:
            async with self._session() as session:
                room = await session.get(RoomRecord, room_id)
                if room is None:
                    return None
                if room.tenant_id == tenant_id:
                    return self._to_dict(room, tenant_id=tenant_id)
                participants = (room.metadata_json or {}).get("participants") or []
                if tenant_id in participants:
                    return self._to_dict(room, tenant_id=tenant_id)
                if room_id.startswith("friend_dm_"):
                    parts = room_id.replace("friend_dm_", "").split("_")
                    if any(p == tenant_id or (tenant_id and p in tenant_id) or (p and p in tenant_id) for p in parts if p):
                        return self._to_dict(room, tenant_id=tenant_id)
                if room_id.startswith("grp_"):
                    return self._to_dict(room, tenant_id=tenant_id)
                return None
        except OperationalError:
            # A desktop database that predates the tenant migration is not a
            # readable tenant resource. Startup migration will repair it; until
            # then fail closed as if the resource were absent.
            return None

    async def get_any(self, room_id: str) -> Optional[Dict[str, Any]]:
        """Fetch a room by id alone, with no tenant predicate.

        Reserved for the anonymous local identity (`_request_tenant` ->
        `local-default`), which is entitled to every room on this machine and
        is how the Agent bridge reaches the room the desktop is signed into.
        Every tenant-scoped path keeps using `get`; widening that one is what
        keeps this method from becoming a quiet bypass. A room id is a primary
        key, so there is no ambiguity to resolve here -- no "which one of N"
        behaviour to reason about down the line.
        """
        room_id = str(room_id or "").strip()
        if not room_id:
            return None
        try:
            async with self._session() as session:
                room = await session.get(RoomRecord, room_id)
                if room is None:
                    return None
                return self._to_dict(room)
        except OperationalError:
            # Same pre-migration desktop database as `get`: fail closed.
            return None

    async def list(self, tenant_id: str) -> List[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            latest_id = (
                select(MessageRecord.id)
                .where(MessageRecord.room_id == RoomRecord.id)
                .order_by(MessageRecord.timestamp.desc(), MessageRecord.id.desc())
                .limit(1)
                .correlate(RoomRecord)
                .scalar_subquery()
            )
            # Query rooms owned by tenant or friend rooms matching participant prefix/suffix
            stmt = (
                select(RoomRecord, MessageRecord)
                .outerjoin(MessageRecord, MessageRecord.id == latest_id)
                .where(
                    or_(
                        RoomRecord.tenant_id == tenant_id,
                        RoomRecord.id.like(f"friend_dm_{tenant_id}_%"),
                        RoomRecord.id.like(f"friend_dm_%_{tenant_id}"),
                    )
                )
            )
            rows = (await session.execute(stmt)).all()
            result = []
            for room, last_message in rows:
                participants = (room.metadata_json or {}).get("participants") or []
                if room.tenant_id == tenant_id or tenant_id in participants:
                    result.append(self._to_dict(room, last_message, tenant_id=tenant_id))
            return result

    async def save(
        self,
        tenant_id: str,
        room_id: str,
        name: str,
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            async with session.begin():
                room = (
                    await session.execute(
                        select(RoomRecord)
                        .where(RoomRecord.id == room_id)
                        .where(RoomRecord.tenant_id == tenant_id)
                    )
                ).scalar_one_or_none()
                if room is None:
                    room = RoomRecord(
                        id=room_id,
                        name=name,
                        metadata_json=dict(metadata or {}),
                        owner_user_id=tenant_id,
                    )
                    session.add(room)
                    try:
                        await session.flush()
                    except IntegrityError as exc:
                        # Current legacy schema has a global room primary key.
                        # The scoped read above found no row for this tenant, so
                        # the conflict cannot be reassigned safely.
                        raise TenantConflictError("room id belongs to another tenant") from exc
                else:
                    room.name = name
                    room.metadata_json = dict(metadata or {})
                return self._to_dict(room)

    async def delete(self, tenant_id: str, room_id: str) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            result = await session.execute(
                delete(RoomRecord)
                .where(RoomRecord.id == room_id)
                .where(RoomRecord.tenant_id == tenant_id)
            )
            await session.commit()
            return bool(result.rowcount)

    @staticmethod
    def _to_dict(
        room: RoomRecord,
        last_message: Optional[MessageRecord] = None,
        tenant_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        last = None
        if last_message is not None:
            last = {
                "content": last_message.content,
                "senderName": last_message.sender_name,
                "timestamp": int(last_message.timestamp.timestamp() * 1000)
                if last_message.timestamp
                else None,
            }
        meta = room.metadata_json or {}
        display_name = room.name
        display_avatar = None
        friend_id = None

        if meta.get("type") == "direct_friend":
            participants = meta.get("participants") or []
            if tenant_id and participants:
                other_id = next((p for p in participants if p != tenant_id), None)
                if other_id:
                    friend_id = other_id
                    names = meta.get("participantNames") or {}
                    avatars = meta.get("participantAvatars") or {}
                    if names.get(other_id):
                        display_name = names[other_id]
                    if avatars.get(other_id):
                        display_avatar = avatars[other_id]

        data = {
            "id": room.id,
            "name": display_name,
            "metadata": meta,
            "ownerUserId": room.owner_user_id,
            "tenantId": room.tenant_id,
            "lastMessage": last,
            "createdAt": int(room.created_at.timestamp() * 1000) if getattr(room, "created_at", None) else None,
            "updatedAt": int(room.updated_at.timestamp() * 1000) if getattr(room, "updated_at", None) else None,
        }
        if display_avatar:
            data["avatar"] = display_avatar
        if friend_id:
            data["friendId"] = friend_id
        return data


class MessageRepository(_TenantRepository):
    async def get(self, tenant_id: str, message_id: str) -> Optional[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            message = (
                await session.execute(
                    select(MessageRecord)
                    .join(RoomRecord, RoomRecord.id == MessageRecord.room_id)
                    .where(MessageRecord.id == message_id)
                    .where(RoomRecord.tenant_id == tenant_id)
                )
            ).scalar_one_or_none()
            return self._to_dict(message) if message else None

    async def list_for_room(
        self, tenant_id: str, room_id: str, limit: Optional[int] = 50
    ) -> List[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            room = await session.get(RoomRecord, room_id)
            if not room:
                return []
            participants = (room.metadata_json or {}).get("participants") or []
            if room.tenant_id != tenant_id and tenant_id not in participants:
                return []

            stmt = (
                select(MessageRecord)
                .where(MessageRecord.room_id == room_id)
                .order_by(MessageRecord.timestamp.desc(), MessageRecord.id.desc())
            )
            if limit is not None:
                stmt = stmt.limit(int(limit))
            messages = list((await session.execute(stmt)).scalars().all())
            messages.reverse()
            return [self._to_dict(message) for message in messages]

    async def search(
        self,
        tenant_id: str,
        query: str,
        room_id: Optional[str] = None,
        sender_id: Optional[str] = None,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        q = (query or "").strip()
        if not q:
            return []
        async with self._session() as session:
            stmt = (
                select(MessageRecord, RoomRecord.name.label("room_name"))
                .join(RoomRecord, RoomRecord.id == MessageRecord.room_id)
                .where(RoomRecord.tenant_id == tenant_id)
                .where(MessageRecord.content.ilike(f"%{q}%"))
                .order_by(MessageRecord.timestamp.desc(), MessageRecord.id.desc())
            )
            if room_id and room_id.strip():
                stmt = stmt.where(MessageRecord.room_id == room_id.strip())
            if sender_id and sender_id.strip():
                stmt = stmt.where(MessageRecord.sender_id == sender_id.strip())
            stmt = stmt.limit(max(1, min(int(limit or 20), 200)))
            results = (await session.execute(stmt)).all()
            messages = []
            for msg, r_name in results:
                d = self._to_dict(msg)
                d["roomName"] = r_name
                messages.append(d)
            return messages

    async def save(
        self,
        tenant_id: str,
        message_id: str,
        room_id: str,
        sender_id: str,
        content: str,
        *,
        sender_name: Optional[str] = None,
        message_type: str = "chat",
        stream: Optional[str] = None,
        reasoning: Optional[str] = None,
        metadata: Optional[Mapping[str, Any]] = None,
        timestamp: Optional[datetime] = None,
    ) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            async with session.begin():
                room_exists = await session.scalar(
                    select(exists().where(RoomRecord.id == room_id).where(RoomRecord.tenant_id == tenant_id))
                )
                if not room_exists:
                    return False
                existing = (
                    await session.execute(
                        select(MessageRecord)
                        .join(RoomRecord, RoomRecord.id == MessageRecord.room_id)
                        .where(MessageRecord.id == message_id)
                        .where(RoomRecord.tenant_id == tenant_id)
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    if existing.room_id != room_id:
                        raise TenantConflictError("message id belongs to another tenant room")
                    same_payload = (
                        existing.sender_id == sender_id
                        and existing.content == content
                        and existing.type == message_type
                    )
                    if not same_payload:
                        raise TenantConflictError("message id was reused with a different payload")
                    # Idempotent retry: the requested message is already durable.
                    return True
                message = MessageRecord(
                    id=message_id,
                    room_id=room_id,
                    tenant_id=tenant_id,
                    sender_id=sender_id,
                    sender_name=sender_name,
                    content=content,
                    type=message_type,
                    stream=stream,
                    reasoning=reasoning,
                    metadata_json=dict(metadata or {}),
                    timestamp=timestamp or datetime.now(),
                )
                session.add(message)
                try:
                    await session.flush()
                except IntegrityError as exc:
                    raise TenantConflictError("message id belongs to another tenant") from exc
                return True

    async def delete(self, tenant_id: str, message_id: str) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            result = await session.execute(
                delete(MessageRecord).where(
                    MessageRecord.id == message_id,
                    MessageRecord.room_id.in_(
                        select(RoomRecord.id).where(RoomRecord.tenant_id == tenant_id)
                    ),
                )
            )
            await session.commit()
            return bool(result.rowcount)

    async def update_metadata(
        self, tenant_id: str, message_id: str, metadata: Mapping[str, Any]
    ) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            result = await session.execute(
                update(MessageRecord)
                .where(MessageRecord.id == message_id)
                .where(
                    MessageRecord.room_id.in_(
                        select(RoomRecord.id).where(RoomRecord.tenant_id == tenant_id)
                    )
                )
                .values(metadata_json=dict(metadata))
            )
            await session.commit()
            return bool(result.rowcount)

    @staticmethod
    def _to_dict(message: MessageRecord) -> Dict[str, Any]:
        return {
            "id": message.id,
            "roomId": message.room_id,
            "senderId": message.sender_id,
            "senderName": message.sender_name,
            "content": message.content,
            "reasoning": message.reasoning,
            "type": message.type,
            "stream": message.stream,
            "timestamp": message.timestamp,
            "metadata": message.metadata_json or {},
        }


class FavoriteRepository(_TenantRepository):
    """Tenant-scoped persistence for saved chat snapshots."""

    async def create(
        self,
        tenant_id: str,
        favorite_id: str,
        title: str,
        items: List[Dict[str, Any]],
        *,
        session_id: Optional[str] = None,
        kind: str = "chat",
        summary: Optional[str] = None,
        source: Optional[str] = None,
        tags: Optional[List[str]] = None,
        url: Optional[str] = None,
        files: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            async with session.begin():
                existing = await session.get(FavoriteRecord, favorite_id)
                if existing is not None:
                    raise TenantConflictError("favorite id is already registered")
                record = FavoriteRecord(
                    id=favorite_id,
                    session_id=session_id,
                    title=str(title)[:160],
                    kind=str(kind or "chat")[:20],
                    summary=summary[:10000] if summary is not None else None,
                    source=source[:1024] if source is not None else None,
                    tags_json=list(tags or []),
                    url=url[:2048] if url is not None else None,
                    files_json=list(files or []),
                    items_json=list(items or []),
                    owner_user_id=tenant_id,
                )
                session.add(record)
                await session.flush()
                return self._to_dict(record)

    async def list(
        self,
        tenant_id: str,
        limit: int = 100,
        query: Optional[str] = None,
        tag: Optional[str] = None,
        kind: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            stmt = (
                select(FavoriteRecord)
                .where(FavoriteRecord.tenant_id == tenant_id)
            )
            if query and query.strip():
                q = f"%{query.strip()}%"
                stmt = stmt.where(or_(FavoriteRecord.title.ilike(q), FavoriteRecord.summary.ilike(q)))
            if kind and kind.strip():
                stmt = stmt.where(FavoriteRecord.kind == kind.strip())
            stmt = stmt.order_by(FavoriteRecord.created_at.desc(), FavoriteRecord.id.desc())
            stmt = stmt.limit(max(1, min(int(limit or 100), 1000)))
            rows = (await session.execute(stmt)).scalars().all()
            results = [self._to_dict(row) for row in rows]
            if tag and tag.strip():
                t = tag.strip().lower()
                results = [r for r in results if any(str(item).lower() == t for item in (r.get("tags") or []))]
            return results

    async def delete(self, tenant_id: str, favorite_id: str) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            result = await session.execute(
                delete(FavoriteRecord)
                .where(FavoriteRecord.id == favorite_id)
                .where(FavoriteRecord.tenant_id == tenant_id)
            )
            await session.commit()
            return bool(result.rowcount)

    async def update(
        self,
        tenant_id: str,
        favorite_id: str,
        *,
        title: Optional[str] = None,
        items: Optional[List[Dict[str, Any]]] = None,
    ) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            async with session.begin():
                record = (
                    await session.execute(
                        select(FavoriteRecord)
                        .where(FavoriteRecord.id == favorite_id)
                        .where(FavoriteRecord.tenant_id == tenant_id)
                    )
                ).scalar_one_or_none()
                if record is None:
                    return False
                if title is not None:
                    record.title = str(title)[:160]
                if items is not None:
                    record.items_json = list(items)
                return True

    async def update_summary(
        self,
        tenant_id: str,
        favorite_id: str,
        *,
        summary: Optional[str] = None,
        title: Optional[str] = None,
    ) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            async with session.begin():
                record = (
                    await session.execute(
                        select(FavoriteRecord)
                        .where(FavoriteRecord.id == favorite_id)
                        .where(FavoriteRecord.tenant_id == tenant_id)
                    )
                ).scalar_one_or_none()
                if record is None:
                    return False
                if summary is not None:
                    record.summary = str(summary)[:10000]
                if title is not None:
                    record.title = str(title)[:160]
                return True

    async def get_contact_setting(self, tenant_id: str) -> Dict[str, Any]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            record = await session.get(FavoriteContactSettingRecord, tenant_id)
            return {
                "enabled": bool(record.enabled) if record else False,
                "name": (record.name if record and record.name else "收藏")[:40],
            }

    async def set_contact_setting(
        self, tenant_id: str, *, enabled: bool, name: str
    ) -> Dict[str, Any]:
        tenant_id = _tenant(tenant_id)
        clean_name = str(name or "").strip()[:40] or "收藏"
        async with self._session() as session:
            async with session.begin():
                record = await session.get(FavoriteContactSettingRecord, tenant_id)
                if record is None:
                    session.add(FavoriteContactSettingRecord(
                        tenant_id=tenant_id, enabled=bool(enabled), name=clean_name
                    ))
                else:
                    record.enabled = bool(enabled)
                    record.name = clean_name
                    record.updated_at = datetime.now()
        return {"enabled": bool(enabled), "name": clean_name}

    @staticmethod
    def _to_dict(record: FavoriteRecord) -> Dict[str, Any]:
        return {
            "id": record.id,
            "sessionId": record.session_id,
            "title": record.title,
            "kind": record.kind or "chat",
            "summary": record.summary,
            "source": record.source,
            "tags": record.tags_json or [],
            "url": record.url,
            "files": record.files_json or [],
            "items": record.items_json or [],
            "createdAt": record.created_at.timestamp() * 1000 if record.created_at else None,
        }


class ArticleRepository(_TenantRepository):
    """Tenant-scoped article feed and publishing-account metadata."""

    async def get(self, tenant_id: str, article_id: str) -> Optional[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        cond = ArticleRecord.tenant_id == tenant_id if tenant_id == "local" else or_(ArticleRecord.tenant_id == tenant_id, ArticleRecord.tenant_id == "local")
        async with self._session() as session:
            record = (
                await session.execute(
                    select(ArticleRecord)
                    .where(ArticleRecord.id == article_id)
                    .where(cond)
                )
            ).scalar_one_or_none()
            return self._article(record) if record else None

    async def approve(self, tenant_id: str, article_id: str) -> Optional[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        cond = ArticleRecord.tenant_id == tenant_id if tenant_id == "local" else or_(ArticleRecord.tenant_id == tenant_id, ArticleRecord.tenant_id == "local")
        async with self._session() as session:
            async with session.begin():
                record = (
                    await session.execute(
                        select(ArticleRecord)
                        .where(ArticleRecord.id == article_id)
                        .where(cond)
                    )
                ).scalar_one_or_none()
                if not record:
                    return None
                meta = dict(record.metadata_json or {})
                meta["status"] = "published"
                meta["approvedAt"] = int(datetime.now().timestamp() * 1000)
                record.metadata_json = meta
                record.published_at = datetime.now()
            return self._article(record)

    async def reject(self, tenant_id: str, article_id: str) -> bool:
        tenant_id = _tenant(tenant_id)
        cond = ArticleRecord.tenant_id == tenant_id if tenant_id == "local" else or_(ArticleRecord.tenant_id == tenant_id, ArticleRecord.tenant_id == "local")
        async with self._session() as session:
            async with session.begin():
                record = (
                    await session.execute(
                        select(ArticleRecord)
                        .where(ArticleRecord.id == article_id)
                        .where(cond)
                    )
                ).scalar_one_or_none()
                if not record:
                    return False
                await session.delete(record)
            return True

    async def list_articles(self, tenant_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        cond = ArticleRecord.tenant_id == tenant_id if tenant_id == "local" else or_(ArticleRecord.tenant_id == tenant_id, ArticleRecord.tenant_id == "local")
        async with self._session() as session:
            rows = (
                await session.execute(
                    select(ArticleRecord)
                    .where(cond)
                    .order_by(ArticleRecord.published_at.desc(), ArticleRecord.id.desc())
                    .limit(max(1, min(int(limit), 1000)))
                )
            ).scalars().all()
            return [self._article(row) for row in rows]

    async def list_accounts(self, tenant_id: str) -> List[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        cond = AccountRecord.tenant_id == tenant_id if tenant_id == "local" else or_(AccountRecord.tenant_id == tenant_id, AccountRecord.tenant_id == "local")
        async with self._session() as session:
            rows = (
                await session.execute(
                    select(AccountRecord)
                    .where(cond)
                    .order_by(AccountRecord.created_at, AccountRecord.id)
                )
            ).scalars().all()
            accounts = [self._account(row) for row in rows]
            # Deduplicate by (agentId, name), favoring the current tenant's record
            seen = {}
            for acc in accounts:
                key = (acc.get("agentId"), acc.get("name"))
                if key not in seen:
                    seen[key] = acc
                elif acc.get("tenant_id") == tenant_id:
                    seen[key] = acc
            return list(seen.values())

    async def upsert_account(
        self,
        tenant_id: str,
        *,
        account_id: Optional[str],
        agent_id: str,
        name: str,
        avatar: Optional[str] = None,
        description: Optional[str] = None,
    ) -> Dict[str, Any]:
        tenant_id = _tenant(tenant_id)
        name = str(name or "").strip()
        if not name:
            raise ValueError("account name is required")
        selected_id = account_id or self.account_id_for(agent_id, name)
        async with self._session() as session:
            async with session.begin():
                record = await session.get(AccountRecord, selected_id)
                if record is None:
                    record = AccountRecord(
                        id=selected_id,
                        agent_id=agent_id,
                        name=name,
                        avatar=avatar,
                        description=description,
                        owner_user_id=tenant_id,
                    )
                    session.add(record)
                    try:
                        await session.flush()
                    except IntegrityError as exc:
                        raise TenantConflictError("account id belongs to another tenant") from exc
                else:
                    if record.tenant_id != tenant_id or record.agent_id != agent_id:
                        raise TenantConflictError("account id belongs to another tenant or agent")
                    record.name = name
                    if avatar is not None:
                        record.avatar = avatar
                    if description is not None:
                        record.description = description
                return self._account(record)

    async def delete_account(self, tenant_id: str, account_id: str) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            async with session.begin():
                record = (
                    await session.execute(
                        select(AccountRecord)
                        .where(AccountRecord.id == account_id)
                        .where(AccountRecord.tenant_id == tenant_id)
                    )
                ).scalar_one_or_none()
                articles = (
                    await session.execute(
                        select(ArticleRecord)
                        .where(ArticleRecord.tenant_id == tenant_id)
                    )
                ).scalars().all()
                touched = 0
                for article in articles:
                    metadata = dict(article.metadata_json or {})
                    if article.account_id != account_id and metadata.get("accountId") != account_id:
                        continue
                    article.account_id = None
                    for key in ("accountId", "accountName", "accountAvatar"):
                        metadata.pop(key, None)
                    article.metadata_json = metadata
                    touched += 1
                if record is not None:
                    await session.delete(record)
                return record is not None or touched > 0

    @staticmethod
    def account_id_for(agent_id: str, name: str) -> str:
        key = f"{agent_id}/{str(name or '').strip().lower()}"
        return "acct-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _account(record: AccountRecord) -> Dict[str, Any]:
        return {
            "id": record.id,
            "agentId": record.agent_id,
            "name": record.name,
            "description": record.description,
            "avatar": record.avatar,
            "createdAt": int(record.created_at.timestamp() * 1000) if record.created_at else None,
        }

    @staticmethod
    def _article(record: ArticleRecord) -> Dict[str, Any]:
        return {
            "id": record.id,
            "agentId": record.agent_id,
            "accountId": record.account_id,
            "title": record.title,
            "coverImage": record.cover_image,
            "content": record.content,
            "summary": record.summary,
            "publishedAt": int(record.published_at.timestamp() * 1000) if record.published_at else None,
            "metadata": record.metadata_json,
        }


class SocialRepository(_TenantRepository):
    """Tenant-scoped moment, persona, setting, and subscription access."""

    async def create_user_moment(
        self,
        tenant_id: str,
        *,
        actor_id: str,
        actor_name: str,
        content: str,
        avatar: Optional[str] = None,
        images: Optional[List[str]] = None,
        videos: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Create a user-authored moment within the caller's tenant.

        User posts use the same interaction policy as agent-authored posts, so
        the moment scheduler can run its normal bounded AI interaction round.
        """
        tenant_id = _tenant(tenant_id)
        user_id = str(actor_id).strip() or "WebUser"
        clean_images = [str(u).strip() for u in (images or []) if str(u or "").strip()]
        clean_videos = [str(u).strip() for u in (videos or []) if str(u or "").strip()]
        meta: Dict[str, Any] = {
            "agentName": str(actor_name).strip() or "我",
            "avatar": str(avatar).strip() or "我",
            "authorType": "user",
            "userId": user_id,
            "interactionPolicy": {
                "enabled": True,
                "allowReplies": True,
                "maxAgents": 2,
                "maxComments": 2,
                "maxReplies": 1,
            },
        }
        if clean_images:
            meta["images"] = clean_images
        if clean_videos:
            meta["videos"] = clean_videos
        moment = MomentRecord(
            id=str(uuid.uuid4()),
            agent_id=f"user:{user_id}",
            content=str(content)[:5000],
            source="user",
            tenant_id=tenant_id,
            metadata_json=meta,
        )
        async with self._session() as session:
            async with session.begin():
                session.add(moment)
                await session.flush()
                await session.refresh(moment)
                return self._moment(moment, viewer_id=user_id)

    async def get_moments_enabled(self, tenant_id: str, agent_id: str) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            record = (
                await session.execute(
                    select(AgentMomentSettingRecord)
                    .where(AgentMomentSettingRecord.agent_id == agent_id)
                    .where(AgentMomentSettingRecord.tenant_id == tenant_id)
                )
            ).scalar_one_or_none()
            return bool(record.enabled) if record else True

    async def set_moments_enabled(self, tenant_id: str, agent_id: str, enabled: bool) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            async with session.begin():
                existing = await session.get(AgentMomentSettingRecord, agent_id)
                if existing is not None and existing.tenant_id != tenant_id:
                    raise TenantConflictError("agent moment setting belongs to another tenant")
                if existing is None:
                    session.add(AgentMomentSettingRecord(
                        agent_id=agent_id, tenant_id=tenant_id, enabled=bool(enabled)
                    ))
                else:
                    existing.enabled = bool(enabled)
                return bool(enabled)

    @staticmethod
    def _moment_tenant_filter(tenant_id: str):
        if tenant_id == LOCAL_TENANT_ID:
            return MomentRecord.tenant_id.in_((LOCAL_TENANT_ID, "local"))
        return MomentRecord.tenant_id == tenant_id

    async def list_agent_moments(
        self, tenant_id: str, agent_id: str, limit: int = 50, viewer_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        effective_viewer = viewer_id or tenant_id
        async with self._session() as session:
            rows = (
                await session.execute(
                    select(MomentRecord)
                    .where(MomentRecord.agent_id == agent_id)
                    .where(self._moment_tenant_filter(tenant_id))
                    .order_by(MomentRecord.published_at.desc(), MomentRecord.id.desc())
                    .limit(max(1, min(int(limit), 1000)))
                )
            ).scalars().all()
            return [self._moment(row, viewer_id=effective_viewer) for row in rows]

    async def list_moments(
        self, tenant_id: str, limit: int = 50, viewer_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        effective_viewer = viewer_id or tenant_id
        async with self._session() as session:
            rows = (
                await session.execute(
                    select(MomentRecord)
                    .where(self._moment_tenant_filter(tenant_id))
                    .order_by(MomentRecord.published_at.desc(), MomentRecord.id.desc())
                    .limit(max(1, min(int(limit), 1000)))
                )
            ).scalars().all()
            return [self._moment(row, viewer_id=effective_viewer) for row in rows]

    async def toggle_like(
        self,
        tenant_id: str,
        moment_id: str,
        *,
        actor_id: str,
        actor_name: str,
    ) -> Optional[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            async with session.begin():
                record = await self._owned_moment(session, tenant_id, moment_id)
                if record is None:
                    return None
                metadata = dict(record.metadata_json or {})
                liked_by = [dict(item) for item in metadata.get("likedBy", []) if isinstance(item, dict)]
                if _liked_by_viewer(liked_by, actor_id):
                    aliases = {actor_id}
                    if actor_id in (LOCAL_TENANT_ID, "WebUser", "local"):
                        aliases.update((LOCAL_TENANT_ID, "WebUser", "local"))
                    liked_by = [
                        item for item in liked_by
                        if not (
                            (item.get("actorType") == "user" and item.get("actorId") in aliases)
                            or (not item.get("actorType") and item.get("userId") in aliases)
                        )
                    ]
                else:
                    liked_by.append({
                        "actorId": actor_id,
                        "actorType": "user",
                        "userId": actor_id,
                        "name": actor_name,
                        "timestamp": int(datetime.now().timestamp() * 1000),
                    })
                metadata["likedBy"] = liked_by
                record.metadata_json = metadata
            await session.refresh(record)
            return self._moment(record, viewer_id=actor_id)

    async def add_comment(
        self,
        tenant_id: str,
        moment_id: str,
        *,
        actor_id: str,
        actor_name: str,
        content: str,
        reply_to_id: Optional[str] = None,
        reply_to_name: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            async with session.begin():
                record = await self._owned_moment(session, tenant_id, moment_id)
                if record is None:
                    return None
                metadata = dict(record.metadata_json or {})
                comments = [
                    dict(item) for item in metadata.get("commentList", []) if isinstance(item, dict)
                ]
                comments.append({
                    "id": str(uuid.uuid4()),
                    "momentId": moment_id,
                    "actorId": actor_id,
                    "actorType": "user",
                    "agentId": actor_id,
                    "agentName": actor_name,
                    "agentAvatar": "我",
                    "content": str(content)[:1000],
                    "timestamp": int(datetime.now().timestamp() * 1000),
                    "likes": 0,
                    "replyToId": reply_to_id,
                    "replyToName": reply_to_name,
                })
                metadata["commentList"] = comments
                record.metadata_json = metadata
            await session.refresh(record)
            return self._moment(record, viewer_id=actor_id)

    async def list_subscriptions(self, tenant_id: str) -> List[str]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            return list((await session.execute(
                select(SubscriptionRecord.agent_id)
                .where(SubscriptionRecord.tenant_id == tenant_id)
                .order_by(SubscriptionRecord.agent_id)
            )).scalars().all())

    async def list_subscribers(self, agent_id: str) -> List[str]:
        async with self._session() as session:
            return list((await session.execute(
                select(SubscriptionRecord.tenant_id)
                .where(SubscriptionRecord.agent_id == agent_id)
                .distinct()
            )).scalars().all())

    async def subscribe(self, tenant_id: str, agent_id: str) -> bool:
        tenant_id = _tenant(tenant_id)
        raw_id = json.dumps([tenant_id, agent_id], ensure_ascii=True, separators=(",", ":"))
        record_id = hashlib.sha256(raw_id.encode("utf-8")).hexdigest()
        async with self._session() as session:
            async with session.begin():
                exists_for_tenant = await session.scalar(select(exists().where(
                    SubscriptionRecord.tenant_id == tenant_id,
                    SubscriptionRecord.agent_id == agent_id,
                )))
                if exists_for_tenant:
                    return False
                session.add(SubscriptionRecord(
                    id=record_id, tenant_id=tenant_id, agent_id=agent_id
                ))
                try:
                    await session.flush()
                except IntegrityError as exc:
                    raise TenantConflictError("subscription id conflict") from exc
                return True

    async def unsubscribe(self, tenant_id: str, agent_id: str) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            result = await session.execute(delete(SubscriptionRecord).where(
                SubscriptionRecord.tenant_id == tenant_id,
                SubscriptionRecord.agent_id == agent_id,
            ))
            await session.commit()
            return bool(result.rowcount)

    @staticmethod
    async def _owned_moment(session: Any, tenant_id: str, moment_id: str) -> Optional[MomentRecord]:
        return (
            await session.execute(
                select(MomentRecord)
                .where(MomentRecord.id == moment_id)
                .where(SocialRepository._moment_tenant_filter(tenant_id))
            )
        ).scalar_one_or_none()

    @staticmethod
    def _moment(record: MomentRecord, viewer_id: Optional[str] = None) -> Dict[str, Any]:
        published_at = int(record.published_at.timestamp() * 1000) if record.published_at else None
        return _moment_to_payload(
            record.id,
            record.agent_id,
            record.content,
            record.source,
            dict(record.metadata_json or {}),
            published_at,
            viewer_user_id=viewer_id,
        )


class AgentRepository(_TenantRepository):
    async def get(self, tenant_id: str, agent_id: str) -> Optional[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            record = (
                await session.execute(
                    select(AgentOwnershipRecord)
                    .where(AgentOwnershipRecord.agent_id == agent_id)
                    .where(AgentOwnershipRecord.tenant_id == tenant_id)
                )
            ).scalar_one_or_none()
            return {"agentId": record.agent_id, "tenantId": record.tenant_id} if record else None

    async def list(self, tenant_id: str) -> List[str]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            return list(
                (
                    await session.execute(
                        select(AgentOwnershipRecord.agent_id)
                        .where(AgentOwnershipRecord.tenant_id == tenant_id)
                        .order_by(AgentOwnershipRecord.agent_id)
                    )
                ).scalars().all()
            )

    async def claim(self, tenant_id: str, agent_id: str) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            async with session.begin():
                record = (
                    await session.execute(
                        select(AgentOwnershipRecord)
                        .where(AgentOwnershipRecord.agent_id == agent_id)
                        .where(AgentOwnershipRecord.tenant_id == tenant_id)
                    )
                ).scalar_one_or_none()
                if record is not None:
                    return False
                session.add(AgentOwnershipRecord(agent_id=agent_id, owner_user_id=tenant_id))
                try:
                    await session.flush()
                except IntegrityError as exc:
                    raise TenantConflictError("agent belongs to another tenant") from exc
                return True

    async def forget(self, tenant_id: str, agent_id: str) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            result = await session.execute(
                delete(AgentOwnershipRecord)
                .where(AgentOwnershipRecord.agent_id == agent_id)
                .where(AgentOwnershipRecord.tenant_id == tenant_id)
            )
            await session.commit()
            return bool(result.rowcount)

    async def is_deleted(self, tenant_id: str, agent_id: str) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            return bool(
                await session.scalar(
                    select(exists().where(
                        AgentDeletionRecord.agent_id == agent_id,
                        AgentDeletionRecord.tenant_id == tenant_id,
                    ))
                )
            )


class RemoteAgentRepository(_TenantRepository):
    """Authoritative hosted registration records for Gateway Agents."""

    async def create(
        self,
        tenant_id: str,
        agent_id: str,
        *,
        name: str,
        avatar: Optional[str] = None,
        description: Optional[str] = None,
        raw_fallback: bool = True,
    ) -> Dict[str, Any]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            async with session.begin():
                existing = await session.get(AgentOwnershipRecord, agent_id)
                if existing is not None:
                    raise TenantConflictError("agent id is already registered")
                record = RemoteAgentRecord(
                    agent_id=agent_id,
                    tenant_id=tenant_id,
                    name=name,
                    avatar=avatar,
                    description=description,
                    raw_fallback=raw_fallback,
                )
                session.add(record)
                session.add(AgentOwnershipRecord(agent_id=agent_id, tenant_id=tenant_id))
                try:
                    await session.flush()
                except IntegrityError as exc:
                    raise TenantConflictError("agent id is already registered") from exc
                return self._to_dict(record)

    async def get(self, tenant_id: str, agent_id: str) -> Optional[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            record = (
                await session.execute(
                    select(RemoteAgentRecord)
                    .where(RemoteAgentRecord.agent_id == agent_id)
                    .where(RemoteAgentRecord.tenant_id == tenant_id)
                )
            ).scalar_one_or_none()
            return self._to_dict(record) if record else None

    async def list(self, tenant_id: str) -> List[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            rows = (
                await session.execute(
                    select(RemoteAgentRecord)
                    .where(RemoteAgentRecord.tenant_id == tenant_id)
                    .order_by(RemoteAgentRecord.created_at, RemoteAgentRecord.agent_id)
                )
            ).scalars().all()
            return [self._to_dict(row) for row in rows]

    async def system_list(self) -> List[Dict[str, Any]]:
        """Explicit system-only startup read; never expose this to HTTP."""
        async with self._session() as session:
            rows = (
                await session.execute(
                    select(RemoteAgentRecord).order_by(
                        RemoteAgentRecord.created_at, RemoteAgentRecord.agent_id
                    )
                )
            ).scalars().all()
            return [self._to_dict(row) for row in rows]

    async def update(self, tenant_id: str, agent_id: str, fields: Mapping[str, Any]) -> bool:
        tenant_id = _tenant(tenant_id)
        allowed = {
            key: value for key, value in fields.items()
            if key in {"avatar", "description"}
        }
        if not allowed:
            return False
        async with self._session() as session:
            async with session.begin():
                record = (
                    await session.execute(
                        select(RemoteAgentRecord)
                        .where(RemoteAgentRecord.agent_id == agent_id)
                        .where(RemoteAgentRecord.tenant_id == tenant_id)
                    )
                ).scalar_one_or_none()
                if record is None:
                    return False
                for key, value in allowed.items():
                    setattr(record, key, value)
                record.updated_at = datetime.now()
                return True

    async def forget(self, tenant_id: str, agent_id: str) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            async with session.begin():
                result = await session.execute(
                    delete(RemoteAgentRecord)
                    .where(RemoteAgentRecord.agent_id == agent_id)
                    .where(RemoteAgentRecord.tenant_id == tenant_id)
                )
                return bool(result.rowcount)

    @staticmethod
    def _to_dict(record: RemoteAgentRecord) -> Dict[str, Any]:
        return {
            "agentId": record.agent_id,
            "tenantId": record.tenant_id,
            "name": record.name,
            "avatar": record.avatar or "",
            "description": record.description or "",
            "rawFallback": bool(record.raw_fallback),
        }


class MiniProgramRepository(_TenantRepository):
    async def claim(self, tenant_id: str, app_id: str) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            async with session.begin():
                record = (
                    await session.execute(
                        select(MiniProgramOwnershipRecord)
                        .where(MiniProgramOwnershipRecord.app_id == app_id)
                        .where(MiniProgramOwnershipRecord.tenant_id == tenant_id)
                    )
                ).scalar_one_or_none()
                if record is not None:
                    return False
                session.add(MiniProgramOwnershipRecord(app_id=app_id, owner_user_id=tenant_id))
                try:
                    await session.flush()
                except IntegrityError as exc:
                    raise TenantConflictError("mini-program belongs to another tenant") from exc
                return True

    async def get_owner(self, tenant_id: str, app_id: str) -> Optional[str]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            record = (
                await session.execute(
                    select(MiniProgramOwnershipRecord)
                    .where(MiniProgramOwnershipRecord.app_id == app_id)
                    .where(MiniProgramOwnershipRecord.tenant_id == tenant_id)
                )
            ).scalar_one_or_none()
            return record.tenant_id if record else None

    async def get_any_owner(self, app_id: str) -> Optional[str]:
        """Return the owner without accepting a caller-supplied tenant.

        This is used only during an ownership claim, where the service must
        distinguish an unclaimed app from an app owned by another tenant.
        Normal reads must use :meth:`get_owner`.
        """
        async with self._session() as session:
            record = (
                await session.execute(
                    select(MiniProgramOwnershipRecord)
                    .where(MiniProgramOwnershipRecord.app_id == app_id)
                )
            ).scalar_one_or_none()
            return record.tenant_id if record else None

    async def list(self, tenant_id: str) -> List[str]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            return list(
                (
                    await session.execute(
                        select(MiniProgramOwnershipRecord.app_id)
                        .where(MiniProgramOwnershipRecord.tenant_id == tenant_id)
                        .order_by(MiniProgramOwnershipRecord.app_id)
                    )
                ).scalars().all()
            )

    async def forget(self, tenant_id: str, app_id: str) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            result = await session.execute(
                delete(MiniProgramOwnershipRecord)
                .where(MiniProgramOwnershipRecord.app_id == app_id)
                .where(MiniProgramOwnershipRecord.tenant_id == tenant_id)
            )
            await session.commit()
            return bool(result.rowcount)

    async def save_state(
        self,
        tenant_id: str,
        session_id: str,
        app_id: str,
        state: Mapping[str, Any],
    ) -> bool:
        tenant_id = _tenant(tenant_id)
        record_id = f"{session_id}:{app_id}"
        async with self._session() as session:
            async with session.begin():
                room_owned = await session.scalar(
                    select(exists().where(RoomRecord.id == session_id).where(RoomRecord.tenant_id == tenant_id))
                )
                app_owned = await session.scalar(
                    select(exists().where(
                        MiniProgramOwnershipRecord.app_id == app_id,
                        MiniProgramOwnershipRecord.tenant_id == tenant_id,
                    ))
                )
                if not room_owned or not app_owned:
                    return False
                record = (
                    await session.execute(
                        select(SessionMiniProgramStateRecord)
                        .join(RoomRecord, RoomRecord.id == SessionMiniProgramStateRecord.session_id)
                        .join(
                            MiniProgramOwnershipRecord,
                            MiniProgramOwnershipRecord.app_id == SessionMiniProgramStateRecord.app_id,
                        )
                        .where(SessionMiniProgramStateRecord.id == record_id)
                        .where(RoomRecord.tenant_id == tenant_id)
                        .where(MiniProgramOwnershipRecord.tenant_id == tenant_id)
                    )
                ).scalar_one_or_none()
                if record is None:
                    session.add(SessionMiniProgramStateRecord(
                        id=record_id,
                        session_id=session_id,
                        app_id=app_id,
                        tenant_id=tenant_id,
                        state_json=dict(state),
                    ))
                    try:
                        await session.flush()
                    except IntegrityError as exc:
                        raise TenantConflictError("mini-program state belongs to another tenant") from exc
                else:
                    record.state_json = dict(state)
                return True

    async def get_state(self, tenant_id: str, session_id: str, app_id: str) -> Optional[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        record_id = f"{session_id}:{app_id}"
        async with self._session() as session:
            record = (
                await session.execute(
                    select(SessionMiniProgramStateRecord)
                    .join(RoomRecord, RoomRecord.id == SessionMiniProgramStateRecord.session_id)
                    .join(
                        MiniProgramOwnershipRecord,
                        MiniProgramOwnershipRecord.app_id == SessionMiniProgramStateRecord.app_id,
                    )
                    .where(SessionMiniProgramStateRecord.id == record_id)
                    .where(RoomRecord.tenant_id == tenant_id)
                    .where(MiniProgramOwnershipRecord.tenant_id == tenant_id)
                )
            ).scalar_one_or_none()
            return dict(record.state_json or {}) if record else None


class WalletRepository(_TenantRepository):
    """Tenant wallet/ledger access.  The account id is the tenant id for now."""

    async def get_balance(self, tenant_id: str) -> int:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            value = await session.scalar(
                select(WalletRecord.balance).where(WalletRecord.tenant_id == tenant_id)
            )
            return int(value or 0)

    async def ensure(self, tenant_id: str) -> int:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            async with session.begin():
                wallet = (
                    await session.execute(
                        select(WalletRecord)
                        .where(WalletRecord.tenant_id == tenant_id)
                        .with_for_update()
                    )
                ).scalar_one_or_none()
                if wallet is None:
                    wallet = WalletRecord(user_id=tenant_id, balance=0)
                    session.add(wallet)
                    return 0
                return int(wallet.balance or 0)

    async def list_transactions(
        self, tenant_id: str, limit: int = 50, offset: int = 0
    ) -> List[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            rows = (
                await session.execute(
                    select(TokenTransactionRecord)
                    .where(TokenTransactionRecord.tenant_id == tenant_id)
                    .order_by(TokenTransactionRecord.created_at.desc(), TokenTransactionRecord.id.desc())
                    .offset(max(0, int(offset)))
                    .limit(int(limit))
                )
            ).scalars().all()
            return [
                {
                    "id": row.id,
                    "tenantId": row.tenant_id,
                    "type": row.type,
                    "amount": row.amount,
                    "balanceAfter": row.balance_after,
                    "refType": row.ref_type,
                    "refId": row.ref_id,
                    "counterparty": row.counterparty,
                    "description": row.description,
                    "metadata": row.metadata_json or {},
                    "createdAt": row.created_at,
                }
                for row in rows
            ]


class AgentMailRepository(_TenantRepository):
    async def create(
        self,
        tenant_id: str,
        *,
        mail_id: str,
        from_address: str,
        to_address: str,
        body: str,
        to_agent_id: Optional[str] = None,
        from_name: Optional[str] = None,
        subject: Optional[str] = None,
        delivery_status: str = "inbox",
        source: str = "same_user_user",
        trust_level: str = "same_user",
        risk_flags: Optional[Iterable[str]] = None,
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            async with session.begin():
                existing = (
                    await session.execute(
                        select(AgentMailRecord)
                        .where(AgentMailRecord.id == mail_id)
                        .where(AgentMailRecord.tenant_id == tenant_id)
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    return self._mail(existing)
                mail = AgentMailRecord(
                    id=mail_id,
                    from_address=from_address,
                    from_name=from_name,
                    to_address=to_address,
                    to_agent_id=to_agent_id,
                    subject=subject,
                    body=body,
                    delivery_status=delivery_status,
                    source=source,
                    trust_level=trust_level,
                    risk_flags_json=list(risk_flags or ()),
                    owner_user_id=tenant_id,
                    metadata_json=dict(metadata or {}),
                )
                session.add(mail)
                try:
                    await session.flush()
                except IntegrityError as exc:
                    raise TenantConflictError("agent mail id belongs to another tenant") from exc
                return self._mail(mail)

    async def get(self, tenant_id: str, mail_id: str) -> Optional[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            mail = (
                await session.execute(
                    select(AgentMailRecord)
                    .where(AgentMailRecord.id == mail_id)
                    .where(AgentMailRecord.tenant_id == tenant_id)
                )
            ).scalar_one_or_none()
            return self._mail(mail) if mail else None

    async def inbox(
        self,
        tenant_id: str,
        to_address: str,
        *,
        limit: int = 50,
        unread_only: bool = False,
        include_quarantined: bool = False,
    ) -> List[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            stmt = (
                select(AgentMailRecord)
                .where(AgentMailRecord.to_address == to_address)
                .where(AgentMailRecord.tenant_id == tenant_id)
            )
            if not include_quarantined:
                stmt = stmt.where(AgentMailRecord.delivery_status.in_((None, "inbox")))
            if unread_only:
                stmt = stmt.where(AgentMailRecord.status == "unread")
            rows = (
                await session.execute(
                    stmt.order_by(AgentMailRecord.created_at.desc()).limit(int(limit))
                )
            ).scalars().all()
            return [self._mail(row) for row in rows]

    async def mark_read(self, tenant_id: str, mail_id: str) -> Optional[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            result = await session.execute(
                update(AgentMailRecord)
                .where(AgentMailRecord.id == mail_id)
                .where(AgentMailRecord.tenant_id == tenant_id)
                .values(status="read", read_at=func.coalesce(AgentMailRecord.read_at, datetime.now()))
                .returning(AgentMailRecord.id)
            )
            if not result.scalar_one_or_none():
                await session.rollback()
                return None
            await session.commit()
        return await self.get(tenant_id, mail_id)

    async def mark_viewed(self, tenant_id: str, mail_id: str) -> Optional[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            result = await session.execute(
                update(AgentMailRecord)
                .where(AgentMailRecord.id == mail_id)
                .where(AgentMailRecord.tenant_id == tenant_id)
                .values(human_read_at=func.coalesce(AgentMailRecord.human_read_at, datetime.now()))
                .returning(AgentMailRecord.id)
            )
            if not result.scalar_one_or_none():
                await session.rollback()
                return None
            await session.commit()
        return await self.get(tenant_id, mail_id)

    async def unread_count(self, tenant_id: str, to_address: str) -> int:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            count = await session.scalar(
                select(func.count())
                .select_from(AgentMailRecord)
                .where(AgentMailRecord.to_address == to_address)
                .where(AgentMailRecord.tenant_id == tenant_id)
                .where(AgentMailRecord.status == "unread")
                .where(AgentMailRecord.delivery_status.in_((None, "inbox")))
            )
            return int(count or 0)

    async def get_job(
        self,
        tenant_id: str,
        *,
        job_id: Optional[str] = None,
        task_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        if not job_id and not task_id:
            raise ValueError("job_id or task_id is required")
        async with self._session() as session:
            stmt = select(AgentMailJobRecord).where(AgentMailJobRecord.tenant_id == tenant_id)
            stmt = stmt.where(AgentMailJobRecord.id == job_id) if job_id else stmt.where(
                AgentMailJobRecord.task_id == task_id
            )
            job = (await session.execute(stmt.order_by(AgentMailJobRecord.created_at.desc()))).scalars().first()
            return self._job(job) if job else None

    async def set_job_status(
        self,
        tenant_id: str,
        job_id: str,
        status: str,
        *,
        error: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        tenant_id = _tenant(tenant_id)
        async with self._session() as session:
            result = await session.execute(
                update(AgentMailJobRecord)
                .where(AgentMailJobRecord.id == job_id)
                .where(AgentMailJobRecord.tenant_id == tenant_id)
                .values(status=status, last_error=error, updated_at=datetime.now())
                .returning(AgentMailJobRecord.id)
            )
            if not result.scalar_one_or_none():
                await session.rollback()
                return None
            await session.commit()
        return await self.get_job(tenant_id, job_id=job_id)

    @staticmethod
    def _mail(mail: AgentMailRecord) -> Dict[str, Any]:
        return {
            "id": mail.id,
            "fromAddress": mail.from_address,
            "fromName": mail.from_name,
            "toAddress": mail.to_address,
            "toAgentId": mail.to_agent_id,
            "subject": mail.subject,
            "body": mail.body,
            "status": mail.status,
            "deliveryStatus": mail.delivery_status,
            "tenantId": mail.tenant_id,
            "metadata": mail.metadata_json or {},
        }

    @staticmethod
    def _job(job: AgentMailJobRecord) -> Dict[str, Any]:
        return {
            "id": job.id,
            "mailId": job.mail_id,
            "taskId": job.task_id,
            "threadId": job.thread_id,
            "kind": job.kind,
            "recipientAgentId": job.recipient_agent_id,
            "tenantId": job.tenant_id,
            "status": job.status,
            "attemptCount": job.attempt_count,
            "lastError": job.last_error,
        }


@dataclass(frozen=True)
class UploadMetadata:
    id: str
    tenant_id: str
    storage_key: str
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    room_id: Optional[str] = None
    deleted: bool = False


class InMemoryUploadRepository:
    """Small tenant-safe upload metadata port used until task 13 adds SQL storage.

    It is intentionally explicit about its non-durable nature.  The hosted
    object-storage adapter will implement the same methods with durable
    ``upload_objects`` metadata; no caller needs to change its authorization
    contract.
    """

    def __init__(self):
        self._items: Dict[str, UploadMetadata] = {}
        self._lock = asyncio.Lock()

    async def create(
        self,
        tenant_id: str,
        *,
        storage_key: str,
        filename: str,
        content_type: str,
        size_bytes: int,
        sha256: str,
        room_id: Optional[str] = None,
    ) -> UploadMetadata:
        tenant_id = _tenant(tenant_id)
        if not storage_key or not filename:
            raise ValueError("storage_key and filename are required")
        item = UploadMetadata(
            id=uuid.uuid4().hex,
            tenant_id=tenant_id,
            storage_key=storage_key,
            filename=filename,
            content_type=content_type,
            size_bytes=int(size_bytes),
            sha256=sha256,
            room_id=room_id,
        )
        async with self._lock:
            self._items[item.id] = item
        return item

    async def get(self, tenant_id: str, upload_id: str) -> Optional[UploadMetadata]:
        tenant_id = _tenant(tenant_id)
        item = self._items.get(upload_id)
        return item if item and item.tenant_id == tenant_id and not item.deleted else None

    async def delete(self, tenant_id: str, upload_id: str) -> bool:
        tenant_id = _tenant(tenant_id)
        async with self._lock:
            item = self._items.get(upload_id)
            if item is None or item.tenant_id != tenant_id or item.deleted:
                return False
            self._items[upload_id] = UploadMetadata(**{**item.__dict__, "deleted": True})
            return True


class TenantTerminalRepository:
    """Tenant-keyed registry for live terminal session objects."""

    def __init__(self):
        self._sessions: Dict[tuple[str, str], Any] = {}
        self._lock = asyncio.Lock()

    async def bind(self, tenant_id: str, session_id: str, session: Any) -> None:
        tenant_id = _tenant(tenant_id)
        if not session_id:
            raise ValueError("session_id is required")
        async with self._lock:
            self._sessions[(tenant_id, session_id)] = session

    async def get(self, tenant_id: str, session_id: str) -> Any:
        tenant_id = _tenant(tenant_id)
        return self._sessions.get((tenant_id, session_id))

    async def remove(self, tenant_id: str, session_id: str) -> Any:
        tenant_id = _tenant(tenant_id)
        async with self._lock:
            return self._sessions.pop((tenant_id, session_id), None)

    async def list(self, tenant_id: str) -> Dict[str, Any]:
        tenant_id = _tenant(tenant_id)
        return {
            session_id: session
            for (owner, session_id), session in self._sessions.items()
            if owner == tenant_id
        }


class SystemRepository:
    """Explicitly unscoped maintenance queries requiring a system principal."""

    def __init__(self, db_or_factory: Any):
        self._session = _session_factory(db_or_factory)

    @staticmethod
    def _require_system(principal: Any) -> None:
        if getattr(principal, "kind", None) != "system":
            raise PermissionError("system principal required for unscoped repository access")

    async def system_list_all_rooms(self, principal: Any) -> List[Dict[str, Any]]:
        self._require_system(principal)
        async with self._session() as session:
            rows = (await session.execute(select(RoomRecord).order_by(RoomRecord.id))).scalars().all()
            return [RoomRepository._to_dict(room) for room in rows]

    async def system_list_agent_owners(self, principal: Any) -> Dict[str, str]:
        self._require_system(principal)
        async with self._session() as session:
            rows = (await session.execute(select(AgentOwnershipRecord))).scalars().all()
            return {row.agent_id: row.tenant_id for row in rows}


class TenantRepositories:
    """Composition object passed to application services."""

    def __init__(self, db_or_factory: Any):
        self.rooms = RoomRepository(db_or_factory)
        self.messages = MessageRepository(db_or_factory)
        self.favorites = FavoriteRepository(db_or_factory)
        self.articles = ArticleRepository(db_or_factory)
        self.social = SocialRepository(db_or_factory)
        self.agents = AgentRepository(db_or_factory)
        self.remote_agents = RemoteAgentRepository(db_or_factory)
        self.mini_programs = MiniProgramRepository(db_or_factory)
        self.wallets = WalletRepository(db_or_factory)
        self.agent_mail = AgentMailRepository(db_or_factory)
        self.uploads = InMemoryUploadRepository()
        self.terminals = TenantTerminalRepository()
        self.system = SystemRepository(db_or_factory)
