"""External agent registry helper service."""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict, Optional
from fastapi import Request

from ahub.config import ConfigLoader


def registry_record_to_agent_config(record: Dict[str, Any], alias: Optional[str] = None) -> Dict[str, Any]:
    agent_id = str(record["agent_id"])
    return {
        "agent_id": agent_id,
        "name": str(alias or record.get("name") or agent_id),
        "type": "socket",
        "avatar": record.get("avatar") or "🤝",
        "description": record.get("description") or "外部注册中心 Agent，等待远端连接接管。",
        "raw_fallback": True,
        "metadata": {
            "registryAgentId": agent_id,
            "registryOwner": record.get("owner"),
            "registryHomepage": record.get("homepage"),
            "registryStatus": "waiting_for_connection",
            "protocolVersion": record.get("protocol_version") or "ahub-ws-v1",
            "endpointHint": record.get("endpoint_hint"),
            "capabilities": record.get("capabilities") or [],
        },
    }


def ensure_registry_shadow_agent_for_hub(hub: Any, record: Dict[str, Any], alias: Optional[str] = None):
    existing = hub.get_agent(record["agent_id"])
    if existing:
        return existing, False

    config_dict = registry_record_to_agent_config(record, alias=alias)
    try:
        ConfigLoader.save_agent_config(config_dict, "ahub.yaml")
    except ValueError:
        config_dict["name"] = f"{config_dict['name']} ({config_dict['agent_id']})"
        ConfigLoader.save_agent_config(config_dict, "ahub.yaml")
    ConfigLoader.load_agents(hub, [config_dict])
    agent = hub.get_agent(record["agent_id"])
    return agent, True


def gateway_url_for_request(request: Request) -> str:
    base_url = str(request.base_url).rstrip("/")
    ws_base = base_url.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    return f"{ws_base}/ws/agent/connect"


async def register_external_agent_for_hub(
    agent_data: Any,
    request: Request,
    *,
    hub: Any,
    agent_to_dict_fn: Callable[[Any], Dict[str, Any]],
    broadcast_agents_fn: Callable[[], Awaitable[None]],
) -> Dict[str, Any]:
    """Register metadata for an external agent and create its AHub shadow."""
    try:
        from ahub.agent_registry import sync_to_github, upsert_agent

        record = upsert_agent(
            {
                "agent_id": agent_data.agent_id,
                "name": agent_data.name,
                "description": agent_data.description,
                "avatar": agent_data.avatar,
                "owner": agent_data.owner,
                "homepage": agent_data.homepage,
                "endpoint_hint": agent_data.endpoint_hint,
                "capabilities": agent_data.capabilities or [],
                "protocol_version": agent_data.protocol_version or "ahub-ws-v1",
                "metadata": agent_data.metadata or {},
            }
        )
        agent, created = ensure_registry_shadow_agent_for_hub(hub, record)
        sync_result = sync_to_github(record)
        await broadcast_agents_fn()
        return {
            "success": True,
            "agent": agent_to_dict_fn(agent) if agent else None,
            "record": record,
            "createdShadow": created,
            "sync": sync_result,
            "gatewayUrl": gateway_url_for_request(request),
        }
    except ValueError as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        return {"success": False, "error": f"Failed to register external agent: {str(e)}"}


async def explain_external_agent_registration_payload(request: Request) -> Dict[str, Any]:
    base_url = str(request.base_url).rstrip("/")
    return {
        "success": False,
        "error": "Use POST with Content-Type: application/json to register an external agent.",
        "method": "POST",
        "registryUrl": f"{base_url}/api/agent-registry/register",
        "gatewayUrl": gateway_url_for_request(request),
        "example": {
            "agent_id": "friend-demo-agent",
            "name": "朋友的 Demo Agent",
            "description": "运行在朋友电脑上的本地 Agent",
            "capabilities": ["chat"],
        },
    }

