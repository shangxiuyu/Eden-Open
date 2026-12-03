"""HTTP routes for the curated AHub Pi Plugin Center."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ahub.pi_plugins import PiPluginError, PiPluginService
from ahub.security import CapabilityDenied


class ConfirmedOperation(BaseModel):
    confirmed: bool = False


def create_router(service: PiPluginService) -> APIRouter:
    router = APIRouter()

    async def execute(action: str, package_id: str, payload: ConfirmedOperation) -> dict[str, object]:
        try:
            if action == "install":
                return await service.install(package_id, payload.confirmed)
            return await service.remove(package_id, payload.confirmed)
        except CapabilityDenied as error:
            raise HTTPException(status_code=403, detail="Pi 插件管理仅支持本地运行模式。") from error
        except PiPluginError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @router.get("/api/pi/plugins")
    async def list_plugins() -> dict[str, object]:
        try:
            return await service.list_packages()
        except CapabilityDenied as error:
            raise HTTPException(status_code=403, detail="Pi 插件管理仅支持本地运行模式。") from error
        except PiPluginError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @router.post("/api/pi/plugins/{package_id}/install")
    async def install_plugin(package_id: str, payload: ConfirmedOperation) -> dict[str, object]:
        return await execute("install", package_id, payload)

    @router.post("/api/pi/plugins/{package_id}/remove")
    async def remove_plugin(package_id: str, payload: ConfirmedOperation) -> dict[str, object]:
        return await execute("remove", package_id, payload)

    @router.post("/api/pi/plugins/reset")
    async def reset_plugins(payload: ConfirmedOperation) -> dict[str, object]:
        try:
            return await service.reset(payload.confirmed)
        except CapabilityDenied as error:
            raise HTTPException(status_code=403, detail="Pi 插件管理仅支持本地运行模式。") from error
        except PiPluginError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    return router
