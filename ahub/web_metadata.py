"""Pure web-agent metadata discovery helpers.

This module intentionally has no dependency on the FastAPI composition root.
The server keeps compatibility imports for callers that historically imported
these helpers from ``ahub.server``.
"""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

import aiohttp

from ahub.url_safety import MAX_REDIRECTS, UnsafeURL, public_connector, redirect_url, validate_http_url


class PageMetadataParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_title = False
        self.title_parts: List[str] = []
        self.meta: Dict[str, str] = {}
        self.icons: List[Tuple[str, str, str, str]] = []
        self.json_ld_parts: List[str] = []
        self.in_json_ld = False

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]):
        tag = tag.lower()
        attr_map = {
            (key or "").lower(): (value or "").strip()
            for key, value in attrs
        }
        if tag == "title":
            self.in_title = True
            return
        if tag == "script" and attr_map.get("type", "").lower() == "application/ld+json":
            self.in_json_ld = True
            return
        if tag == "meta":
            key = (attr_map.get("property") or attr_map.get("name") or "").lower()
            content = attr_map.get("content") or ""
            if key and content:
                self.meta[key] = content
            return
        if tag == "link":
            rel = attr_map.get("rel", "").lower()
            href = attr_map.get("href", "")
            if href and ("icon" in rel or "apple-touch-icon" in rel):
                self.icons.append((
                    href,
                    rel,
                    attr_map.get("sizes", "").lower(),
                    attr_map.get("type", "").lower(),
                ))

    def handle_endtag(self, tag: str):
        tag = tag.lower()
        if tag == "title":
            self.in_title = False
        if tag == "script":
            self.in_json_ld = False

    def handle_data(self, data: str):
        if self.in_title:
            self.title_parts.append(data)
        if self.in_json_ld:
            self.json_ld_parts.append(data)

    @property
    def title(self) -> str:
        return " ".join("".join(self.title_parts).split())

    @property
    def json_ld_name(self) -> str:
        raw = "".join(self.json_ld_parts).strip()
        if not raw:
            return ""
        try:
            data = json.loads(raw)
        except Exception:
            return ""
        candidates = data if isinstance(data, list) else [data]
        for item in candidates:
            if isinstance(item, dict) and item.get("name"):
                return str(item["name"]).strip()
        return ""

    @property
    def icon(self) -> str:
        if not self.icons:
            return ""

        def score(candidate: Tuple[str, str, str, str]) -> Tuple[int, int, int]:
            _, rel, sizes, _ = candidate
            largest = 0
            for value in sizes.split():
                match = re.fullmatch(r"(\d+)x(\d+)", value)
                if match:
                    largest = max(largest, int(match.group(1)) * int(match.group(2)))
            is_apple_touch = "apple-touch-icon" in rel
            if not largest and is_apple_touch:
                largest = max(largest, 180 * 180)
            return largest, int(is_apple_touch), self.icons.index(candidate)

        return max(self.icons, key=score)[0]


def normalize_web_url(raw_url: str) -> str:
    raw_url = (raw_url or "").strip()
    if not raw_url:
        raise ValueError("URL is required")
    if not re.match(r"^https?://", raw_url, re.I):
        raw_url = f"https://{raw_url}"
    parsed = urlparse(raw_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Only http(s) URLs are supported")
    return raw_url


def fallback_site_name(url: str) -> str:
    host = urlparse(url).hostname or url
    return host[4:] if host.startswith("www.") else host


def site_favicon_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "🌐"
    return f"{parsed.scheme}://{parsed.netloc}/favicon.ico"


def known_site_metadata(url: str) -> Dict[str, str]:
    host = (urlparse(url).hostname or "").lower()
    if host == "work.trae.ai":
        return {"name": "TRAE", "avatar": "https://work.trae.ai/favicon.ico"}
    if host == "aily.feishu.cn":
        return {"name": "Aily", "avatar": "https://aily.feishu.cn/favicon.ico"}
    if host in ("xyq.jianying.com", "xiaoyunque.jianying.com"):
        return {
            "name": "小云雀",
            "avatar": "https://p26-piu.byteimg.com/tos-cn-i-8jisjyls3a/6c764ca8350d46218d462fe23ea42072~tplv-8jisjyls3a-3:0:0:q75.png",
        }
    if host in ("notebook.google.com", "notebooklm.google.com"):
        return {
            "name": "NotebookLM",
            "avatar": "https://www.gstatic.com/tailwind/_/static/branding/v6/light_mode/favicon/apple-touch-icon.png",
        }
    return {}


def apply_known_web_metadata(name: str, avatar: str, metadata: Dict[str, Any]) -> Tuple[str, str]:
    url = str(metadata.get("url") or "")
    known = known_site_metadata(url)
    if not known:
        return name, avatar
    try:
        fallback_name = fallback_site_name(normalize_web_url(url))
    except ValueError:
        fallback_name = ""
    if name in ("", "自定义 Web Agent", fallback_name):
        name = known.get("name") or name
    if avatar in ("", "🌐") or avatar.endswith("/favicon.ico"):
        avatar = known.get("avatar") or avatar
    return name, avatar


async def fetch_url_metadata(raw_url: str) -> Dict[str, str]:
    url = normalize_web_url(raw_url)
    try:
        url = validate_http_url(url)
    except UnsafeURL as exc:
        # Do not return a client-loadable favicon URL for an unsafe target.
        print(f"[URLMetadata] Rejected unsafe URL {url}: {exc}", flush=True)
        return {"url": url, "name": fallback_site_name(url), "avatar": "🌐"}
    fallback_name = fallback_site_name(url)
    metadata = {"url": url, "name": fallback_name, "avatar": site_favicon_url(url)}
    metadata.update(known_site_metadata(url))
    try:
        timeout = aiohttp.ClientTimeout(total=8)
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }
        async with aiohttp.ClientSession(
            timeout=timeout,
            headers=headers,
            connector=public_connector(),
        ) as session:
            current_url = url
            for redirect_count in range(MAX_REDIRECTS + 1):
                next_url = None
                async with session.get(current_url, allow_redirects=False) as resp:
                    status = getattr(resp, "status", 200)
                    if status in {301, 302, 303, 307, 308}:
                        if redirect_count >= MAX_REDIRECTS:
                            raise UnsafeURL("Too many redirects")
                        next_url = redirect_url(
                            current_url,
                            resp.headers.get("Location", ""),
                        )
                    else:
                        resp.raise_for_status()
                        final_url = validate_http_url(str(getattr(resp, "url", current_url)))
                        content_type = resp.headers.get("Content-Type", "")
                        if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
                            metadata["url"] = final_url
                            return metadata
                        body = await resp.content.read(524288)
                        charset_match = re.search(r"charset=([^;\s]+)", content_type, re.I)
                        charset = charset_match.group(1).strip("\"'") if charset_match else "utf-8"
                        html = body.decode(charset, errors="ignore")
                        break
                if next_url is None:
                    raise UnsafeURL("Invalid redirect response")
                current_url = next_url
        parser = PageMetadataParser()
        parser.feed(html)
        title = (
            parser.meta.get("og:site_name") or parser.meta.get("application-name")
            or parser.json_ld_name or parser.meta.get("twitter:app:name:iphone")
            or parser.meta.get("og:title") or parser.title or fallback_name
        )
        icon = parser.icon
        metadata.update({
            "url": final_url,
            "name": str(title).strip()[:80] or fallback_name,
            "avatar": urljoin(final_url, icon) if icon else site_favicon_url(final_url),
        })
        metadata.update(known_site_metadata(final_url))
    except Exception as exc:
        print(f"[URLMetadata] Failed to parse {url}: {exc}", flush=True)
    return metadata


# Compatibility aliases for the old server-local helper names.
_PageMetadataParser = PageMetadataParser
_normalize_web_url = normalize_web_url
_fallback_site_name = fallback_site_name
_site_favicon_url = site_favicon_url
_favicon_service_url = site_favicon_url
_known_site_metadata = known_site_metadata
_apply_known_web_metadata = apply_known_web_metadata
_fetch_url_metadata = fetch_url_metadata
