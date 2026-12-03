"""Shared upload application service used by HTTP and Agent message paths."""

from __future__ import annotations

import base64
import binascii
import mimetypes
import os
import re
from typing import Any, Optional

from ahub.object_storage import create_upload, delete_upload, storage_from_environment
from ahub.persistence import db_manager


MAX_UPLOAD_BYTES = 10 * 1024 * 1024
_IMAGE_NAME_RE = re.compile(r"\.(png|jpe?g|gif|webp|bmp|svg|heic|heif|tiff?)$", re.I)
_VIDEO_NAME_RE = re.compile(r"\.(mp4|webm|ogg|mov|m4v)$", re.I)
_ALLOWED_MIME_PREFIXES = ("image/", "video/", "text/")
_ALLOWED_MIME_TYPES = frozenset({"application/pdf", "application/json", "application/zip"})


class UploadBatchError(RuntimeError):
    """Raised when strict batch upload cannot persist every requested file."""

    def __init__(self, failures: list[dict[str, str]]):
        self.failures = failures
        names = ", ".join(item["name"] for item in failures if item.get("name"))
        detail = f": {names}" if names else ""
        super().__init__(f"附件上传失败{detail}")


def default_upload_root() -> str:
    return os.path.abspath(
        os.path.join(os.path.dirname(os.path.abspath(db_manager.db_path)) or ".", "uploads")
    )


class UploadService:
    def __init__(self, root: str, *, max_bytes: int = MAX_UPLOAD_BYTES):
        self.root = os.path.abspath(root)
        self.max_bytes = int(max_bytes)

    async def save(
        self,
        session_id: Optional[str],
        files: Optional[list[dict[str, Any]]],
        tenant_id: Optional[str] = None,
        *,
        strict: bool = False,
    ) -> list[dict[str, Any]]:
        attachments: list[dict[str, Any]] = []
        if not files:
            return attachments
        storage = storage_from_environment(self.root)
        tenant_id = tenant_id or "local-default"
        failures: list[dict[str, str]] = []

        for file in files:
            try:
                attachment = await self._save_one(
                    storage, tenant_id, session_id, file
                )
                attachments.append(attachment)
            except Exception as exc:
                name = os.path.basename(str(file.get("name") or "file"))
                failures.append({"name": name, "error": str(exc)})
                if not strict:
                    print(f"[Upload] Failed to save {name}: {exc}", flush=True)

        if failures and strict:
            await self._cleanup_batch(tenant_id, attachments, storage)
            raise UploadBatchError(failures)
        return attachments

    @staticmethod
    async def _cleanup_batch(
        tenant_id: str, attachments: list[dict[str, Any]], storage: Any
    ) -> None:
        for attachment in attachments:
            object_id = str(attachment.get("objectId") or "").strip()
            if not object_id:
                continue
            try:
                await delete_upload(tenant_id, object_id, storage=storage)
            except Exception as exc:
                # Keep the original upload error as the one visible to callers;
                # failed cleanup is logged and can be repaired by a later sweep.
                print(f"[Upload] Failed to clean up {object_id}: {exc}", flush=True)

    async def _save_one(
        self,
        storage: Any,
        tenant_id: str,
        session_id: Optional[str],
        file: dict[str, Any],
    ) -> dict[str, Any]:
        name = os.path.basename(file.get("name") or "file")
        mime = file.get("type") or mimetypes.guess_type(name)[0] or ""
        encoding = file.get("encoding") or "base64"
        raw = file.get("content") or ""
        is_image = mime.startswith("image/") or bool(_IMAGE_NAME_RE.search(name))
        is_video = not is_image and (mime.startswith("video/") or bool(_VIDEO_NAME_RE.search(name)))

        if encoding == "base64":
            encoded = raw if isinstance(raw, (str, bytes, bytearray)) else str(raw)
            # Reject oversized encoded payloads before decoding so a malicious
            # request cannot force a large temporary allocation.
            max_encoded = ((self.max_bytes + 2) // 3) * 4 + 4
            if len(encoded) > max_encoded:
                raise ValueError(f"upload exceeds {self.max_bytes} bytes")
            try:
                data = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError, TypeError) as exc:
                raise ValueError("invalid base64 upload") from exc
        else:
            data = str(raw).encode("utf-8")
        if len(data) > self.max_bytes:
            raise ValueError(f"upload exceeds {self.max_bytes} bytes")
        if is_image and not mime:
            mime = "image/png"
        elif is_video and not mime:
            mime = mimetypes.guess_type(name)[0] or "video/mp4"
        if mime and not (
            mime.startswith(_ALLOWED_MIME_PREFIXES) or mime in _ALLOWED_MIME_TYPES
        ):
            raise ValueError(f"unsupported upload MIME type: {mime}")
        if is_image and not os.path.splitext(name)[1]:
            name = f"{name}{mimetypes.guess_extension(mime) or '.png'}"
        elif is_video and not os.path.splitext(name)[1]:
            name = f"{name}{mimetypes.guess_extension(mime) or '.mp4'}"

        stored = await create_upload(
            tenant_id=tenant_id,
            room_id=session_id,
            name=name,
            mime_type=mime,
            content=data,
            storage=storage,
        )
        kind = (
            "image"
            if is_image
            else ("video" if is_video else ("text" if encoding == "utf8" else "file"))
        )
        attachment = {
            "name": name,
            "mime": mime,
            "kind": kind,
            "objectId": stored["id"],
            "path": stored.get("path"),
            "url": f"/api/uploads/{stored['id']}",
            "size": stored["size"],
        }
        if kind == "text" and len(data) <= 64 * 1024:
            attachment["text"] = data.decode("utf-8", errors="replace")
        return attachment


_default_upload_service: Optional[UploadService] = None


def _get_default_upload_service() -> UploadService:
    # Constructing `UploadService` eagerly at module import time (the former
    # `default_upload_service = UploadService(default_upload_root())`) called
    # `default_upload_root()` -> `db_manager.db_path` the moment anything
    # imported this module -- e.g. `server.py`'s top level -- forcing
    # `db_manager`'s lazily-configuring engine to lock onto its path before a
    # test fixture (or real startup env) gets to set AHUB_DB_PATH. Resolving
    # it lazily, on first real use, keeps import time free of that side effect.
    global _default_upload_service
    if _default_upload_service is None:
        root = default_upload_root()
        os.makedirs(root, exist_ok=True)
        _default_upload_service = UploadService(root)
    return _default_upload_service


def get_uploads_root() -> str:
    """Lazily resolve (and ensure on disk) the shared uploads root directory."""
    return _get_default_upload_service().root


async def save_uploaded_files(
    session_id: Optional[str],
    files: Optional[list[dict[str, Any]]],
    tenant_id: Optional[str] = None,
    *,
    strict: bool = False,
) -> list[dict[str, Any]]:
    return await _get_default_upload_service().save(
        session_id, files, tenant_id, strict=strict
    )


async def discard_uploaded_files(
    tenant_id: Optional[str], attachments: Optional[list[dict[str, Any]]]
) -> None:
    """Best-effort removal for attachments created before a later operation fails."""
    if not attachments:
        return
    resolved_tenant = tenant_id or "local-default"
    storage = storage_from_environment(default_upload_root())
    await UploadService._cleanup_batch(resolved_tenant, attachments, storage)
