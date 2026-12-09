"""Live context-window token usage & category breakdown store + API (L3).

Mirrors Orca's `claude-context-usage.ts` and Codex `thread/tokenUsage/updated`:
  - Tracks per-room `(usedTokens, maxTokens, percentage, categories)` updated
    continuously by Claude Code, Codex, and ACP transports.
  - Exposes `GET /api/local-runtime/rooms/{room_id}/context-usage` so the chat
    top bar can render a live context pill and hover breakdown card.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter


@dataclass
class ContextCategoryItem:
    name: str
    tokens: int = 0
    percentage: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "tokens": self.tokens,
            "percentage": round(self.percentage, 1),
        }


@dataclass
class ContextUsageSnapshot:
    room_id: str
    runtime_id: str
    used_tokens: int
    max_tokens: int
    percentage: float = 0.0
    categories: List[ContextCategoryItem] = field(default_factory=list)
    model: str = ""
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        pct = self.percentage
        if pct <= 0 and self.max_tokens > 0 and self.used_tokens > 0:
            pct = min(100.0, (self.used_tokens / self.max_tokens) * 100.0)
        return {
            "roomId": self.room_id,
            "runtimeId": self.runtime_id,
            "usedTokens": self.used_tokens,
            "maxTokens": self.max_tokens,
            "percentage": round(pct, 1),
            "model": self.model,
            "categories": [c.to_dict() for c in self.categories],
            "updatedAt": self.updated_at,
        }


class ContextUsageStore:
    """Latest context-window snapshot per Eden room (with optional JSON persistence)."""

    def __init__(self, persist_path: Optional[Path] = None) -> None:
        self._snapshots: Dict[str, ContextUsageSnapshot] = {}
        self._persist_path = persist_path
        if self._persist_path is not None:
            self._load_from_disk()

    def _load_from_disk(self) -> None:
        if not self._persist_path or not self._persist_path.exists():
            return
        try:
            raw = json.loads(self._persist_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            for rid, item in raw.items():
                if not isinstance(item, dict):
                    continue
                cats = [
                    ContextCategoryItem(
                        name=str(c.get("name") or ""),
                        tokens=int(c.get("tokens") or 0),
                        percentage=float(c.get("percentage") or 0.0),
                    )
                    for c in (item.get("categories") or [])
                    if isinstance(c, dict) and c.get("name")
                ]
                self._snapshots[rid] = ContextUsageSnapshot(
                    room_id=str(item.get("roomId") or rid),
                    runtime_id=str(item.get("runtimeId") or ""),
                    used_tokens=int(item.get("usedTokens") or 0),
                    max_tokens=int(item.get("maxTokens") or 0),
                    percentage=float(item.get("percentage") or 0.0),
                    categories=cats,
                    model=str(item.get("model") or ""),
                    updated_at=float(item.get("updatedAt") or time.time()),
                )
        except Exception:
            pass

    def _save_to_disk(self) -> None:
        if not self._persist_path:
            return
        try:
            self._persist_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {rid: snap.to_dict() for rid, snap in self._snapshots.items()}
            self._persist_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def update(self, snapshot: ContextUsageSnapshot) -> None:
        existing = self._snapshots.get(snapshot.room_id)
        if existing is not None and not snapshot.categories and existing.categories and snapshot.runtime_id == existing.runtime_id:
            # Preserve detailed category breakdown if this update only carries total usage.
            snapshot.categories = existing.categories
        if existing is not None and snapshot.max_tokens <= 0 and existing.max_tokens > 0:
            snapshot.max_tokens = existing.max_tokens
        self._snapshots[snapshot.room_id] = snapshot
        self._save_to_disk()

    def get(self, room_id: str) -> Optional[ContextUsageSnapshot]:
        return self._snapshots.get(room_id)

    def clear(self, room_id: str) -> None:
        self._snapshots.pop(room_id, None)
        self._save_to_disk()


_DEFAULT_PERSIST_PATH = Path(os.path.expanduser("~/.eden/context_usage.json"))
_GLOBAL_CONTEXT_STORE = ContextUsageStore(persist_path=_DEFAULT_PERSIST_PATH)


def get_context_usage_store() -> ContextUsageStore:
    return _GLOBAL_CONTEXT_STORE


def parse_claude_context_report(
    room_id: str,
    payload: Dict[str, Any],
    *,
    runtime_id: str = "claude",
) -> Optional[ContextUsageSnapshot]:
    """Parse Claude CLI `get_context_usage` control_response payload."""
    if not isinstance(payload, dict):
        return None
    total = int(payload.get("totalTokens") or payload.get("usedTokens") or payload.get("used") or 0)
    max_tokens = int(payload.get("maxTokens") or payload.get("contextWindow") or payload.get("size") or 0)
    pct = float(payload.get("percentage") or 0.0)
    model = str(payload.get("model") or "")

    raw_cats = payload.get("categories") or []
    categories: List[ContextCategoryItem] = []
    for item in raw_cats:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        tokens = int(item.get("tokens") or 0)
        cat_pct = float(item.get("percentage") or 0.0)
        if cat_pct <= 0 and max_tokens > 0 and tokens > 0:
            cat_pct = (tokens / max_tokens) * 100.0
        categories.append(ContextCategoryItem(name=name, tokens=tokens, percentage=cat_pct))

    if total <= 0 and max_tokens <= 0 and not categories:
        return None
    if pct <= 0 and max_tokens > 0 and total > 0:
        pct = min(100.0, (total / max_tokens) * 100.0)

    return ContextUsageSnapshot(
        room_id=room_id,
        runtime_id=runtime_id,
        used_tokens=total,
        max_tokens=max_tokens,
        percentage=pct,
        categories=categories,
        model=model,
    )


def create_context_usage_router(
    hub_getter: Callable[[], Any],
    *,
    store: Optional[ContextUsageStore] = None,
) -> APIRouter:
    active_store = store or get_context_usage_store()
    router = APIRouter(prefix="/api/local-runtime/rooms", tags=["local-runtime-context"])

    @router.get("/{room_id}/context-usage")
    async def get_room_context_usage(room_id: str, refresh: bool = False):
        if refresh:
            hub = hub_getter()
            room = hub.get_room(room_id) if (hub and hasattr(hub, "get_room")) else None
            if room is not None:
                for ag in getattr(room, "agents", {}).values():
                    transport = getattr(ag, "transport", None)
                    refresher = getattr(transport, "refresh_context_usage", None)
                    if callable(refresher):
                        try:
                            await refresher(room_id)
                        except Exception:
                            pass
                        break
        snap = active_store.get(room_id)
        return {"contextUsage": snap.to_dict() if snap else None}

    return router
