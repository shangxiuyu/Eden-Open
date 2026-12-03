"""Local-only Agent runtime lifecycle routes with injected runtime callbacks."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request

from ahub.security import CapabilityDenied, require_capability


ManageableAgent = Callable[[str, Request], Awaitable[Any]]
Broadcast = Callable[[], Awaitable[None]]
Installer = Callable[[dict[str, Any]], Awaitable[tuple[bool, str]]]
Publish = Callable[[Optional[str], dict[str, Any]], Awaitable[int]]
TenantForRequest = Callable[[Request], Optional[str]]


def _require_local_runtime() -> None:
    try:
        require_capability("local_process")
    except CapabilityDenied as exc:
        raise HTTPException(status_code=403, detail="Agent runtime control is local-only") from exc


def create_router(
    manageable_agent: ManageableAgent,
    broadcast: Broadcast,
    run_installer: Installer,
    installers: dict[str, dict[str, Any]],
    publish: Publish,
    tenant_for_request: TenantForRequest,
) -> APIRouter:
    router = APIRouter()

    @router.post("/api/agents/{agent_id}/start")
    async def start(agent_id: str, request: Request):
        _require_local_runtime()
        agent = await manageable_agent(agent_id, request)
        if agent is None:
            return {"success": False, "error": "Agent not found"}
        try:
            action = getattr(agent, "start", None)
            if action is None:
                return {"success": False, "error": "Agent does not support explicit start"}
            result = action()
            if asyncio.iscoroutine(result):
                await result
            await broadcast()
            return {"success": True, "message": f"Agent {agent.name} started"}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    @router.post("/api/agents/{agent_id}/stop")
    async def stop(agent_id: str, request: Request):
        _require_local_runtime()
        agent = await manageable_agent(agent_id, request)
        if agent is None:
            return {"success": False, "error": "Agent not found"}
        try:
            action = getattr(agent, "stop", None)
            if action is None:
                return {"success": False, "error": "Agent does not support explicit stop"}
            result = action()
            if asyncio.iscoroutine(result):
                await result
            await broadcast()
            return {"success": True, "message": f"Agent {agent.name} stopped"}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    @router.post("/api/agents/{agent_id}/install")
    async def install(agent_id: str, request: Request):
        _require_local_runtime()
        agent = await manageable_agent(agent_id, request)
        if agent is None:
            return {"success": False, "error": "Agent not found"}
        installer = installers.get(agent.name)
        if installer is None:
            return {"success": False, "error": f"「{agent.name}」暂不支持一键安装（内置/自定义 Agent，请参考其文档手动安装）"}

        async def notify(status: str, message: str = "") -> None:
            await publish(tenant_for_request(request), {
                "type": "agent_install_status",
                "data": {"agentId": agent.id, "status": status, "message": message},
            })

        label = installer.get("label", agent.name)
        try:
            await notify("installing", f"正在安装 {label} ...")
            ok, message = await run_installer(installer)
            if not ok:
                await notify("failed", message)
                return {"success": False, "error": message}
            if agent.__class__.__name__ == "OpenCodeAdapter":
                try:
                    await agent.start()
                except Exception:
                    pass
            await notify("success", f"{label} 安装成功")
            await broadcast()
            return {"success": True, "message": f"{label} 安装成功！绑定模型供应商后即可使用。"}
        except Exception as exc:
            await notify("failed", str(exc))
            return {"success": False, "error": str(exc)}

    return router
