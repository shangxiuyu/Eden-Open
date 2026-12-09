"""Local-only Seed intake API.

Seed (种子) is the intake layer for the knowledge Tree: captured conversations
land here durably so distillation no longer has to read volatile in-memory room
state.  The capture content itself stays on this machine — these endpoints are
gated to local mode like the Tree's own filesystem API.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException

from ahub.security import CapabilityDenied, require_capability


DatabaseGetter = Callable[[], Any]


def _require_local_seed() -> None:
    try:
        require_capability("local_filesystem")
    except CapabilityDenied as exc:
        raise HTTPException(status_code=403, detail="Seed is available only in local mode") from exc


def create_router(db: DatabaseGetter) -> APIRouter:
    router = APIRouter()

    @router.post("/api/seed/ingest")
    async def ingest_conversation_endpoint(payload: dict):
        _require_local_seed()
        from ahub.seed_intake import ingest_conversation

        try:
            result = await ingest_conversation(db(), payload)
        except (OSError, TypeError, ValueError) as exc:
            return {"success": False, "error": str(exc)}
        return {"success": True, "result": result}

    @router.get("/api/seed/conversations")
    async def list_seed_conversations(limit: int = 100):
        _require_local_seed()
        import sys
        from ahub.seed_intake import backfill_eden_rooms_to_seed, list_conversations

        try:
            db_conn = db()
            app_server = sys.modules.get("ahub.server")
            hub = getattr(app_server, "hub", None) if app_server else None
            try:
                await backfill_eden_rooms_to_seed(db_conn, hub=hub)
            except Exception:
                pass
            conversations = await list_conversations(db_conn, limit=limit)
        except (OSError, TypeError, ValueError) as exc:
            return {"success": False, "error": str(exc), "conversations": []}
        return {"success": True, "conversations": conversations}

    @router.post("/api/seed/conversations/{conversation_pk}/reset")
    async def reset_seed_cursor(conversation_pk: str):
        """清掉这场对话的沉淀水位线，允许重新蒸馏。

        唯一一处明知会让同一批内容二次进 Tree 的操作，所以只由用户显式触发。
        """
        _require_local_seed()
        from ahub.seed_intake import reset_cursor

        try:
            result = await reset_cursor(db(), conversation_pk)
        except (OSError, TypeError, ValueError) as exc:
            return {"success": False, "error": str(exc)}
        return {"success": True, **result}

    @router.get("/api/seed/external/sources")
    async def list_external_seed_sources(refresh: bool = False):
        _require_local_seed()
        from ahub.external_seed_scanner import list_external_sources

        try:
            data = await list_external_sources(force_refresh=refresh)
        except (OSError, TypeError, ValueError, RuntimeError) as exc:
            return {"success": False, "error": str(exc), "sources": []}
        return {"success": True, **data}

    @router.get("/api/seed/external/conversations")
    async def list_external_seed_conversations(
        source: str = "",
        q: str = "",
        offset: int = 0,
        limit: int = 50,
        refresh: bool = False,
    ):
        _require_local_seed()
        from ahub.external_seed_scanner import scan_external_conversations

        try:
            data = await scan_external_conversations(
                source=source,
                query=q,
                offset=offset,
                limit=limit,
                force_refresh=refresh,
            )
        except (OSError, TypeError, ValueError, RuntimeError) as exc:
            return {
                "success": False,
                "error": str(exc),
                "sources": [],
                "conversations": [],
                "total": 0,
                "offset": offset,
                "limit": limit,
                "hasMore": False,
                "sourceCounts": {},
            }
        return {"success": True, **data}

    @router.get("/api/seed/external/conversations/{source}/{conv_id:path}")
    async def get_external_seed_conversation(source: str, conv_id: str):
        _require_local_seed()
        from ahub.external_seed_scanner import read_external_conversation_messages

        try:
            detail = await read_external_conversation_messages(source, conv_id)
        except (OSError, TypeError, ValueError, RuntimeError) as exc:
            return {"success": False, "error": str(exc)}
        return {"success": True, **detail}

    @router.post("/api/seed/external/sync")
    async def sync_external_seed_conversations(payload: dict | None = None):
        _require_local_seed()
        import sys
        from ahub.external_seed_scanner import sync_external_histories_to_seed

        body = payload if isinstance(payload, dict) else {}
        excluded_keys: list[str] = []
        app_server = sys.modules.get("ahub.server")
        coordinator = getattr(app_server, "auto_distill_coordinator", None) if app_server else None
        if coordinator is not None:
            try:
                cfg = coordinator.get_config()
                excluded_keys = list(cfg.get("excluded_room_ids") or [])
            except Exception:
                excluded_keys = []
        try:
            stats = await sync_external_histories_to_seed(
                db(),
                excluded_keys=excluded_keys,
                max_per_source=int(body.get("maxPerSource", 15)),
                max_total=int(body.get("maxTotal", 80)),
                days=int(body.get("days", 30)),
                force_refresh=bool(body.get("refresh", False)),
            )
        except (OSError, TypeError, ValueError, RuntimeError) as exc:
            return {"success": False, "error": str(exc)}
        return {"success": True, "stats": stats}

    @router.get("/api/seed/conversations/{conversation_pk}")
    async def get_seed_conversation(conversation_pk: str, includeSuperseded: bool = False):
        _require_local_seed()
        from ahub.seed_intake import conversation_for_distillation

        try:
            conversation = await conversation_for_distillation(
                db(), conversation_pk, include_superseded=includeSuperseded
            )
        except (OSError, TypeError, ValueError) as exc:
            return {"success": False, "error": str(exc)}
        return {"success": True, **conversation}

    return router
