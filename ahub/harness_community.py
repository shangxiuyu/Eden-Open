"""Persistence service for read-only Harness community candidates."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select

from ahub.harness_community_sources import (
    HarnessCommunitySourceError,
    community_sources,
    fetch_source_payload,
    get_community_source,
    parse_source_payload,
)
from ahub.persistence import HarnessCommunityCandidateRecord


class HarnessCommunityService:
    """Store inert source metadata and preserve review decisions across refreshes."""

    def __init__(self, db_manager: Any):
        # `db_manager.async_session` is a lazily-configuring property; grab it
        # via a thin wrapper instead of storing it directly, since this
        # service is constructed at server.py's module top level (import
        # time) and an eager attribute access there would force DB
        # configuration before tests (or startup) get to set AHUB_DB_PATH.
        self._session = lambda: db_manager.async_session()

    async def list_sources(self) -> list[dict[str, Any]]:
        async with self._session() as session:
            counts = {
                source_id: int(count)
                for source_id, count in (
                    await session.execute(
                        select(
                            HarnessCommunityCandidateRecord.source_id,
                            func.count(HarnessCommunityCandidateRecord.id),
                        ).group_by(HarnessCommunityCandidateRecord.source_id)
                    )
                ).all()
            }
            updated = {
                source_id: timestamp.isoformat() if timestamp else None
                for source_id, timestamp in (
                    await session.execute(
                        select(
                            HarnessCommunityCandidateRecord.source_id,
                            func.max(HarnessCommunityCandidateRecord.updated_at),
                        ).group_by(HarnessCommunityCandidateRecord.source_id)
                    )
                ).all()
            }
        return [
            source.public_payload(counts.get(source.id, 0), updated.get(source.id))
            for source in community_sources()
        ]

    async def list_candidates(
        self,
        source_id: str | None = None,
        *,
        limit: int = 60,
        offset: int = 0,
    ) -> dict[str, Any]:
        bounded_limit = min(max(int(limit), 1), 200)
        bounded_offset = max(int(offset), 0)
        async with self._session() as session:
            statement = select(HarnessCommunityCandidateRecord).order_by(
                HarnessCommunityCandidateRecord.updated_at.desc(),
                HarnessCommunityCandidateRecord.name.asc(),
            )
            count_statement = select(func.count(HarnessCommunityCandidateRecord.id))
            if source_id:
                get_community_source(source_id)
                statement = statement.where(
                    HarnessCommunityCandidateRecord.source_id == source_id
                )
                count_statement = count_statement.where(
                    HarnessCommunityCandidateRecord.source_id == source_id
                )
            records = (
                await session.execute(statement.offset(bounded_offset).limit(bounded_limit))
            ).scalars().all()
            total = int((await session.execute(count_statement)).scalar_one())
            return {
                "candidates": [self._serialize(record) for record in records],
                "total": total,
                "limit": bounded_limit,
                "offset": bounded_offset,
            }

    async def refresh_source(self, source_id: str) -> dict[str, Any]:
        source = get_community_source(source_id)
        text = await fetch_source_payload(source)
        candidates = parse_source_payload(source, text)
        now = datetime.now()
        async with self._session() as session:
            async with session.begin():
                existing = {
                    record.external_id: record
                    for record in (
                        await session.execute(
                            select(HarnessCommunityCandidateRecord).where(
                                HarnessCommunityCandidateRecord.source_id == source.id
                            )
                        )
                    ).scalars().all()
                }
                for candidate in candidates:
                    record = existing.get(candidate["externalId"])
                    if record is None:
                        record = HarnessCommunityCandidateRecord(
                            id=f"hcc-{uuid.uuid4().hex}",
                            source_id=source.id,
                            external_id=candidate["externalId"],
                            review_status="pending",
                            created_at=now,
                        )
                        session.add(record)
                    record.name = candidate["name"]
                    record.description = candidate["description"]
                    record.repository_url = candidate["repositoryUrl"]
                    record.candidate_json = candidate["candidate"]
                    record.updated_at = now
            return {
                "source": source.public_payload(len(candidates), now.isoformat()),
                "candidateCount": len(candidates),
            }

    @staticmethod
    def _serialize(record: HarnessCommunityCandidateRecord) -> dict[str, Any]:
        return {
            "id": record.id,
            "sourceId": record.source_id,
            "externalId": record.external_id,
            "name": record.name,
            "description": record.description,
            "repositoryUrl": record.repository_url,
            "candidate": dict(record.candidate_json or {}),
            "reviewStatus": record.review_status,
            "reviewedBy": record.reviewed_by,
            "reviewedAt": record.reviewed_at.isoformat() if record.reviewed_at else None,
            "createdAt": record.created_at.isoformat() if record.created_at else None,
            "updatedAt": record.updated_at.isoformat() if record.updated_at else None,
            "installable": False,
        }
