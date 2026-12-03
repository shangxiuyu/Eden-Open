"""Object storage port and local tenant-scoped implementation."""

from __future__ import annotations

import hashlib
import os
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from sqlalchemy import select
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from ahub.persistence import UploadObjectRecord, db_manager


class LocalObjectStorage:
    def __init__(self, root: str):
        self.root = Path(root).resolve()

    def _target(self, object_key: str) -> Path:
        target = (self.root / str(object_key)).resolve()
        try:
            target.relative_to(self.root)
        except ValueError as exc:
            raise ValueError("object key escapes storage root") from exc
        return target

    def put(self, object_key: str, content: bytes) -> str:
        target = self._target(object_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return str(target)

    def get_path(self, object_key: str) -> Optional[str]:
        try:
            target = self._target(object_key)
        except ValueError:
            return None
        return str(target) if target.is_file() else None

    def delete(self, object_key: str) -> None:
        try:
            target = self._target(object_key)
        except ValueError:
            return
        if target.is_file():
            target.unlink()


class S3ObjectStorage:
    """S3-compatible adapter loaded lazily so local installs need no SDK."""

    def __init__(self, bucket: str, *, prefix: str = "", client=None):
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.client = client

    def _key(self, object_key: str) -> str:
        return f"{self.prefix}/{object_key}" if self.prefix else object_key

    def put(self, object_key: str, content: bytes, *, content_type: str = "application/octet-stream") -> str:
        client = self.client
        if client is None:
            import boto3
            client = boto3.client("s3")
        client.put_object(Bucket=self.bucket, Key=self._key(object_key), Body=content, ContentType=content_type)
        return self._key(object_key)

    def get_path(self, object_key: str) -> str:
        # Hosted callers should stream/sign through the provider, never expose a
        # local filesystem path.
        return self._key(object_key)

    def get_stream(self, object_key: str):
        client = self.client
        if client is None:
            import boto3
            client = boto3.client("s3")
        return client.get_object(Bucket=self.bucket, Key=self._key(object_key))["Body"]

    def delete(self, object_key: str) -> None:
        client = self.client
        if client is None:
            import boto3
            client = boto3.client("s3")
        client.delete_object(Bucket=self.bucket, Key=self._key(object_key))


async def create_upload(
    *, tenant_id: str, room_id: Optional[str], name: str, mime_type: str,
    content: bytes, storage,
) -> dict:
    object_id = str(uuid.uuid4())
    object_key = f"objects/{object_id}"
    try:
        storage.put(object_key, content, content_type=mime_type) if isinstance(storage, S3ObjectStorage) else storage.put(object_key, content)
        record = UploadObjectRecord(
            id=object_id, tenant_id=tenant_id, room_id=room_id, object_key=object_key,
            original_name=name[:255], mime_type=mime_type[:255],
            content_hash=hashlib.sha256(content).hexdigest(), size_bytes=len(content),
            created_at=datetime.now(),
        )
        async with db_manager.async_session() as session:
            async with session.begin():
                session.add(record)
    except Exception:
        # Do not leave a storage object behind when the database insert fails.
        try:
            delete = getattr(storage, "delete", None)
            if callable(delete):
                delete(object_key)
        except Exception:
            pass
        raise
    return {
        "id": record.id, "name": record.original_name, "mime": record.mime_type,
        "size": record.size_bytes, "path": storage.get_path(record.object_key),
    }


async def get_upload(tenant_id: str, object_id: str) -> Optional[UploadObjectRecord]:
    async with db_manager.async_session() as session:
        return await session.scalar(select(UploadObjectRecord).where(
            UploadObjectRecord.id == str(object_id),
            UploadObjectRecord.tenant_id == str(tenant_id),
        ))


async def delete_upload(tenant_id: str, object_id: str, storage=None) -> bool:
    """Delete one tenant-owned upload record and its backing object."""
    async with db_manager.async_session() as session:
        async with session.begin():
            record = await session.scalar(select(UploadObjectRecord).where(
                UploadObjectRecord.id == str(object_id),
                UploadObjectRecord.tenant_id == str(tenant_id),
            ))
            if record is None:
                return False
            if storage is None:
                # Import lazily to keep this module usable in migrations/tests.
                from ahub.services.uploads import default_upload_root
                storage = storage_from_environment(default_upload_root())
            delete = getattr(storage, "delete", None)
            if callable(delete):
                try:
                    delete(record.object_key)
                except Exception:
                    # Remove the DB row only after a best-effort object delete;
                    # callers can retry cleanup if the provider is unavailable.
                    raise
            await session.delete(record)
            return True


def storage_from_environment(local_root: str):
    """Select the explicit hosted S3 adapter or the local filesystem adapter."""
    from ahub.security import is_local_dev_mode
    if is_local_dev_mode():
        return LocalObjectStorage(local_root)
    bucket = os.environ.get("AHUB_OBJECT_STORAGE_BUCKET", "").strip()
    if not bucket:
        raise RuntimeError("AHUB_OBJECT_STORAGE_BUCKET is required in hosted mode")
    return S3ObjectStorage(bucket, prefix=os.environ.get("AHUB_OBJECT_STORAGE_PREFIX", ""))


async def import_legacy_uploads(database_url: str, uploads_root: str, tenant_id: str, *, apply: bool = False) -> dict:
    """Explicitly copy legacy pathname uploads into opaque object records."""
    root = Path(uploads_root).resolve()
    if not root.is_dir():
        raise ValueError("uploads root does not exist")
    candidates = [
        path for path in root.rglob("*")
        if path.is_file() and "objects" not in path.relative_to(root).parts
    ]
    total_bytes = sum(path.stat().st_size for path in candidates)
    result = {"tenantId": tenant_id, "files": len(candidates), "bytes": total_bytes, "applied": apply}
    if not apply:
        return result
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as connection:
            user = await connection.execute(text("SELECT 1 FROM users WHERE id = :tenant_id"), {"tenant_id": tenant_id})
            if user.scalar_one_or_none() is None and tenant_id != "system":
                raise ValueError("tenant_id must be an existing user or system")
            for source in candidates:
                relative = source.relative_to(root)
                room_id = relative.parts[0] if len(relative.parts) > 1 and relative.parts[0] != "agent-avatars" else None
                object_id = str(uuid.uuid4())
                object_key = f"objects/{object_id}"
                target = root / object_key
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                content = target.read_bytes()
                mime = __import__("mimetypes").guess_type(source.name)[0] or "application/octet-stream"
                await connection.execute(text(
                    "INSERT INTO upload_objects (id, tenant_id, room_id, object_key, original_name, mime_type, content_hash, size_bytes, created_at) "
                    "VALUES (:id, :tenant_id, :room_id, :object_key, :original_name, :mime_type, :content_hash, :size_bytes, :created_at)"
                ), {
                    "id": object_id, "tenant_id": tenant_id, "room_id": room_id,
                    "object_key": object_key, "original_name": source.name, "mime_type": mime,
                    "content_hash": hashlib.sha256(content).hexdigest(), "size_bytes": len(content),
                    "created_at": datetime.now(),
                })
    finally:
        await engine.dispose()
    return result
