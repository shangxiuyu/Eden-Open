"""Tenant-scoped read/delete boundary for saved favorites."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel


Tenant = Callable[[Request], str]
ListFavorites = Callable[[str], Awaitable[list[dict[str, Any]]]]
DeleteFavorite = Callable[[str, str], Awaitable[bool]]
UpdateFavorite = Callable[
    [str, str, Optional[str], Optional[list[dict[str, Any]]]],
    Awaitable[bool],
]


class FavoriteUpdatePayload(BaseModel):
    title: Optional[str] = None
    items: Optional[list[dict[str, Any]]] = None


def create_router(
    tenant_for_request: Tenant,
    list_favorites: ListFavorites,
    delete_favorite: DeleteFavorite,
    update_favorite: UpdateFavorite,
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/favorites")
    async def list_endpoint(request: Request):
        return await list_favorites(tenant_for_request(request))

    @router.delete("/api/favorites/{fav_id}")
    async def delete_endpoint(fav_id: str, request: Request):
        if not await delete_favorite(fav_id, tenant_for_request(request)):
            raise HTTPException(status_code=404, detail="Favorite not found")
        return {"success": True}

    @router.patch("/api/favorites/{fav_id}")
    async def update_endpoint(fav_id: str, payload: FavoriteUpdatePayload, request: Request):
        tenant = tenant_for_request(request)
        if not await update_favorite(fav_id, tenant, payload.title, payload.items):
            raise HTTPException(status_code=404, detail="Favorite not found")
        return {"success": True}

    return router
