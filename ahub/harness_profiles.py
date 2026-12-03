"""Tenant-scoped, versioned Harness Profile persistence service."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select, update

from ahub.harness_plugins import (
    DEFAULT_OPTIONAL_PLUGIN_IDS,
    HarnessPluginError,
    resolve_manifest,
)
from ahub.persistence import HarnessProfileRecord, HarnessProfileRevisionRecord


class HarnessProfileNotFoundError(LookupError):
    """Raised when a profile or revision is outside the active tenant."""


class HarnessProfileService:
    """Own profile creation, immutable revisions, and tenant-bound resolution."""

    def __init__(self, db_manager: Any):
        # `db_manager.async_session` is a lazily-configuring property; grab it
        # via a thin wrapper instead of storing it directly, since this
        # service is constructed at server.py's module top level (import
        # time) and an eager attribute access there would force DB
        # configuration before tests (or startup) get to set AHUB_DB_PATH.
        self._session = lambda: db_manager.async_session()

    async def list_profiles(self, tenant_id: str) -> list[dict[str, Any]]:
        await self.ensure_default_profile(tenant_id)
        async with self._session() as session:
            records = (
                await session.execute(
                    select(HarnessProfileRecord)
                    .where(HarnessProfileRecord.tenant_id == tenant_id)
                    .order_by(
                        HarnessProfileRecord.is_default.desc(),
                        HarnessProfileRecord.updated_at.desc(),
                        HarnessProfileRecord.id.asc(),
                    )
                )
            ).scalars().all()
            return [await self._serialize_profile(session, record) for record in records]

    async def get_profile(self, tenant_id: str, profile_id: str) -> dict[str, Any]:
        async with self._session() as session:
            profile = await self._profile(session, tenant_id, profile_id)
            return await self._serialize_profile(session, profile)

    async def create_profile(
        self,
        tenant_id: str,
        name: str,
        *,
        actor_id: Optional[str] = None,
        plugin_ids: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        normalized_name = str(name or "").strip()[:80]
        if not normalized_name:
            raise HarnessPluginError("Harness Profile name is required")
        manifest = resolve_manifest(
            DEFAULT_OPTIONAL_PLUGIN_IDS if plugin_ids is None else plugin_ids
        )
        now = datetime.now()
        profile = HarnessProfileRecord(
            id=f"hp-{uuid.uuid4().hex}",
            tenant_id=tenant_id,
            name=normalized_name,
            is_default=False,
            current_revision=1,
            created_at=now,
            updated_at=now,
        )
        revision = HarnessProfileRevisionRecord(
            id=f"hpr-{uuid.uuid4().hex}",
            profile_id=profile.id,
            tenant_id=tenant_id,
            revision=1,
            source_revision=None,
            manifest_json=manifest,
            created_by=actor_id,
            created_at=now,
        )
        async with self._session() as session:
            async with session.begin():
                session.add(profile)
                session.add(revision)
            return await self._serialize_profile(session, profile)

    async def create_revision(
        self,
        tenant_id: str,
        profile_id: str,
        plugin_ids: Iterable[str],
        *,
        actor_id: Optional[str] = None,
    ) -> dict[str, Any]:
        manifest = resolve_manifest(plugin_ids)
        now = datetime.now()
        async with self._session() as session:
            async with session.begin():
                profile = await self._profile(session, tenant_id, profile_id)
                next_revision = int(profile.current_revision) + 1
                revision = HarnessProfileRevisionRecord(
                    id=f"hpr-{uuid.uuid4().hex}",
                    profile_id=profile.id,
                    tenant_id=tenant_id,
                    revision=next_revision,
                    source_revision=profile.current_revision,
                    manifest_json=manifest,
                    created_by=actor_id,
                    created_at=now,
                )
                profile.current_revision = next_revision
                profile.updated_at = now
                session.add(revision)
            return await self._serialize_profile(session, profile)

    async def set_default_profile(self, tenant_id: str, profile_id: str) -> dict[str, Any]:
        async with self._session() as session:
            async with session.begin():
                profile = await self._profile(session, tenant_id, profile_id)
                await session.execute(
                    update(HarnessProfileRecord)
                    .where(HarnessProfileRecord.tenant_id == tenant_id)
                    .values(is_default=False)
                )
                profile.is_default = True
                profile.updated_at = datetime.now()
            return await self._serialize_profile(session, profile)

    async def resolve_binding(
        self, tenant_id: str, profile_id: str, revision_number: int
    ) -> dict[str, Any]:
        if not isinstance(revision_number, int) or isinstance(revision_number, bool):
            raise HarnessPluginError("Harness Profile revision must be a positive integer")
        async with self._session() as session:
            await self._profile(session, tenant_id, profile_id)
            revision = (
                await session.execute(
                    select(HarnessProfileRevisionRecord).where(
                        HarnessProfileRevisionRecord.profile_id == profile_id,
                        HarnessProfileRevisionRecord.tenant_id == tenant_id,
                        HarnessProfileRevisionRecord.revision == revision_number,
                    )
                )
            ).scalar_one_or_none()
            if revision is None:
                raise HarnessProfileNotFoundError("Harness Profile revision was not found")
            manifest = dict(revision.manifest_json or {})
            preset = manifest.get("resolvedPreset")
            if not isinstance(preset, str):
                raise HarnessPluginError("Harness Profile revision has an invalid runtime manifest")
            return {
                "profileId": profile_id,
                "profileRevision": revision_number,
                "preset": preset,
            }

    async def ensure_default_profile(self, tenant_id: str) -> dict[str, Any]:
        async with self._session() as session:
            existing = (
                await session.execute(
                    select(HarnessProfileRecord).where(
                        HarnessProfileRecord.tenant_id == tenant_id,
                        HarnessProfileRecord.is_default.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                return await self._serialize_profile(session, existing)

        profile = await self.create_profile(
            tenant_id,
            "我的 Harness",
            plugin_ids=DEFAULT_OPTIONAL_PLUGIN_IDS,
        )
        async with self._session() as session:
            async with session.begin():
                record = await self._profile(session, tenant_id, profile["id"])
                await session.execute(
                    update(HarnessProfileRecord)
                    .where(HarnessProfileRecord.tenant_id == tenant_id)
                    .values(is_default=False)
                )
                record.is_default = True
            return await self._serialize_profile(session, record)

    async def _profile(self, session: Any, tenant_id: str, profile_id: str) -> HarnessProfileRecord:
        profile = (
            await session.execute(
                select(HarnessProfileRecord).where(
                    HarnessProfileRecord.id == profile_id,
                    HarnessProfileRecord.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if profile is None:
            raise HarnessProfileNotFoundError("Harness Profile was not found")
        return profile

    async def _serialize_profile(
        self, session: Any, profile: HarnessProfileRecord
    ) -> dict[str, Any]:
        revision = (
            await session.execute(
                select(HarnessProfileRevisionRecord).where(
                    HarnessProfileRevisionRecord.profile_id == profile.id,
                    HarnessProfileRevisionRecord.tenant_id == profile.tenant_id,
                    HarnessProfileRevisionRecord.revision == profile.current_revision,
                )
            )
        ).scalar_one()
        return {
            "id": profile.id,
            "name": profile.name,
            "isDefault": bool(profile.is_default),
            "currentRevision": int(profile.current_revision),
            "createdAt": profile.created_at.isoformat() if profile.created_at else None,
            "updatedAt": profile.updated_at.isoformat() if profile.updated_at else None,
            "revision": {
                "id": revision.id,
                "revision": int(revision.revision),
                "sourceRevision": revision.source_revision,
                "manifest": dict(revision.manifest_json or {}),
                "createdAt": revision.created_at.isoformat() if revision.created_at else None,
            },
        }
