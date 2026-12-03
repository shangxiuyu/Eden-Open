"""Local/LAN Agent Registry HTTP surface with injected application callbacks."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ahub.security import CapabilityDenied, require_capability


class RegistryAgentSchema(BaseModel):
    agent_id: str
    name: str
    description: Any = None
    avatar: Any = None
    owner: Any = None
    homepage: Any = None
    endpoint_hint: Any = None
    capabilities: Any = None
    protocol_version: Any = None
    metadata: Any = None


class RegistryDocSchema(BaseModel):
    public_base_url: Optional[str] = None


EnsureShadow = Callable[[dict[str, Any], Optional[str]], tuple[Any, bool]]
SerializeAgent = Callable[[Any], dict[str, Any]]
Broadcast = Callable[[], Awaitable[None]]


def _require_local_registry() -> None:
    try:
        require_capability("local_filesystem")
    except CapabilityDenied as exc:
        raise HTTPException(403, "This endpoint is available only in local mode") from exc


def _gateway_url(request: Request) -> str:
    base = str(request.base_url).rstrip("/")
    return f"{base.replace('https://', 'wss://', 1).replace('http://', 'ws://', 1)}/ws/agent/connect"


def create_router(ensure_shadow: EnsureShadow, serialize_agent: SerializeAgent, broadcast: Broadcast) -> APIRouter:
    router = APIRouter()

    @router.post("/api/agent-registry/register")
    async def register(payload: RegistryAgentSchema, request: Request):
        _require_local_registry()
        try:
            from ahub.agent_registry import sync_to_github, upsert_agent
            record = upsert_agent({key: value for key, value in payload.dict().items() if value is not None})
            record.setdefault("capabilities", [])
            record.setdefault("protocol_version", "ahub-ws-v1")
            agent, created = ensure_shadow(record, None)
            await broadcast()
            return {"success": True, "agent": serialize_agent(agent) if agent else None,
                    "record": record, "createdShadow": created, "sync": sync_to_github(record),
                    "gatewayUrl": _gateway_url(request)}
        except ValueError as exc:
            return {"success": False, "error": str(exc)}
        except Exception as exc:
            return {"success": False, "error": f"Failed to register external agent: {exc}"}

    @router.get("/api/agent-registry/register")
    async def registration_help(request: Request):
        _require_local_registry()
        base = str(request.base_url).rstrip("/")
        return {"success": False, "error": "Use POST with JSON to register an external agent.",
                "method": "POST", "registryUrl": f"{base}/api/agent-registry/register",
                "gatewayUrl": _gateway_url(request)}

    @router.get("/api/agent-registry")
    async def list_records():
        _require_local_registry()
        from ahub.agent_registry import list_agents
        return {"success": True, "agents": list_agents()}

    @router.get("/api/agent-registry/lan-info")
    async def lan_info(port: int = 8000):
        _require_local_registry()
        from ahub.agent_registry import lan_urls
        return lan_urls(port=port)

    @router.post("/api/agent-registry/doc")
    async def write_doc(payload: RegistryDocSchema):
        _require_local_registry()
        from ahub.agent_registry import lan_urls, write_registration_doc
        public_base_url = payload.public_base_url
        if not public_base_url:
            info = lan_urls()
            public_base_url = info.get("baseUrl") if info.get("success") else "http://127.0.0.1:8000"
        return {"success": True, "path": write_registration_doc(public_base_url), "publicBaseUrl": public_base_url}

    @router.get("/api/agent-registry/doc")
    async def read_doc():
        _require_local_registry()
        from ahub.agent_registry import REGISTRY_DOC, lan_urls, write_registration_doc
        if not REGISTRY_DOC.exists():
            info = lan_urls()
            write_registration_doc(info.get("baseUrl") if info.get("success") else "http://127.0.0.1:8000")
        return {"success": True, "path": str(REGISTRY_DOC), "content": REGISTRY_DOC.read_text(encoding="utf-8")}

    @router.get("/api/agent-registry/{agent_id}")
    async def get_record(agent_id: str):
        _require_local_registry()
        from ahub.agent_registry import find_agent
        record = find_agent(agent_id)
        return {"success": True, "agent": record} if record else {"success": False, "error": "Agent ID not found"}

    return router
