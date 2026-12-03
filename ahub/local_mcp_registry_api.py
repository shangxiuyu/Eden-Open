"""Local-only AHub-managed MCP registry routes.

The router owns request validation and capability enforcement.  The FastAPI
composition root injects the runtime reload callback because only it owns the
Hub and tenant event publisher.
"""

from __future__ import annotations

import shlex
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, HTTPException

from ahub.config import ConfigLoader
from ahub.security import CapabilityDenied, require_capability


ReloadRegistry = Callable[[], Awaitable[None]]


def _require_local_mcp_registry() -> None:
    try:
        require_capability("server_url_adapter")
    except CapabilityDenied as exc:
        raise HTTPException(
            status_code=403,
            detail="This endpoint is available only in local mode",
        ) from exc


def _mask_env(values: dict[str, Any] | None) -> dict[str, str]:
    return {
        key: "****" if len(text := str(value)) <= 6 else f"{text[:3]}****{text[-3:]}"
        for key, value in (values or {}).items()
    }


def create_router(reload_registry: ReloadRegistry) -> APIRouter:
    router = APIRouter()

    @router.get("/api/mcp-registry")
    async def get_mcp_registry_servers():
        _require_local_mcp_registry()
        servers = []
        for server in ConfigLoader.load_mcp_servers("ahub.yaml"):
            record = dict(server)
            if record.get("env"):
                record["env"] = _mask_env(record["env"])
            if record.get("headers"):
                record["headers"] = _mask_env(record["headers"])
            servers.append(record)
        return {"servers": servers}

    @router.post("/api/mcp-registry")
    async def save_mcp_registry_server(payload: dict):
        _require_local_mcp_registry()
        name = str(payload.get("name") or "").strip()
        transport = str(payload.get("transport") or "stdio").strip().lower()
        if not name:
            return {"success": False, "error": "Missing MCP name"}

        spec: dict[str, Any] = {"name": name}
        if transport in ("http", "sse", "url"):
            url = str(payload.get("url") or "").strip()
            if not url:
                return {"success": False, "error": "HTTP/SSE MCP requires a URL"}
            spec["url"] = url
            if isinstance(headers := payload.get("headers"), dict) and headers:
                spec["headers"] = headers
        else:
            command = str(payload.get("command") or "").strip()
            if not command:
                return {"success": False, "error": "stdio MCP requires a command"}
            spec["command"] = command
            args = payload.get("args")
            spec["args"] = shlex.split(args) if isinstance(args, str) else list(args or [])
            if isinstance(environment := payload.get("env"), dict) and environment:
                spec["env"] = environment

        if isinstance(agents := payload.get("agents"), list) and agents:
            spec["agents"] = [str(agent) for agent in agents if agent]

        try:
            ConfigLoader.save_mcp_server(spec, "ahub.yaml")
            await reload_registry()
            return {"success": True, "server": spec}
        except Exception as exc:
            return {"success": False, "error": f"Unable to save MCP: {exc}"}

    @router.post("/api/mcp-registry/probe")
    async def probe_mcp_registry_server(payload: dict):
        _require_local_mcp_registry()
        try:
            spec = dict(payload)
            if spec.get("transport") in ("http", "sse", "url") and spec.get("url"):
                spec.pop("command", None)
            if isinstance(spec.get("args"), str):
                spec["args"] = shlex.split(spec["args"])
            from ahub.mcp_client import discover_tools
            return {"success": True, "tools": await discover_tools(spec)}
        except Exception as exc:
            return {"success": False, "error": str(exc), "tools": []}

    return router
