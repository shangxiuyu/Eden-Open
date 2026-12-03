"""HTTP boundary for tenant-authorized Agent deletion."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Request

DeleteAgent = Callable[[str, Request], Awaitable[dict[str, Any]]]

def create_router(delete_agent: DeleteAgent) -> APIRouter:
    router = APIRouter()

    @router.delete("/api/agents/{agent_id}")
    async def delete(agent_id: str, request: Request):
        return await delete_agent(agent_id, request)

    return router
