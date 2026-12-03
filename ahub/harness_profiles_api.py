"""HTTP surface for curated DeepSeek Harness Profiles."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ahub.harness_plugins import HarnessPluginError, catalog
from ahub.harness_profiles import HarnessProfileNotFoundError, HarnessProfileService
from ahub.deepseek_harness import HarnessWebUiProcessManager


Scope = Callable[[Optional[str]], str]
CurrentUser = Callable[[Request], str]
Audit = Callable[..., Awaitable[None]]


class CreateProfilePayload(BaseModel):
    name: str
    plugin_ids: list[str] | None = Field(default=None, alias="pluginIds")


class CreateRevisionPayload(BaseModel):
    plugin_ids: list[str] = Field(alias="pluginIds")


def create_router(
    service: HarnessProfileService,
    scope_for_user: Scope,
    current_user: CurrentUser,
    audit: Audit,
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/harness/webui/status")
    async def get_webui_status() -> dict[str, object]:
        return await HarnessWebUiProcessManager.get_status()

    @router.post("/api/harness/webui/start")
    async def start_webui() -> dict[str, object]:
        ok, failure = await HarnessWebUiProcessManager.start()
        if not ok:
            return {"ok": False, "error": failure}
        status = await HarnessWebUiProcessManager.get_status()
        return {"ok": True, **status}

    @router.post("/api/harness/webui/stop")
    async def stop_webui() -> dict[str, object]:
        ok = await HarnessWebUiProcessManager.stop()
        return {"ok": ok}

    @router.get("/api/harness/plugins")
    async def list_plugins() -> dict[str, object]:
        return {"plugins": catalog()}

    @router.get("/api/harness/profiles")
    async def list_profiles(request: Request) -> dict[str, object]:
        tenant_id = scope_for_user(current_user(request))
        return {"profiles": await service.list_profiles(tenant_id)}

    @router.post("/api/harness/profiles")
    async def create_profile(payload: CreateProfilePayload, request: Request) -> dict[str, object]:
        tenant_id = scope_for_user(current_user(request))
        try:
            profile = await service.create_profile(
                tenant_id,
                payload.name,
                actor_id=current_user(request),
                plugin_ids=payload.plugin_ids,
            )
        except HarnessPluginError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        await audit(
            "harness.profile.create",
            "success",
            actor_id=current_user(request),
            tenant_id=tenant_id,
            resource_type="harness_profile",
            resource_id=profile["id"],
        )
        return {"profile": profile}

    @router.get("/api/harness/profiles/{profile_id}")
    async def get_profile(profile_id: str, request: Request) -> dict[str, object]:
        tenant_id = scope_for_user(current_user(request))
        try:
            return {"profile": await service.get_profile(tenant_id, profile_id)}
        except HarnessProfileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @router.post("/api/harness/profiles/{profile_id}/revisions")
    async def create_revision(
        profile_id: str, payload: CreateRevisionPayload, request: Request
    ) -> dict[str, object]:
        tenant_id = scope_for_user(current_user(request))
        try:
            profile = await service.create_revision(
                tenant_id,
                profile_id,
                payload.plugin_ids,
                actor_id=current_user(request),
            )
        except HarnessProfileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except HarnessPluginError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        await audit(
            "harness.profile.revision.create",
            "success",
            actor_id=current_user(request),
            tenant_id=tenant_id,
            resource_type="harness_profile",
            resource_id=profile_id,
            metadata={"revision": profile["currentRevision"]},
        )
        return {"profile": profile}

    @router.patch("/api/harness/profiles/{profile_id}/default")
    async def set_default_profile(profile_id: str, request: Request) -> dict[str, object]:
        tenant_id = scope_for_user(current_user(request))
        try:
            profile = await service.set_default_profile(tenant_id, profile_id)
        except HarnessProfileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        await audit(
            "harness.profile.default",
            "success",
            actor_id=current_user(request),
            tenant_id=tenant_id,
            resource_type="harness_profile",
            resource_id=profile_id,
        )
        return {"profile": profile}

    return router
