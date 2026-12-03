"""Authorized Agent profile and avatar HTTP surface."""
from __future__ import annotations
import base64
import inspect
import os
from collections.abc import Awaitable, Callable
from typing import Any
from fastapi import APIRouter, Request
from pydantic import BaseModel
import httpx
from ahub.object_storage import storage_from_environment
from ahub.principal import LOCAL_TENANT_ID
from ahub.public_avatars import create_public_avatar

class UpdateAgentProfileSchema(BaseModel):
    name: Any = None
    avatar: Any = None
    description: Any = None
    llm_config: Any = None
    model: Any = None
class UploadAgentAvatarSchema(BaseModel):
    filename: str
    content: str
    mime: Any = None

async def ingest_remote_avatar(url: str, tenant_id: str, storage: Any) -> str | None:
    """Fetch external avatar image and ingest into local object storage."""
    if not (url.startswith("http://") or url.startswith("https://")):
        return None
    try:
        async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as client:
            resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0 EdenAgent/1.0"})
            if resp.status_code == 200 and resp.content:
                if len(resp.content) > 15 * 1024 * 1024:
                    return None
                stored = await create_public_avatar(
                    tenant_id=tenant_id,
                    name="avatar.png",
                    mime_type="image/png",
                    content=resp.content,
                    storage=storage,
                )
                return f"/avatars/{stored['id']}"
    except Exception:
        return None

def create_router(manageable: Callable[[str, Request], Awaitable[Any]], tenant: Callable[[Request], str | None], update: Callable[[str, dict], Any], serialize: Callable[[Any], dict], broadcast: Callable[[], Awaitable[None]], root: Callable[[], str]) -> APIRouter:
    router = APIRouter()
    @router.patch("/api/agents/{agent_id}/profile")
    async def profile(agent_id: str, payload: UpdateAgentProfileSchema, request: Request):
        agent = await manageable(agent_id, request)
        if not agent: return {"success": False, "error": "Agent not found"}
        fields: dict[str, Any] = {}
        if payload.name is not None:
            name_val = str(payload.name).strip()
            if name_val:
                fields["name"] = name_val
        if payload.avatar is not None:
            avatar_val = str(payload.avatar).strip()
            if avatar_val.startswith(("http://", "https://")):
                ingested = await ingest_remote_avatar(
                    avatar_val,
                    tenant(request) or LOCAL_TENANT_ID,
                    storage_from_environment(root()),
                )
                if ingested:
                    avatar_val = ingested
            fields["avatar"] = avatar_val
        if payload.description is not None:
            fields["description"] = str(payload.description)
        if payload.llm_config is not None:
            fields["llm_config"] = str(payload.llm_config).strip()
        if payload.model is not None:
            fields["model"] = str(payload.model).strip()
        if not fields: return {"success": False, "error": "No profile fields provided"}
        if "llm_config" in fields or "model" in fields:
            from ahub.eden_gateway import is_eden_llm_config_name, is_eden_model, is_eden_only_agent
            if is_eden_only_agent(agent):
                bad_cfg = "llm_config" in fields and not is_eden_llm_config_name(fields["llm_config"])
                bad_model = "model" in fields and fields["model"] and not is_eden_model(fields["model"])
                if bad_cfg or bad_model:
                    return {
                        "success": False,
                        "error": "该官方内置智能体仅支持使用 Eden 官方内置大模型",
                    }
        try:
            result = update(agent.id, fields)
            if inspect.isawaitable(result):
                await result
            for key, value in fields.items(): setattr(agent, key, value)
            if payload.llm_config is not None or payload.model is not None:
                llm_cfg_name = str(payload.llm_config).strip() if payload.llm_config is not None else getattr(agent, "llm_config", None)
                model_name = str(payload.model).strip() if payload.model is not None else getattr(agent, "model", "")
                if llm_cfg_name:
                    from ahub.model_switcher import apply_agent_llm_config
                    await apply_agent_llm_config(agent, llm_cfg_name, model_name)
                elif model_name:
                    from ahub.model_switcher import apply_agent_model_override
                    await apply_agent_model_override(agent, model_name)
            try:
                from ahub.services.agent_serializer import invalidate_agent_serialization_cache
                invalidate_agent_serialization_cache(agent)
                invalidate_agent_serialization_cache(agent.id)
                invalidate_agent_serialization_cache(getattr(agent, "name", None))
            except Exception:
                pass
            await broadcast()
            return {"success": True, "agent": serialize(agent)}
        except Exception as exc: return {"success": False, "error": f"Failed to update agent profile: {exc}"}
    @router.post("/api/agents/{agent_id}/avatar")
    async def avatar(agent_id: str, payload: UploadAgentAvatarSchema, request: Request):
        agent = await manageable(agent_id, request)
        if not agent: return {"success": False, "error": "Agent not found"}
        mime = str(payload.mime or "image/png").lower()
        if mime not in {"image/jpeg", "image/png", "image/gif", "image/webp"}: return {"success": False, "error": "Only image files are supported"}
        try:
            raw = str(payload.content or ""); raw = raw.split(",", 1)[1] if raw.startswith("data:") and "," in raw else raw
            data = base64.b64decode(raw, validate=True)
            if not data or len(data) > 5 * 1024 * 1024: return {"success": False, "error": "Avatar image must be 5MB or smaller"}
            ext = os.path.splitext(os.path.basename(payload.filename or ""))[1].lower() or {"image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif", "image/webp": ".webp"}[mime]
            stored = await create_public_avatar(tenant_id=tenant(request) or LOCAL_TENANT_ID, name=f"avatar{ext}", mime_type=mime, content=data, storage=storage_from_environment(root()))
            url = f"/avatars/{stored['id']}"
            result = update(agent.id, {"avatar": url})
            if inspect.isawaitable(result):
                await result
            agent.avatar = url
            await broadcast()
            return {"success": True, "avatar": url, "agent": serialize(agent)}
        except Exception as exc: return {"success": False, "error": f"Failed to upload avatar: {exc}"}
    return router
