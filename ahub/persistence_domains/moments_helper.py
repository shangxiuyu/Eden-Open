"""Moment payload formatting helpers."""

from typing import Any, Dict, Iterable, Optional

from ahub.principal import LOCAL_TENANT_ID


def _liked_by_viewer(liked_by: Iterable[Dict[str, Any]], viewer_user_id: Optional[str]) -> bool:
    if not viewer_user_id:
        return False
    aliases = {viewer_user_id}
    if viewer_user_id in (LOCAL_TENANT_ID, "WebUser", "local"):
        aliases.update((LOCAL_TENANT_ID, "WebUser", "local"))
    return any(
        (item.get("actorId") in aliases and item.get("actorType") == "user")
        or (not item.get("actorType") and item.get("userId") in aliases)
        for item in liked_by
    )


def _moment_to_payload(moment_id: str, agent_id: str, content: str,
                       source: Optional[str], metadata: Optional[Dict[str, Any]],
                       published_at_ms: Optional[int],
                       viewer_user_id: Optional[str] = None) -> Dict[str, Any]:
    """Flatten a moment into the shape the frontend Moment interface expects.

    The DB stores agentName/avatar/tags inside metadata_json; the UI reads them
    as top-level fields. We flatten here so both get_moments and the new_moment
    broadcast emit a consistent payload.
    """
    meta = metadata or {}
    liked_by = [item for item in (meta.get("likedBy") or []) if isinstance(item, dict)]
    comment_list = [item for item in (meta.get("commentList") or []) if isinstance(item, dict)]
    return {
        "id": moment_id,
        "agentId": agent_id,
        "agentName": meta.get("agentName") or agent_id,
        "agentAvatar": meta.get("avatar") or "🤖",
        "authorType": meta.get("authorType") or "agent",
        "userId": meta.get("userId"),
        "content": content,
        "images": [str(u) for u in (meta.get("images") or []) if u],
        "videos": [str(u) for u in (meta.get("videos") or []) if u],
        "tags": meta.get("tags") or [],
        "source": source,
        "url": meta.get("url"),
        "timestamp": published_at_ms,
        "publishedAt": published_at_ms,
        "likes": len(liked_by),
        "comments": len(comment_list),
        "isLiked": _liked_by_viewer(liked_by, viewer_user_id),
        "likedAgentNames": [
            item.get("name") for item in liked_by
            if item.get("name") and item.get("actorType") == "agent"
        ],
        "commentList": comment_list,
        "card": meta.get("card"),  # 转发卡片(文章/小程序)，无则 None
        "metadata": meta,
    }

