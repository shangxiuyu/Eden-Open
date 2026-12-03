"""Read-only community source registry and inert Harness candidate parsers.

Community sources are discovery inputs only. Their payloads are normalized to
metadata and never become executable Eden, Cordis, browser, or package code.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx


MAX_SOURCE_BYTES = 2 * 1024 * 1024
_ALLOWED_SOURCE_HOSTS = frozenset({"github.com", "raw.githubusercontent.com"})
_ALLOWED_REPOSITORY_HOSTS = frozenset({"github.com", "www.github.com"})
_MARKDOWN_LINK_RE = re.compile(
    r"(?m)^\s*(?:[-*+]\s+|\d+\.\s+)"
    r"(?:\*\*)?\[([^\]]{1,160})\]\((https://github\.com/[^)\s]+)\)"
    r"(?:\*\*)?(?:\s*(?:[-:|]\s*)?(.{0,320}))?\s*$"
)


class HarnessCommunitySourceError(ValueError):
    """Raised when a community source cannot be safely read or parsed."""


@dataclass(frozen=True)
class HarnessCommunitySource:
    id: str
    name: str
    description: str
    kind: str
    catalog_url: str
    homepage_url: str
    warning: str

    def public_payload(self, candidate_count: int = 0, updated_at: str | None = None) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "kind": self.kind,
            "catalogUrl": self.catalog_url,
            "homepageUrl": self.homepage_url,
            "warning": self.warning,
            "candidateCount": candidate_count,
            "updatedAt": updated_at,
            "readOnly": True,
        }


_SOURCES: tuple[HarnessCommunitySource, ...] = (
    HarnessCommunitySource(
        id="dsh-market",
        name="dsh-market",
        description="DeepSeek Harness 社区插件市场的机器可读目录快照。",
        kind="json",
        catalog_url=(
            "https://raw.githubusercontent.com/dsh-market/dsh-market/"
            "main/data/registry-snapshot.json"
        ),
        homepage_url="https://github.com/dsh-market/dsh-market",
        warning="社区目录只用于发现候选；Eden 不会直接安装或执行其中的代码。",
    ),
    HarnessCommunitySource(
        id="awesome-dsh-plugin",
        name="awesome-dsh-plugin",
        description="DeepSeek Harness 社区插件的人工维护 Markdown 清单。",
        kind="markdown",
        catalog_url=(
            "https://raw.githubusercontent.com/awesome-dsh-plugin/awesome-dsh-plugin/"
            "main/README.md"
        ),
        homepage_url="https://github.com/awesome-dsh-plugin/awesome-dsh-plugin",
        warning="Markdown 清单不是安全审查结果；候选必须经过 Eden 审核。",
    ),
)
_SOURCES_BY_ID = {source.id: source for source in _SOURCES}


def community_sources() -> tuple[HarnessCommunitySource, ...]:
    return _SOURCES


def get_community_source(source_id: str) -> HarnessCommunitySource:
    source = _SOURCES_BY_ID.get(str(source_id or "").strip())
    if source is None:
        raise HarnessCommunitySourceError(f"Unknown Harness community source: {source_id}")
    return source


def _bounded_text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.strip().split())[:limit]


def _safe_repository_url(value: Any) -> str:
    candidate = _bounded_text(value, 500)
    parsed = urlparse(candidate)
    if parsed.scheme != "https" or parsed.hostname not in _ALLOWED_REPOSITORY_HOSTS:
        return ""
    return candidate


def _candidate(
    source: HarnessCommunitySource,
    external_id: Any,
    name: Any,
    description: Any,
    repository_url: Any,
    *,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    normalized_name = _bounded_text(name, 160)
    normalized_repo = _safe_repository_url(repository_url)
    if not normalized_name or not normalized_repo:
        return None
    normalized_external_id = _bounded_text(external_id, 300) or normalized_repo
    payload = {
        "sourceId": source.id,
        "externalId": normalized_external_id,
        "name": normalized_name,
        "description": _bounded_text(description, 1000),
        "repositoryUrl": normalized_repo,
        "metadata": metadata or {},
    }
    digest = hashlib.sha256(
        f"{source.id}:{normalized_external_id}".encode("utf-8")
    ).hexdigest()[:24]
    return {
        "externalId": normalized_external_id,
        "name": normalized_name,
        "description": payload["description"],
        "repositoryUrl": normalized_repo,
        "candidate": payload,
        "stableKey": f"{source.id}:{digest}",
    }


def _first_value(record: dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        value = record.get(key)
        if value not in (None, ""):
            return value
    return None


def _json_records(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [record for record in payload if isinstance(record, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("plugins", "items", "packages", "entries", "repositories", "data"):
        nested = payload.get(key)
        records = _json_records(nested)
        if records:
            return records
    return [payload]


def parse_json_candidates(source: HarnessCommunitySource, text: str) -> list[dict[str, Any]]:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as error:
        raise HarnessCommunitySourceError("Community JSON source is invalid") from error

    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record in _json_records(payload):
        repository = _first_value(
            record,
            (
                "repository",
                "repositoryUrl",
                "repo",
                "repoUrl",
                "github",
                "homepage",
                "url",
            ),
        )
        if isinstance(repository, dict):
            repository = _first_value(repository, ("url", "html_url", "homepage"))
        name = _first_value(record, ("name", "displayName", "title", "id"))
        description = _first_value(record, ("description", "summary", "readme"))
        external_id = _first_value(record, ("id", "slug", "name", "repository"))

        # Extract author
        raw_author = _first_value(record, ("author", "publisher", "owner", "maintainer", "creator"))
        author_name = ""
        if isinstance(raw_author, dict):
            author_name = str(_first_value(raw_author, ("name", "login", "username", "url")) or "")
        elif isinstance(raw_author, str):
            author_name = raw_author

        # Extract stars / score
        raw_stars = _first_value(record, ("stars", "stargazers_count", "stargazersCount", "starCount", "downloads", "score"))
        stars_count = 0
        if raw_stars is not None:
            try:
                stars_count = int(raw_stars)
            except (ValueError, TypeError):
                stars_count = 0

        # Extract tags / keywords
        raw_tags = _first_value(record, ("tags", "keywords", "labels", "topics"))
        tags_list: list[str] = []
        if isinstance(raw_tags, list):
            tags_list = [str(t).strip() for t in raw_tags if t and isinstance(t, (str, int))]
        elif isinstance(raw_tags, str) and raw_tags:
            tags_list = [t.strip() for t in raw_tags.split(",") if t.strip()]

        # Extract category
        category = str(_first_value(record, ("category", "type", "kind")) or "")

        candidate = _candidate(
            source,
            external_id,
            name,
            description,
            repository,
            metadata={
                "version": _bounded_text(
                    _first_value(record, ("version", "latestVersion")), 80
                ),
                "author": _bounded_text(author_name, 100),
                "stars": stars_count,
                "tags": tags_list[:10],
                "category": _bounded_text(category, 50),
                "sourceType": "json",
            },
        )
        if candidate and candidate["stableKey"] not in seen:
            seen.add(candidate["stableKey"])
            candidates.append(candidate)
    return candidates


def parse_markdown_candidates(source: HarnessCommunitySource, text: str) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for match in _MARKDOWN_LINK_RE.finditer(text):
        candidate = _candidate(
            source,
            match.group(2),
            match.group(1),
            match.group(3),
            match.group(2),
            metadata={"sourceType": "markdown"},
        )
        if candidate and candidate["stableKey"] not in seen:
            seen.add(candidate["stableKey"])
            candidates.append(candidate)
    return candidates


def parse_source_payload(source: HarnessCommunitySource, text: str) -> list[dict[str, Any]]:
    if len(text.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise HarnessCommunitySourceError("Community source exceeds the size limit")
    if source.kind == "json":
        return parse_json_candidates(source, text)
    if source.kind == "markdown":
        return parse_markdown_candidates(source, text)
    raise HarnessCommunitySourceError(f"Unsupported community source type: {source.kind}")


def validate_source_url(url: str) -> None:
    parsed = urlparse(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in _ALLOWED_SOURCE_HOSTS
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise HarnessCommunitySourceError("Community source URL is not allowlisted")


async def fetch_source_payload(source: HarnessCommunitySource) -> str:
    validate_source_url(source.catalog_url)
    try:
        async with httpx.AsyncClient(
            timeout=12.0,
            trust_env=False,
            follow_redirects=False,
            headers={"User-Agent": "Eden-Harness-Community-Reader/1.0"},
        ) as client:
            response = await client.get(source.catalog_url)
    except httpx.HTTPError as error:
        raise HarnessCommunitySourceError("Community source could not be reached") from error
    if response.status_code != 200:
        raise HarnessCommunitySourceError(
            f"Community source returned HTTP {response.status_code}"
        )
    if len(response.content) > MAX_SOURCE_BYTES:
        raise HarnessCommunitySourceError("Community source exceeds the size limit")
    return response.text
