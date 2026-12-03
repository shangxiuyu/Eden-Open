"""HTTP boundary for local and hosted Agent creation."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ahub.security import CapabilityDenied, is_local_dev_mode
from ahub.repositories import TenantConflictError
from ahub.services.agent_creation import AgentCreationError, AgentCreationService


class CreateAgentSchema(BaseModel):
    agent_id: Any = None
    name: str
    type: str
    command: Any = None
    model: Any = None
    base_url: Any = None
    api_key: Any = None
    api_key_env: Any = None
    llm_config: Any = None
    provider: Any = None
    api_config: Any = None
    system_prompt: Any = None
    avatar: Any = None
    description: Any = None
    url: Any = None
    skills: Any = None
    transport: Any = None
    args: Any = None
    env: Any = None
    headers: Any = None
    startup_calls: Any = None
    metadata: Any = None
    raw_fallback: Any = None
    filesystem_policy: Any = None
    tool_policy: Any = None
    mcp_servers: Any = None
    skill_paths: Any = None
    max_turns: Any = None
    cwd: Any = None
    coding_provider: Any = None


TenantForRequest = Callable[[Request], Optional[str]]
FetchMetadata = Callable[[str], Awaitable[dict[str, str]]]
ValidateMcp = Callable[[dict[str, Any]], Awaitable[Optional[str]]]
SetOwner = Callable[[str, str], Awaitable[None]]
ScopeForUser = Callable[[Optional[str]], Optional[str]]


def create_router(
    service: AgentCreationService,
    tenant_for_request: TenantForRequest,
    fetch_metadata: FetchMetadata,
    validate_mcp: ValidateMcp,
    set_owner: SetOwner,
    scope_for_user: Optional[ScopeForUser] = None,
) -> APIRouter:
    router = APIRouter()

    @router.post("/api/agents")
    async def create_agent(payload: CreateAgentSchema, request: Request):
        raw = payload.dict(exclude_none=True)
        try:
            tenant_id = tenant_for_request(request)
            if is_local_dev_mode():
                effective_tenant = scope_for_user(tenant_id) if scope_for_user else tenant_id
                return await service.create_local(
                    raw,
                    fetch_metadata=fetch_metadata,
                    validate_mcp=validate_mcp,
                    set_owner=set_owner,
                    tenant_id=effective_tenant or tenant_id,
                )
            if not tenant_id:
                raise HTTPException(status_code=401, detail="Authentication required")
            return await service.create_hosted(tenant_id, raw)
        except CapabilityDenied as exc:
            raise HTTPException(status_code=403, detail="This Agent type is disabled in hosted mode") from exc
        except (ValueError, AgentCreationError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except TenantConflictError as exc:
            raise HTTPException(status_code=409, detail="agent id is already registered") from exc
        except HTTPException:
            raise
        except Exception as exc:
            import traceback
            print(f"[create_agent] Error: {exc}", flush=True)
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"Failed to create agent: {exc}") from exc

    return router
