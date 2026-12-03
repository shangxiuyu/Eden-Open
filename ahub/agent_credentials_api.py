"""HTTP surface for the tenant-scoped remote Agent credential lifecycle.

The composition root supplies the in-memory Agent/Gateway hooks.  This module
owns HTTP validation and never reaches back into ``ahub.server``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request

from ahub.agent_credentials import issue_credential, list_credentials, revoke_credential


TenantResolver = Callable[[Request], Optional[str]]
AgentLookup = Callable[[str], Any]
OwnerLookup = Callable[[str], Awaitable[Optional[str]]]
DisconnectAgent = Callable[[str], Awaitable[None]]

_MIN_CREDENTIAL_TTL_SECONDS = 60
_MAX_CREDENTIAL_TTL_SECONDS = 31_536_000


def _credential_ttl(payload: Optional[dict[str, Any]]) -> Optional[int]:
    ttl = (payload or {}).get("ttlSeconds")
    if ttl is None:
        return None
    if isinstance(ttl, bool) or not isinstance(ttl, int):
        raise HTTPException(status_code=400, detail="ttlSeconds must be between 60 and 31536000")
    if not _MIN_CREDENTIAL_TTL_SECONDS <= ttl <= _MAX_CREDENTIAL_TTL_SECONDS:
        raise HTTPException(status_code=400, detail="ttlSeconds must be between 60 and 31536000")
    return ttl


def create_router(
    tenant_for_request: TenantResolver,
    find_agent: AgentLookup,
    owner_for_agent: OwnerLookup,
    disconnect_agent: DisconnectAgent,
) -> APIRouter:
    """Create the credential router with composition-root runtime dependencies."""
    router = APIRouter()

    async def owned_agent(agent_id: str, request: Request) -> tuple[Any, Optional[str]]:
        tenant_id = tenant_for_request(request)
        agent = find_agent(agent_id)
        owner = await owner_for_agent(agent_id)
        # Deliberately use the same not-found response for absent and foreign
        # resources so this API cannot be used for cross-tenant enumeration.
        if not tenant_id or agent is None or owner != tenant_id:
            return None, None
        return agent, tenant_id

    @router.post("/api/agents/{agent_id}/credentials")
    async def issue(agent_id: str, request: Request, payload: Optional[dict[str, Any]] = None):
        _agent, tenant_id = await owned_agent(agent_id, request)
        if not tenant_id:
            raise HTTPException(status_code=404, detail="Agent not found")
        body = payload or {}
        return await issue_credential(
            tenant_id,
            agent_id,
            name=str(body.get("name") or "default"),
            ttl_seconds=_credential_ttl(body),
        )

    @router.get("/api/agents/{agent_id}/credentials")
    async def list_for_agent(agent_id: str, request: Request):
        _agent, tenant_id = await owned_agent(agent_id, request)
        if not tenant_id:
            raise HTTPException(status_code=404, detail="Agent not found")
        return {"credentials": await list_credentials(tenant_id, agent_id)}

    @router.delete("/api/agents/{agent_id}/credentials/{credential_id}")
    async def revoke(agent_id: str, credential_id: str, request: Request):
        _agent, tenant_id = await owned_agent(agent_id, request)
        if not tenant_id:
            raise HTTPException(status_code=404, detail="Agent not found")
        if not await revoke_credential(tenant_id, credential_id):
            raise HTTPException(status_code=404, detail="Credential not found")
        await disconnect_agent(agent_id)
        return {"success": True}

    @router.post("/api/agents/{agent_id}/credentials/{credential_id}/rotate")
    async def rotate(agent_id: str, credential_id: str, request: Request, payload: Optional[dict[str, Any]] = None):
        _agent, tenant_id = await owned_agent(agent_id, request)
        if not tenant_id:
            raise HTTPException(status_code=404, detail="Agent not found")
        if not await revoke_credential(tenant_id, credential_id):
            raise HTTPException(status_code=404, detail="Credential not found")
        await disconnect_agent(agent_id)
        body = payload or {}
        return await issue_credential(
            tenant_id,
            agent_id,
            name=str(body.get("name") or "default"),
            ttl_seconds=_credential_ttl(body),
        )

    return router
