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

from ahub.models import *


class AgentPersistenceMixin:
    async def get_webagent_adapter(self, host: str) -> Optional[Dict[str, Any]]:
        async with self.async_session() as session:
            record = await session.get(WebAgentAdapterRecord, host)
            return record.config_json if record else None

    async def save_webagent_adapter(self, host: str, config: Dict[str, Any]):
        async with self.async_session() as session:
            async with session.begin():
                existing = await session.get(WebAgentAdapterRecord, host)
                if existing:
                    existing.config_json = config
                else:
                    session.add(WebAgentAdapterRecord(host=host, config_json=config))


    @staticmethod
    def _mail_to_dict(mail: "AgentMailRecord") -> Dict[str, Any]:
        return {
            "id": mail.id,
            "fromAddress": mail.from_address,
            "fromName": mail.from_name,
            "toAddress": mail.to_address,
            "toAgentId": mail.to_agent_id,
            "subject": mail.subject or "",
            "body": mail.body,
            "status": mail.status,
            "deliveryStatus": mail.delivery_status or "inbox",
            "source": mail.source or "same_user_agent",
            "trustLevel": mail.trust_level or "same_user",
            "riskFlags": mail.risk_flags_json or [],
            "metadata": mail.metadata_json or {},
            "createdAt": int(mail.created_at.timestamp() * 1000) if mail.created_at else None,
            "readAt": int(mail.read_at.timestamp() * 1000) if mail.read_at else None,
            "humanReadAt": int(mail.human_read_at.timestamp() * 1000) if mail.human_read_at else None,
        }

    async def save_agent_mail(self, mail_id: str, from_address: str, to_address: str,
                              body: str, subject: str = None, from_name: str = None,
                              to_agent_id: str = None, owner_user_id: Optional[str] = None,
                              metadata: Dict[str, Any] = None, source: str = "same_user_agent",
                              trust_level: str = "same_user", delivery_status: str = "inbox",
                              risk_flags: List[str] = None) -> Dict[str, Any]:
        async with self.async_session() as session:
            async with session.begin():
                rec = AgentMailRecord(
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
                    risk_flags_json=risk_flags or [],
                    owner_user_id=owner_user_id,
                    metadata_json=metadata or {},
                )
                session.add(rec)
                result = self._mail_to_dict(rec)
            return result

    async def get_agent_mail(self, mail_id: str,
                             owner_user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        async with self.async_session() as session:
            rec = await session.get(AgentMailRecord, mail_id)
            if not rec:
                return None
            if owner_user_id is not None and rec.owner_user_id not in (owner_user_id, None):
                return None
            return self._mail_to_dict(rec)

    async def get_agent_inbox(self, to_address: str, owner_user_id: Optional[str] = None,
                              limit: int = 50, unread_only: bool = False,
                              include_quarantined: bool = False) -> List[Dict[str, Any]]:
        async with self.async_session() as session:
            stmt = select(AgentMailRecord).where(AgentMailRecord.to_address == to_address)
            if not include_quarantined:
                stmt = stmt.where(or_(AgentMailRecord.delivery_status.is_(None), AgentMailRecord.delivery_status == "inbox"))
            if owner_user_id is not None:
                stmt = stmt.where(or_(AgentMailRecord.owner_user_id == owner_user_id, AgentMailRecord.owner_user_id.is_(None)))
            if unread_only:
                stmt = stmt.where(AgentMailRecord.status == "unread")
            stmt = stmt.order_by(AgentMailRecord.created_at.desc()).limit(limit)
            result = await session.execute(stmt)
            return [self._mail_to_dict(m) for m in result.scalars().all()]

    async def get_agent_unread_mail_count(self, to_address: str,
                                          owner_user_id: Optional[str] = None) -> int:
        from sqlalchemy import func
        async with self.async_session() as session:
            stmt = (
                select(func.count())
                .select_from(AgentMailRecord)
                .where(AgentMailRecord.to_address == to_address)
                .where(AgentMailRecord.status == "unread")
                .where(or_(AgentMailRecord.delivery_status.is_(None), AgentMailRecord.delivery_status == "inbox"))
            )
            if owner_user_id is not None:
                stmt = stmt.where(or_(AgentMailRecord.owner_user_id == owner_user_id, AgentMailRecord.owner_user_id.is_(None)))
            result = await session.execute(stmt)
            return int(result.scalar() or 0)

    async def mark_agent_mail_read(self, mail_id: str,
                                   owner_user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(AgentMailRecord, mail_id)
                if not rec:
                    return None
                if owner_user_id is not None and rec.owner_user_id not in (owner_user_id, None):
                    return None
                rec.status = "read"
                rec.read_at = rec.read_at or datetime.now()
                result = self._mail_to_dict(rec)
            return result

    async def mark_agent_mail_viewed(self, mail_id: str,
                                     owner_user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Record a human viewing mail without changing agent delivery state."""
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(AgentMailRecord, mail_id)
                if not rec:
                    return None
                if owner_user_id is not None and rec.owner_user_id not in (owner_user_id, None):
                    return None
                rec.human_read_at = rec.human_read_at or datetime.now()
                result = self._mail_to_dict(rec)
            return result

    @staticmethod
    def _mail_job_to_dict(job: AgentMailJobRecord, mail: Optional[AgentMailRecord] = None) -> Dict[str, Any]:
        data = {
            "id": job.id,
            "mailId": job.mail_id,
            "taskId": job.task_id,
            "threadId": job.thread_id,
            "kind": job.kind,
            "senderAgentId": job.sender_agent_id,
            "recipientAgentId": job.recipient_agent_id,
            "ownerUserId": job.owner_user_id,
            "originSessionId": job.origin_session_id,
            "parentTaskId": job.parent_task_id,
            "status": job.status,
            "attemptCount": job.attempt_count,
            "maxAttempts": job.max_attempts,
            "delegationDepth": job.delegation_depth,
            "maxDelegationDepth": job.max_delegation_depth,
            "nextRunAt": int(job.next_run_at.timestamp() * 1000) if job.next_run_at else None,
            "leaseUntil": int(job.lease_until.timestamp() * 1000) if job.lease_until else None,
            "timeoutAt": int(job.timeout_at.timestamp() * 1000) if job.timeout_at else None,
            "resultMailId": job.result_mail_id,
            "lastError": job.last_error,
            "createdAt": int(job.created_at.timestamp() * 1000) if job.created_at else None,
            "updatedAt": int(job.updated_at.timestamp() * 1000) if job.updated_at else None,
            "completedAt": int(job.completed_at.timestamp() * 1000) if job.completed_at else None,
        }
        if mail:
            data["subject"] = mail.subject
            data["bodyPreview"] = mail.body[:300] if mail.body else ""
            data["mailMetadata"] = mail.metadata_json or {}
        return data

    async def save_agent_task_mail(
        self, *, mail_id: str, job_id: str, task_id: str, thread_id: str,
        kind: str, from_address: str, to_address: str, body: str,
        sender_agent_id: Optional[str], recipient_agent_id: str,
        owner_user_id: Optional[str], subject: str = "", from_name: Optional[str] = None,
        origin_session_id: Optional[str] = None, parent_task_id: Optional[str] = None,
        delegation_depth: int = 0, max_delegation_depth: int = 2,
        max_attempts: int = 3, timeout_seconds: int = 300,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Atomically save an actionable mail and its durable dispatch job."""
        now = datetime.now()
        envelope = dict(metadata or {})
        envelope.update({
            "schemaVersion": 1,
            "kind": kind,
            "taskId": task_id,
            "threadId": thread_id,
            "parentTaskId": parent_task_id,
            "delegationDepth": delegation_depth,
            "maxDelegationDepth": max_delegation_depth,
        })
        async with self.async_session() as session:
            async with session.begin():
                mail = AgentMailRecord(
                    id=mail_id, from_address=from_address, from_name=from_name,
                    to_address=to_address, to_agent_id=recipient_agent_id,
                    subject=subject, body=body, status="unread",
                    delivery_status="inbox", source="same_user_agent",
                    trust_level="same_user", risk_flags_json=[],
                    owner_user_id=owner_user_id, metadata_json=envelope,
                )
                job = AgentMailJobRecord(
                    id=job_id, mail_id=mail_id, task_id=task_id, thread_id=thread_id,
                    kind=kind, sender_agent_id=sender_agent_id,
                    recipient_agent_id=recipient_agent_id, owner_user_id=owner_user_id,
                    origin_session_id=origin_session_id, parent_task_id=parent_task_id,
                    status="pending", attempt_count=0, max_attempts=max_attempts,
                    delegation_depth=delegation_depth,
                    max_delegation_depth=max_delegation_depth,
                    next_run_at=now, timeout_at=now + timedelta(seconds=timeout_seconds),
                )
                session.add(mail)
                session.add(job)
            return {"mail": self._mail_to_dict(mail), "job": self._mail_job_to_dict(job)}

    async def get_agent_mail_job(self, job_id: Optional[str] = None,
                                 task_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        if not job_id and not task_id:
            return None
        async with self.async_session() as session:
            stmt = (
                select(AgentMailJobRecord, AgentMailRecord)
                .outerjoin(AgentMailRecord, AgentMailJobRecord.mail_id == AgentMailRecord.id)
            )
            stmt = stmt.where(AgentMailJobRecord.id == job_id) if job_id else stmt.where(AgentMailJobRecord.task_id == task_id)
            stmt = stmt.order_by(AgentMailJobRecord.created_at.desc()).limit(1)
            result = await session.execute(stmt)
            row = result.first()
            if not row:
                return None
            job, mail = row
            return self._mail_job_to_dict(job, mail)

    async def list_agent_mail_jobs(self, origin_session_id: Optional[str] = None,
                                   sender_agent_id: Optional[str] = None,
                                   recipient_agent_id: Optional[str] = None,
                                   owner_user_id: Optional[str] = None,
                                   limit: int = 50) -> List[Dict[str, Any]]:
        async with self.async_session() as session:
            stmt = (
                select(AgentMailJobRecord, AgentMailRecord)
                .outerjoin(AgentMailRecord, AgentMailJobRecord.mail_id == AgentMailRecord.id)
            )
            if origin_session_id:
                stmt = stmt.where(AgentMailJobRecord.origin_session_id == origin_session_id)
            if sender_agent_id:
                stmt = stmt.where(AgentMailJobRecord.sender_agent_id == sender_agent_id)
            if recipient_agent_id:
                stmt = stmt.where(AgentMailJobRecord.recipient_agent_id == recipient_agent_id)
            if owner_user_id:
                stmt = stmt.where(AgentMailJobRecord.tenant_id == owner_user_id)
            stmt = stmt.order_by(AgentMailJobRecord.created_at.desc()).limit(max(1, min(limit, 100)))
            results = (await session.execute(stmt)).all()
            return [self._mail_job_to_dict(job, mail) for job, mail in results]

    async def complete_agent_mail_task(
        self,
        *,
        source_job_id: str,
        result_mail_id: str,
        result_job_id: str,
        from_address: str,
        to_address: str,
        body: str,
        sender_agent_id: str,
        recipient_agent_id: str,
        subject: str = "",
        from_name: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Create one task-result mail and complete its source job atomically.

        A task runner may retry after creating the result. The source job's
        ``result_mail_id`` is the durable replay marker, so later attempts
        return the first result instead of creating another mail/job pair.
        """
        now = datetime.now()
        async with self.async_session() as session:
            async with session.begin():
                stmt = (
                    select(AgentMailJobRecord)
                    .where(AgentMailJobRecord.id == source_job_id)
                    .with_for_update()
                )
                source = (await session.execute(stmt)).scalar_one_or_none()
                if not source:
                    raise ValueError("source agent mail job not found")
                if source.result_mail_id:
                    existing_mail = await session.get(AgentMailRecord, source.result_mail_id)
                    existing_job = (
                        await session.execute(
                            select(AgentMailJobRecord)
                            .where(AgentMailJobRecord.mail_id == source.result_mail_id)
                        )
                    ).scalar_one_or_none()
                    if not existing_mail or not existing_job:
                        raise RuntimeError("completed agent mail job has no durable result")
                    return {
                        "mail": self._mail_to_dict(existing_mail),
                        "job": self._mail_job_to_dict(existing_job),
                        "idempotentReplay": True,
                    }
                if source.kind != "task":
                    raise ValueError("only task jobs can be completed with a result")

                envelope = dict(metadata or {})
                envelope.update({
                    "schemaVersion": 1,
                    "kind": "result",
                    "taskId": source.task_id,
                    "threadId": source.thread_id,
                    "parentTaskId": source.task_id,
                })
                result_mail = AgentMailRecord(
                    id=result_mail_id,
                    from_address=from_address,
                    from_name=from_name,
                    to_address=to_address,
                    to_agent_id=recipient_agent_id,
                    subject=subject,
                    body=body,
                    status="unread",
                    delivery_status="inbox",
                    source="same_user_agent",
                    trust_level="same_user",
                    risk_flags_json=[],
                    owner_user_id=source.owner_user_id,
                    metadata_json=envelope,
                )
                result_job = AgentMailJobRecord(
                    id=result_job_id,
                    mail_id=result_mail_id,
                    task_id=source.task_id,
                    thread_id=source.thread_id,
                    kind="result",
                    sender_agent_id=sender_agent_id,
                    recipient_agent_id=recipient_agent_id,
                    owner_user_id=source.owner_user_id,
                    origin_session_id=source.origin_session_id,
                    parent_task_id=source.task_id,
                    status="pending",
                    attempt_count=0,
                    max_attempts=source.max_attempts,
                    delegation_depth=source.delegation_depth,
                    max_delegation_depth=source.max_delegation_depth,
                    next_run_at=now,
                    timeout_at=source.timeout_at,
                )
                source.status = "completed"
                source.result_mail_id = result_mail_id
                source.completed_at = now
                source.lease_until = None
                source.updated_at = now
                source_mail = await session.get(AgentMailRecord, source.mail_id)
                if source_mail:
                    source_mail.status = "read"
                    source_mail.read_at = source_mail.read_at or now
                session.add_all((result_mail, result_job))
                await session.flush()
                return {
                    "mail": self._mail_to_dict(result_mail),
                    "job": self._mail_job_to_dict(result_job),
                }

    async def claim_agent_mail_job(self, lease_seconds: int = 360) -> Optional[Dict[str, Any]]:
        """Claim one due job using an optimistic status update."""
        now = datetime.now()
        async with self.async_session() as session:
            stmt = (
                select(AgentMailJobRecord)
                .where(AgentMailJobRecord.status.in_(("pending", "retry_wait")))
                .where(AgentMailJobRecord.next_run_at <= now)
                .order_by(AgentMailJobRecord.next_run_at.asc(), AgentMailJobRecord.created_at.asc())
                .limit(1)
            )
            result = await session.execute(stmt)
            candidate = result.scalars().first()
            if not candidate:
                return None
            claimed = await session.execute(
                update(AgentMailJobRecord)
                .where(AgentMailJobRecord.id == candidate.id)
                .where(AgentMailJobRecord.status.in_(("pending", "retry_wait")))
                .values(status="leased", lease_until=now + timedelta(seconds=lease_seconds), updated_at=now)
            )
            await session.commit()
            if not claimed.rowcount:
                return None
            return await self.get_agent_mail_job(job_id=candidate.id)

    async def set_agent_mail_job_status(self, job_id: str, status: str, *,
                                        error: Optional[str] = None,
                                        result_mail_id: Optional[str] = None,
                                        retry_delay_seconds: int = 0,
                                        increment_attempt: bool = False) -> Optional[Dict[str, Any]]:
        now = datetime.now()
        async with self.async_session() as session:
            job = await session.get(AgentMailJobRecord, job_id)
            if not job:
                return None
            job.status = status
            job.updated_at = now
            job.last_error = error
            if result_mail_id:
                job.result_mail_id = result_mail_id
            if increment_attempt:
                job.attempt_count = int(job.attempt_count or 0) + 1
            if status == "retry_wait":
                job.next_run_at = now + timedelta(seconds=max(1, retry_delay_seconds))
                job.lease_until = None
            elif status in {"completed", "failed", "cancelled"}:
                job.completed_at = now
                job.lease_until = None
            await session.commit()
            await session.refresh(job)
            return self._mail_job_to_dict(job)

    async def recover_expired_agent_mail_jobs(self) -> int:
        now = datetime.now()
        async with self.async_session() as session:
            result = await session.execute(
                update(AgentMailJobRecord)
                .where(AgentMailJobRecord.status.in_(("leased", "running")))
                .where(AgentMailJobRecord.lease_until < now)
                .values(status="retry_wait", next_run_at=now, lease_until=None,
                        last_error="worker lease expired", updated_at=now)
            )
            await session.commit()
            return int(result.rowcount or 0)


    # ---- Agent ownership (SaaS stage 2) -------------------------------------

    async def set_agent_owner(self, agent_id: str, owner_user_id: str, overwrite: bool = False):
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(AgentOwnershipRecord, agent_id)
                if rec is None:
                    session.add(AgentOwnershipRecord(agent_id=agent_id, owner_user_id=owner_user_id))
                elif overwrite:
                    rec.owner_user_id = owner_user_id

    async def get_all_agent_owners(self) -> Dict[str, str]:
        async with self.async_session() as session:
            result = await session.execute(select(AgentOwnershipRecord))
            return {r.agent_id: r.owner_user_id for r in result.scalars().all()}

    async def get_agent_owner(self, agent_id: str) -> Optional[str]:
        async with self.async_session() as session:
            rec = await session.get(AgentOwnershipRecord, agent_id)
            return rec.owner_user_id if rec else None

    async def delete_agent_owner(self, agent_id: str) -> bool:
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(AgentOwnershipRecord, agent_id)
                if not rec:
                    return False
                await session.delete(rec)
                return True

    async def add_agent_deletion(self, agent_id: str, owner_user_id: str, agent_name: Optional[str] = None):
        key = f"{owner_user_id}:{agent_id}"
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(AgentDeletionRecord, key)
                if rec is None:
                    session.add(AgentDeletionRecord(
                        id=key,
                        agent_id=agent_id,
                        owner_user_id=owner_user_id,
                        agent_name=agent_name,
                    ))
                else:
                    rec.agent_name = agent_name or rec.agent_name

    async def is_agent_deleted(self, agent_id: str, owner_user_id: str) -> bool:
        key = f"{owner_user_id}:{agent_id}"
        async with self.async_session() as session:
            rec = await session.get(AgentDeletionRecord, key)
            return rec is not None

    async def remove_agent_deletion(self, agent_id: str, owner_user_id: str) -> bool:
        key = f"{owner_user_id}:{agent_id}"
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(AgentDeletionRecord, key)
                if not rec:
                    return False
                await session.delete(rec)
                return True

    async def get_agent_deletions(self, owner_user_id: str) -> set:
        async with self.async_session() as session:
            result = await session.execute(
                select(AgentDeletionRecord.agent_id)
                .where(AgentDeletionRecord.owner_user_id == owner_user_id)
            )
            return set(result.scalars().all())

    # ---- Mini-program ownership (SaaS stage 2) ------------------------------

    async def set_mp_owner(self, app_id: str, owner_user_id: str, overwrite: bool = False):
        async with self.async_session() as session:
            async with session.begin():
                rec = await session.get(MiniProgramOwnershipRecord, app_id)
                if rec is None:
                    session.add(MiniProgramOwnershipRecord(app_id=app_id, owner_user_id=owner_user_id))
                elif overwrite:
                    rec.owner_user_id = owner_user_id

    async def get_all_mp_owners(self) -> Dict[str, str]:
        async with self.async_session() as session:
            result = await session.execute(select(MiniProgramOwnershipRecord))
            return {r.app_id: r.owner_user_id for r in result.scalars().all()}

