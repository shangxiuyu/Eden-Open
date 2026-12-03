"""Application service for local and hosted Agent registration.

Hosted registrations are deliberately limited to reverse-connect Gateway
Agents.  They contain no process, filesystem, URL-adapter, or tenant secret
configuration and are persisted through the tenant repository rather than the
machine-wide local YAML file.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Mapping
import asyncio
from typing import Any, Optional, Union

from ahub.agent_factory import build_agent
from ahub.config import ConfigLoader
from ahub.pi_skills import PiSkillConfigurationError, build_pi_skill_manifest
from ahub.security import require_agent_capability


FetchMetadata = Callable[[str], Awaitable[dict[str, str]]]
ValidateMcp = Callable[[dict[str, Any]], Awaitable[Optional[str]]]
Broadcast = Callable[[], Awaitable[None]]
CountAgents = Callable[[Optional[str]], Union[int, Awaitable[int]]]


class AgentCreationError(ValueError):
    """A request that is valid JSON but cannot become an Agent."""


def _text(value: Any, field: str, *, required: bool = False, limit: int = 500) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise AgentCreationError(f"{field} must be a string")
    value = value.strip()
    if required and not value:
        raise AgentCreationError(f"{field} is required")
    if len(value) > limit:
        raise AgentCreationError(f"{field} is too long")
    return value


MAX_AGENTS = 50


class AgentCreationService:
    """Coordinates registration without giving HTTP routes persistence access."""

    def __init__(
        self,
        hub: Any,
        repositories: Any,
        broadcast: Broadcast,
        count_agents: Optional[CountAgents] = None,
    ):
        self._hub = hub
        self._repositories = repositories
        self._broadcast = broadcast
        self._count_agents = count_agents

    async def _count_for_tenant(self, tenant_id: Optional[str]) -> int:
        if self._count_agents is not None:
            res = self._count_agents(tenant_id)
            if asyncio.iscoroutine(res):
                return await res
            return res
        if tenant_id:
            owned = [
                a for a in self._hub.registered_agents.values()
                if getattr(a, "owner_user_id", None) == tenant_id
            ]
            if owned:
                return len(owned)
        return len([
            a for a in self._hub.registered_agents.values()
            if getattr(a, "id", None) not in {"ws-bridge", "__favorites__"}
            and getattr(a, "name", None) != "ws-bridge"
            and getattr(a, "__class__", None) and a.__class__.__name__ != "WebSocketBridgeAgent"
        ])

    async def create_hosted(self, tenant_id: str, raw: Mapping[str, Any]) -> dict[str, Any]:
        """Create a tenant-owned, reverse-connect Agent placeholder.

        A remote client subsequently proves control of this identity with a
        credential through ``/ws/agent/connect``.  It cannot request a local
        subprocess or an arbitrary outbound adapter from the hosted server.
        """
        tenant_id = _text(tenant_id, "tenant_id", required=True, limit=200)
        current_count = await self._count_for_tenant(tenant_id)
        if current_count >= MAX_AGENTS:
            raise AgentCreationError(f"Agent 数量已达到上限（最多 {MAX_AGENTS} 个）")
        kind = _text(raw.get("type"), "type", required=True, limit=80).lower().replace("-", "_")
        config = dict(raw)
        require_agent_capability(kind, config)
        if kind not in {"socket", "gateway", "gateway_agent"}:
            raise AgentCreationError("Hosted mode supports only remote socket agents")
        if config.get("command") or config.get("cwd") or config.get("working_dir") or config.get("install_path"):
            raise AgentCreationError("Remote agents cannot include local runtime configuration")
        transport = config.get("transport")
        if transport not in (None, "", "websocket"):
            raise AgentCreationError("Remote agents must use websocket transport")

        name = _text(config.get("name"), "name", required=True, limit=120)
        avatar = _text(config.get("avatar"), "avatar", limit=2000)
        description = _text(config.get("description"), "description", limit=4000)
        requested_id = _text(config.get("agent_id"), "agent_id", limit=200)
        agent_id = requested_id or f"remote_{uuid.uuid4().hex}"
        if self._hub.get_agent(agent_id) is not None:
            raise AgentCreationError("agent id is already registered")

        record = await self._repositories.remote_agents.create(
            tenant_id,
            agent_id,
            name=name,
            avatar=avatar or None,
            description=description or None,
            raw_fallback=bool(config.get("raw_fallback", True)),
        )
        try:
            agent = build_agent("socket", {
                "type": "socket",
                "transport": "websocket",
                "agent_id": agent_id,
                "name": name,
                "avatar": avatar,
                "description": description,
                "raw_fallback": record["rawFallback"],
            })
            if agent is None:
                raise RuntimeError("remote Agent factory did not return an Agent")
            agent.owner_user_id = tenant_id
            self._hub.register(agent)
        except Exception:
            await self._repositories.remote_agents.forget(tenant_id, agent_id)
            await self._repositories.agents.forget(tenant_id, agent_id)
            raise

        await self._broadcast()
        return {"success": True, "agentId": agent_id, "agent": record}

    async def restore_hosted_agents(self) -> int:
        """Restore durable hosted placeholders before room recovery."""
        restored = 0
        for record in await self._repositories.remote_agents.system_list():
            if self._hub.get_agent(record["agentId"]) is not None:
                continue
            agent = build_agent("socket", {
                "type": "socket",
                "transport": "websocket",
                "agent_id": record["agentId"],
                "name": record["name"],
                "avatar": record["avatar"],
                "description": record["description"],
                "raw_fallback": record["rawFallback"],
            })
            if agent is None:
                continue
            agent.owner_user_id = record["tenantId"]
            self._hub.register(agent)
            restored += 1
        return restored

    async def create_local(
        self,
        raw: Mapping[str, Any],
        *,
        fetch_metadata: FetchMetadata,
        validate_mcp: ValidateMcp,
        set_owner: Callable[[str, str], Awaitable[None]],
        tenant_id: Optional[str],
    ) -> dict[str, Any]:
        """Preserve the desktop YAML workflow behind the same API boundary."""
        current_count = await self._count_for_tenant(tenant_id)
        if current_count >= MAX_AGENTS:
            raise AgentCreationError(f"Agent 数量已达到上限（最多 {MAX_AGENTS} 个）")
        config = dict(raw)
        kind = _text(config.get("type"), "type", required=True, limit=80)
        require_agent_capability(kind, config)
        if kind == "web" and config.get("url"):
            metadata = await fetch_metadata(_text(config["url"], "url", required=True, limit=2000))
            if metadata.get("url"):
                config["url"] = metadata["url"]
            if not _text(config.get("name"), "name") and metadata.get("name"):
                config["name"] = metadata["name"]
            if not _text(config.get("avatar"), "avatar") and metadata.get("avatar"):
                config["avatar"] = metadata["avatar"]

        name = _text(config.get("name"), "name", required=True, limit=120)
        if kind == "pi_agent" and config.get("skill_paths") is not None:
            try:
                selected_skills = build_pi_skill_manifest(
                    config["skill_paths"],
                    strict=True,
                )
            except PiSkillConfigurationError as exc:
                raise AgentCreationError(str(exc)) from exc
            config["skill_paths"] = [
                {"name": item["name"], "path": item["path"]}
                for item in selected_skills
            ]
        if not config.get("agent_id"):
            from ahub.agent_address import unique_agent_address
            config["agent_id"] = unique_agent_address(name, self._hub.registered_agents.keys())
        if kind == "mcp":
            validation_error = await validate_mcp(config)
            if validation_error:
                raise AgentCreationError(validation_error.replace("Error: ", "", 1))
        ConfigLoader.save_agent_config(config, "ahub.yaml")
        ConfigLoader.load_agents(self._hub, [config])
        agent = self._hub.get_agent(config["agent_id"])
        if agent is None:
            raise RuntimeError("Agent config was saved but could not be loaded")
        if tenant_id:
            agent.owner_user_id = tenant_id
            await set_owner(agent.id, tenant_id)
        await self._broadcast()
        return {
            "success": True,
            "message": f"Agent {name} created successfully.",
            "agentId": config["agent_id"],
        }
