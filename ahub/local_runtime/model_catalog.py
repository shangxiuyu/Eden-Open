"""Dynamic local model catalog & live hot-switching for Eden local_runtime v2.

Inspired by Orca's `agent-model-catalog`:
  - Never hardcodes static model lists for local CLI agents.
  - Queries the live CLI protocol (ACP `new_session` models/configOptions,
    Codex `app-server` `model/list`, Claude Code local settings) and caches
    results with a bounded TTL.
  - Supports in-place hot switching via `POST /api/local-runtime/agents/{agent_id}/model`.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .local_runtime_agent import LocalRuntimeAgent
from .transports.acp_transport import AcpTransport
from .transports.claude_stream import ClaudeStreamTransport
from .transports.codex_app_server import CodexAppServerTransport


CACHE_TTL_SECONDS = 300.0


@dataclass
class CachedModelCatalog:
    runtime_id: str
    current_model: str
    models: List[Dict[str, str]]
    source: str
    fetched_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        error_msg = ""
        if self.source.startswith("fallback (") and self.source.endswith(")"):
            error_msg = self.source[len("fallback ("):-1].strip()
        lower_err = error_msg.lower()
        needs_auth = any(
            kw in lower_err
            for kw in ("authentication required", "not logged in", "login", "unauthorized", "api key")
        )
        return {
            "runtimeId": self.runtime_id,
            "currentModel": self.current_model,
            "models": list(self.models),
            "source": self.source,
            "error": error_msg or None,
            "needsAuth": needs_auth,
            "supportsSwitch": True,
            "fetchedAt": self.fetched_at,
        }


def _read_claude_local_models(current_override: Optional[str] = None) -> Dict[str, Any]:
    """Read Claude Code's active model & configured model aliases from `~/.claude/settings.json`."""
    settings_path = Path.home() / ".claude" / "settings.json"
    current = (current_override or "").strip()
    seen: Dict[str, Dict[str, str]] = {}

    def _add(mid: str, label: Optional[str] = None, desc: str = "") -> None:
        key = (mid or "").strip()
        if not key or key in seen:
            return
        seen[key] = {"id": key, "label": label or key, "description": desc}

    if settings_path.exists():
        try:
            data = json.loads(settings_path.read_text(encoding="utf-8", errors="ignore"))
            env = data.get("env") if isinstance(data.get("env"), dict) else {}
            if not current:
                current = str(
                    env.get("ANTHROPIC_MODEL")
                    or data.get("model")
                    or ""
                ).strip()
            for env_key, label_hint in (
                ("ANTHROPIC_MODEL", "当前默认"),
                ("ANTHROPIC_DEFAULT_OPUS_MODEL", "Opus"),
                ("ANTHROPIC_DEFAULT_SONNET_MODEL", "Sonnet"),
                ("ANTHROPIC_DEFAULT_HAIKU_MODEL", "Haiku"),
            ):
                val = str(env.get(env_key) or "").strip()
                if val:
                    _add(val, val, f"来自 ~/.claude/settings.json ({label_hint})")
            model_settings = data.get("modelSettings")
            if isinstance(model_settings, dict):
                for mkey in model_settings.keys():
                    _add(str(mkey), str(mkey), "已配置模型")
        except Exception:
            pass

    for builtin_alias, label in (
        ("sonnet", "Claude Sonnet (默认)"),
        ("opus", "Claude Opus"),
        ("haiku", "Claude Haiku"),
    ):
        _add(builtin_alias, label, "Claude CLI 内置别名")

    if current:
        _add(current, current, "当前活跃模型")

    return {
        "currentModel": current or (next(iter(seen.keys()), "")),
        "models": list(seen.values()),
    }


def _read_codex_config_model() -> str:
    cfg_path = Path.home() / ".codex" / "config.toml"
    if not cfg_path.exists():
        return ""
    try:
        text = cfg_path.read_text(encoding="utf-8", errors="ignore")
        match = re.search(r'^\s*model\s*=\s*"([^"]+)"', text, re.MULTILINE)
        return match.group(1).strip() if match else ""
    except OSError:
        return ""


class LocalModelCatalogService:
    """Caches and serves live model catalogs for LocalRuntimeAgent instances."""

    def __init__(self, *, ttl_seconds: float = CACHE_TTL_SECONDS) -> None:
        self._ttl = ttl_seconds
        self._cache: Dict[str, CachedModelCatalog] = {}

    async def discover(
        self,
        agent: LocalRuntimeAgent,
        *,
        refresh: bool = False,
    ) -> CachedModelCatalog:
        cache_key = agent.id or agent.name
        cached = self._cache.get(cache_key)
        if not refresh and cached is not None and (time.time() - cached.fetched_at) < self._ttl:
            active_model = getattr(agent.transport, "model", None) or cached.current_model
            if active_model and active_model != cached.current_model:
                cached.current_model = active_model
            return cached

        transport = agent.transport
        runtime_id = agent.spec.runtime_id
        current_model = str(getattr(transport, "model", None) or "").strip()
        models: List[Dict[str, str]] = []
        source = "live_probe"

        try:
            if isinstance(transport, AcpTransport):
                probed = await transport.probe_session_models(cwd=agent.working_dir)
                current_model = current_model or str(probed.get("currentModel") or "")
                models = list(probed.get("models") or [])
                source = "acp_live"
            elif isinstance(transport, CodexAppServerTransport):
                probed = await transport.probe_models(cwd=agent.working_dir)
                cfg_model = _read_codex_config_model()
                current_model = current_model or cfg_model or str(probed.get("currentModel") or "")
                models = list(probed.get("models") or [])
                source = "codex_app_server"
            elif isinstance(transport, ClaudeStreamTransport):
                probed = _read_claude_local_models(current_override=current_model)
                current_model = current_model or str(probed.get("currentModel") or "")
                models = list(probed.get("models") or [])
                source = "claude_settings"
        except Exception as exc:
            source = f"fallback ({exc})"

        if current_model and not any(m.get("id") == current_model for m in models):
            models.insert(0, {"id": current_model, "label": current_model, "description": "当前模型"})

        if current_model:
            agent.metadata["localModel"] = current_model
            bound_cfg = str(agent.metadata.get("llm_config") or "").strip()
            if not agent.metadata.get("model") or bound_cfg in ("", "__native__"):
                agent.metadata["model"] = current_model

        entry = CachedModelCatalog(
            runtime_id=runtime_id,
            current_model=current_model,
            models=models,
            source=source,
        )
        self._cache[cache_key] = entry
        return entry

    def update_cached_model(self, agent: LocalRuntimeAgent, model_id: str) -> None:
        cache_key = agent.id or agent.name
        cached = self._cache.get(cache_key)
        if cached is not None:
            cached.current_model = model_id
            if model_id and not any(m.get("id") == model_id for m in cached.models):
                cached.models.insert(0, {"id": model_id, "label": model_id, "description": "当前模型"})

    def invalidate(self, agent: Any) -> None:
        for key in (getattr(agent, "id", None), getattr(agent, "name", None)):
            if key:
                self._cache.pop(key, None)


_GLOBAL_MODEL_CATALOG = LocalModelCatalogService()


def get_local_model_catalog() -> LocalModelCatalogService:
    return _GLOBAL_MODEL_CATALOG


class SwitchModelBody(BaseModel):
    model: str


def create_model_catalog_router(
    hub_getter: Callable[[], Any],
    *,
    catalog: Optional[LocalModelCatalogService] = None,
) -> APIRouter:
    active_catalog = catalog or get_local_model_catalog()
    router = APIRouter(prefix="/api/local-runtime/agents", tags=["local-runtime-models"])

    def _resolve_v2_agent(agent_id: str) -> LocalRuntimeAgent:
        hub = hub_getter()
        agent = hub.get_agent(agent_id) if (hub and hasattr(hub, "get_agent")) else None
        if agent is None and hub and hasattr(hub, "agents"):
            for ag in hub.agents.values():
                if getattr(ag, "name", None) == agent_id or getattr(ag, "id", None) == agent_id:
                    agent = ag
                    break
        if not isinstance(agent, LocalRuntimeAgent):
            raise HTTPException(status_code=404, detail=f"LocalRuntimeAgent `{agent_id}` not found")
        return agent

    @router.get("/{agent_id:path}/models")
    async def list_agent_models(agent_id: str, refresh: bool = False):
        agent = _resolve_v2_agent(agent_id)
        entry = await active_catalog.discover(agent, refresh=refresh)
        return entry.to_dict()

    @router.post("/{agent_id:path}/model")
    async def switch_agent_model(agent_id: str, body: SwitchModelBody):
        agent = _resolve_v2_agent(agent_id)
        model_id = body.model.strip()
        if not model_id:
            raise HTTPException(status_code=400, detail="model must not be empty")
        await agent.set_model(model_id)
        active_catalog.update_cached_model(agent, model_id)
        try:
            from ahub.config import ConfigLoader
            ConfigLoader.update_agent_llm_config(agent.name, "__native__", model=model_id)
        except Exception:
            pass
        try:
            from ahub.services.agent_serializer import invalidate_agent_serialization_cache
            invalidate_agent_serialization_cache(agent)
            invalidate_agent_serialization_cache(agent_id)
        except Exception:
            pass
        return {
            "ok": True,
            "agentId": agent.id,
            "runtimeId": agent.spec.runtime_id,
            "currentModel": model_id,
            "llmConfig": "__native__",
        }

    return router
