"""Anonymous read surface for explicitly-public profile avatar objects."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, StreamingResponse

from ahub.object_storage import S3ObjectStorage, storage_from_environment
from ahub.public_avatars import get_public_avatar


def create_router(storage_root: Callable[[], str]) -> APIRouter:
    router = APIRouter()

    @router.get("/avatars/{object_id}")
    async def public_avatar(object_id: str):
        record = await get_public_avatar(object_id)
        if record is not None:
            storage = storage_from_environment(storage_root())
            if isinstance(storage, S3ObjectStorage):
                try:
                    stream = storage.get_stream(record.object_key)
                except Exception as exc:
                    raise HTTPException(status_code=404, detail="Avatar not found") from exc
                return StreamingResponse(
                    stream.iter_chunks(),
                    media_type=record.mime_type,
                    headers={"Cache-Control": "public, max-age=86400"},
                )
            path = storage.get_path(record.object_key)
            if not path:
                raise HTTPException(status_code=404, detail="Avatar not found")
            return FileResponse(path, media_type=record.mime_type, headers={"Cache-Control": "public, max-age=86400"})

        clean_name = os.path.basename(object_id)
        base_dir = os.path.dirname(__file__)
        for static_dir in [
            os.path.join(base_dir, "frontend/public/avatars"),
            os.path.join(base_dir, "frontend/dist/avatars"),
        ]:
            static_file = os.path.join(static_dir, clean_name)
            if os.path.isfile(static_file):
                return FileResponse(static_file, headers={"Cache-Control": "public, max-age=86400"})

        raise HTTPException(status_code=404, detail="Avatar not found")

    return router
