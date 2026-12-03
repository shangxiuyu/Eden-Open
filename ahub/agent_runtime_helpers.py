"""Shared prompt and environment helpers for Agent runtimes."""

from __future__ import annotations

from typing import Any, Dict, Optional

from ahub.core import (
    Message,
    attachment_text_note,
    favorite_text_note,
    prompt_text_with_runtime_context,
    quote_text_note,
    share_text_note,
)
from ahub.runtime.base import BaseRuntime

async def _send_runtime_input(runtime: BaseRuntime, text: str, message: Message, session_id: Optional[str]):
    import inspect
    sig = inspect.signature(runtime.send_input)
    kwargs: Dict[str, Any] = {}
    if "session_id" in sig.parameters:
        kwargs["session_id"] = session_id
    if "message_id" in sig.parameters:
        kwargs["message_id"] = message.id
    if "metadata" in sig.parameters:
        kwargs["metadata"] = message.metadata or {}
    if "sender_id" in sig.parameters:
        kwargs["sender_id"] = message.sender_id
    if "message_type" in sig.parameters:
        kwargs["message_type"] = getattr(message, "type", "chat")
    await runtime.send_input(text, **kwargs)


def external_prompt_text(
    message: Message,
    base_content: Optional[str] = None,
    *,
    prefix: Optional[str] = None,
) -> str:
    """Build the text delivered to an external agent for one turn.

    ``prefix`` is the already-rendered runtime-context block, or ``""`` to omit
    it; leave it as ``None`` to render the block here.
    """
    agent_prompt = (message.metadata or {}).get("agent_prompt") if isinstance(message.metadata, dict) else None
    content = agent_prompt if isinstance(agent_prompt, str) and agent_prompt.strip() else (
        base_content if base_content is not None else message.content
    )
    note = (
        attachment_text_note(message.metadata)
        + favorite_text_note(message.metadata)
        + quote_text_note(message.metadata)
        + share_text_note(message.metadata)
    )
    return prompt_text_with_runtime_context(content + note, message, prefix)


class RuntimeContextInjector:
    """Tracks which rooms have already been told their runtime context.

    The block is rendered every turn regardless — the room context has to be
    read to know whether it even changed — so this only answers whether the
    turn should carry it.

    A record commits only once the prompt actually reached the agent, so a
    launch that fails before delivery re-injects next turn rather than leaving
    the agent permanently uninformed.
    """

    def __init__(self) -> None:
        self._injected: Dict[str, Any] = {}
        self._pending: Dict[str, str] = {}

    def stage(self, room_id: Optional[str], block: str, session_token: Optional[str]) -> bool:
        """Return whether this turn should carry ``block``, and stage it.

        Injects when the room has no record, when the block differs from what
        was delivered last time (group membership, announcement, working dir or
        knowledge tree changed), or when the backing CLI session is not the one
        that was told — a reset session has no memory of it.
        """
        if not room_id or not block:
            return False
        recorded = self._injected.get(room_id)
        inject = recorded is None or recorded[0] != block or recorded[1] != session_token
        if inject:
            self._pending[room_id] = block
        else:
            self._pending.pop(room_id, None)
        return inject

    def commit(self, room_id: Optional[str], session_token: Optional[str]) -> bool:
        """Record the staged block as delivered.

        ``session_token`` is read now rather than stashed at stage time: a CLI
        that only reports its session id after the turn (kimi reads it back from
        its own session store) would otherwise be recorded as having none, and
        every following turn would look like a fresh one.
        """
        if not room_id:
            return False
        block = self._pending.pop(room_id, None)
        if block is None:
            return False
        self._injected[room_id] = (block, session_token)
        return True

    def discard(self, room_id: Optional[str]) -> None:
        """Drop a staged block for a turn that will not be delivered."""
        if room_id:
            self._pending.pop(room_id, None)



# ==============================================================================
# Shared: LLM Environment Variable Injection
# ==============================================================================

def get_llm_env_vars(agent_name: str, llm_config_name: Optional[str],
                     scope: str = "generic") -> Dict[str, str]:
    """Build environment variables from an LLM config name.

    scope="generic": broad aliases (OPENAI_*, LLM_*, API_KEY, ANTHROPIC_*)
      for in-house bridge/stdio/REST agents that follow the OpenAI-compatible
      convention and read whichever alias they know.

    scope="cli": for third-party multi-provider CLIs (opencode, codex,
      gemini...). These treat well-known vendor vars as provider-availability
      signals, so only vars that truthfully describe the bound provider may
      be injected. Handing opencode a DeepSeek key as OPENAI_API_KEY conjures a
      phantom "openai" provider: its TUI then restores a remembered openai
      model and every request 404s against the DeepSeek endpoint.
    """
    env_vars: Dict[str, str] = {}
    if not llm_config_name:
        return env_vars

    try:
        from ahub.llm_config import get_llm_config
        llm_config = get_llm_config(llm_config_name)
        if llm_config and llm_config.api_key:
            provider = (llm_config.provider or "openai").lower()
            # Neutral AHub-namespaced binding plus the provider's own vars:
            # truthful in both scopes.
            env_vars.update({
                "AHUB_LLM_PROVIDER": provider,
                "AHUB_LLM_API_KEY": llm_config.api_key,
                "AHUB_LLM_BASE_URL": llm_config.base_url or "",
                "AHUB_LLM_MODEL": llm_config.model,
            })
            p = provider.upper()
            env_vars[f"{p}_API_KEY"] = llm_config.api_key
            if llm_config.base_url:
                env_vars[f"{p}_API_BASE"] = llm_config.base_url

            if provider in {"deepseek", "deepseek-ai"}:
                from ahub.local_backend import gateway_anthropic_base_url
                is_harness = "harness" in agent_name.lower() or "deepseek-harness" in agent_name.lower()
                if is_harness and not (llm_config.base_url and "anthropic" in llm_config.base_url.lower()):
                    gw_base = gateway_anthropic_base_url()
                    env_vars["DEEPSEEK_BASE_URL"] = gw_base
                    env_vars["DEEPSEEK_API_BASE"] = gw_base
                    env_vars["DEEPSEEK_API_KEY"] = "eden-token"
                    env_vars["ANTHROPIC_BASE_URL"] = gw_base
                    env_vars["ANTHROPIC_AUTH_TOKEN"] = "eden-token"
                else:
                    env_vars["DEEPSEEK_API_KEY"] = llm_config.api_key
                    if llm_config.base_url:
                        env_vars["DEEPSEEK_BASE_URL"] = llm_config.base_url
                        env_vars["DEEPSEEK_API_BASE"] = llm_config.base_url
            elif provider in {"moonshot", "kimi", "kimi-coding"}:
                env_vars["KIMI_API_KEY"] = llm_config.api_key
                if llm_config.base_url:
                    kimi_base_url = llm_config.base_url.rstrip("/")
                    # Hermes' Anthropic client appends /v1/messages itself;
                    # Kimi Coding's base is /coding, not /coding/v1.
                    if llm_config.api_key.startswith("sk-kimi-"):
                        kimi_base_url = kimi_base_url.removesuffix("/v1")
                    env_vars["KIMI_BASE_URL"] = kimi_base_url
            elif provider in {"minimax", "minimax-cn"}:
                env_vars["MINIMAX_CN_API_KEY"] = llm_config.api_key
                if llm_config.base_url:
                    env_vars["MINIMAX_CN_BASE_URL"] = llm_config.base_url

            if scope == "cli":
                if provider == "openai":
                    env_vars["OPENAI_MODEL"] = llm_config.model
                    if llm_config.base_url:
                        env_vars["OPENAI_BASE_URL"] = llm_config.base_url
                elif provider == "anthropic" and llm_config.base_url:
                    env_vars["ANTHROPIC_AUTH_TOKEN"] = llm_config.api_key
                    env_vars["ANTHROPIC_BASE_URL"] = llm_config.base_url
                    if llm_config.model:
                        env_vars["ANTHROPIC_MODEL"] = llm_config.model
            else:
                env_vars.update({
                    "OPENAI_API_KEY": llm_config.api_key,
                    "OPENAI_BASE_URL": llm_config.base_url or "",
                    "OPENAI_MODEL": llm_config.model,
                    "API_KEY": llm_config.api_key,
                    "LLM_API_KEY": llm_config.api_key,
                    "LLM_BASE_URL": llm_config.base_url or "",
                    "LLM_MODEL": llm_config.model,
                })
                # Claude Code CLI reads these (the same mechanism cc-switch uses):
                # assigning a provider config to a claude agent redirects it to the
                # custom endpoint. Only set when a custom base_url exists, so agents
                # on the official Anthropic login keep their own credentials.
                if llm_config.base_url:
                    env_vars["ANTHROPIC_AUTH_TOKEN"] = llm_config.api_key
                    env_vars["ANTHROPIC_BASE_URL"] = llm_config.base_url
                    if llm_config.model:
                        env_vars["ANTHROPIC_MODEL"] = llm_config.model
            print(f"[{agent_name}] Injecting LLM config ({scope}): {llm_config_name} ({llm_config.provider}/{llm_config.model})")
    except Exception as e:
        print(f"[{agent_name}] Error loading LLM config: {e}")

    return env_vars

