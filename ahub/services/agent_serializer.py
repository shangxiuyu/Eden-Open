"""Agent serialization and runtime probe caching service.

Extracted from ahub/server.py so HTTP/WebSocket handlers (such as
agent_profile_api and ws_local_config_commands) can invalidate or query the
agent serialization cache without reverse-importing the server composition root.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Callable, Optional

from ahub.agent_address import make_agent_address
from ahub.web_metadata import apply_known_web_metadata as _apply_known_web_metadata

_AGENT_SERIALIZATION_TIMEOUT_SECONDS = 1.2
_AGENT_SERIALIZATION_TIMED_OUT: dict[str, float] = {}
_AGENT_SERIALIZATION_CACHE: dict[str, dict[str, Any]] = {}
_AGENT_SERIALIZATION_COOLDOWN_SECONDS = 10.0


def _agent_serialization_key(agent: Any) -> str:
    return str(getattr(agent, "id", "") or id(agent))


def invalidate_agent_serialization_cache(agent_or_id: Any = None) -> None:
    """Invalidate serialization cache for a specific agent or all agents."""
    if agent_or_id is None:
        _AGENT_SERIALIZATION_CACHE.clear()
        _AGENT_SERIALIZATION_TIMED_OUT.clear()
        return
    if isinstance(agent_or_id, str):
        _AGENT_SERIALIZATION_CACHE.pop(agent_or_id, None)
        _AGENT_SERIALIZATION_TIMED_OUT.pop(agent_or_id, None)
    else:
        key = _agent_serialization_key(agent_or_id)
        _AGENT_SERIALIZATION_CACHE.pop(key, None)
        _AGENT_SERIALIZATION_TIMED_OUT.pop(key, None)
        aid = getattr(agent_or_id, "id", None)
        aname = getattr(agent_or_id, "name", None)
        if aid:
            _AGENT_SERIALIZATION_CACHE.pop(str(aid), None)
            _AGENT_SERIALIZATION_TIMED_OUT.pop(str(aid), None)
        if aname:
            _AGENT_SERIALIZATION_CACHE.pop(str(aname), None)
            _AGENT_SERIALIZATION_TIMED_OUT.pop(str(aname), None)


def _agent_category(a: Any) -> str:
    """Classify an agent into two running modes: 'local' / 'cloud'."""
    try:
        from ahub.agents import (
            AliceAdapter,
            CLIAgentBase,
            GatewayAgent,
            OpenCodeAdapter,
            StdioAdapter,
            WebAgent,
        )
        from ahub.claude_wrapper import ClaudeWrapperAgent
        from ahub.llm_agent import LLMAgent
    except Exception:
        return "local"

    t = getattr(a, "type", "")
    if isinstance(a, WebAgent) or t == "web" or isinstance(a, LLMAgent) or t in ("llm", "mcp", "cloud"):
        return "cloud"
    if isinstance(
        a,
        (
            ClaudeWrapperAgent,
            OpenCodeAdapter,
            CLIAgentBase,
            StdioAdapter,
            GatewayAgent,
            AliceAdapter,
        ),
    ):
        return "local"
    return "local"


def _cli_runtime_status_metadata(agent: Any, status: str, metadata: dict) -> Optional[dict]:
    """Return non-sensitive availability data for registry-backed agents."""
    runtime_meta = metadata.get("cliRuntime")
    if not isinstance(runtime_meta, dict) or not runtime_meta.get("id"):
        return None
    try:
        from ahub.cli_runtime_registry import get_cli_runtime

        definition = get_cli_runtime(str(runtime_meta["id"]))
    except Exception:
        return None

    installed = status != "not_installed"
    result = {
        "availability": "available" if installed else "not_installed",
        "executable": definition.bin,
        "authStatus": "unknown",
    }
    if not installed:
        result["detail"] = f"Executable '{definition.bin}' was not found"
    return result


def serialize_agent_to_dict(
    a: Any,
    *,
    hub: Any = None,
    builtin_runtime_installed_fn: Optional[Callable[[Any], bool]] = None,
) -> dict[str, Any]:
    """Serialize an agent for the frontend, enriching metadata with effective LLM bindings."""
    meta = dict(getattr(a, "metadata", {}) or {})
    agent_type_value = getattr(a, "type", a.__class__.__name__)
    agent_status = a.status
    meta.setdefault("address", make_agent_address(getattr(a, "name", "") or getattr(a, "id", "")))
    cfg_name = meta.get("llm_config") or getattr(a, "llm_config", None)
    try:
        if cfg_name:
            from ahub.llm_config import get_llm_config_manager

            cfg = get_llm_config_manager().get_config(cfg_name)
            meta["llm_config"] = cfg_name
            if cfg:
                meta.setdefault("model", cfg.model)
                meta.setdefault("provider", cfg.provider)
                meta.setdefault("baseUrl", cfg.base_url)
        from ahub.llm_agent import LLMAgent as _LLMAgent

        if isinstance(a, _LLMAgent):
            meta["model"] = a.model
            meta["baseUrl"] = a.base_url
    except Exception:
        pass

    probed = False
    try:
        from ahub.cli_model_probe import probe_cli_model

        probe = probe_cli_model(a)
        if probe:
            if probe.get("probe"):
                meta["localModelProbe"] = probe["probe"]
            if probe.get("model"):
                meta["localModel"] = probe["model"]
                probed = True
            if probe.get("baseUrl"):
                meta["localBaseUrl"] = probe["baseUrl"]
            if probe.get("wireApi"):
                meta["localModelWireApi"] = probe["wireApi"]
            if probe.get("gateway"):
                meta["localModelIsGateway"] = True
            if not cfg_name and not meta.get("model"):
                if probe.get("probe"):
                    meta["modelProbe"] = probe["probe"]
                if probe.get("model"):
                    meta["model"] = probe["model"]
                if probe.get("baseUrl"):
                    meta["baseUrl"] = probe["baseUrl"]
    except Exception:
        pass

    if cfg_name:
        meta["modelSource"] = "config"
    elif probed:
        meta["modelSource"] = "local"
    else:
        meta["modelSource"] = "inline" if meta.get("model") else "self"
    if hasattr(a, "runtime_source"):
        meta["runtimeSource"] = getattr(a, "runtime_source")
    if hasattr(a, "runtime_warning") and getattr(a, "runtime_warning"):
        meta["runtimeWarning"] = getattr(a, "runtime_warning")
    if hasattr(a, "api_base_url"):
        meta["runtimeApiBaseUrl"] = getattr(a, "api_base_url")
    cli_runtime_status = _cli_runtime_status_metadata(a, agent_status, meta)
    if cli_runtime_status:
        meta["cliRuntimeStatus"] = cli_runtime_status
    try:
        meta["supportsTerminal"] = a.get_terminal_spec(None) is not None
    except Exception:
        meta["supportsTerminal"] = False
    meta["supportsCloudMode"] = bool(getattr(a, "supports_cloud_mode", False))
    if hasattr(a, "mode"):
        meta["executionMode"] = getattr(a, "mode")
    meta["terminalDarkOnly"] = bool(getattr(a, "terminal_dark_only", False))
    try:
        equipped = list(getattr(a, "equipped_skills", []) or [])
        builtin_skills = []
        target_hub = hub or getattr(a, "hub", None)
        for sname in equipped:
            sk = target_hub.skill_manager.get_skill(sname) if getattr(target_hub, "skill_manager", None) else None
            desc = ""
            if sk and getattr(sk, "metadata", None):
                desc = getattr(sk.metadata, "description", "") or ""
            display_name = "eden-system" if sname == "eden_system" else sname
            builtin_skills.append({"name": display_name, "description": desc})
        if builtin_skills:
            meta["builtinSkills"] = builtin_skills
    except Exception:
        pass
    display_name = getattr(a, "name", "")
    display_avatar = getattr(a, "avatar", "")
    if agent_type_value == "web":
        display_name, display_avatar = _apply_known_web_metadata(display_name, display_avatar, meta)
    effective_model = meta.get("model") or getattr(a, "model", None) or meta.get("localModel") or None
    try:
        if effective_model:
            a.model = effective_model
    except Exception:
        pass
    installed_val = builtin_runtime_installed_fn(a) if builtin_runtime_installed_fn else True
    return {
        "id": a.id,
        "name": display_name,
        "avatar": display_avatar,
        "description": a.description if hasattr(a, "description") and a.description else a.__class__.__name__,
        "capabilities": [],
        "status": agent_status,
        "type": agent_type_value,
        "category": _agent_category(a),
        "model": effective_model,
        "installed": installed_val,
        "metadata": meta,
    }


def serialize_agent_to_dict_fast(agent: Any) -> dict[str, Any]:
    """Return a safe roster entry without touching adapter runtime probes."""
    cached = _AGENT_SERIALIZATION_CACHE.get(_agent_serialization_key(agent))
    if cached:
        meta = dict(cached.get("metadata", {}) or {})
        meta["serializationWarning"] = "本地运行时检查超时；可稍后重试。"
        live_meta = getattr(agent, "metadata", {}) or {}
        fresh_model = live_meta.get("model") or getattr(agent, "model", None) or cached.get("model")
        if fresh_model:
            cached["model"] = fresh_model
            meta["model"] = fresh_model
        if live_meta.get("llm_config"):
            meta["llm_config"] = live_meta["llm_config"]
        res = dict(cached)
        res["metadata"] = meta
        return res

    meta = dict(getattr(agent, "metadata", {}) or {})
    meta["serializationWarning"] = "本地运行时检查超时；可稍后重试。"
    meta.setdefault(
        "address",
        make_agent_address(getattr(agent, "name", "") or getattr(agent, "id", "")),
    )
    try:
        if hasattr(agent, "get_terminal_spec"):
            meta.setdefault("supportsTerminal", True)
    except Exception:
        pass
    effective_model = meta.get("model") or getattr(agent, "model", None) or meta.get("localModel") or None
    return {
        "id": getattr(agent, "id", ""),
        "name": getattr(agent, "name", ""),
        "avatar": getattr(agent, "avatar", ""),
        "description": getattr(agent, "description", "") or agent.__class__.__name__,
        "capabilities": [],
        "status": "unavailable",
        "type": getattr(agent, "type", agent.__class__.__name__),
        "category": _agent_category(agent),
        "model": effective_model,
        "installed": True,
        "metadata": meta,
    }


async def serialize_agent_to_dict_bounded(
    agent: Any,
    *,
    serializer_fn: Optional[Callable[[Any], dict[str, Any]]] = None,
    timeout_seconds: float = _AGENT_SERIALIZATION_TIMEOUT_SECONDS,
    cooldown_seconds: float = _AGENT_SERIALIZATION_COOLDOWN_SECONDS,
) -> dict[str, Any]:
    """Serialize one roster entry without allowing a local adapter to block IO."""
    key = _agent_serialization_key(agent)
    now = time.monotonic()
    last_timeout = _AGENT_SERIALIZATION_TIMED_OUT.get(key)
    if last_timeout and (now - last_timeout) < cooldown_seconds:
        return serialize_agent_to_dict_fast(agent)
    target_fn = serializer_fn or serialize_agent_to_dict
    try:
        payload = await asyncio.wait_for(
            asyncio.to_thread(target_fn, agent),
            timeout=timeout_seconds,
        )
    except asyncio.TimeoutError:
        _AGENT_SERIALIZATION_TIMED_OUT[key] = time.monotonic()
        return serialize_agent_to_dict_fast(agent)
    except Exception:
        return serialize_agent_to_dict_fast(agent)
    _AGENT_SERIALIZATION_TIMED_OUT.pop(key, None)
    _AGENT_SERIALIZATION_CACHE[key] = payload
    return payload

