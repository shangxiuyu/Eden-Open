"""Multimodal media localization helpers for Eden Moments.

Downloads or imports remote community images/videos (including hotlink-protected
WeChat / Bilibili / Jike / X / Xiaoyuzhou assets) and safe local temp captures
into Eden's UploadService (`/api/uploads/{id}`), so browsers render them cleanly
without 403 Referer blocks or expired external URLs.
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import mimetypes
import os
import re
import socket
import tempfile
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import aiohttp

from ahub.services.uploads import (
    MAX_UPLOAD_BYTES,
    _IMAGE_NAME_RE,
    _VIDEO_NAME_RE,
    get_uploads_root,
    save_uploaded_files,
)

_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

_PLACEHOLDER_HOSTS = frozenset({
    "example.com",
    "www.example.com",
    "example.org",
    "example.net",
    "localhost",
    "127.0.0.1",
    "0.0.0.0",
    "::1",
})

# Hosts known to enforce hotlink Referer checks or short-lived signed URLs.
_HOTLINK_PROTECTED_SUFFIXES = (
    "qpic.cn",
    "qlogo.cn",
    "weixin.qq.com",
    "hdslb.com",
    "biliimg.com",
    "bilivideo.com",
    "ruguoapp.com",
    "okjike.com",
    "xhscdn.com",
    "xyzcdn.net",
    "twimg.com",
    "opengraph.githubassets.com",
)


_TUN_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")


def _is_non_public_ip(ip_str: str, *, allow_tun_fake_ip: bool = False) -> bool:
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if allow_tun_fake_ip and ip_obj.version == 4 and ip_obj in _TUN_FAKE_IP_NET:
        return False
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def is_safe_public_http_url(url: str) -> bool:
    raw = str(url or "").strip()
    if not raw:
        return False
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    if parsed.username or parsed.password:
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host or host in _PLACEHOLDER_HOSTS or host.endswith(".local"):
        return False
    if _is_non_public_ip(host, allow_tun_fake_ip=False):
        return False
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        for info in infos:
            addr = info[4][0]
            if _is_non_public_ip(addr, allow_tun_fake_ip=True):
                return False
    except OSError:
        # DNS may be unavailable in restricted/offline test environments; let
        # literal-IP & hostname checks guard private targets without breaking tests.
        pass
    return True


def referer_for_url(url: str) -> Optional[str]:
    host = (urlparse(str(url or "")).hostname or "").lower()
    if not host:
        return None
    if host.endswith(("qpic.cn", "qlogo.cn", "weixin.qq.com")):
        return "https://mp.weixin.qq.com/"
    if host.endswith(("hdslb.com", "biliimg.com", "bilivideo.com", "bilibili.com")):
        return "https://www.bilibili.com/"
    if host.endswith(("ruguoapp.com", "okjike.com")):
        return "https://web.okjike.com/"
    if host.endswith(("xyzcdn.net", "xiaoyuzhoufm.com")):
        return "https://www.xiaoyuzhoufm.com/"
    if host.endswith(("xhscdn.com", "xiaohongshu.com")):
        return "https://www.xiaohongshu.com/"
    if host.endswith(("twimg.com", "x.com", "twitter.com")):
        return "https://x.com/"
    return None


def _requires_localization(url: str) -> bool:
    host = (urlparse(str(url or "")).hostname or "").lower()
    return any(host == s or host.endswith(f".{s}") for s in _HOTLINK_PROTECTED_SUFFIXES)


def _allowed_local_media_roots() -> tuple[str, ...]:
    roots = [
        tempfile.gettempdir(),
        "/tmp",
        str(Path.home() / ".agent-reach"),
        get_uploads_root(),
    ]
    return tuple(os.path.realpath(r) for r in roots if r)


def _resolve_allowed_local_file(raw_path: str) -> Optional[str]:
    text = str(raw_path or "").strip()
    if not text:
        return None
    if text.startswith("file://"):
        text = urlparse(text).path
    if not (text.startswith("/") or text.startswith("~/")):
        return None
    expanded = os.path.realpath(os.path.expanduser(text))
    if not os.path.isfile(expanded):
        return None
    for root in _allowed_local_media_roots():
        try:
            if os.path.commonpath([expanded, root]) == root:
                return expanded
        except ValueError:
            continue
    return None


def _infer_filename_and_mime(
    url: str,
    content_type: str,
    *,
    expected_kind: str = "image",
) -> tuple[str, str]:
    clean_ct = (content_type or "").split(";", 1)[0].strip().lower()
    parsed = urlparse(url)
    base = os.path.basename(parsed.path or "") or f"moment-{expected_kind}"
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base)[:64] or f"moment-{expected_kind}"

    if not clean_ct:
        guessed = mimetypes.guess_type(base)[0] or ""
        clean_ct = guessed.lower()
    if not clean_ct or clean_ct == "application/octet-stream":
        if expected_kind == "video" or _VIDEO_NAME_RE.search(base):
            clean_ct = "video/mp4"
        else:
            clean_ct = "image/jpeg"

    if not os.path.splitext(base)[1]:
        ext = mimetypes.guess_extension(clean_ct) or (
            ".mp4" if clean_ct.startswith("video/") else ".jpg"
        )
        if ext == ".jpe":
            ext = ".jpg"
        base = f"{base}{ext}"
    return base, clean_ct


async def _fetch_remote_bytes(url: str, *, timeout_seconds: float = 12.0) -> Optional[tuple[bytes, str, str]]:
    if not await asyncio.to_thread(is_safe_public_http_url, url):
        return None
    headers = {
        "User-Agent": _BROWSER_UA,
        "Accept": "image/avif,image/webp,image/apng,image/*,video/*,*/*;q=0.8",
    }
    referer = referer_for_url(url)
    if referer:
        headers["Referer"] = referer

    timeout = aiohttp.ClientTimeout(total=timeout_seconds)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, headers=headers, allow_redirects=True) as resp:
            if resp.status >= 400:
                return None
            final_url = str(resp.url)
            if final_url != url and not await asyncio.to_thread(is_safe_public_http_url, final_url):
                return None
            content_type = (resp.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            content_length = resp.headers.get("Content-Length")
            if content_length:
                try:
                    if int(content_length) > MAX_UPLOAD_BYTES:
                        return None
                except ValueError:
                    pass

            chunks = bytearray()
            async for chunk in resp.content.iter_chunked(64 * 1024):
                chunks.extend(chunk)
                if len(chunks) > MAX_UPLOAD_BYTES:
                    return None
            return bytes(chunks), content_type, final_url


async def localize_media_url(
    raw_url: str,
    *,
    owner_user_id: Optional[str] = None,
    expected_kind: str = "image",
    cache_all_images: bool = True,
) -> Optional[str]:
    """Normalize and, when helpful/needed, cache media into UploadService."""
    text = str(raw_url or "").strip()
    if not text:
        return None
    if text.startswith(("/api/uploads/", "/uploads/", "data:")):
        return text

    local_path = _resolve_allowed_local_file(text)
    if local_path:
        try:
            size = os.path.getsize(local_path)
            if size <= 0 or size > MAX_UPLOAD_BYTES:
                return None
            with open(local_path, "rb") as f:
                data = f.read()
            name = os.path.basename(local_path)
            mime = mimetypes.guess_type(name)[0] or (
                "video/mp4" if expected_kind == "video" or _VIDEO_NAME_RE.search(name) else "image/png"
            )
            saved = await save_uploaded_files(
                None,
                [{
                    "name": name,
                    "type": mime,
                    "encoding": "base64",
                    "content": base64.b64encode(data).decode("ascii"),
                }],
                tenant_id=owner_user_id,
            )
            return saved[0]["url"] if saved else None
        except Exception:
            return None

    parsed = urlparse(text)
    if parsed.scheme.lower() not in ("http", "https"):
        return None
    if not await asyncio.to_thread(is_safe_public_http_url, text):
        return None

    must_cache = _requires_localization(text)
    should_try_cache = (expected_kind == "image" and cache_all_images) or must_cache
    if not should_try_cache:
        return text

    try:
        fetched = await _fetch_remote_bytes(text)
    except Exception:
        fetched = None

    if not fetched:
        return None if must_cache else text

    data, content_type, final_url = fetched
    min_bytes = 256 if expected_kind == "image" else 1024
    if len(data) < min_bytes:
        return None

    # Reject HTML / JSON error payloads disguised under image/video URLs.
    if content_type.startswith(("text/html", "application/json", "text/plain")):
        return None
    if expected_kind == "image" and content_type and not (
        content_type.startswith("image/") or content_type == "application/octet-stream"
    ):
        return None
    if expected_kind == "video" and content_type and not (
        content_type.startswith("video/") or content_type == "application/octet-stream"
    ):
        return None

    name, mime = _infer_filename_and_mime(final_url, content_type, expected_kind=expected_kind)
    if expected_kind == "image" and not (mime.startswith("image/") or _IMAGE_NAME_RE.search(name)):
        return None if must_cache else text
    if expected_kind == "video" and not (mime.startswith("video/") or _VIDEO_NAME_RE.search(name)):
        return None if must_cache else text

    try:
        saved = await save_uploaded_files(
            None,
            [{
                "name": name,
                "type": mime,
                "encoding": "base64",
                "content": base64.b64encode(data).decode("ascii"),
            }],
            tenant_id=owner_user_id,
        )
        if saved and saved[0].get("url"):
            return saved[0]["url"]
    except Exception:
        pass
    return None if must_cache else text


async def localize_moment_media(
    images: Optional[list[str]] = None,
    videos: Optional[list[str]] = None,
    card: Optional[dict[str, Any]] = None,
    *,
    owner_user_id: Optional[str] = None,
) -> tuple[list[str], list[str], Optional[dict[str, Any]]]:
    """Localize images, videos, and optional card.cover in parallel."""
    sem = asyncio.Semaphore(4)

    async def _guard(url: str, kind: str) -> Optional[str]:
        async with sem:
            return await localize_media_url(
                url,
                owner_user_id=owner_user_id,
                expected_kind=kind,
                cache_all_images=(kind == "image"),
            )

    raw_images = [str(u).strip() for u in (images or []) if str(u or "").strip()][:9]
    raw_videos = [str(u).strip() for u in (videos or []) if str(u or "").strip()][:3]

    img_tasks = [_guard(u, "image") for u in raw_images]
    vid_tasks = [_guard(u, "video") for u in raw_videos]

    next_card = dict(card) if isinstance(card, dict) else None
    cover_task = None
    if next_card and next_card.get("cover"):
        cover_task = _guard(str(next_card["cover"]).strip(), "image")

    localized_images = [
        res for res in await asyncio.gather(*img_tasks) if res
    ] if img_tasks else []
    localized_videos = [
        res for res in await asyncio.gather(*vid_tasks) if res
    ] if vid_tasks else []
    if cover_task is not None and next_card is not None:
        localized_cover = await cover_task
        if localized_cover:
            next_card["cover"] = localized_cover
        else:
            next_card.pop("cover", None)

    return localized_images, localized_videos, next_card
