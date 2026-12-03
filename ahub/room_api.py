"""HTTP boundary for tenant-authorized room deletion and transcripts."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Optional

from fastapi import APIRouter, Request


DeleteRoom = Callable[[str, Request], Awaitable[dict[str, Any]]]
GetTranscript = Callable[[str, Request], Awaitable[dict[str, Any]]]


def create_router(
    delete_room: DeleteRoom,
    get_transcript: Optional[GetTranscript] = None,
) -> APIRouter:
    router = APIRouter()

    @router.delete("/api/rooms/{room_id}")
    async def delete(room_id: str, request: Request):
        return await delete_room(room_id, request)

    if get_transcript is not None:
        @router.get("/api/rooms/{room_id}/transcript")
        async def transcript(room_id: str, request: Request):
            return await get_transcript(room_id, request)

    return router

