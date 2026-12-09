"""User preferences and settings routes (/api/ai-heartbeat, /api/favorite-contact)."""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict, List, Optional
from fastapi import APIRouter, Request
from pydantic import BaseModel


class AIHeartbeatSettingSchema(BaseModel):
    enabled: Optional[bool] = None
    frequencyProfile: Optional[str] = None


class FavoriteContactSettingSchema(BaseModel):
    enabled: bool
    name: str = "收藏"


class MomentDiscoverSchema(BaseModel):
    agentId: Optional[str] = None
    platforms: Optional[List[str]] = None
    topic: Optional[str] = None


def create_user_settings_router(
    *,
    hub_getter: Callable[[], Any],
    db_manager_getter: Callable[[], Any],
    socket_manager_getter: Callable[[], Any],
    current_user_id_fn: Callable[[Request], str],
    scope_fn: Callable[[Optional[str]], Optional[str]],
    tenant_scope_fn: Callable[[Optional[str]], str],
    favorites_contact_setting_fn: Callable[[Optional[str]], Awaitable[Dict[str, Any]]],
    is_favorites_sink_metadata_fn: Callable[[Optional[Dict[str, Any]]], bool],
    send_session_list_fn: Callable[[Any], Awaitable[None]],
    broadcast_agents_list_fn: Callable[[], Awaitable[None]],
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ai-heartbeat")
    async def get_ai_heartbeat_setting(request: Request):
        from ahub import proactive_heartbeat as hb

        hub = hub_getter()
        db_manager = db_manager_getter()
        scope = scope_fn(current_user_id_fn(request))
        setting = await db_manager.get_ai_heartbeat_setting(scope)
        profile_id = setting.get("frequency_profile") or "balanced"
        profile = hb.heartbeat_profile(profile_id)
        usage = await db_manager.get_heartbeat_usage(scope)
        interactions = await db_manager.list_heartbeat_interactions(scope, limit=8, days=30)
        for interaction in interactions:
            agent = hub.get_agent(interaction.get("agentId"))
            metadata = interaction.get("metadata") or {}
            interaction["agentName"] = (
                getattr(agent, "name", None)
                or metadata.get("agentName")
                or interaction.get("agentId")
            )
            interaction["agentAvatar"] = (
                getattr(agent, "avatar", None) or metadata.get("agentAvatar") or ""
            )
        chat_usage = usage.get("chat") or {"today": 0, "week": 0, "last_sent_at": None}
        moment_usage = usage.get("moment") or {"today": 0, "week": 0, "last_sent_at": None}
        chat_daily_limit = profile.get("chat_daily_limit", profile["daily_limit"])
        chat_weekly_limit = profile.get("chat_weekly_limit", profile["weekly_limit"])
        moment_daily_limit = profile.get("moment_daily_limit", profile["daily_limit"])
        moment_weekly_limit = profile.get("moment_weekly_limit", profile["weekly_limit"])
        return {
            "success": True,
            "enabled": setting.get("enabled", True),
            "frequencyProfile": profile_id,
            "profiles": hb.heartbeat_profiles_payload(),
            "usage": {
                "today": usage.get("today", 0),
                "week": usage.get("week", 0),
                "dailyLimit": profile["daily_limit"],
                "weeklyLimit": profile["weekly_limit"],
                "weeklyRemaining": max(0, profile["weekly_limit"] - usage.get("week", 0)),
                "lastSentAt": (
                    int(usage["last_sent_at"].timestamp() * 1000)
                    if usage.get("last_sent_at")
                    else None
                ),
                "chat": {
                    "today": chat_usage.get("today", 0),
                    "week": chat_usage.get("week", 0),
                    "dailyLimit": chat_daily_limit,
                    "weeklyLimit": chat_weekly_limit,
                    "lastSentAt": (
                        int(chat_usage["last_sent_at"].timestamp() * 1000)
                        if chat_usage.get("last_sent_at")
                        else None
                    ),
                },
                "moment": {
                    "today": moment_usage.get("today", 0),
                    "week": moment_usage.get("week", 0),
                    "dailyLimit": moment_daily_limit,
                    "weeklyLimit": moment_weekly_limit,
                    "lastSentAt": (
                        int(moment_usage["last_sent_at"].timestamp() * 1000)
                        if moment_usage.get("last_sent_at")
                        else None
                    ),
                },
            },
            "recentInteractions": interactions,
            "cadence": {
                "roomIdleMinutes": profile["room_idle_seconds"] // 60,
                "agentGapDays": round(profile["agent_gap_seconds"] / 86400, 1),
                "globalGapHours": round(profile["global_gap_seconds"] / 3600, 1),
                "chatGapHours": round(profile.get("chat_gap_seconds", profile["global_gap_seconds"]) / 3600, 1),
                "momentGapHours": round(profile.get("moment_gap_seconds", profile["global_gap_seconds"]) / 3600, 1),
                "nextWindowHours": [
                    round(profile["next_min_seconds"] / 3600, 1),
                    round(profile["next_max_seconds"] / 3600, 1),
                ],
                "activeHours": [hb.ACTIVE_HOUR_START, hb.ACTIVE_HOUR_END],
            },
        }

    @router.post("/api/ai-heartbeat")
    async def set_ai_heartbeat_setting(payload: AIHeartbeatSettingSchema, request: Request):
        db_manager = db_manager_getter()
        scope = scope_fn(current_user_id_fn(request))
        try:
            setting = await db_manager.set_ai_heartbeat_setting(
                scope,
                enabled=payload.enabled,
                frequency_profile=payload.frequencyProfile,
            )
        except ValueError as e:
            return {"success": False, "error": str(e)}
        return {
            "success": True,
            "enabled": setting["enabled"],
            "frequencyProfile": setting["frequency_profile"],
        }

    @router.get("/api/favorite-contact")
    async def get_favorite_contact_setting(request: Request):
        setting = await favorites_contact_setting_fn(current_user_id_fn(request))
        return {"success": True, **setting}

    @router.post("/api/favorite-contact")
    async def set_favorite_contact_setting(payload: FavoriteContactSettingSchema, request: Request):
        hub = hub_getter()
        db_manager = db_manager_getter()
        socket_manager = socket_manager_getter()
        uid = current_user_id_fn(request)
        tenant_id = tenant_scope_fn(uid)
        setting = await db_manager.repositories.favorites.set_contact_setting(
            tenant_id,
            enabled=payload.enabled,
            name=payload.name,
        )
        rooms = await db_manager.repositories.rooms.list(tenant_id)
        for room_record in rooms:
            metadata = dict(
                room_record.get("metadata", {})
                if isinstance(room_record.get("metadata"), dict)
                else {}
            )
            if not is_favorites_sink_metadata_fn(metadata):
                continue
            room = hub.get_room(room_record.get("id"))
            if room:
                room.name = setting["name"]
            await db_manager.repositories.rooms.save(
                tenant_id, room_record["id"], setting["name"], metadata=metadata
            )
        for ws in list(socket_manager.active_connections):
            if socket_manager.user_id_of(ws) == uid:
                await send_session_list_fn(ws)
        await broadcast_agents_list_fn()
        return {"success": True, **setting}

    @router.post("/api/moments/discover")
    async def trigger_moment_discovery(payload: MomentDiscoverSchema, request: Request):
        from ahub import proactive_heartbeat as hb

        scheduler = hb.proactive_heartbeat_scheduler or hb.ProactiveHeartbeatScheduler(hub_getter())
        scope = scope_fn(current_user_id_fn(request))
        result = await scheduler.discover_and_post_moment(
            owner_user_id=scope,
            agent_id=payload.agentId,
            platforms=payload.platforms,
            topic=payload.topic,
        )
        return result

    return router
