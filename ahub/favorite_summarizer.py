"""Background enrichment for Ahub favorites.

When a favorite is created from a bare URL (or is explicitly tagged as a link),
this module fetches the page, extracts readable text, and asks the configured
primary LLM to write a short summary. The summary (and optionally the page
title) is written back into the favorite record so the cards can show it as
metadata instead of the raw URL.
"""

import asyncio
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import aiohttp
from bs4 import BeautifulSoup

from ahub.persistence import db_manager
from ahub.providers.base import ProviderMessage
from ahub.url_safety import MAX_REDIRECTS, UnsafeURL, public_connector, redirect_url, validate_http_url

_MAX_CONTENT_LEN = 12000
_MAX_FETCH_BYTES = 1 * 1024 * 1024
_MAX_SUMMARY_LEN = 50
_MAX_TITLE_LEN = 30
_FETCH_TIMEOUT = aiohttp.ClientTimeout(total=20)

_LLM_MAX_TOKENS = 256
_LLM_TEMPERATURE = 0.3
_LLM_MAX_RETRIES = 3
_LLM_RETRY_DELAY_SECONDS = 1.0

def _truncate(text: str, max_len: int) -> str:
    """Trim *text* to *max_len* characters without breaking mid-sentence."""
    if not text:
        return ""
    if len(text) <= max_len:
        return text
    truncated = text[:max_len]
    for punct in "。！？；.!?;":
        idx = truncated.rfind(punct)
        if idx > max_len * 0.6:
            return truncated[: idx + 1] + "…"
    return truncated[:-1] + "…"


def _clean_summary(summary: str) -> Optional[str]:
    """Normalize raw LLM output: strip prefixes, collapse whitespace, etc."""
    if not summary:
        return None
    summary = str(summary).strip()
    # Collapse all whitespace to a single space.
    summary = re.sub(r"\s+", " ", summary)
    # Remove common Chinese/English prefixes.
    summary = re.sub(
        r"^(摘要|总结|概述|简评|提示|Summary|Note)\s*[:：]\s*",
        "",
        summary,
        flags=re.IGNORECASE,
    )
    # Remove leading markdown bullets.
    summary = re.sub(r"^[-*•]\s+", "", summary)
    # Remove surrounding quotes.
    summary = summary.strip("'\"")
    summary = summary.strip()
    if not summary:
        return None
    return summary


def _build_fallback_summary(
    page_title: Optional[str], description: Optional[str], text: Optional[str]
) -> Optional[str]:
    """Return a non-LLM fallback summary from page metadata or first paragraph."""
    if description and description.strip():
        return _truncate(description.strip(), _MAX_SUMMARY_LEN)
    if text:
        for line in text.splitlines():
            line = line.strip()
            if len(line) >= 20 and not line.lower().startswith("http"):
                return _truncate(line, _MAX_SUMMARY_LEN)
    if page_title and page_title.strip():
        return _truncate(page_title.strip(), _MAX_SUMMARY_LEN)
    return None

_HTMLISH_CONTENT_TYPES = (
    "text/html",
    "application/xhtml+xml",
    "application/xml",
)

_BINARY_FILE_EXTENSIONS = re.compile(
    r"\.(pdf|zip|tar|gz|mp3|mp4|avi|mov|jpg|jpeg|png|gif|webp|svg|exe|dmg|iso|rar|7z|docx?|xlsx?|pptx?)$",
    re.IGNORECASE,
)

_URL_RE = re.compile(r"https?://[^\s<>()]+", re.IGNORECASE)


def _is_http_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


def _is_binary_file_url(url: str) -> bool:
    path = urlparse(url).path
    if not path:
        return False
    return bool(_BINARY_FILE_EXTENSIONS.search(path.lower()))


async def fetch_page_text(url: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Fetch *url* and return (page_title, extracted_text) or (None, None).

    We strip scripts, nav, footers, and other boilerplate to give the LLM a
    clean text representation. Non-HTML or binary URLs are skipped.
    """
    if not _is_http_url(url) or _is_binary_file_url(url):
        return None, None, None

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    try:
        current_url = validate_http_url(url)
        async with aiohttp.ClientSession(
            timeout=_FETCH_TIMEOUT,
            headers=headers,
            connector=public_connector(),
        ) as session:
            for redirect_count in range(MAX_REDIRECTS + 1):
                next_url = None
                async with session.get(current_url, allow_redirects=False) as resp:
                    if resp.status in {301, 302, 303, 307, 308}:
                        if redirect_count >= MAX_REDIRECTS:
                            raise UnsafeURL("Too many redirects")
                        next_url = redirect_url(
                            current_url,
                            resp.headers.get("Location", ""),
                        )
                    else:
                        if resp.status != 200:
                            return None, None, None
                        content_type = resp.headers.get("Content-Type", "").lower()
                        if not any(ct in content_type for ct in _HTMLISH_CONTENT_TYPES):
                            return None, None, None
                        content_length = resp.headers.get("Content-Length")
                        try:
                            if content_length is not None and int(content_length) > _MAX_FETCH_BYTES:
                                return None, None, None
                        except (TypeError, ValueError):
                            pass
                        raw = await resp.content.read(_MAX_FETCH_BYTES + 1)
                        if len(raw) > _MAX_FETCH_BYTES:
                            return None, None, None
                        charset = getattr(resp, "charset", None) or "utf-8"
                        html = raw.decode(charset, errors="ignore")
                        break
                if next_url is None:
                    raise UnsafeURL("Invalid redirect response")
                current_url = next_url
    except Exception as e:
        print(f"[FavoriteSummarizer] fetch failed for {url}: {e}")
        return None, None, None

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup([
        "script", "style", "nav", "footer", "aside", "header", "noscript",
        "iframe", "svg", "canvas", "form", "button", "amp-img",
    ]):
        tag.decompose()

    title = None
    if soup.title and soup.title.string:
        title = soup.title.string.strip()
    if not title:
        meta_title = soup.find("meta", property="og:title") or soup.find(
            "meta", attrs={"name": "twitter:title"}
        )
        title = meta_title.get("content") if meta_title else None
    if title:
        title = title.strip()

    meta_desc = soup.find("meta", attrs={"name": "description"}) or soup.find(
        "meta", property="og:description"
    )
    description = meta_desc.get("content") if meta_desc else ""

    # Prefer main/article, then body; fall back to the whole document.
    main = soup.find("main") or soup.find("article") or soup.find("body")
    text = main.get_text(separator="\n", strip=True) if main else soup.get_text(separator="\n", strip=True)

    seen = set()
    lines = []
    for line in (l.strip() for l in text.splitlines()):
        if not line or len(line) < 3:
            continue
        lower = line.lower()
        if line in seen or lower in seen:
            continue
        seen.add(line)
        seen.add(lower)
        lines.append(line)
    text = "\n".join(lines)

    if description and description.strip() and description.strip() not in text[:500]:
        text = f"描述：{description.strip()}\n\n{text}"

    return title, text[:_MAX_CONTENT_LEN], description


async def llm_summarize_text(url: str, text: str, hub) -> Optional[str]:
    """Ask the primary LLM to summarize *text* from *url*.

    Retries transient failures and falls back to a sanitized, length-capped
    summary if the model returns unusable output.
    """
    provider = hub.get_provider("primary")
    if not provider:
        return None

    from ahub.llm_config import get_llm_config_manager
    llm_config = get_llm_config_manager().get_config()
    model = llm_config.model if llm_config and llm_config.model else "gpt-4o"

    prompt = (
        "请阅读下面的网页内容，并用 1-2 句话总结它。说明这个页面是什么、"
        "提供了什么信息或资源、以及它的核心要点。"
        "请直接输出摘要，不要加标题，不要加“摘要：”等前缀，不要使用 Markdown 列表。"
        f"保持简洁，不超过 {_MAX_SUMMARY_LEN} 字。\n\n"
        f"URL：{url}\n\n网页内容：\n{text}"
    )

    last_error: Optional[Exception] = None
    for attempt in range(1, _LLM_MAX_RETRIES + 1):
        try:
            result = await provider.chat(
                model=model,
                messages=[ProviderMessage(role="user", content=prompt)],
                max_tokens=_LLM_MAX_TOKENS,
                temperature=_LLM_TEMPERATURE,
            )
        except Exception as e:
            last_error = e
            print(f"[FavoriteSummarizer] LLM attempt {attempt}/{_LLM_MAX_RETRIES} failed for {url}: {e}")
            if attempt < _LLM_MAX_RETRIES:
                await asyncio.sleep(_LLM_RETRY_DELAY_SECONDS)
            continue

        content = getattr(result, "content", None)
        if not content and isinstance(result, dict):
            content = result.get("content")

        summary = _clean_summary(content)
        if summary:
            return _truncate(summary, _MAX_SUMMARY_LEN)

    if last_error:
        print(f"[FavoriteSummarizer] LLM failed after {_LLM_MAX_RETRIES} attempts for {url}: {last_error}")
    else:
        print(f"[FavoriteSummarizer] LLM returned empty summary for {url}")
    return None


async def summarize_and_update_favorite(
    fav_id: str,
    url: str,
    original_title: str,
    owner_user_id: Optional[str],
    hub,
) -> None:
    """Fetch *url*, summarize it, and persist the result on the favorite.

    If the LLM is unavailable or returns unusable output, a non-LLM fallback
    summary is built from the page meta description or first paragraph.
    """
    try:
        page_title, text, description = await fetch_page_text(url)
        if not text:
            return
        summary = await llm_summarize_text(url, text, hub)
        if not summary:
            summary = _build_fallback_summary(page_title, description, text)
        if not summary:
            return

        # If the user never gave a custom title (title is just the raw URL),
        # replace it with the fetched page title so cards look nicer.
        new_title = None
        if page_title and original_title:
            normalized_original = original_title.strip()
            normalized_url = url.strip()
            if normalized_original == normalized_url or normalized_original == normalized_url.rstrip("/"):
                new_title = _truncate(page_title, _MAX_TITLE_LEN)

        await db_manager.update_favorite_summary(
            fav_id,
            summary=summary,
            title=new_title,
            owner_user_id=owner_user_id,
        )
    except Exception as e:
        print(f"[FavoriteSummarizer] failed to enrich favorite {fav_id}: {e}")


async def backfill_favorite_summaries_for_user(
    owner_user_id: Optional[str],
    hub,
    limit: int = 200,
    delay_seconds: float = 1.0,
) -> int:
    """Backfill LLM summaries for existing link/URL favorites that lack one.

    Scans *limit* favorites newest-first, identifies those with a bare URL but
    no summary, and schedules a background task to enrich them. Returns the
    number of favorites queued.
    """
    favorites = await db_manager.get_favorites(
        owner_user_id=owner_user_id, limit=limit
    )
    candidates = []
    for fav in favorites:
        url = infer_url_from_favorite(
            fav.get("url"),
            fav.get("title") or "",
            fav.get("items") or [],
        )
        if should_enrich_favorite(
            fav.get("kind") or "chat",
            url,
            fav.get("summary"),
            fav.get("items") or [],
        ):
            candidates.append((fav, url))

    async def _run():
        for fav, url in candidates:
            try:
                await summarize_and_update_favorite(
                    fav["id"],
                    url,
                    fav.get("title") or "",
                    owner_user_id,
                    hub,
                )
            except Exception as e:
                print(f"[Backfill] skipped favorite {fav['id']}: {e}")
            if delay_seconds > 0:
                await asyncio.sleep(delay_seconds)
        print(f"[Backfill] finished {len(candidates)} favorites")

    asyncio.create_task(_run())
    return len(candidates)


def _candidate_is_bare_url(candidate: str) -> Optional[str]:
    """Return the URL if *candidate* is essentially just a single URL."""
    if not isinstance(candidate, str):
        return None
    m = _URL_RE.search(candidate)
    if not m:
        return None
    candidate_url = m.group(0)
    rest = candidate.strip().replace(candidate_url, "", 1).strip()
    # Allow a tiny bit of surrounding whitespace/punctuation.
    if len(rest) < 5:
        return candidate_url
    return None


def infer_url_from_favorite(
    url: Optional[str],
    title: str,
    clean_items: List[Dict[str, Any]],
) -> Optional[str]:
    """Return the best URL to summarize for a favorite payload.

    Prefers the explicit top-level URL, then falls back to a bare URL found in
    the title or item contents. This catches favorites created from global
    selections or forwarded messages that only contain a URL.
    """
    if url:
        return url
    for candidate in [title] + [it.get("content") for it in clean_items]:
        found = _candidate_is_bare_url(candidate)
        if found:
            return found
    return None


def should_enrich_favorite(
    kind: str,
    url: Optional[str],
    summary: Optional[str],
    clean_items: List[Dict[str, Any]],
) -> bool:
    """Return True if the favorite is a link/URL without an explicit summary."""
    if summary:
        return False
    if url:
        return True
    if kind == "link":
        return True
    return any(_candidate_is_bare_url(it.get("content")) for it in clean_items)
