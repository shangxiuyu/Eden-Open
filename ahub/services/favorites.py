"""Favorite snapshot construction and persistence application service."""

from __future__ import annotations

import asyncio
import base64
import io
import mimetypes
import os
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from PIL import Image, ImageOps

from ahub.principal import LOCAL_TENANT_ID
from ahub.share_refs import sanitize_share_ref
from ahub.favorite_summarizer import (
    infer_url_from_favorite,
    should_enrich_favorite,
    summarize_and_update_favorite,
)


FAVORITE_IMAGE_DATA_URL_LIMIT = 2_800_000
FAVORITE_IMAGE_MAX_DIMENSION = 1600
FAVORITES_CONTACT_NAME = "收藏"
_IMAGE_NAME_RE = re.compile(r"\.(png|jpe?g|gif|webp|bmp|svg|heic|heif|tiff?)$", re.I)

def _data_url_for_uploaded_file(file: Dict[str, Any]) -> str:
    mime = str(file.get("type") or "")
    content = str(file.get("content") or "")
    if not content:
        return ""
    if content.startswith("data:image/"):
        return content
    if str(file.get("encoding") or "").lower() == "base64" and mime.startswith("image/"):
        return f"data:{mime};base64,{content}"
    return ""


def _fit_favorite_image_snapshot(data_url: Any) -> str:
    """Keep a complete, browser-decodable favorite image under the DB limit.

    Never slice a base64 image string: doing so leaves a PNG/JPEG header that
    browsers can partially paint, which looks like a thin strip at the top of
    an otherwise empty preview. Oversized images are re-encoded as JPEG previews
    instead, preserving their full frame and aspect ratio.
    """
    snapshot = str(data_url or "")
    if not snapshot.startswith("data:image/"):
        return ""
    if len(snapshot) <= FAVORITE_IMAGE_DATA_URL_LIMIT:
        return snapshot
    try:
        header, encoded = snapshot.split(",", 1)
        if ";base64" not in header.lower():
            return ""
        raw = base64.b64decode(encoded + ("=" * (-len(encoded) % 4)))
        with Image.open(io.BytesIO(raw)) as source:
            image = ImageOps.exif_transpose(source)
            if image.mode in ("RGBA", "LA") or "transparency" in image.info:
                alpha = image.convert("RGBA")
                flattened = Image.new("RGB", alpha.size, "white")
                flattened.paste(alpha, mask=alpha.getchannel("A"))
                image = flattened
            else:
                image = image.convert("RGB")

            image.thumbnail(
                (FAVORITE_IMAGE_MAX_DIMENSION, FAVORITE_IMAGE_MAX_DIMENSION),
                Image.Resampling.LANCZOS,
            )
            # base64 adds ~33% overhead; check raw byte length to avoid encoding on every attempt
            raw_limit = int(FAVORITE_IMAGE_DATA_URL_LIMIT * 3 / 4)
            data_prefix_len = len("data:image/jpeg;base64,")
            while True:
                for quality in (86, 78, 70, 62):
                    output = io.BytesIO()
                    image.save(output, format="JPEG", quality=quality, optimize=True, progressive=True)
                    raw_bytes = output.getvalue()
                    # base64 length is predictable: ceil(n/3)*4
                    b64_len = -(-len(raw_bytes) * 4 // 3)
                    if data_prefix_len + b64_len <= FAVORITE_IMAGE_DATA_URL_LIMIT:
                        return f"data:image/jpeg;base64,{base64.b64encode(raw_bytes).decode('ascii')}"
                if min(image.size) <= 320:
                    break
                image = image.resize(
                    (max(1, int(image.width * 0.75)), max(1, int(image.height * 0.75))),
                    Image.Resampling.LANCZOS,
                )
    except Exception as e:
        print(f"[Favorite] Failed to compress image snapshot: {e}", flush=True)
    return ""


def _image_snapshot_from_attachment(attachment: Dict[str, Any]) -> str:
    """Create the self-contained image data URL used by favorite snapshots.

    Files sent to the 收藏 contact are persisted before the favorite row is
    created. Reading the persisted attachment here also covers clipboard uploads
    whose browser payload omitted an image MIME type.
    """
    if not isinstance(attachment, dict):
        return ""
    name = str(attachment.get("name") or attachment.get("path") or "")
    mime = str(attachment.get("mime") or "")
    kind = str(attachment.get("kind") or "")
    is_image = kind == "image" or mime.startswith("image/") or bool(_IMAGE_NAME_RE.search(name))
    path = str(attachment.get("path") or "")
    if not is_image or not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
        resolved_mime = mime or mimetypes.guess_type(name)[0] or "image/png"
        # Build data URL directly from raw bytes — avoids base64-encode then decode round-trip
        snapshot = f"data:{resolved_mime};base64,{base64.b64encode(raw).decode('ascii')}"
        return _fit_favorite_image_snapshot(snapshot)
    except OSError as e:
        print(f"[Favorite] Failed to snapshot image attachment {name}: {e}", flush=True)
        return ""


def _favorite_payload_from_sink_message(
    msg_data: Dict[str, Any],
    session_id: str,
    attachments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    favorite = msg_data.get("favorite")
    if isinstance(favorite, dict) and isinstance(favorite.get("items"), list) and favorite.get("items"):
        return {
            "sessionId": session_id,
            "title": str(favorite.get("title") or "聊天记录")[:160],
            "kind": str(favorite.get("kind") or "chat")[:20],
            "summary": str(favorite.get("summary") or "")[:500] or None,
            "source": str(favorite.get("source") or FAVORITES_CONTACT_NAME)[:120],
            "tags": favorite.get("tags") if isinstance(favorite.get("tags"), list) else [],
            "url": str(favorite.get("url") or "")[:500] or None,
            "files": favorite.get("files") if isinstance(favorite.get("files"), list) else [],
            "items": favorite.get("items")[:50],
        }

    share = sanitize_share_ref(msg_data.get("share"))
    if share:
        title = share.get("title") or "分享"
        content_parts = [share.get("description") or "", share.get("url") or ""]
        return {
            "sessionId": session_id,
            "title": title,
            "kind": "link",
            "summary": share.get("description") or "",
            "source": share.get("sourceName") or "聊天分享",
            "url": share.get("url"),
            "items": [{
                "senderName": share.get("sourceName") or "聊天分享",
                "avatar": share.get("avatar") or "",
                "content": "\n".join([p for p in content_parts if p]).strip() or title,
                "timestamp": int(datetime.now().timestamp() * 1000),
                "isUser": False,
                "kind": "link",
                "title": title,
                "summary": share.get("description") or "",
                "source": share.get("sourceName") or "",
                "url": share.get("url") or "",
                "images": [share.get("coverImage")] if share.get("coverImage") else [],
            }],
        }

    raw_files = msg_data.get("files") if isinstance(msg_data.get("files"), list) else []
    saved_attachments = attachments if isinstance(attachments, list) else []
    file_items = []
    for index, file in enumerate(raw_files[:20]):
        if not isinstance(file, dict):
            continue
        name = str(file.get("name") or file.get("path") or "附件")[:120]
        text = str(file.get("content") or "")
        is_text = str(file.get("encoding") or "").lower() == "utf8"
        saved_attachment = saved_attachments[index] if index < len(saved_attachments) else {}
        image = _fit_favorite_image_snapshot(
            _data_url_for_uploaded_file(file) or _image_snapshot_from_attachment(saved_attachment)
        )
        is_image = bool(image)
        file_items.append({
            "senderName": "我",
            "avatar": "",
            "content": text[:20000] if is_text else ("" if is_image else name),
            "timestamp": int(datetime.now().timestamp() * 1000),
            "isUser": True,
            "kind": "image" if is_image else "file",
            "title": "" if is_image else name,
            "summary": text[:500] if is_text else ("" if is_image else name),
            "source": "图片" if is_image else "聊天",
            "files": [{
                "name": name,
                "path": str(file.get("path") or name)[:200],
                "content": image or (text[:2_800_000] if is_text else ""),
                "size": int(file.get("size") or 0),
                "type": str(file.get("type") or "")[:120],
                "encoding": "base64" if image else ("utf8" if is_text else str(file.get("encoding") or "")),
            }],
            "images": [image] if image else [],
        })

    text_content = str(msg_data.get("content") or "").strip()
    items = []
    if text_content:
        items.append({
            "senderName": "我",
            "avatar": "",
            "content": text_content[:20000],
            "timestamp": int(datetime.now().timestamp() * 1000),
            "isUser": True,
            "kind": "text",
            "summary": text_content[:500],
            "source": "聊天",
        })
    items.extend(file_items)
    image_only = bool(file_items) and not text_content and all(item.get("kind") == "image" for item in file_items)
    return {
        "sessionId": session_id,
        "title": "图片收藏" if image_only else (text_content[:40] if text_content else (file_items[0]["title"] if file_items else "聊天收藏")),
        "kind": "text" if text_content and not file_items else ("image" if image_only else "file" if file_items else "chat"),
        "summary": "" if image_only else None,
        "source": "图片" if image_only else FAVORITES_CONTACT_NAME,
        "tags": ["图片"] if image_only else [],
        "items": items,
    }


async def _save_favorite_payload(payload: Dict[str, Any], owner_user_id: Optional[str], favorites: Any) -> Dict[str, Any]:
    items = payload.get("items") if isinstance(payload.get("items"), list) else []
    clean_items = []
    for item in items[:50]:
        if not isinstance(item, dict):
            continue
        content = str(item.get("content") or "")[:20_000]
        images = []
        if isinstance(item.get("images"), list):
            for image in item["images"][:9]:
                snapshot = _fit_favorite_image_snapshot(image)
                if snapshot:
                    images.append(snapshot)
        files = []
        if isinstance(item.get("files"), list):
            for file in item["files"][:20]:
                if not isinstance(file, dict):
                    continue
                raw_content = str(file.get("content") or "")
                is_image = (
                    raw_content.startswith("data:image/")
                    or (
                        str(file.get("encoding") or "").lower() == "base64"
                        and str(file.get("type") or "").startswith("image/")
                    )
                )
                if is_image and raw_content and not raw_content.startswith("data:image/"):
                    raw_content = f"data:{str(file.get('type') or 'image/png')};base64,{raw_content}"
                file_content = _fit_favorite_image_snapshot(raw_content) if is_image else raw_content[:2_800_000]
                if is_image and not file_content:
                    continue
                files.append({
                    "name": str(file.get("name") or "")[:120],
                    "path": str(file.get("path") or "")[:200],
                    "content": file_content,
                    "size": int(file.get("size") or 0),
                    "type": str(file.get("type") or "")[:120],
                    "encoding": str(file.get("encoding") or "")[:20],
                })
        fallback = str(item.get("title") or item.get("summary") or item.get("source") or "")[:20_000]
        if not content.strip() and not images and not files and not fallback:
            continue
        avatar = str(item.get("avatar") or "")
        clean_items.append({
            **item,
            "senderName": str(item.get("senderName") or "")[:100],
            "avatar": avatar[:262144] if avatar.startswith("data:") else avatar[:300],
            "content": content or fallback,
            "images": images,
            "files": files,
            "title": str(item.get("title") or "")[:120],
            "summary": str(item.get("summary") or "")[:500],
            "source": str(item.get("source") or "")[:120],
            "url": str(item.get("url") or "")[:500],
            "tags": [str(tag)[:40] for tag in (item.get("tags") or []) if str(tag).strip()] if isinstance(item.get("tags"), list) else [],
        })
    if not clean_items:
        return {"success": False, "error": "no non-empty items"}
    title = str(payload.get("title") or "").strip() or "聊天收藏"
    fav_id = str(uuid.uuid4())
    await favorites.create(
        owner_user_id or LOCAL_TENANT_ID,
        fav_id,
        title[:160],
        clean_items[:50],
        session_id=payload.get("sessionId"),
        kind=str(payload.get("kind") or "chat")[:20],
        summary=(str(payload.get("summary") or "").strip() or None),
        source=(str(payload.get("source") or "").strip() or None),
        tags=[str(t).strip()[:40] for t in (payload.get("tags") or []) if str(t).strip()] if isinstance(payload.get("tags"), list) else [],
        url=(str(payload.get("url") or "").strip() or None),
        files=payload.get("files") if isinstance(payload.get("files"), list) else [],
    )
    return {"success": True, "id": fav_id, "title": title[:160]}



fit_favorite_image_snapshot = _fit_favorite_image_snapshot


class FavoriteApplicationService:
    def __init__(self, favorites: Any, hub: Any = None):
        self._favorites = favorites
        self._hub = hub

    async def create(self, payload: Dict[str, Any], tenant_id: str) -> Dict[str, Any]:
        items = payload.get("items") or []
        if not isinstance(items, list) or not items:
            items = []
        kind = str(payload.get("kind") or "chat").strip() or "chat"
        title = str(payload.get("title") or "").strip()
        summary = str(payload.get("summary") or "").strip() or None
        source = str(payload.get("source") or "").strip() or None
        url = str(payload.get("url") or "").strip() or None
        tags = payload.get("tags")
        tags = [str(t).strip()[:40] for t in tags if str(t).strip()] if isinstance(tags, list) else []
        raw_files = payload.get("files")
        clean_files = []
        if isinstance(raw_files, list):
            for file in raw_files[:20]:
                if not isinstance(file, dict):
                    continue
                name = str(file.get("name") or "")[:120]
                path = str(file.get("path") or "")[:200]
                content = str(file.get("content") or "")
                size = int(file.get("size") or 0)
                ftype = str(file.get("type") or "")[:120]
                encoding = str(file.get("encoding") or "").strip() or None
                if not name and not content:
                    continue
                is_image = (
                    content.startswith("data:image/")
                    or (str(encoding or "").lower() == "base64" and ftype.startswith("image/"))
                    or (bool(_IMAGE_NAME_RE.search(name)) and str(encoding or "").lower() == "base64")
                )
                if is_image and content and not content.startswith("data:image/"):
                    content = f"data:{ftype or 'image/png'};base64,{content}"
                content = fit_favorite_image_snapshot(content) if is_image else content[:2_800_000]
                if is_image and not content:
                    continue
                clean_files.append({
                    "name": name,
                    "path": path,
                    "content": content,
                    "size": size,
                    "type": ftype,
                    "encoding": "base64" if is_image else encoding,
                })
        # Keep only the snapshot fields we render, with a sanity cap per item.
        clean_items = []
        for it in items:
            if not isinstance(it, dict):
                continue
            content = str(it.get("content") or "")[:20000]
            # 图片快照（收藏网页 AI 图文时用）：每张是 base64 data URL，落库为快照，
            # 收藏页在任意源都能渲染、不裂图。限每张 ~2.7MB、最多 9 张，防 DB 膨胀。
            images = []
            raw_images = it.get("images")
            if isinstance(raw_images, list):
                for im in raw_images[:9]:
                    snapshot = fit_favorite_image_snapshot(im)
                    if snapshot:
                        images.append(snapshot)
            # 允许只有文件名、只有图片、甚至纯空附加信息的收藏；
            # 若文本为空但有文件快照，下面会补一个内容占位，不再丢弃。
            if not content.strip() and not images:
                content = str(it.get("title") or it.get("summary") or it.get("source") or "").strip()[:20000]
            # Avatars may be emoji / short paths (/icons/x.png) or inline base64
            # data URLs (用户上传头像)。data URL 动辄数十 KB，300 截断会让 <img>
            # 渲染成裂图，故对 data: 放宽上限，其余维持短上限防滥用。
            avatar = str(it.get("avatar") or "")
            avatar = avatar[:262144] if avatar.startswith("data:") else avatar[:300]
            clean_items.append({
                "senderName": str(it.get("senderName") or "")[:100],
                "avatar": avatar,
                "content": content,
                "images": images,
                "files": clean_files,
                "bodySource": str(it.get("bodySource") or "text")[:20],
                "timestamp": it.get("timestamp"),
                "isUser": bool(it.get("isUser")),
                "kind": str(it.get("kind") or kind)[:20],
                "title": str(it.get("title") or "")[:120],
                "summary": str(it.get("summary") or "")[:500],
                "source": str(it.get("source") or "")[:120],
                "url": str(it.get("url") or "")[:500],
                "tags": [str(t)[:40] for t in (it.get("tags") or []) if str(t).strip()] if isinstance(it.get("tags"), list) else [],
            })
        # If the client did not send an explicit top-level URL but the title or an
        # item content is essentially a bare URL, treat it as a link so the page
        # can be fetched and summarized in the background.
        inferred_url = infer_url_from_favorite(url, title, clean_items)
        if inferred_url:
            url = inferred_url
    
        if not clean_items and (summary or source or url or tags or clean_files):
            clean_items = [{
                "senderName": source or (kind or "收藏"),
                "avatar": "",
                "content": summary or source or url or (clean_files[0]["name"] if clean_files else ""),
                "images": [],
                "files": clean_files,
                "bodySource": "attachment" if clean_files else "text",
                "timestamp": int(datetime.now().timestamp() * 1000),
                "isUser": False,
                "kind": kind,
                "title": title,
                "summary": summary or "",
                "source": source or "",
                "url": url or "",
                "tags": tags,
            }]
        if not clean_items:
            return {"success": False, "error": "no non-empty items"}
        session_id = payload.get("sessionId")
        if not title:
            names = []
            for it in clean_items:
                n = it["senderName"] or ("我" if it["isUser"] else "")
                if n and n not in names:
                    names.append(n)
            title = f"{'、'.join(names[:3])}的聊天记录" if names else "聊天记录"
        fav_id = str(uuid.uuid4())
        await self._favorites.create(
            tenant_id,
            fav_id,
            title,
            clean_items,
            session_id=session_id,
            kind=kind,
            summary=summary,
            source=source,
            tags=tags,
            url=url,
            files=clean_files,
        )
        # Enrich bare link favorites with an LLM-generated summary in the background.
        if should_enrich_favorite(kind, url, summary, clean_items):
            asyncio.create_task(
                summarize_and_update_favorite(
                    fav_id,
                    url,
                    title,
                    tenant_id,
                    self._hub,
                )
            )
    
        return {"success": True, "id": fav_id}


    @staticmethod
    def payload_from_sink_message(
        message: Dict[str, Any],
        session_id: str,
        attachments: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        return _favorite_payload_from_sink_message(message, session_id, attachments)

    async def save_payload(
        self, payload: Dict[str, Any], owner_user_id: Optional[str]
    ) -> Dict[str, Any]:
        return await _save_favorite_payload(payload, owner_user_id, self._favorites)
