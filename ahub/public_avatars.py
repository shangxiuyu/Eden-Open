"""Public, non-sensitive profile avatar objects backed by ObjectStorage.

This is intentionally separate from chat attachments. Browser image requests
cannot attach an Authorization header, while chat uploads must stay private.
Only objects tagged with this exact internal marker can be read anonymously.
"""

from __future__ import annotations

import io
import os
from typing import Any, Optional
from PIL import Image, ImageOps
from sqlalchemy import select

from ahub.object_storage import create_upload
from ahub.persistence import UploadObjectRecord, db_manager


PUBLIC_AVATAR_ROOM_ID = "__public_avatar__"
AVATAR_TARGET_SIZE = 256


def normalize_avatar_image(
    content: bytes, target_size: int = AVATAR_TARGET_SIZE
) -> tuple[bytes, str, str]:
    """Normalizes an avatar image:
    1. EXIF orientation correction
    2. Center-crop to 1:1 square
    3. Lanczos resize down to (target_size, target_size)
    4. Save as compact optimized PNG
    Returns: (compressed_bytes, mime_type, extension)
    """
    try:
        with Image.open(io.BytesIO(content)) as raw_img:
            img = ImageOps.exif_transpose(raw_img)
            w, h = img.size
            if w != h:
                min_dim = min(w, h)
                left = (w - min_dim) // 2
                top = (h - min_dim) // 2
                img = img.crop((left, top, left + min_dim, top + min_dim))

            if img.width > target_size or img.height > target_size:
                img = img.resize((target_size, target_size), Image.Resampling.LANCZOS)

            output = io.BytesIO()
            img.save(output, format="PNG", optimize=True, compress_level=9)
            return output.getvalue(), "image/png", ".png"
    except Exception:
        return content, "image/png", ".png"


async def create_public_avatar(
    *, tenant_id: str, name: str, mime_type: str, content: bytes, storage: Any
) -> dict[str, Any]:
    content, mime_type, ext = normalize_avatar_image(content)
    base_name = os.path.splitext(name)[0] or "avatar"
    name = f"{base_name}{ext}"
    return await create_upload(
        tenant_id=tenant_id,
        room_id=PUBLIC_AVATAR_ROOM_ID,
        name=name,
        mime_type=mime_type,
        content=content,
        storage=storage,
    )


async def get_public_avatar(object_id: str) -> Optional[UploadObjectRecord]:
    """Fetch only a deliberately-public profile image, never a chat upload."""
    async with db_manager.async_session() as session:
        return await session.scalar(
            select(UploadObjectRecord)
            .where(UploadObjectRecord.id == str(object_id))
            .where(UploadObjectRecord.room_id == PUBLIC_AVATAR_ROOM_ID)
        )
