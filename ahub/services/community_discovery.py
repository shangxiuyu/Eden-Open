"""Read-only external community discovery & media metadata extraction.

Unified read-only adapter layer so both native LLMAgents (including proactive
heartbeat curation) and interactive sessions can discover and inspect content from:
- GitHub (`gh` CLI / REST API)
- X / Twitter (`bird` CLI)
- YouTube (`yt-dlp`)
- Bilibili (`api.bilibili.com` / `yt-dlp`)
- 即刻 Jike (`jike_client.py`)
- 小宇宙 Xiaoyuzhou (`xyz_client.py`)
- 微信公众号 WeChat Official Accounts (`wechat_summary.py` + optional `miku_ai`)
- General Web (`search_web`, `mcporter` Exa, `r.jina.ai` / OpenGraph metadata)

Returns normalized JSON payloads containing real titles, summaries, canonical
source URLs, images, videos, and covers so Moments never fabricate links/media.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import shutil
import sys
from html import unescape
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, quote_plus, urlparse

import aiohttp
from bs4 import BeautifulSoup

from ahub.services.moment_media import is_safe_public_http_url

_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

_DEFAULT_TIMEOUT = 15.0

PLATFORM_ALIASES: Dict[str, str] = {
    "github": "github",
    "gh": "github",
    "x": "x",
    "twitter": "x",
    "推": "x",
    "推特": "x",
    "youtube": "youtube",
    "yt": "youtube",
    "油管": "youtube",
    "bilibili": "bilibili",
    "bili": "bilibili",
    "b站": "bilibili",
    "哔哩哔哩": "bilibili",
    "jike": "jike",
    "即刻": "jike",
    "xiaoyuzhou": "xiaoyuzhou",
    "xyz": "xiaoyuzhou",
    "小宇宙": "xiaoyuzhou",
    "podcast": "xiaoyuzhou",
    "播客": "xiaoyuzhou",
    "wechat": "wechat",
    "wx": "wechat",
    "mp": "wechat",
    "微信": "wechat",
    "公众号": "wechat",
    "微信公众号": "wechat",
    "web": "web",
    "网页": "web",
    "auto": "auto",
}

SUPPORTED_PLATFORMS = (
    "github",
    "x",
    "youtube",
    "bilibili",
    "jike",
    "xiaoyuzhou",
    "wechat",
    "web",
)

PLATFORM_LABELS: Dict[str, str] = {
    "github": "GitHub",
    "x": "X",
    "youtube": "YouTube",
    "bilibili": "B站",
    "jike": "即刻",
    "xiaoyuzhou": "小宇宙",
    "wechat": "微信公众号",
    "web": "全网",
}


def normalize_platform(platform: Optional[str]) -> str:
    raw = str(platform or "auto").strip().lower()
    return PLATFORM_ALIASES.get(raw, "auto")


def _clean_text(value: Any, max_len: int = 320) -> str:
    text = re.sub(r"<[^>]+>", "", str(value or ""))
    text = unescape(re.sub(r"\s+", " ", text)).strip()
    if max_len > 0 and len(text) > max_len:
        return text[: max_len - 1].rstrip() + "…"
    return text


def _normalize_https_url(url: Any) -> Optional[str]:
    text = str(url or "").strip()
    if not text:
        return None
    if text.startswith("//"):
        text = "https:" + text
    if not text.startswith(("http://", "https://")):
        return None
    return text


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _find_skill_file(*relative_candidates: str) -> Optional[Path]:
    bases = [
        _repo_root() / ".agents" / "skills",
        Path.home() / ".agents" / "skills",
    ]
    for base in bases:
        for rel in relative_candidates:
            candidate = base / rel
            if candidate.is_file():
                return candidate
    return None


def _load_python_module(name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(name, str(file_path))
    if not spec or not spec.loader:
        raise ImportError(f"Cannot load module from {file_path}")
    module = importlib.util.module_from_spec(spec)
    # Only pass dir temporarily on sys.path while loading module imports.
    parent_dir = str(file_path.parent)
    added = parent_dir not in sys.path
    if added:
        sys.path.insert(0, parent_dir)
    try:
        spec.loader.exec_module(module)
    finally:
        if added and parent_dir in sys.path:
            sys.path.remove(parent_dir)
    return module


async def _run_exec(
    cmd: List[str],
    *,
    timeout: float = _DEFAULT_TIMEOUT,
) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        return 124, "", f"command timed out after {timeout:.0f}s"
    return (
        proc.returncode or 0,
        stdout.decode("utf-8", errors="replace"),
        stderr.decode("utf-8", errors="replace"),
    )


async def _search_github(query: str, limit: int = 5) -> Dict[str, Any]:
    q = (query or "trending AI agent tools").strip()
    limit = max(1, min(int(limit or 5), 10))
    items: List[Dict[str, Any]] = []

    gh_bin = shutil.which("gh")
    if gh_bin:
        code, out, _err = await _run_exec(
            [
                gh_bin,
                "search",
                "repos",
                q,
                "--sort",
                "stars",
                "--limit",
                str(limit),
                "--json",
                "fullName,name,description,url,stargazersCount,language,owner",
            ],
            timeout=_DEFAULT_TIMEOUT,
        )
        if code == 0 and out.strip():
            try:
                rows = json.loads(out)
                for r in rows[:limit]:
                    full_name = str(r.get("fullName") or "").strip()
                    url = _normalize_https_url(r.get("url")) or (
                        f"https://github.com/{full_name}" if full_name else None
                    )
                    if not url:
                        continue
                    cover = f"https://opengraph.githubassets.com/1/{full_name}" if full_name else None
                    stars = r.get("stargazersCount") or 0
                    lang = r.get("language") or ""
                    desc = _clean_text(r.get("description") or "")
                    summary = " · ".join(
                        p for p in (f"★ {stars}" if stars else "", lang, desc) if p
                    )
                    items.append({
                        "platform": "github",
                        "platformLabel": "GitHub",
                        "title": full_name or r.get("name") or url,
                        "summary": summary,
                        "url": url,
                        "author": (r.get("owner") or {}).get("login") or "",
                        "cover": cover,
                        "images": [cover] if cover else [],
                        "videos": [],
                    })
            except Exception:
                items = []

    if not items:
        api_url = (
            f"https://api.github.com/search/repositories?q={quote_plus(q)}"
            f"&sort=stars&order=desc&per_page={limit}"
        )
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=_DEFAULT_TIMEOUT)) as session:
                async with session.get(
                    api_url,
                    headers={"Accept": "application/vnd.github+json", "User-Agent": _BROWSER_UA},
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        for r in (data.get("items") or [])[:limit]:
                            full_name = str(r.get("full_name") or "").strip()
                            url = _normalize_https_url(r.get("html_url"))
                            if not url:
                                continue
                            cover = f"https://opengraph.githubassets.com/1/{full_name}" if full_name else None
                            stars = r.get("stargazers_count") or 0
                            lang = r.get("language") or ""
                            desc = _clean_text(r.get("description") or "")
                            summary = " · ".join(
                                p for p in (f"★ {stars}" if stars else "", lang, desc) if p
                            )
                            items.append({
                                "platform": "github",
                                "platformLabel": "GitHub",
                                "title": full_name or url,
                                "summary": summary,
                                "url": url,
                                "author": (r.get("owner") or {}).get("login") or "",
                                "cover": cover,
                                "images": [cover] if cover else [],
                                "videos": [],
                            })
        except Exception as exc:
            return {"platform": "github", "items": [], "error": str(exc)}

    return {"platform": "github", "items": items}


def _extract_tweet_media(tweet: Dict[str, Any]) -> tuple[List[str], List[str]]:
    images: List[str] = []
    videos: List[str] = []

    def _add_img(u: Any) -> None:
        nu = _normalize_https_url(u)
        if nu and nu not in images:
            images.append(nu)

    def _add_vid(u: Any) -> None:
        nu = _normalize_https_url(u)
        if nu and nu not in videos:
            videos.append(nu)

    for entry in tweet.get("media") or []:
        if not isinstance(entry, dict):
            continue
        m_type = str(entry.get("type") or "").lower()
        if m_type in ("video", "animated_gif"):
            if entry.get("url"):
                _add_vid(entry["url"])
            for v in (entry.get("variants") or []):
                if isinstance(v, dict) and ".mp4" in str(v.get("url") or ""):
                    _add_vid(v["url"])
                    break
            _add_img(entry.get("previewUrl") or entry.get("thumbnailUrl") or entry.get("media_url_https"))
        else:
            _add_img(entry.get("url") or entry.get("media_url_https") or entry.get("previewUrl"))

    for photo in tweet.get("photos") or []:
        if isinstance(photo, dict):
            _add_img(photo.get("url"))
        elif isinstance(photo, str):
            _add_img(photo)

    if isinstance(tweet.get("video"), dict):
        vid = tweet["video"]
        _add_vid(vid.get("url"))
        _add_img(vid.get("poster") or vid.get("thumbnail"))

    return images[:9], videos[:3]


def _normalize_tweet_item(tweet: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(tweet, dict):
        return None
    author_obj = tweet.get("author") or tweet.get("user") or {}
    if isinstance(author_obj, dict):
        handle = author_obj.get("username") or author_obj.get("screen_name") or ""
        name = author_obj.get("name") or handle
    else:
        handle = ""
        name = str(author_obj or "")
    author = f"{name} (@{handle})" if handle and name and name != handle else (f"@{handle}" if handle else name)
    tid = tweet.get("id") or tweet.get("rest_id") or ""
    url = _normalize_https_url(tweet.get("url")) or (
        f"https://x.com/{handle or 'i'}/status/{tid}" if tid else None
    )
    if not url:
        return None
    text = _clean_text(tweet.get("text") or tweet.get("full_text") or "", 400)
    images, videos = _extract_tweet_media(tweet)
    return {
        "platform": "x",
        "platformLabel": "X",
        "title": f"{author or 'X 动态'} 的分享",
        "summary": text,
        "url": url,
        "author": author,
        "cover": images[0] if images else None,
        "images": images,
        "videos": videos,
    }


async def _search_x(query: str, limit: int = 5) -> Dict[str, Any]:
    bird_bin = shutil.which("bird")
    if not bird_bin:
        return {"platform": "x", "items": [], "error": "bird CLI 未安装"}
    q = (query or "AI").strip()
    limit = max(1, min(int(limit or 5), 10))
    if q.startswith("@"):
        cmd = [bird_bin, "user-tweets", q, "-n", str(limit), "--json"]
    else:
        cmd = [bird_bin, "search", q, "-n", str(limit), "--json"]

    code, out, err = await _run_exec(cmd, timeout=20.0)
    if code != 0 or not out.strip():
        return {
            "platform": "x",
            "items": [],
            "error": _clean_text(err or out or "X/Twitter 检索失败（可能需要先登录 Chrome/Firefox Cookie）", 200),
        }
    try:
        parsed = json.loads(out)
    except Exception:
        # Handle occasional trailing/leading status lines around JSON payload
        match = re.search(r"(\[.*\]|\{.*\})", out, re.DOTALL)
        if not match:
            return {"platform": "x", "items": [], "error": "bird 返回非 JSON 输出"}
        try:
            parsed = json.loads(match.group(1))
        except Exception as exc:
            return {"platform": "x", "items": [], "error": str(exc)}

    raw_tweets = parsed if isinstance(parsed, list) else (parsed.get("tweets") or [parsed])
    items = []
    for raw in raw_tweets[:limit]:
        normalized = _normalize_tweet_item(raw)
        if normalized:
            items.append(normalized)
    return {"platform": "x", "items": items}


async def _search_youtube(query: str, limit: int = 5) -> Dict[str, Any]:
    ytdlp = shutil.which("yt-dlp")
    if not ytdlp:
        return {"platform": "youtube", "items": [], "error": "yt-dlp 未安装"}
    q = (query or "AI demo").strip()
    limit = max(1, min(int(limit or 5), 8))
    code, out, err = await _run_exec(
        [
            ytdlp,
            "--dump-json",
            "--skip-download",
            "--no-warnings",
            "--flat-playlist",
            f"ytsearch{limit}:{q}",
        ],
        timeout=25.0,
    )
    if code != 0 and not out.strip():
        return {"platform": "youtube", "items": [], "error": _clean_text(err or "YouTube 检索失败", 200)}

    items: List[Dict[str, Any]] = []
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except Exception:
            continue
        vid_id = data.get("id") or ""
        url = _normalize_https_url(data.get("webpage_url") or data.get("url")) or (
            f"https://www.youtube.com/watch?v={vid_id}" if vid_id else None
        )
        if not url:
            continue
        thumbs = data.get("thumbnails") or []
        thumb = data.get("thumbnail") or (thumbs[-1].get("url") if thumbs and isinstance(thumbs[-1], dict) else None)
        thumb = _normalize_https_url(thumb)
        channel = data.get("channel") or data.get("uploader") or ""
        dur = data.get("duration_string") or ""
        desc = _clean_text(data.get("description") or "", 220)
        summary = " · ".join(p for p in (channel, dur, desc) if p)
        items.append({
            "platform": "youtube",
            "platformLabel": "YouTube",
            "title": _clean_text(data.get("title") or url, 160),
            "summary": summary,
            "url": url,
            "author": channel,
            "cover": thumb,
            "images": [thumb] if thumb else [],
            "videos": [],
        })
        if len(items) >= limit:
            break
    return {"platform": "youtube", "items": items}


async def _search_bilibili(query: str, limit: int = 5) -> Dict[str, Any]:
    q = (query or "AI").strip()
    limit = max(1, min(int(limit or 5), 10))
    search_url = (
        f"https://api.bilibili.com/x/web-interface/search/type"
        f"?search_type=video&keyword={quote_plus(q)}"
    )
    items: List[Dict[str, Any]] = []
    try:
        headers = {
            "User-Agent": _BROWSER_UA,
            "Referer": "https://search.bilibili.com/",
        }
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=_DEFAULT_TIMEOUT)) as session:
            async with session.get(search_url, headers=headers) as resp:
                if resp.status == 200:
                    payload = await resp.json()
                    rows = (payload.get("data") or {}).get("result") or []
                    for row in rows[:limit]:
                        bvid = str(row.get("bvid") or "").strip()
                        arcurl = _normalize_https_url(row.get("arcurl")) or (
                            f"https://www.bilibili.com/video/{bvid}" if bvid else None
                        )
                        if not arcurl:
                            continue
                        cover = _normalize_https_url(row.get("pic"))
                        author = _clean_text(row.get("author") or "", 60)
                        dur = str(row.get("duration") or "").strip()
                        desc = _clean_text(row.get("description") or "", 200)
                        summary = " · ".join(p for p in (f"UP主: {author}" if author else "", dur, desc) if p)
                        items.append({
                            "platform": "bilibili",
                            "platformLabel": "B站",
                            "title": _clean_text(row.get("title") or arcurl, 160),
                            "summary": summary,
                            "url": arcurl,
                            "author": author,
                            "cover": cover,
                            "images": [cover] if cover else [],
                            "videos": [],
                        })
    except Exception as exc:
        return {"platform": "bilibili", "items": [], "error": str(exc)}

    return {"platform": "bilibili", "items": items}


def _sync_search_jike(query: str, limit: int = 5) -> Dict[str, Any]:
    client_path = _find_skill_file("jike-ai/jike_client.py")
    if not client_path:
        return {"platform": "jike", "items": [], "error": "jike-ai 技能未安装"}
    try:
        mod = _load_python_module("_eden_jike_client", client_path)
        client = mod.JikeClient()
        q = (query or "").strip()
        raw_posts: List[Dict[str, Any]] = []
        if q.startswith("topic:"):
            topic_name = q.split(":", 1)[1].strip() or "AI探索站"
            raw_posts = client.get_topic_posts(topic_name, max_count=limit)
        elif q.startswith("@"):
            raw_posts = client.get_user_posts(q.lstrip("@"), max_count=limit)
        elif q and client.is_authenticated:
            res = client.search(q, limit=limit)
            raw_posts = res.get("posts") or []
        if not raw_posts:
            # 免登录兜底：拉取“AI探索站”或指定圈子并按关键词轻过滤
            topic_id = "AI探索站"
            raw_posts = client.get_topic_posts(topic_id, max_count=max(limit * 2, 10))
            if q:
                q_low = q.lower()
                matched = [
                    p for p in raw_posts
                    if q_low in str(p.get("content") or "").lower()
                ]
                raw_posts = matched or raw_posts[:limit]
        items: List[Dict[str, Any]] = []
        for p in raw_posts[:limit]:
            post_url = _normalize_https_url(p.get("url"))
            if not post_url:
                continue
            pics = [u for u in (_normalize_https_url(x) for x in (p.get("pictures") or [])) if u]
            video_info = p.get("video") if isinstance(p.get("video"), dict) else {}
            vid_url = _normalize_https_url(video_info.get("url"))
            thumb = _normalize_https_url(video_info.get("thumbnail"))
            if thumb and not pics:
                pics = [thumb]
            author_obj = p.get("author") if isinstance(p.get("author"), dict) else {}
            author = author_obj.get("screenName") or p.get("authorName") or "即友"
            topic_obj = p.get("topic") if isinstance(p.get("topic"), dict) else {}
            topic_name = topic_obj.get("content") or ""
            content = _clean_text(p.get("content") or "", 320)
            items.append({
                "platform": "jike",
                "platformLabel": f"即刻 · {topic_name}" if topic_name else "即刻",
                "title": f"{author} 的即刻动态",
                "summary": content,
                "url": post_url,
                "author": author,
                "cover": pics[0] if pics else None,
                "images": pics[:9],
                "videos": [vid_url] if vid_url else [],
            })
        return {"platform": "jike", "items": items}
    except Exception as exc:
        return {"platform": "jike", "items": [], "error": str(exc)}


async def _search_jike(query: str, limit: int = 5) -> Dict[str, Any]:
    return await asyncio.to_thread(_sync_search_jike, query, limit)


def _sync_search_xiaoyuzhou(query: str, limit: int = 5) -> Dict[str, Any]:
    client_path = _find_skill_file("jike-ai/xyz_client.py")
    if not client_path:
        return {"platform": "xiaoyuzhou", "items": [], "error": "小宇宙工具(xyz_client)未安装"}
    try:
        mod = _load_python_module("_eden_xyz_client", client_path)
        client = mod.XiaoyuzhouClient()
        q = (query or "AI 科技 播客").strip()
        rows = client.search(q, limit=limit) or []
        items: List[Dict[str, Any]] = []
        for row in rows[:limit]:
            eid = row.get("eid") or ""
            url = _normalize_https_url(row.get("url")) or (
                f"https://www.xiaoyuzhoufm.com/episode/{eid}" if eid else None
            )
            if not url:
                continue
            cover = _normalize_https_url(row.get("cover_url") or row.get("cover"))
            podcast_name = _clean_text(row.get("podcast_title") or row.get("podcast_name") or "", 80)
            title = _clean_text(row.get("title") or url, 160)
            dur = row.get("duration_str") or ""
            desc = _clean_text(row.get("description") or row.get("shownotes") or "", 220)
            summary = " · ".join(p for p in (podcast_name, dur, desc) if p)
            items.append({
                "platform": "xiaoyuzhou",
                "platformLabel": "小宇宙",
                "title": title,
                "summary": summary,
                "url": url,
                "author": podcast_name,
                "cover": cover,
                "images": [cover] if cover else [],
                "videos": [],
            })
        return {"platform": "xiaoyuzhou", "items": items}
    except Exception as exc:
        return {"platform": "xiaoyuzhou", "items": [], "error": str(exc)}


async def _search_xiaoyuzhou(query: str, limit: int = 5) -> Dict[str, Any]:
    return await asyncio.to_thread(_sync_search_xiaoyuzhou, query, limit)


async def _search_wechat(query: str, limit: int = 5) -> Dict[str, Any]:
    limit = max(1, min(int(limit or 5), 10))
    script = _find_skill_file("wechat-summary/wechat_summary.py")
    items: List[Dict[str, Any]] = []
    q = (query or "").strip()

    if script:
        fetch_limit = max(limit * 4, 20) if q else limit
        code, out, _err = await _run_exec(
            [sys.executable, str(script), "articles", "--limit", str(fetch_limit)],
            timeout=15.0,
        )
        if code == 0 and out.strip():
            try:
                data = json.loads(out)
                articles = data.get("articles") or []
                if q:
                    q_tokens = [tok.lower() for tok in q.split() if tok.strip()]
                    scored = []
                    for a in articles:
                        hay = " ".join(
                            str(a.get(k) or "") for k in ("title", "digest", "account", "author")
                        ).lower()
                        score = sum(1 for tok in q_tokens if tok in hay)
                        if score > 0:
                            scored.append((score, a))
                    scored.sort(key=lambda pair: pair[0], reverse=True)
                    articles = [pair[1] for pair in scored] or articles[:limit]
                for a in articles[:limit]:
                    url = _normalize_https_url(a.get("url"))
                    if not url:
                        continue
                    cover = _normalize_https_url(a.get("cover"))
                    account = _clean_text(a.get("account") or a.get("author") or "", 60)
                    digest = _clean_text(a.get("digest") or "", 240)
                    summary = " · ".join(p for p in (account, digest) if p)
                    items.append({
                        "platform": "wechat",
                        "platformLabel": f"公众号 · {account}" if account else "微信公众号",
                        "title": _clean_text(a.get("title") or url, 160),
                        "summary": summary,
                        "url": url,
                        "author": account,
                        "cover": cover,
                        "images": [cover] if cover else [],
                        "videos": [],
                    })
            except Exception:
                items = []

    if not items and q:
        try:
            from miku_ai import get_wexin_article

            rows = await get_wexin_article(q, limit)
            for a in (rows or [])[:limit]:
                url = _normalize_https_url(a.get("url"))
                if not url:
                    continue
                items.append({
                    "platform": "wechat",
                    "platformLabel": "微信公众号",
                    "title": _clean_text(a.get("title") or url, 160),
                    "summary": _clean_text(a.get("snippet") or a.get("source") or "", 220),
                    "url": url,
                    "author": _clean_text(a.get("source") or "", 60),
                    "cover": None,
                    "images": [],
                    "videos": [],
                })
        except Exception:
            pass

    return {"platform": "wechat", "items": items}


async def _search_web(query: str, limit: int = 5) -> Dict[str, Any]:
    q = (query or "").strip()
    if not q:
        return {"platform": "web", "items": []}
    limit = max(1, min(int(limit or 5), 10))
    items: List[Dict[str, Any]] = []
    try:
        from ahub.skills.crawler.tools import _sync_search

        results = await asyncio.to_thread(_sync_search, q)
        for r in (results or [])[:limit]:
            url = _normalize_https_url(r.get("href"))
            if not url:
                continue
            items.append({
                "platform": "web",
                "platformLabel": "全网",
                "title": _clean_text(r.get("title") or url, 160),
                "summary": _clean_text(r.get("body") or "", 240),
                "url": url,
                "author": urlparse(url).hostname or "",
                "cover": None,
                "images": [],
                "videos": [],
            })
    except Exception as exc:
        return {"platform": "web", "items": [], "error": str(exc)}
    return {"platform": "web", "items": items}


async def discover_community_content(
    platform: str = "auto",
    query: str = "",
    limit: int = 5,
) -> Dict[str, Any]:
    """Read-only search across external communities or auto-fanout."""
    norm_platform = normalize_platform(platform)
    limit = max(1, min(int(limit or 5), 10))

    if norm_platform == "github":
        return await _search_github(query, limit)
    if norm_platform == "x":
        return await _search_x(query, limit)
    if norm_platform == "youtube":
        return await _search_youtube(query, limit)
    if norm_platform == "bilibili":
        return await _search_bilibili(query, limit)
    if norm_platform == "jike":
        return await _search_jike(query, limit)
    if norm_platform == "xiaoyuzhou":
        return await _search_xiaoyuzhou(query, limit)
    if norm_platform == "wechat":
        return await _search_wechat(query, limit)
    if norm_platform == "web":
        return await _search_web(query, limit)

    # "auto": fan out across core communities concurrently (3 items per channel).
    per_limit = min(3, limit)
    tasks = [
        _search_github(query, per_limit),
        _search_jike(query, per_limit),
        _search_xiaoyuzhou(query, per_limit),
        _search_bilibili(query, per_limit),
        _search_wechat(query, per_limit),
        _search_x(query, per_limit),
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    merged: List[Dict[str, Any]] = []
    errors: Dict[str, str] = {}
    for res in results:
        if isinstance(res, Exception):
            continue
        plat = res.get("platform") or "unknown"
        if res.get("error"):
            errors[plat] = res["error"]
        for item in res.get("items") or []:
            merged.append(item)
    return {
        "platform": "auto",
        "query": query,
        "items": merged[: max(limit, 8)],
        "errors": errors,
    }


def _sync_inspect_jike_post(url: str) -> Dict[str, Any]:
    client_path = _find_skill_file("jike-ai/jike_client.py")
    if not client_path:
        return {"error": "jike-ai 未安装"}
    mod = _load_python_module("_eden_jike_client", client_path)
    client = mod.JikeClient()
    m = re.search(r"/(?:originalPosts?|reposts?)/([A-Za-z0-9]+)", url)
    if not m:
        return {"error": "无法解析即刻动态 ID"}
    post_type = "REPOST" if "repost" in url.lower() else "ORIGINAL_POST"
    post = client.get_post_detail(m.group(1), post_type=post_type)
    if not post:
        return {"error": "未找到即刻动态内容"}
    pics = [u for u in (_normalize_https_url(x) for x in (post.get("pictures") or [])) if u]
    v = post.get("video") if isinstance(post.get("video"), dict) else {}
    vid_url = _normalize_https_url(v.get("url"))
    thumb = _normalize_https_url(v.get("thumbnail"))
    if thumb and not pics:
        pics = [thumb]
    author = (post.get("author") or {}).get("screenName") or "即友"
    return {
        "platform": "jike",
        "platformLabel": "即刻",
        "title": f"{author} 的即刻动态",
        "summary": _clean_text(post.get("content") or "", 900),
        "url": post.get("url") or url,
        "author": author,
        "cover": pics[0] if pics else None,
        "images": pics[:9],
        "videos": [vid_url] if vid_url else [],
    }


def _sync_inspect_xiaoyuzhou_episode(url: str) -> Dict[str, Any]:
    client_path = _find_skill_file("jike-ai/xyz_client.py")
    if not client_path:
        return {"error": "小宇宙工具未安装"}
    mod = _load_python_module("_eden_xyz_client", client_path)
    client = mod.XiaoyuzhouClient()
    ep = client.get_episode(url)
    if not ep:
        return {"error": "未找到小宇宙单集"}
    cover = _normalize_https_url(ep.get("cover_url"))
    podcast_name = _clean_text(ep.get("podcast_title") or ep.get("podcast_name") or "", 80)
    shownotes = _clean_text(ep.get("shownotes") or ep.get("description") or "", 1000)
    return {
        "platform": "xiaoyuzhou",
        "platformLabel": "小宇宙",
        "title": _clean_text(ep.get("title") or url, 180),
        "summary": shownotes,
        "url": ep.get("url") or url,
        "author": podcast_name,
        "cover": cover,
        "images": [cover] if cover else [],
        "videos": [],
    }


async def inspect_external_url(url: str) -> Dict[str, Any]:
    """Read and extract title, summary, images, videos, and cover from a URL."""
    target = str(url or "").strip()
    if not target or not await asyncio.to_thread(is_safe_public_http_url, target):
        return {"error": "仅支持合法的公网 http/https 链接"}

    host = (urlparse(target).hostname or "").lower()

    # 1. WeChat Official Account article (filtered high-value images/videos)
    if "mp.weixin.qq.com" in host:
        script = _find_skill_file("wechat-summary/wechat_summary.py")
        if script:
            code, out, _ = await _run_exec(
                [sys.executable, str(script), "read-article", target],
                timeout=20.0,
            )
            if code == 0 and out.strip():
                try:
                    data = json.loads(out)
                    if data.get("success"):
                        media = data.get("media") or []
                        images = [
                            _normalize_https_url(m.get("url"))
                            for m in media
                            if isinstance(m, dict) and m.get("type") == "image"
                        ]
                        images = [u for u in images if u][:9]
                        videos = [
                            _normalize_https_url(m.get("url"))
                            for m in media
                            if isinstance(m, dict) and m.get("type") == "video"
                        ]
                        videos = [u for u in videos if u][:3]
                        return {
                            "platform": "wechat",
                            "platformLabel": "微信公众号",
                            "title": _clean_text(data.get("title") or target, 180),
                            "summary": _clean_text(data.get("content") or "", 1000),
                            "url": data.get("url") or target,
                            "author": _clean_text(data.get("author") or "", 80),
                            "cover": images[0] if images else None,
                            "images": images,
                            "videos": videos,
                        }
                except Exception:
                    pass

    # 2. Jike post
    if "okjike.com" in host:
        res = await asyncio.to_thread(_sync_inspect_jike_post, target)
        if not res.get("error"):
            return res

    # 3. Xiaoyuzhou episode
    if "xiaoyuzhoufm.com" in host and "/episode/" in target:
        res = await asyncio.to_thread(_sync_inspect_xiaoyuzhou_episode, target)
        if not res.get("error"):
            return res

    # 4. X / Twitter single status
    if host in ("x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"):
        bird_bin = shutil.which("bird")
        if bird_bin:
            code, out, _ = await _run_exec([bird_bin, "read", target, "--json"], timeout=15.0)
            if code == 0 and out.strip():
                try:
                    parsed = json.loads(out)
                    norm = _normalize_tweet_item(parsed)
                    if norm:
                        return norm
                except Exception:
                    pass

    # 5. YouTube / Bilibili via yt-dlp single URL metadata
    if any(dom in host for dom in ("youtube.com", "youtu.be", "bilibili.com", "b23.tv")):
        ytdlp = shutil.which("yt-dlp")
        if ytdlp:
            code, out, _ = await _run_exec(
                [ytdlp, "--dump-json", "--skip-download", "--no-warnings", target],
                timeout=20.0,
            )
            if code == 0 and out.strip():
                try:
                    meta = json.loads(out.splitlines()[0])
                    thumb = _normalize_https_url(meta.get("thumbnail"))
                    platform = "bilibili" if ("bilibili.com" in host or "b23.tv" in host) else "youtube"
                    return {
                        "platform": platform,
                        "platformLabel": PLATFORM_LABELS[platform],
                        "title": _clean_text(meta.get("title") or target, 180),
                        "summary": _clean_text(meta.get("description") or "", 700),
                        "url": _normalize_https_url(meta.get("webpage_url")) or target,
                        "author": _clean_text(meta.get("uploader") or meta.get("channel") or "", 80),
                        "cover": thumb,
                        "images": [thumb] if thumb else [],
                        "videos": [],
                    }
                except Exception:
                    pass

    # 6. GitHub repository URL
    gh_match = re.match(r"^https?://github\.com/([^/]+)/([^/#?]+)", target)
    if gh_match:
        owner, repo = gh_match.group(1), gh_match.group(2).removesuffix(".git")
        api_url = f"https://api.github.com/repos/{quote(owner)}/{quote(repo)}"
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=_DEFAULT_TIMEOUT)) as session:
                async with session.get(
                    api_url,
                    headers={"Accept": "application/vnd.github+json", "User-Agent": _BROWSER_UA},
                ) as resp:
                    if resp.status == 200:
                        r = await resp.json()
                        full_name = r.get("full_name") or f"{owner}/{repo}"
                        cover = f"https://opengraph.githubassets.com/1/{full_name}"
                        stars = r.get("stargazers_count") or 0
                        lang = r.get("language") or ""
                        desc = _clean_text(r.get("description") or "", 400)
                        return {
                            "platform": "github",
                            "platformLabel": "GitHub",
                            "title": full_name,
                            "summary": " · ".join(p for p in (f"★ {stars}", lang, desc) if p),
                            "url": f"https://github.com/{full_name}",
                            "author": owner,
                            "cover": cover,
                            "images": [cover],
                            "videos": [],
                        }
        except Exception:
            pass

    # 7. Generic HTML OpenGraph / Twitter Card + body text extraction
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=_DEFAULT_TIMEOUT)) as session:
            async with session.get(target, headers={"User-Agent": _BROWSER_UA}, allow_redirects=True) as resp:
                if resp.status >= 400:
                    return {"error": f"HTTP {resp.status}", "url": target}
                html_text = await resp.text(errors="replace")
                soup = BeautifulSoup(html_text[:300_000], "html.parser")

                def _meta(attr: str, key: str) -> str:
                    tag = soup.find("meta", attrs={attr: key})
                    return str(tag.get("content") or "").strip() if tag else ""

                title = (
                    _meta("property", "og:title")
                    or _meta("name", "twitter:title")
                    or (soup.title.get_text(strip=True) if soup.title else "")
                    or target
                )
                desc = (
                    _meta("property", "og:description")
                    or _meta("name", "description")
                    or _meta("name", "twitter:description")
                )
                if not desc:
                    paragraphs = [
                        p.get_text(" ", strip=True)
                        for p in soup.find_all("p")
                        if len(p.get_text(strip=True)) > 40
                    ]
                    desc = " ".join(paragraphs[:4])

                cover = _normalize_https_url(
                    _meta("property", "og:image") or _meta("name", "twitter:image")
                )
                og_video = _normalize_https_url(
                    _meta("property", "og:video:url") or _meta("property", "og:video")
                )
                videos = [og_video] if (og_video and re.search(r"\.(mp4|webm|mov)(\?|$)", og_video, re.I)) else []
                return {
                    "platform": "web",
                    "platformLabel": urlparse(str(resp.url)).hostname or "推荐链接",
                    "title": _clean_text(title, 180),
                    "summary": _clean_text(desc, 900),
                    "url": str(resp.url),
                    "author": _meta("name", "author") or urlparse(str(resp.url)).hostname or "",
                    "cover": cover,
                    "images": [cover] if cover else [],
                    "videos": videos,
                }
    except Exception as exc:
        return {"error": str(exc), "url": target}

