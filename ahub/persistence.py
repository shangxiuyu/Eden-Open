"""Unified persistence facade and DatabaseManager for Eden / AHub.

ORM models live in `ahub.models` and domain persistence operations live in
`ahub.persistence_domains`. Everything is re-exported here so existing imports
(`from ahub.persistence import db_manager, RoomRecord, ...`) remain 100% compatible.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ahub.models import *  # noqa: F401,F403
from ahub.models import __all__ as _MODELS_ALL
from ahub.persistence_domains import (
    AgentPersistenceMixin,
    BillingPersistenceMixin,
    ChatPersistenceMixin,
    IdentityPersistenceMixin,
    SocialPersistenceMixin,
    _moment_to_payload,
)


class DatabaseManager(
    ChatPersistenceMixin,
    SocialPersistenceMixin,
    AgentPersistenceMixin,
    BillingPersistenceMixin,
    IdentityPersistenceMixin,
):
    """Async database manager with domain mixins, WAL concurrency, and safe path resolution."""

    def __init__(self, db_path: Optional[str] = None):
        self._explicit_db_path = db_path
        self._url: Optional[str] = None
        self._db_path: Optional[str] = None
        self._engine = None
        self._session_factory = None
        self._wallet_lock = asyncio.Lock()
        self._repositories = None

    def _configure(self):
        db_path = self._explicit_db_path
        if db_path is not None and db_path.strip().startswith(("postgres://", "postgresql://", "postgresql+asyncpg://")):
            url = db_path.strip()
            db_path = None
        else:
            url = "" if db_path is not None else os.environ.get("DATABASE_URL", "").strip()

        if url:
            if url.startswith("postgres://"):
                url = "postgresql://" + url[len("postgres://"):]
            if url.startswith("postgresql://"):
                url = "postgresql+asyncpg://" + url[len("postgresql://"):]
            if url.startswith(("sqlite+aiosqlite:///", "sqlite:///")):
                prefix = "sqlite+aiosqlite:///" if url.startswith("sqlite+aiosqlite:///") else "sqlite:///"
                raw_path = url[len(prefix):]
                selected_path = os.path.expanduser(raw_path) if raw_path and raw_path != ":memory:" else raw_path
                self._db_path = selected_path
                self._url = f"sqlite+aiosqlite:///{selected_path}"
                if selected_path and selected_path != ":memory:":
                    Path(selected_path).parent.mkdir(parents=True, exist_ok=True)
            else:
                self._url = url
                self._db_path = url
        else:
            selected_path = (db_path or os.environ.get("AHUB_DB_PATH", "").strip() or "ahub.db").strip()
            if selected_path.startswith("sqlite+aiosqlite:///"):
                selected_path = selected_path[len("sqlite+aiosqlite:///"):]
            elif selected_path.startswith("sqlite:///"):
                selected_path = selected_path[len("sqlite:///"):]
            if selected_path != ":memory:":
                selected_path = os.path.expanduser(selected_path)
                Path(selected_path).parent.mkdir(parents=True, exist_ok=True)
            self._db_path = selected_path
            self._url = f"sqlite+aiosqlite:///{selected_path}"

        engine_kwargs: Dict[str, Any] = {}
        if self._url.startswith("postgresql"):
            engine_kwargs = {"pool_pre_ping": True, "pool_size": 10, "max_overflow": 20}
        engine = create_async_engine(self._url, **engine_kwargs)
        if self._url.startswith("sqlite"):
            busy_timeout_ms = max(
                1, int(os.environ.get("AHUB_SQLITE_BUSY_TIMEOUT_MS", "5000"))
            )

            @event.listens_for(engine.sync_engine, "connect")
            def _configure_sqlite(dbapi_connection, _connection_record):
                cursor = dbapi_connection.cursor()
                try:
                    cursor.execute("PRAGMA journal_mode=WAL")
                    cursor.execute("PRAGMA synchronous=NORMAL")
                    cursor.execute(f"PRAGMA busy_timeout={busy_timeout_ms}")
                finally:
                    cursor.close()

        self._engine = engine
        self._session_factory = async_sessionmaker(engine, expire_on_commit=False)

    @property
    def engine(self):
        if self._engine is None:
            self._configure()
        return self._engine

    @property
    def async_session(self):
        if self._session_factory is None:
            self._configure()
        return self._session_factory

    @property
    def url(self):
        if self._url is None:
            self._configure()
        return self._url

    @property
    def db_path(self):
        if self._db_path is None:
            self._configure()
        return self._db_path

    @property
    def repositories(self):
        """Tenant-scoped repository facade for application services."""
        if self._repositories is None:
            from .repositories import TenantRepositories

            self._repositories = TenantRepositories(self)
        return self._repositories

    async def init_db(self):
        """Explicit test/tool migration helper; application startup never calls it."""
        from .database_migrations import upgrade_database

        await asyncio.to_thread(upgrade_database, self.url)
        print(f"[Database] Migrated at {self.db_path}")

    async def check_schema_revision(self) -> str:
        from .database_migrations import require_current_revision

        return await require_current_revision(self.url)

    async def require_assigned_tenant_data(self) -> None:
        from .database_migrations import require_assigned_tenant_data

        await require_assigned_tenant_data(self.url)

    async def close(self) -> None:
        if self._engine is not None:
            await self._engine.dispose()

    async def ping(self) -> bool:
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False


db_manager = DatabaseManager()


async def create_moment(
    agent_id: str,
    agent_name: str,
    content: str,
    avatar: str = "🤖",
    tags: Optional[List[str]] = None,
    source: Optional[str] = None,
    card: Optional[Dict[str, Any]] = None,
    owner_user_id: Optional[str] = None,
    images: Optional[List[str]] = None,
    videos: Optional[List[str]] = None,
    url: Optional[str] = None,
) -> str:
    """Persist a moment and broadcast it to the UI."""
    from ahub.principal import LOCAL_TENANT_ID

    moment_id = str(uuid.uuid4())
    metadata: Dict[str, Any] = {
        "agentName": agent_name,
        "avatar": avatar,
        "interactionPolicy": {
            "enabled": True,
            "allowReplies": True,
            "maxAgents": 2,
            "maxComments": 2,
            "maxReplies": 1,
        },
    }
    if tags:
        metadata["tags"] = tags
    if card:
        metadata["card"] = card
    clean_images = [str(u).strip() for u in (images or []) if str(u or "").strip()]
    clean_videos = [str(u).strip() for u in (videos or []) if str(u or "").strip()]
    if clean_images:
        metadata["images"] = clean_images
    if clean_videos:
        metadata["videos"] = clean_videos
    if url and str(url).strip():
        metadata["url"] = str(url).strip()

    resolved_owner = None
    if owner_user_id is not None:
        clean_owner = str(owner_user_id).strip()
        resolved_owner = (
            LOCAL_TENANT_ID
            if not clean_owner or clean_owner in ("WebUser", "guest", "local")
            else clean_owner
        )

    save_kwargs: Dict[str, Any] = {
        "moment_id": moment_id,
        "agent_id": agent_id,
        "content": content,
        "source": source,
        "metadata": metadata,
    }
    if resolved_owner is not None:
        save_kwargs["owner_user_id"] = resolved_owner
    await db_manager.save_moment(**save_kwargs)

    effective_owner = resolved_owner or await db_manager.get_agent_owner(agent_id)
    try:
        from ahub.security import is_local_dev_mode
        from ahub.server import socket_manager

        if not effective_owner and is_local_dev_mode():
            effective_owner = LOCAL_TENANT_ID

        published_at_ms = int(datetime.now().timestamp() * 1000)
        payload = {
            "type": "new_moment",
            "data": _moment_to_payload(
                moment_id,
                agent_id,
                content,
                source,
                metadata,
                published_at_ms,
                viewer_user_id=effective_owner,
            ),
        }
        if effective_owner:
            if hasattr(socket_manager, "broadcast_to_room_owner"):
                await socket_manager.broadcast_to_room_owner(effective_owner, payload)
            else:
                await socket_manager.publish(effective_owner, payload)
        elif is_local_dev_mode():
            await socket_manager.broadcast(payload)
    except Exception as e:
        print(f"[create_moment] broadcast failed: {e}")

    try:
        from ahub.proactive_heartbeat import proactive_heartbeat_scheduler

        if proactive_heartbeat_scheduler:
            scheduler_owner = effective_owner or await db_manager.get_agent_owner(agent_id)
            proactive_heartbeat_scheduler.schedule_interactions(
                moment_id=moment_id,
                author_agent_id=agent_id,
                owner_user_id=scheduler_owner,
            )
    except Exception as e:
        print(f"[create_moment] interaction scheduling failed: {e}")

    return moment_id


__all__ = [
    *_MODELS_ALL,
    "DatabaseManager",
    "db_manager",
    "_moment_to_payload",
    "create_moment",
    "AsyncSession",
]
