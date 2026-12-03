"""Tenant-scoped remote Agent Gateway credential lifecycle."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import select

from ahub.persistence import AgentConnectionCredentialRecord, db_manager


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _expired(record: AgentConnectionCredentialRecord, now: Optional[datetime] = None) -> bool:
    now = now or datetime.now()
    return bool(record.revoked_at or (record.expires_at and record.expires_at <= now))


async def issue_credential(
    tenant_id: str,
    agent_id: str,
    *,
    name: str = "default",
    ttl_seconds: Optional[int] = None,
) -> dict[str, Any]:
    """Create a credential and return the raw secret exactly once."""
    raw_secret = "ahc_" + secrets.token_urlsafe(32)
    now = datetime.now()
    expires_at = now + timedelta(seconds=int(ttl_seconds)) if ttl_seconds else None
    record = AgentConnectionCredentialRecord(
        id=str(uuid.uuid4()), tenant_id=str(tenant_id), agent_id=str(agent_id),
        name=str(name or "default")[:120], secret_hash=_hash(raw_secret),
        created_at=now, expires_at=expires_at,
    )
    async with db_manager.async_session() as session:
        async with session.begin():
            session.add(record)
    from ahub.audit import record_event
    await record_event(
        action="agent.credential.issue",
        result="success",
        tenant_id=tenant_id,
        actor_id=tenant_id,
        resource_type="agent",
        resource_id=agent_id,
        metadata={"credentialId": record.id, "name": record.name},
    )
    return {
        "id": record.id,
        "agentId": record.agent_id,
        "name": record.name,
        "secret": raw_secret,
        "createdAt": record.created_at.isoformat(),
        "expiresAt": record.expires_at.isoformat() if record.expires_at else None,
    }


async def list_credentials(tenant_id: str, agent_id: Optional[str] = None) -> list[dict[str, Any]]:
    async with db_manager.async_session() as session:
        query = select(AgentConnectionCredentialRecord).where(
            AgentConnectionCredentialRecord.tenant_id == str(tenant_id)
        )
        if agent_id:
            query = query.where(AgentConnectionCredentialRecord.agent_id == str(agent_id))
        rows = (await session.scalars(query.order_by(AgentConnectionCredentialRecord.created_at.desc()))).all()
    return [
        {
            "id": row.id,
            "agentId": row.agent_id,
            "name": row.name,
            "createdAt": row.created_at.isoformat() if row.created_at else None,
            "expiresAt": row.expires_at.isoformat() if row.expires_at else None,
            "lastUsedAt": row.last_used_at.isoformat() if row.last_used_at else None,
            "revoked": bool(row.revoked_at),
        }
        for row in rows
    ]


async def revoke_credential(tenant_id: str, credential_id: str) -> bool:
    revoked = False
    async with db_manager.async_session() as session:
        async with session.begin():
            row = await session.scalar(select(AgentConnectionCredentialRecord).where(
                AgentConnectionCredentialRecord.id == str(credential_id),
                AgentConnectionCredentialRecord.tenant_id == str(tenant_id),
            ))
            if not row:
                return False
            row.revoked_at = datetime.now()
            revoked = True
    if revoked:
        from ahub.audit import record_event
        await record_event(
            action="agent.credential.revoke",
            result="success",
            tenant_id=tenant_id,
            actor_id=tenant_id,
            resource_type="agent_credential",
            resource_id=credential_id,
        )
    return revoked


async def verify_credential(secret: str, agent_id: Optional[str] = None) -> Optional[dict[str, str]]:
    """Verify a raw secret without exposing hashes; refresh last-used atomically."""
    if not isinstance(secret, str) or not secret:
        return None
    digest = _hash(secret)
    async with db_manager.async_session() as session:
        async with session.begin():
            query = select(AgentConnectionCredentialRecord).where(
                AgentConnectionCredentialRecord.secret_hash == digest
            )
            if agent_id:
                query = query.where(AgentConnectionCredentialRecord.agent_id == str(agent_id))
            row = await session.scalar(query)
            if not row or _expired(row):
                return None
            # Constant-time comparison remains explicit if storage is ever
            # migrated to a verifier that returns candidate hashes.
            if not hmac.compare_digest(row.secret_hash, digest):
                return None
            row.last_used_at = datetime.now()
            return {"id": row.id, "tenant_id": row.tenant_id, "agent_id": row.agent_id}
