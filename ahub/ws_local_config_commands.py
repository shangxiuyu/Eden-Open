"""Local configuration and host-integration WebSocket commands."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Optional

from ahub.security import CapabilityDenied, require_capability


class LocalConfigCommandHandler:
    command_names = frozenset({
        "refresh_agents",
        "get_skills",
        "get_llm_configs",
        "add_llm_config",
        "update_llm_config",
        "delete_llm_config",
        "scan_local_models",
        "probe_llm_configs",
        "update_agent_config",
        "update_agent_model",
        "shadow_ask_result",
    })
    read_commands = frozenset({"get_skills", "get_llm_configs"})

    def __init__(
        self,
        *,
        hub: Any,
        agent_manager: Any,
        send: Callable[[Any, dict[str, Any]], Awaitable[None]],
        user_id_of: Callable[[Any], Optional[str]],
        scope_for_user: Callable[[Optional[str]], Optional[str]],
        owns_agent: Callable[[Any, Optional[str]], bool],
        llm_dto: Callable[[str, Any], dict[str, Any]],
        broadcast_llm: Callable[[Any], Awaitable[None]],
        broadcast_agents: Callable[[], Awaitable[None]],
        audit: Callable[..., Awaitable[None]],
    ):
        self._hub = hub
        self._agent_manager = agent_manager
        self._send = send
        self._user_id_of = user_id_of
        self._scope = scope_for_user
        self._owns_agent = owns_agent
        self._llm_dto = llm_dto
        self._broadcast_llm = broadcast_llm
        self._broadcast_agents = broadcast_agents
        self._audit = audit

    async def handle(
        self, websocket: Any, user_id: Optional[str], name: str, raw: dict[str, Any]
    ) -> bool:
        if name not in self.command_names:
            return False
        if name not in self.read_commands and not await self._require_local(websocket):
            if name == "scan_local_models":
                await self._send(websocket, {
                    "type": "local_scan_result",
                    "data": {
                        "discovered": 0,
                        "imported": [],
                        "skipped": 0,
                        "error": "当前运行模式不允许扫描本机环境变量或 CLI 配置",
                        "code": "local_capability_disabled",
                    },
                })
            return True
        payload = raw.get("data") or {}
        if name == "refresh_agents":
            self._agent_manager.discover_and_register()
            await self._broadcast_agents()
        elif name == "get_skills":
            await self._skills(websocket, user_id)
        elif name == "get_llm_configs":
            await self._configs(websocket)
        elif name == "add_llm_config":
            await self._add(websocket, user_id, payload)
        elif name == "update_llm_config":
            await self._update(websocket, user_id, payload)
        elif name == "delete_llm_config":
            await self._delete(websocket, user_id, payload)
        elif name == "scan_local_models":
            await self._scan(websocket, payload)
        elif name == "probe_llm_configs":
            await self._probe(websocket, payload)
        elif name in {"update_agent_config", "update_agent_model"}:
            await self._update_agent(websocket, user_id, name, payload)
        else:
            from ahub.shadow_bridge import resolve_shadow_ask
            resolve_shadow_ask(
                payload.get("requestId"),
                bool(payload.get("ok")),
                payload.get("answer") or "",
                payload.get("error") or "",
                payload.get("images") if isinstance(payload.get("images"), list) else [],
            )
        return True

    async def _require_local(self, websocket: Any) -> bool:
        try:
            require_capability("local_process")
            return True
        except CapabilityDenied:
            await self._send(websocket, {
                "type": "error",
                "data": {
                    "code": "local_capability_disabled",
                    "message": "Local configuration is disabled in hosted mode",
                },
            })
            return False

    async def _skills(self, websocket: Any, user_id: Optional[str]) -> None:
        manager = self._hub.skill_manager
        skills = [{
            "name": skill.name,
            "description": skill.metadata.description if skill.metadata else skill.name,
            "tools": [tool["function"]["name"] for tool in skill.tools],
        } for skill in manager.skills.values()]
        await self._send(websocket, {
            "type": "skills_list",
            "data": {
                "skills": skills,
                "path": manager.skills_dir if self._scope(user_id) is None else None,
            },
        })

    @staticmethod
    def _manager():
        from ahub.llm_config import get_llm_config_manager
        return get_llm_config_manager()

    async def _configs(self, websocket: Any) -> None:
        manager = self._manager()
        await self._send(websocket, {
            "type": "llm_configs_list",
            "data": {"configs": [self._llm_dto(name, config) for name, config in manager.configs.items()]},
        })

    async def _audit_change(
        self, websocket: Any, config_id: str, operation: str, **metadata: Any
    ) -> None:
        user_id = self._user_id_of(websocket)
        await self._audit(
            "llm.configuration.change",
            "success",
            actor_id=user_id,
            tenant_id=self._scope(user_id),
            resource_type="llm_config",
            resource_id=config_id,
            metadata={"operation": operation, **metadata},
        )

    async def _add(
        self, websocket: Any, user_id: Optional[str], payload: dict[str, Any]
    ) -> None:
        name = str(payload.get("name") or "").strip()
        if not name:
            return
        manager = self._manager()
        requested_name = name
        suffix = 2
        while name in manager.configs:
            name = f"{requested_name} {suffix}"
            suffix += 1
        manager.add_config(name, {
            "provider": payload.get("provider", "openai"),
            "model": payload.get("model"),
            "base_url": payload.get("baseUrl"),
            "api_key": payload.get("apiKey"),
            "enabled": payload.get("enabled", True),
            "description": payload.get("description", ""),
        })
        await self._broadcast_llm(websocket)
        await self._audit_change(websocket, name, "add")

    async def _update(
        self, websocket: Any, user_id: Optional[str], payload: dict[str, Any]
    ) -> None:
        manager = self._manager()
        config_id = payload.get("id")
        updates = payload.get("updates") if isinstance(payload.get("updates"), dict) else {}
        if config_id not in manager.configs:
            return
        config = manager.configs[config_id]
        mapping = {
            "model": "model", "baseUrl": "base_url", "apiKey": "api_key",
            "provider": "provider", "description": "description", "enabled": "enabled",
        }
        for source, target in mapping.items():
            if source in updates:
                # Password fields return blank after a config reload because
                # secrets are never sent back to browsers. Preserve an existing
                # key when a client saves that untouched blank field.
                if source == "apiKey" and isinstance(updates[source], str) and not updates[source].strip():
                    continue
                setattr(config, target, updates[source])
        from ahub.llm_local import resolve_base_url
        config.base_url = resolve_base_url(config.provider, config.api_key, config.base_url)
        manager._save_configs()
        await self._broadcast_llm(websocket)
        await self._audit_change(websocket, config_id, "update", fields=sorted(updates))

        if "model" in updates and config.model:
            from ahub.cli_model_apply import apply_model_for_agent
            for agent in self._hub.registered_agents.values():
                metadata = getattr(agent, "metadata", None) or {}
                bound_name = metadata.get("llm_config") or getattr(agent, "llm_config", None)
                if bound_name == config_id and not metadata.get("model"):
                    apply_model_for_agent(
                        agent, config.model, provider=config.provider, base_url=config.base_url
                    )

    async def _delete(
        self, websocket: Any, user_id: Optional[str], payload: dict[str, Any]
    ) -> None:
        config_id = payload.get("id")
        if not config_id:
            return
        self._manager().remove_config(config_id)
        await self._broadcast_llm(websocket)
        await self._audit_change(websocket, config_id, "delete")

    async def _scan(self, websocket: Any, payload: dict[str, Any]) -> None:
        from ahub import llm_local
        from ahub.llm_config import import_scan_candidates
        manager = self._manager()
        try:
            candidates = llm_local.scan_local(payload.get("sources") or ["env", "cli", "files"])
        except Exception as exc:
            await self._send(websocket, {
                "type": "local_scan_result",
                "data": {
                    "discovered": 0,
                    "imported": [],
                    "skipped": 0,
                    "error": f"扫描本地模型配置失败：{exc}",
                    "code": "scan_failed",
                },
            })
            return
        imported, skipped = import_scan_candidates(manager, candidates)
        await self._broadcast_llm(websocket)
        await self._send(websocket, {
            "type": "local_scan_result",
            "data": {
                "discovered": len(candidates),
                "imported": [{
                    "name": item["name"], "provider": item["provider"],
                    "model": item["model"], "hasKey": bool(item.get("apiKey")),
                    "source": item.get("source", ""),
                } for item in imported],
                "skipped": len(skipped),
            },
        })

    async def _probe(self, websocket: Any, payload: dict[str, Any]) -> None:
        from ahub import llm_local
        manager = self._manager()
        wanted = set(payload.get("ids") or [])
        configs = [{
            "id": name,
            "provider": config.provider,
            "model": config.model,
            "baseUrl": config.base_url,
            "apiKey": config.api_key,
        } for name, config in manager.configs.items() if not wanted or name in wanted]
        health = await llm_local.probe_all(configs)
        await self._send(websocket, {
            "type": "llm_config_health", "data": {"health": health},
        })

    async def _update_agent(
        self, websocket: Any, user_id: Optional[str], name: str, payload: dict[str, Any]
    ) -> None:
        agent_id = payload.get("agentId")
        from urllib.parse import unquote
        agent = self._hub.get_agent(agent_id) if agent_id else None
        if not agent and agent_id:
            agent = self._hub.get_agent(unquote(str(agent_id)))
        if not agent and agent_id:
            for candidate in self._hub.registered_agents.values():
                if (candidate.id == agent_id or candidate.name == agent_id or
                    getattr(candidate, "address", None) == agent_id):
                    agent = candidate
                    break
        if not agent or not self._owns_agent(agent, user_id):
            if websocket:
                await self._send(websocket, {
                    "type": "agent_config_updated",
                    "data": {
                        "agentId": agent_id,
                        "applied": False,
                        "error": "智能体不存在或无权配置",
                        "warnings": ["Agent not found or access denied"],
                    },
                })
            return
        apply_res = None
        if name == "update_agent_config":
            updates = payload.get("updates") if isinstance(payload.get("updates"), dict) else {}
            profile_fields = {}
            if "name" in updates:
                new_name = str(updates["name"]).strip()
                if new_name:
                    agent.name = new_name
                    profile_fields["name"] = new_name
            if "description" in updates:
                new_desc = str(updates["description"])
                agent.description = new_desc
                profile_fields["description"] = new_desc
            if "avatar" in updates:
                new_avatar = str(updates["avatar"]).strip()
                if new_avatar:
                    agent.avatar = new_avatar
                    profile_fields["avatar"] = new_avatar
            if profile_fields:
                from ahub.config import ConfigLoader
                ConfigLoader.update_agent_fields(agent.id, profile_fields, "ahub.yaml")
                if getattr(agent, "name", None) and agent.name != agent.id:
                    ConfigLoader.update_agent_fields(agent.name, profile_fields, "ahub.yaml")
            if "llm_config" in updates:
                from ahub.model_switcher import apply_agent_llm_config
                apply_res = await apply_agent_llm_config(
                    agent, updates["llm_config"], updates.get("model", "")
                )
        else:
            model = payload.get("model")
            if model is None:
                return
            from ahub.model_switcher import apply_agent_model_override
            apply_res = await apply_agent_model_override(agent, model)

        # 立即清除该智能体的序列化缓存，确保随后广播或查询拿到最新状态
        try:
            from ahub.services.agent_serializer import invalidate_agent_serialization_cache
            invalidate_agent_serialization_cache(agent)
            invalidate_agent_serialization_cache(agent_id)
        except Exception:
            pass

        if websocket and apply_res is not None:
            await self._send(websocket, {
                "type": "agent_config_updated",
                "data": {
                    "agentId": agent.id,
                    "applied": getattr(apply_res, "applied", True),
                    "warnings": getattr(apply_res, "warnings", []),
                    "effectiveModel": getattr(apply_res, "effective_model", None),
                },
            })

        await self._broadcast_agents()

