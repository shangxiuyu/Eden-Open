"""Unified model switching for AHub agents.

This module centralizes the scattered "bind llm_config / apply model" logic so
new local agents can add one adapter path instead of growing websocket handler
branches. The first version intentionally preserves existing behavior while
returning a structured result for UI/debugging.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional


@dataclass
class ModelApplyResult:
    supported: bool
    applied: bool
    method: str
    restart_required: bool = False
    restarted: bool = False
    written_files: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    effective_model: Optional[str] = None
    effective_provider: Optional[str] = None
    effective_base_url: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _ensure_metadata(agent) -> dict:
    if not hasattr(agent, "metadata") or agent.metadata is None:
        agent.metadata = {}
    return agent.metadata


def _add_warning(result: ModelApplyResult, message: str):
    if message and message not in result.warnings:
        result.warnings.append(message)


def _unsupported_reason(agent) -> Optional[str]:
    agent_type = getattr(agent, "type", "")
    if agent_type == "web":
        return "Web agents run in the browser page and manage their own model; AHub cannot change their backend model"
    if agent_type == "mcp":
        return "MCP agents do not expose a model switching contract yet"
    return None


def _model_env_updates(agent, model: str, provider: Optional[str] = None) -> dict[str, str]:
    return {
        "ANTHROPIC_MODEL": model,
        "OPENAI_MODEL": model,
        "LLM_MODEL": model,
        "AHUB_LLM_MODEL": model,
    }


def _pi_coding_env_updates(agent, llm_config, model: str) -> dict[str, str]:
    """Map an Eden LLM binding to Pi Coding Agent's RPC CLI arguments."""
    if getattr(agent, "type", "") != "pi_coding_agent" or not llm_config:
        return {}

    from ahub.pi_plugins import normalize_pi_provider, pi_provider_environment

    base_url = getattr(llm_config, "base_url", None)
    return pi_provider_environment(
        model or str(llm_config.model or ""),
        normalize_pi_provider(llm_config.provider, base_url),
        base_url,
        llm_config.api_key,
    )


async def _restart_pi_sessions(agent) -> bool:
    """Make a hot model switch take effect for already-open Pi rooms."""
    if getattr(agent, "type", "") != "pi_coding_agent":
        return False
    session_ids = list(getattr(agent, "_sessions", {}) or {})
    close_session = getattr(agent, "close_session", None)
    if not callable(close_session):
        return False
    for session_id in session_ids:
        await close_session(session_id)
    return bool(session_ids)


async def apply_agent_llm_config(
    agent,
    llm_config_name: str,
    model_override: str = "",
) -> ModelApplyResult:
    """Bind an agent to a named llm_config and apply it to the live runtime."""
    from ahub.config import ConfigLoader
    from ahub.process_manager import process_manager
    from ahub.agents import get_llm_env_vars, OpenCodeAdapter
    from ahub.llm_agent import LLMAgent, model_supports_vision
    from ahub.llm_config import get_llm_config_manager

    result = ModelApplyResult(
        supported=True,
        applied=False,
        method="metadata",
    )
    if not agent:
        result.supported = False
        result.method = "missing_agent"
        _add_warning(result, "Agent not found")
        return result

    unsupported = _unsupported_reason(agent)
    if unsupported:
        result.supported = False
        result.method = "unsupported"
        _add_warning(result, unsupported)
        meta = _ensure_metadata(agent)
        meta["modelApply"] = result.to_dict()
        return result

    from ahub.eden_gateway import is_eden_llm_config_name, is_eden_model, is_eden_only_agent
    if is_eden_only_agent(agent):
        if (llm_config_name and not is_eden_llm_config_name(llm_config_name)) or (
            model_override and not is_eden_model(model_override)
        ):
            result.supported = False
            result.method = "unsupported"
            _add_warning(result, "该官方内置智能体仅支持使用 Eden 官方内置大模型")
            meta = _ensure_metadata(agent)
            meta["modelApply"] = result.to_dict()
            return result

    bound = get_llm_config_manager().get_config(llm_config_name)
    is_eden = llm_config_name in ("Eden 官方内置大模型", "eden") or (
        not bound and bool(model_override and model_override.startswith("eden-"))
    )

    if is_eden:
        if not model_override:
            agent_name_lower = (getattr(agent, "name", "") or "").lower()
            agent_type = getattr(agent, "agent_type", "") or getattr(agent, "type", "")
            if agent_name_lower == "eve" or agent_type == "eve":
                effective_model = "eden-flash"
            elif agent_name_lower == "eden" or "pi_coding" in agent_type or agent_type == "eden":
                effective_model = "eden-code"
            else:
                effective_model = "eden-main"
        else:
            effective_model = model_override

        result.effective_model = effective_model
        result.effective_provider = "eden"
        result.effective_base_url = None

        ConfigLoader.update_agent_llm_config(
            agent.name,
            "Eden 官方内置大模型",
            model=effective_model,
        )

        new_env = get_llm_env_vars(agent.name, "Eden 官方内置大模型")
        new_env.update(_model_env_updates(agent, effective_model, "eden"))

        if getattr(agent, "type", "") == "pi_coding_agent":
            # Resolve the same credential description the agent launches with.
            # Rebuilding it here from the user's default LLM config instead is
            # how a hot switch could land on a provider the launch path never
            # agreed to.
            try:
                from ahub.eden_gateway import get_eden_builtin_credentials
                from ahub.pi_plugins import pi_provider_environment

                cli_model, prov, base_url, api_key = get_eden_builtin_credentials(effective_model)
                new_env.update(pi_provider_environment(cli_model, prov, base_url, api_key))
            except Exception:
                new_env["PI_CODING_MODEL"] = effective_model
            if hasattr(agent, "model"):
                agent.model = effective_model

        if hasattr(agent, "runtime") and hasattr(agent.runtime, "env"):
            agent.runtime.env.update(new_env)
            result.method = "env"
        elif hasattr(agent, "runtime_env") and isinstance(agent.runtime_env, dict):
            agent.runtime_env.update(new_env)
            result.method = "env"

        meta = _ensure_metadata(agent)
        meta["llm_config"] = "Eden 官方内置大模型"
        meta["model"] = effective_model

        from ahub.llm_agent import LLMAgent, model_supports_vision
        if isinstance(agent, LLMAgent):
            agent.model = effective_model
            agent.api_key = None
            agent.base_url = None
            agent.supports_vision = model_supports_vision(agent.model)
            agent._owned_provider = None
            result.method = "hot_swap"
            result.applied = True
        elif getattr(agent, "type", "") == "pi_coding_agent":
            agent.model = effective_model
            result.method = "env"
            result.applied = True
        try:
            agent.model = effective_model
        except Exception:
            pass
        if hasattr(agent, "llm_config"):
            agent.llm_config = "Eden 官方内置大模型"

        from ahub.cli_model_apply import apply_model_for_agent
        notes_before = len(result.warnings)
        written = apply_model_for_agent(
            agent,
            effective_model,
            provider="eden",
            base_url=None,
            api_key=None,
            notes=result.warnings,
        )
        if written:
            result.written_files.append(written)
            result.applied = True
            if result.method == "metadata":
                result.method = "config_file"
        elif len(result.warnings) > notes_before:
            result.applied = False
            result.method = "config_failed"
        else:
            result.applied = True

        if isinstance(agent, OpenCodeAdapter):
            result.method = "restart"
            result.restart_required = True
            await agent.stop()
            await agent.start()
            result.restarted = True
            result.applied = True
        elif written and agent.__class__.__name__ == "LocalRuntimeAgent":
            meta["localModel"] = effective_model
            try:
                from ahub.local_runtime.model_catalog import get_local_model_catalog
                get_local_model_catalog().invalidate(agent)
            except Exception:
                pass
            try:
                await agent.stop()
                result.restarted = True
            except Exception:
                pass
            result.method = "config_restart" if result.restarted else "config_file"
            result.applied = True

        meta["modelApply"] = result.to_dict()
        return result

    effective_model = model_override or (bound.model if bound else "")
    result.effective_model = effective_model or None
    result.effective_provider = bound.provider if bound else None
    result.effective_base_url = bound.base_url if bound else None

    ConfigLoader.update_agent_llm_config(
        agent.name,
        llm_config_name,
        model=effective_model,
    )

    new_env = get_llm_env_vars(agent.name, llm_config_name)
    pi_env = _pi_coding_env_updates(agent, bound, effective_model)
    # Pi's native RPC CLI has its own explicit provider contract. Do not hand
    # it generic OPENAI_* aliases, which can make a non-OpenAI binding appear
    # as a second provider.
    if getattr(agent, "type", "") == "pi_coding_agent":
        new_env = pi_env
    else:
        new_env.update(pi_env)
    if model_override:
        new_env.update(_model_env_updates(agent, model_override, bound.provider if bound else None))

    if hasattr(agent, "runtime") and hasattr(agent.runtime, "env"):
        agent.runtime.env.update(new_env)
        result.method = "env"
    elif hasattr(agent, "runtime_env") and isinstance(agent.runtime_env, dict):
        agent.runtime_env.update(new_env)
        result.method = "env"

    meta = _ensure_metadata(agent)
    meta["llm_config"] = llm_config_name
    meta["model"] = effective_model

    if isinstance(agent, LLMAgent):
        if bound:
            agent.model = effective_model or bound.model
            agent.api_key = bound.api_key
            agent.base_url = bound.base_url
            agent.supports_vision = model_supports_vision(agent.model)
            agent._owned_provider = None
            result.method = "hot_swap"
            result.applied = True
    try:
        agent.model = effective_model
    except Exception:
        pass
    if hasattr(agent, "llm_config"):
        agent.llm_config = llm_config_name

    if getattr(agent, "type", "") == "pi_coding_agent":
        if hasattr(agent, "model"):
            agent.model = effective_model
        if await _restart_pi_sessions(agent):
            result.method = "env_restart"
            result.restart_required = True
            result.restarted = True

    # Native CLI config must be written before restarting a managed process;
    # ACP/CLI runtimes read their model during startup.
    config_write_failed = False
    if bound and effective_model:
        from ahub.cli_model_apply import apply_model_for_agent
        notes_before = len(result.warnings)
        written = apply_model_for_agent(
            agent,
            effective_model,
            provider=bound.provider,
            base_url=bound.base_url,
            api_key=bound.api_key,
            notes=result.warnings,
        )
        if written:
            result.written_files.append(written)
            result.applied = True
            if result.method == "metadata":
                result.method = "config_file"
        elif len(result.warnings) > notes_before:
            # The writer refused and said why. That file is where this runtime
            # reads its model from, so the switch did not take effect -- claiming
            # otherwise is what left users staring at a new model that never ran.
            config_write_failed = True
        else:
            result.applied = True

    if isinstance(agent, OpenCodeAdapter):
        result.method = "restart"
        result.restart_required = True
        await agent.stop()
        await agent.start()
        result.restarted = True
        result.applied = True
    elif not config_write_failed and result.written_files and agent.__class__.__name__ == "LocalRuntimeAgent":
        if effective_model:
            meta["localModel"] = effective_model
        try:
            from ahub.local_runtime.model_catalog import get_local_model_catalog
            get_local_model_catalog().invalidate(agent)
        except Exception:
            pass
        try:
            await agent.stop()
            result.restarted = True
        except Exception:
            pass
        result.method = "config_restart" if result.restarted else "config_file"
        result.applied = True

    agent_id = getattr(agent, "id", None)
    if agent_id in process_manager._managed:
        mp = process_manager._managed[agent_id]
        managed_agent = mp.agent
        if hasattr(managed_agent, "runtime") and hasattr(managed_agent.runtime, "env"):
            managed_agent.runtime.env.update(new_env)
        elif hasattr(managed_agent, "runtime_env") and isinstance(managed_agent.runtime_env, dict):
            managed_agent.runtime_env.update(new_env)
            managed_meta = _ensure_metadata(managed_agent)
            managed_meta["llm_config"] = llm_config_name
            if model_override:
                managed_meta["model"] = model_override
            else:
                managed_meta.pop("model", None)
        result.method = "env_restart"
        result.restart_required = True
        await managed_agent.stop()
        await managed_agent.start()
        result.restarted = True
        result.applied = True

    runtime = getattr(agent, "runtime", None)
    send_llm_config = getattr(runtime, "send_llm_config", None)
    if callable(send_llm_config) and bound:
        ok = await send_llm_config(llm_config_name, bound, effective_model)
        if ok:
            if result.restarted:
                result.method = "protocol_restart"
                result.applied = True
            else:
                result.method = "protocol_notice"
                _add_warning(
                    result,
                    "Model switch notice was sent to the socket agent, but no acknowledgement protocol is available yet",
                )

    if config_write_failed:
        # A writer refusal outranks everything below it. Env vars, restarts and
        # protocol notices are how a model is *applied*; the file is where this
        # runtime *stores* it, so a restart would only re-read the old model.
        # Claiming otherwise is what left users staring at a new model that
        # never ran.
        result.applied = False
        result.method = "config_failed"
    elif result.method in {"metadata", "env"}:
        # The binding is persisted and env was updated, but without a hot
        # swap, restart, protocol ack, or native config write we cannot prove
        # the live agent has changed models yet.
        result.applied = result.applied or bool(new_env)
        if result.method == "metadata":
            _add_warning(result, "Only AHub metadata was updated; runtime support is unknown")

    meta["modelApply"] = result.to_dict()
    return result


async def apply_agent_model_override(agent, model: str) -> ModelApplyResult:
    """Apply a model-only override while keeping the bound provider credentials."""
    from ahub.config import ConfigLoader
    from ahub.process_manager import process_manager
    from ahub.llm_agent import LLMAgent, model_supports_vision

    result = ModelApplyResult(
        supported=bool(agent),
        applied=False,
        method="missing_agent" if not agent else "metadata",
        effective_model=model or None,
    )
    if not agent:
        _add_warning(result, "Agent not found")
        return result

    unsupported = _unsupported_reason(agent)
    if unsupported:
        result.supported = False
        result.method = "unsupported"
        _add_warning(result, unsupported)
        meta = _ensure_metadata(agent)
        meta["modelApply"] = result.to_dict()
        return result

    from ahub.eden_gateway import is_eden_model, is_eden_only_agent
    if is_eden_only_agent(agent) and model and not is_eden_model(model):
        result.supported = False
        result.method = "unsupported"
        _add_warning(result, "该官方内置智能体仅支持使用 Eden 官方内置大模型")
        meta = _ensure_metadata(agent)
        meta["modelApply"] = result.to_dict()
        return result

    ConfigLoader.update_agent_llm_config(agent.name, None, model=model)
    meta = _ensure_metadata(agent)
    if model:
        meta["model"] = model
    else:
        meta.pop("model", None)

    config_write_failed = False
    if model:
        from ahub.cli_model_apply import apply_model_for_agent
        notes_before = len(result.warnings)
        written = apply_model_for_agent(agent, model, notes=result.warnings)
        if written:
            result.written_files.append(written)
            result.applied = True
            if result.method == "metadata":
                result.method = "config_file"
        elif len(result.warnings) > notes_before:
            config_write_failed = True

    try:
        agent.model = model
    except Exception:
        pass
    if isinstance(agent, LLMAgent) and model:
        agent.model = model
        agent.supports_vision = model_supports_vision(model)
        agent._owned_provider = None
        result.method = "hot_swap"
        result.applied = True
    elif model and getattr(agent, "type", "") == "pi_coding_agent" and hasattr(agent, "runtime_env") and isinstance(agent.runtime_env, dict):
        agent.runtime_env["PI_CODING_MODEL"] = model
        result.method = "env"
        result.applied = True
        agent_id = getattr(agent, "id", None)
        if agent_id in process_manager._managed:
            managed_agent = process_manager._managed[agent_id].agent
            if hasattr(managed_agent, "runtime_env") and isinstance(managed_agent.runtime_env, dict):
                managed_agent.runtime_env["PI_CODING_MODEL"] = model
            result.method = "env_restart"
            result.restart_required = True
            await managed_agent.stop()
            await managed_agent.start()
            result.restarted = True
    elif model and hasattr(agent, "runtime") and hasattr(agent.runtime, "env"):
        env_updates = _model_env_updates(agent, model)
        agent.runtime.env.update(env_updates)
        result.method = "env"
        result.applied = True
        agent_id = getattr(agent, "id", None)
        if agent_id in process_manager._managed:
            managed_agent = process_manager._managed[agent_id].agent
            if hasattr(managed_agent, "runtime") and hasattr(managed_agent.runtime, "env"):
                managed_agent.runtime.env.update(env_updates)
            result.method = "env_restart"
            result.restart_required = True
            await managed_agent.stop()
            await managed_agent.start()
            result.restarted = True
    elif model and hasattr(agent, "runtime_env") and isinstance(agent.runtime_env, dict):
        env_updates = _model_env_updates(agent, model)
        agent.runtime_env.update(env_updates)
        result.method = "env"
        result.applied = True
        agent_id = getattr(agent, "id", None)
        if agent_id in process_manager._managed:
            managed_agent = process_manager._managed[agent_id].agent
            if hasattr(managed_agent, "runtime_env") and isinstance(managed_agent.runtime_env, dict):
                managed_agent.runtime_env.update(env_updates)
            result.method = "env_restart"
            result.restart_required = True
            await managed_agent.stop()
            await managed_agent.start()
            result.restarted = True

    if config_write_failed:
        # Same rule as the binding path: an env update or a restart cannot stand
        # in for a config file the runtime reads its model from.
        result.applied = False
        result.method = "config_failed"

    meta["modelApply"] = result.to_dict()
    return result


AGENT_PREFERRED_PROVIDERS = {
    "qwen": "qwen",
    "qwen-code": "qwen",
    "claude": "claude",
    "claude-code": "claude",
    "her": "claude",
    "codex": "openai",
    "gemini": "google",
    "kimi": "moonshot",
    "hermes": "minimax",
    "minimax-code": "minimax",
    "mcode": "minimax",
    "deepseek-harness": "deepseek",
    "pi": "deepseek",
    "pi-coding": "deepseek",
    "opencode": "deepseek",
}

# Native desktop/CLI ACP agents authenticated by their own client account/quota
# rather than Eden's API-key LLM configs; auto-inheriting Eden's default model
# (e.g. deepseek-v4-flash) misleads users in UI and writes stale metadata.
NATIVE_ACCOUNT_ACP_PROVIDERS = frozenset({
    "antigravity",
    "workbuddy",
    "deepseek-harness",
    "deepseek_harness",
})


def _is_native_account_acp_agent(agent) -> bool:
    meta = getattr(agent, "metadata", None) or {}
    channel_kind = str((meta.get("channelRuntime") or {}).get("kind") or "").lower()
    if channel_kind in NATIVE_ACCOUNT_ACP_PROVIDERS:
        return True
    agent_name = (getattr(agent, "name", "") or "").lower()
    agent_id = (getattr(agent, "id", "") or "").lower()
    agent_type = (getattr(agent, "agent_type", "") or getattr(agent, "type", "") or "").lower()
    return any(
        provider in agent_name or provider in agent_id or agent_type == provider
        for provider in NATIVE_ACCOUNT_ACP_PROVIDERS
    )


async def auto_inherit_model_for_agent(agent) -> tuple[str, str, str]:
    """Automatically deduce and apply the best matching LLM config for any local/CLI agent.
    
    Preference order:
    1. Agent's native preferred provider (if API key is configured).
    2. Default system provider with an active API key.
    3. 'Eden 官方内置大模型' (100% zero configuration, powered by Eden Token Wallet).
    
    Returns:
        (chosen_config_name, effective_model, display_summary)
    """
    if not agent or _is_native_account_acp_agent(agent):
        return ("", "", "")

    from ahub.llm_config import get_llm_config_manager
    mgr = get_llm_config_manager()
    agent_name = (getattr(agent, "name", "") or "").lower()
    agent_id = (getattr(agent, "id", "") or "").lower()
    agent_type = (getattr(agent, "agent_type", "") or getattr(agent, "type", "") or "").lower()

    # Find preferred provider key
    pref_prov = None
    for k, v in AGENT_PREFERRED_PROVIDERS.items():
        if k in agent_name or k in agent_id or k in agent_type:
            pref_prov = v
            break

    chosen_config = None
    effective_model = ""
    display_summary = ""

    # Check 1: Preferred provider has configured API key
    if pref_prov:
        for cfg_name, cfg in mgr.configs.items():
            if cfg.enabled and cfg.api_key and (cfg.provider.lower() == pref_prov or cfg_name.lower() == pref_prov):
                chosen_config = cfg_name
                effective_model = cfg.model
                prov_display = {"qwen": "通义千问 Qwen", "claude": "Claude", "openai": "OpenAI",
                                "google": "Google Gemini", "moonshot": "Moonshot Kimi",
                                "minimax": "MiniMax", "deepseek": "DeepSeek"}.get(pref_prov, cfg.provider)
                display_summary = f"{prov_display} ({effective_model})"
                break

    # Check 2: Any active provider with an API key
    if not chosen_config:
        default_cfg = mgr.get_default_config()
        if default_cfg and default_cfg.api_key and default_cfg.enabled:
            chosen_config = default_cfg.name
            effective_model = default_cfg.model
            display_summary = f"{default_cfg.provider} ({effective_model})"
        else:
            for cfg_name, cfg in mgr.configs.items():
                if cfg.enabled and cfg.api_key:
                    chosen_config = cfg_name
                    effective_model = cfg.model
                    display_summary = f"{cfg.provider} ({effective_model})"
                    break

    # Check 3: Eden official built-in model fallback (zero-config, out of the box)
    if not chosen_config:
        chosen_config = "Eden 官方内置大模型"
        # Differentiate coding specialist vs general reasoning
        is_coding = any(tag in agent_name or tag in agent_id or tag in agent_type
                        for tag in ("code", "codex", "gemini", "kimi", "pi", "eden", "cli", "stdio"))
        if is_coding:
            effective_model = "eden-code"
            display_summary = "Eden 官方编程专家大模型 (免配置密钥·开箱即用)"
        elif "eve" in agent_name:
            effective_model = "eden-flash"
            display_summary = "Eden 智能模型极速版 (免配置密钥·开箱即用)"
        else:
            effective_model = "eden-main"
            display_summary = "Eden 智能模型主力版 (免配置密钥·开箱即用)"

    # Apply the deduced configuration to both runtime environment and native config file
    try:
        await apply_agent_llm_config(agent, chosen_config, model_override=effective_model)
        print(f"[auto_inherit] Agent '{agent.name}' automatically inherited '{chosen_config}' ({effective_model})", flush=True)
    except Exception as e:
        print(f"[auto_inherit] Failed to apply inherited model to agent '{agent.name}': {e}", flush=True)

    return (chosen_config, effective_model, display_summary)

