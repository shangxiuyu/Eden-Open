"""Compact, validated share-card references for persisted chat metadata."""

from __future__ import annotations

from typing import Any, Optional


def sanitize_share_ref(raw: Any) -> Optional[dict[str, Any]]:
    if not raw or not isinstance(raw, dict):
        return None
    share_type = raw.get("type")
    if share_type not in ("article", "miniProgram"):
        return None
    title = (raw.get("title") or "").strip()
    share_id = (raw.get("id") or "").strip()
    if not title or not share_id:
        return None

    def compact(value: Any, limit: int) -> Optional[str]:
        text = str(value or "").strip()
        return text[:limit] if text else None

    clean: dict[str, Any] = {
        "type": share_type,
        "id": share_id[:160],
        "title": title[:180],
    }
    for key, limit in (
        ("description", 300),
        ("sourceName", 120),
        ("avatar", 500),
        ("coverImage", 500),
        ("url", 800),
    ):
        value = compact(raw.get(key), limit)
        if value:
            clean[key] = value
    metadata = raw.get("metadata")
    if isinstance(metadata, dict):
        compact_metadata = {}
        for key, limit in (
            ("agentId", 160),
            ("agentName", 160),
            ("version", 160),
            ("packageUrl", 800),
            ("expiresAt", 64),
        ):
            value = compact(metadata.get(key), limit)
            if value:
                compact_metadata[key] = value
        if compact_metadata:
            clean["metadata"] = compact_metadata
    return clean
