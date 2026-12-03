"""HTTP API for read-only Harness community source discovery."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Optional

from fastapi import APIRouter, HTTPException, Request

from ahub.harness_community import HarnessCommunityService
from ahub.harness_community_sources import (
    HarnessCommunitySourceError,
    get_community_source,
)


CurrentUser = Callable[[Request], str]
Audit = Callable[..., Awaitable[None]]
AllowRefresh = Callable[[], bool]


def create_router(
    service: HarnessCommunityService,
    current_user: CurrentUser,
    audit: Audit,
    allow_refresh: AllowRefresh,
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/harness/community-sources")
    async def list_sources() -> dict[str, object]:
        return {"sources": await service.list_sources()}

    @router.get("/api/harness/community-candidates")
    async def list_candidates(
        source_id: Optional[str] = None,
        limit: int = 60,
        offset: int = 0,
    ) -> dict[str, object]:
        try:
            page = await service.list_candidates(
                source_id,
                limit=limit,
                offset=offset,
            )
        except HarnessCommunitySourceError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return page

    @router.post("/api/harness/community-sources/{source_id}/refresh")
    async def refresh_source(source_id: str, request: Request) -> dict[str, object]:
        if not allow_refresh():
            raise HTTPException(
                status_code=403,
                detail="Community source refresh is available only in local Eden mode",
            )
        try:
            get_community_source(source_id)
        except HarnessCommunitySourceError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        try:
            result = await service.refresh_source(source_id)
        except HarnessCommunitySourceError as error:
            await audit(
                "harness.community_source.refresh",
                "failure",
                actor_id=current_user(request),
                resource_type="harness_community_source",
                resource_id=source_id,
                metadata={"error": str(error)},
            )
            raise HTTPException(status_code=502, detail=str(error)) from error
        await audit(
            "harness.community_source.refresh",
            "success",
            actor_id=current_user(request),
            resource_type="harness_community_source",
            resource_id=source_id,
            metadata={"candidateCount": result["candidateCount"]},
        )
        return result

    return router
