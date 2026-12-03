"""Tenant-aware HTTP API for Agent Mail.

The router has no dependency on the FastAPI composition root. Runtime Agent
lookups are supplied explicitly so the application service remains reusable.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ahub.agent_address import is_agent_address, make_agent_address
from ahub.services.agent_mail import AgentMailService


TenantResolver = Callable[[Request], Optional[str]]
ActorResolver = Callable[[Request], Optional[str]]
AgentLookup = Callable[[str], Any]
AgentList = Callable[[], Iterable[Any]]
OwnerLookup = Callable[[str], Awaitable[Optional[str]]]


class SendAgentMailSchema(BaseModel):
    to: str
    subject: Any = None
    body: str
    metadata: Any = None


def _agent_address(agent: Any) -> str:
    metadata = getattr(agent, "metadata", None) or {}
    if isinstance(metadata, dict):
        value = str(metadata.get("address") or metadata.get("agentAddress") or "").strip()
        if value:
            return value
    return make_agent_address(getattr(agent, "name", "") or getattr(agent, "id", ""))


def create_router(
    tenant_for_request: TenantResolver,
    actor_for_request: ActorResolver,
    find_agent: AgentLookup,
    all_agents: AgentList,
    owner_for_agent: OwnerLookup,
    service: AgentMailService,
) -> APIRouter:
    router = APIRouter()

    async def owned_agent(agent_id: str, request: Request) -> tuple[Any, Optional[str]]:
        tenant_id = tenant_for_request(request)
        agent = find_agent(agent_id)
        if agent is None:
            return None, tenant_id
        owner = await owner_for_agent(agent_id)
        # Local/dev has a shared roster and intentionally keeps the legacy
        # unowned behavior. Hosted tenants must have an explicit ownership
        # record; otherwise a legacy Agent would become visible cross-tenant.
        if tenant_id is not None and owner != tenant_id:
            return None, tenant_id
        return agent, tenant_id

    def recipient(value: str) -> tuple[Any, str]:
        raw = str(value or "").strip()
        if not raw:
            return None, ""
        agent = find_agent(raw)
        if agent is not None:
            return agent, _agent_address(agent)
        normalized = raw.lower()
        for candidate in all_agents():
            if _agent_address(candidate).lower() == normalized:
                return candidate, _agent_address(candidate)
            if str(getattr(candidate, "name", "")).lower() == normalized:
                return candidate, _agent_address(candidate)
        return None, normalized if is_agent_address(normalized) else raw

    @router.get("/api/agent-mail/{agent_id}/inbox")
    async def inbox(agent_id: str, request: Request, limit: int = 50):
        agent, tenant_id = await owned_agent(agent_id, request)
        if agent is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        address = _agent_address(agent)
        return {
            "success": True,
            "agentId": agent.id,
            "address": address,
            "mails": await service.inbox(tenant_id, address, max(1, min(int(limit or 50), 100))),
        }

    @router.get("/api/agent-mail/{agent_id}/unread-count")
    async def unread_count(agent_id: str, request: Request):
        agent, tenant_id = await owned_agent(agent_id, request)
        if agent is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        address = _agent_address(agent)
        return {
            "success": True,
            "agentId": agent.id,
            "address": address,
            "unreadCount": await service.unread_count(tenant_id, address),
        }

    @router.post("/api/agent-mail/send")
    async def send(payload: SendAgentMailSchema, request: Request):
        recipient_agent, recipient_address = recipient(payload.to)
        if recipient_agent is None:
            raise HTTPException(status_code=404, detail="Recipient not found")
        tenant_id = tenant_for_request(request)
        recipient_owner = await owner_for_agent(recipient_agent.id)
        if tenant_id is not None and recipient_owner != tenant_id:
            raise HTTPException(status_code=404, detail="Recipient not found")
        body = str(payload.body or "").strip()
        if not body:
            return {"success": False, "error": "邮件正文不能为空"}
        return await service.send(
            tenant_id,
            actor_id=actor_for_request(request),
            recipient_id=recipient_agent.id,
            recipient_address=recipient_address,
            subject=str(payload.subject or "").strip(),
            body=body,
            metadata=payload.metadata if isinstance(payload.metadata, dict) else {},
        )

    @router.post("/api/agent-mail/{mail_id}/view")
    async def mark_viewed(mail_id: str, request: Request):
        mail = await service.mark_viewed(tenant_for_request(request), mail_id)
        if mail is None:
            raise HTTPException(status_code=404, detail="Mail not found")
        return {"success": True, "mail": mail}

    @router.post("/api/agent-mail/{mail_id}/read")
    async def mark_read(mail_id: str, request: Request):
        return await mark_viewed(mail_id, request)

    @router.get("/api/agent-mail/jobs")
    async def list_jobs(request: Request, session_id: Optional[str] = None, limit: int = 50):
        from ahub.persistence import db_manager
        tenant_id = tenant_for_request(request)
        jobs = await db_manager.list_agent_mail_jobs(
            origin_session_id=session_id,
            owner_user_id=tenant_id,
            limit=limit,
        )
        return {"success": True, "jobs": jobs}

    @router.get("/api/agent-mail/jobs/{job_id}")
    async def get_job(job_id: str, request: Request):
        from ahub.persistence import db_manager
        job = await db_manager.get_agent_mail_job(job_id=job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return {"success": True, "job": job}

    return router
