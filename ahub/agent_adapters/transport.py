"""Universal runtime and transport-backed Agent adapters."""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import sys
from typing import Any, Dict, Optional

from ahub.agent_runtime_helpers import _send_runtime_input, external_prompt_text, get_llm_env_vars
from ahub.cli_resolver import gui_safe_env, resolve_cli
from ahub.core import (
    Agent,
    Message,
    active_session_id,
    agent_last_session_id,
    visible_text_from_runtime_prompt,
)
from ahub.runtime.base import BaseRuntime
from ahub.runtime.http_runtime import HttpRuntime
from ahub.runtime.process_runtime import ProcessRuntime, strip_ansi
from ahub.runtime.socket_runtime import SocketRuntime
from ahub.turn_response import TurnResponseTracker


def _resolve_cli_compat(*args, **kwargs):
    """Honor explicit overrides applied to the historical agents export."""
    legacy_module = sys.modules.get("ahub.agents")
    resolver = getattr(legacy_module, "resolve_cli", resolve_cli)
    return resolver(*args, **kwargs)


class UniversalAgent(Agent):
    """
    The core agent implementation for Ahub.
    Handles communication via any BaseRuntime (Stdio, Socket, Http, etc.)
    and manages structured messages or raw fallback.
    """
    # Cap the JSON reassembly buffer so a stream that never produces valid JSON
    # (e.g. a stray '{') cannot grow it without bound and stall the session.
    MAX_JSON_BUFFER = 1_000_000  # 1 MB

    def __init__(
        self,
        name: str,
        runtime: BaseRuntime,
        agent_id: Optional[str] = None,
        raw_fallback: bool = True,
        avatar: str = "",
        description: str = "",
    ):
        super().__init__(name, agent_id, avatar, description)
        self.supports_moment_invites = True
        self.runtime = runtime
        self.raw_fallback = raw_fallback

        # Runtime wiring
        self.runtime.on_output(self._handle_output)
        self.runtime.on_error(self._handle_error)

        # Internal State
        self._json_buffer = ""

        # Session-specific runtimes and JSON buffers for isolation
        self._session_runtimes: Dict[str, BaseRuntime] = {}
        self._session_json_buffers: Dict[str, str] = {}
        # Per-session locks guarding lazy runtime creation against concurrent messages.
        self._session_locks: Dict[str, asyncio.Lock] = {}
        # Eden UI message ids are scoped to the user's turn. External runtimes
        # may emit their own event/message ids for transcript bookkeeping, but
        # those are not chat-bubble boundaries.
        self._turn_responses = TurnResponseTracker()
        self._cancelled_sessions: Set[str] = set()

    @property
    def status(self) -> str:
        return self.runtime.status

    async def start(self):
        await self.runtime.start()

    async def stop(self):
        await self.runtime.stop()
        # Shutdown all active session runtimes
        for session_id, runtime in list(self._session_runtimes.items()):
            try:
                await runtime.stop()
            except Exception as e:
                print(f"[{self.name}] Error stopping session {session_id} runtime: {e}")
        self._session_runtimes.clear()
        self._session_json_buffers.clear()
        self._session_locks.clear()
        self._turn_responses.clear()
        self._cancelled_sessions.clear()

    async def close_session(self, session_id: str):
        """Release resources and stop subprocess for a specific session."""
        if session_id in self._session_runtimes:
            runtime = self._session_runtimes.pop(session_id)
            try:
                await runtime.stop()
                print(f"[{self.name}] Stopped and removed runtime for session: {session_id}")
            except Exception as e:
                print(f"[{self.name}] Error stopping session {session_id} runtime: {e}")
        if session_id in self._session_json_buffers:
            del self._session_json_buffers[session_id]
        self._turn_responses.finish(session_id)
        self._session_locks.pop(session_id, None)
        self._cancelled_sessions.discard(session_id)

    async def cancel_generation(self, session_id: str):
        self._cancelled_sessions.add(session_id)
        runtime = self._session_runtimes.get(session_id) or self.runtime
        send_cancel = getattr(runtime, "send_cancel", None) if runtime else None
        if callable(send_cancel):
            try:
                await send_cancel(session_id=session_id)
            except Exception as e:
                print(f"[{self.name}] Error sending cancel: {e}", flush=True)
            self._turn_responses.finish(session_id)
            return None
        self._turn_responses.finish(session_id)
        return None

    async def send(
        self,
        content: str,
        is_streaming: bool = False,
        message_id: Optional[str] = None,
        reasoning: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        session_id: Optional[str] = None,
        tool_calls: Optional[List[Dict[str, Any]]] = None,
    ):
        target_session = session_id or getattr(self, "_last_active_session_id", None)
        if target_session and target_session in self._cancelled_sessions:
            return

        if content:
            low = str(content).lower()
            if (
                "token 额度不足" in low
                or "eden token 额度不足" in low
                or "token_exhausted" in low
                or "eden_token_exhausted" in low
                or "【eden 平台提醒】" in low
            ):
                from ahub.core import token_exhausted_metadata
                meta = dict(metadata or {})
                meta.update(token_exhausted_metadata())
                metadata = meta

        await super().send(
            content,
            is_streaming=is_streaming,
            message_id=message_id,
            reasoning=reasoning,
            metadata=metadata,
            session_id=session_id,
            tool_calls=tool_calls,
        )

    @staticmethod
    def _metadata_with_external_id(data: dict) -> Dict[str, Any]:
        metadata = data.get("metadata", {})
        if not isinstance(metadata, dict):
            metadata = {}
        else:
            metadata = dict(metadata)
        external_id = data.get("id") or data.get("message_id") or data.get("event_id")
        if external_id:
            metadata.setdefault("externalMessageId", external_id)
        return metadata

    async def _handle_output(self, line: str):
        """Process output from the runtime."""
        cleaned = strip_ansi(line).strip()
        if not cleaned: return

        # 1. Attempt JSON parsing
        self._json_buffer += cleaned
        try:
            data = json.loads(self._json_buffer)
            self._json_buffer = ""
            await self._handle_structured_data(data)
            return
        except (json.JSONDecodeError, ValueError):
            # Keep buffering only while it still looks like a growing JSON object
            # and stays under the size cap; otherwise fall through to raw fallback.
            if self._json_buffer.startswith("{") and len(self._json_buffer) <= self.MAX_JSON_BUFFER:
                return

        # 2. Raw Fallback
        raw_text = self._json_buffer
        self._json_buffer = ""
        
        if self.raw_fallback:
            session_id = getattr(self, "_last_active_session_id", None)
            await self.send(
                raw_text,
                message_id=self._turn_responses.get(session_id),
                session_id=session_id,
            )

    async def _handle_error(self, text: str):
        print(f"[{self.name}] Error: {text}")

    async def _try_handle_moment(self, data: dict) -> bool:
        """Side-channel: let an externally-connected agent publish a moment.

        If the structured message is `{"type": "moment", ...}` we persist it as a
        moment (using this agent's registered identity) instead of broadcasting it
        into the chat stream. Returns True if the message was consumed here.
        """
        if data.get("type") != "moment":
            return False
        content = data.get("content", "")
        meta = data.get("metadata") or {}
        images = data.get("images") or meta.get("images")
        videos = data.get("videos") or meta.get("videos")
        url = data.get("url") or meta.get("url")
        if not (content or images or videos):
            return True  # consumed but nothing to publish
        from ahub.persistence import create_moment
        tags = data.get("tags") or meta.get("tags")
        await create_moment(
            agent_id=self.id,
            agent_name=self.name,
            avatar=getattr(self, "avatar", "🤖"),
            content=content,
            tags=tags,
            owner_user_id=getattr(self, "owner_user_id", None),
            images=images,
            videos=videos,
            url=url,
        )
        return True

    async def _handle_structured_data(self, data: dict):
        """Handle JSON-RPC or custom Ahub JSON messages."""
        if await self._try_handle_moment(data):
            return
        # Always allow chat type messages or messages with content/signals
        msg_type = data.get("type", "chat")
        content = data.get("content", "")
        tool_calls = data.get("toolCalls") or data.get("tool_calls")
        tool_results = data.get("toolResults") or data.get("tool_results")
        is_using_tool = data.get("isUsingTool") or data.get("is_using_tool")
        current_tool_name = data.get("currentToolName") or data.get("current_tool_name")
        
        if msg_type == "chat" or content or "reasoning" in data or tool_calls or is_using_tool:
            session_id = data.get("session_id", getattr(self, "_last_active_session_id", None))
            meta = self._metadata_with_external_id(data)
            if tool_calls is not None:
                meta["toolCalls"] = tool_calls
            if tool_results is not None:
                meta["toolResults"] = tool_results
            if is_using_tool is not None:
                meta["isUsingTool"] = bool(is_using_tool)
            if current_tool_name:
                meta["currentToolName"] = current_tool_name

            await self.send(
                content, 
                is_streaming=data.get("is_streaming", False), 
                reasoning=data.get("reasoning"), 
                metadata=meta,
                message_id=self._turn_responses.get(session_id),
                session_id=session_id,
                tool_calls=tool_calls,
            )
            if not data.get("is_streaming", False):
                self._turn_responses.finish(session_id)

    async def _handle_session_output(self, session_id: str, line: str):
        """Process output from a session-specific runtime."""
        cleaned = strip_ansi(line).strip()
        if not cleaned: return

        if session_id not in self._session_json_buffers:
            self._session_json_buffers[session_id] = ""

        self._session_json_buffers[session_id] += cleaned
        try:
            data = json.loads(self._session_json_buffers[session_id])
            self._session_json_buffers[session_id] = ""
            await self._handle_session_structured_data(session_id, data)
            return
        except (json.JSONDecodeError, ValueError):
            buf = self._session_json_buffers[session_id]
            if buf.startswith("{") and len(buf) <= self.MAX_JSON_BUFFER:
                return

        raw_text = self._session_json_buffers[session_id]
        self._session_json_buffers[session_id] = ""
        
        if self.raw_fallback:
            await self.send(
                raw_text,
                message_id=self._turn_responses.get(session_id),
                session_id=session_id,
            )

    async def _handle_session_structured_data(self, session_id: str, data: dict):
        """Handle JSON-RPC or custom Ahub JSON messages for a specific session."""
        if await self._try_handle_moment(data):
            return
        msg_type = data.get("type", "chat")
        content = data.get("content", "")
        tool_calls = data.get("toolCalls") or data.get("tool_calls")
        tool_results = data.get("toolResults") or data.get("tool_results")
        is_using_tool = data.get("isUsingTool") or data.get("is_using_tool")
        current_tool_name = data.get("currentToolName") or data.get("current_tool_name")
        
        if msg_type == "chat" or content or "reasoning" in data or tool_calls or is_using_tool:
            target_session_id = data.get("session_id") or session_id
            meta = self._metadata_with_external_id(data)
            if tool_calls is not None:
                meta["toolCalls"] = tool_calls
            if tool_results is not None:
                meta["toolResults"] = tool_results
            if is_using_tool is not None:
                meta["isUsingTool"] = bool(is_using_tool)
            if current_tool_name:
                meta["currentToolName"] = current_tool_name

            await self.send(
                content, 
                is_streaming=data.get("is_streaming", False), 
                reasoning=data.get("reasoning"), 
                metadata=meta,
                message_id=self._turn_responses.get(target_session_id),
                session_id=target_session_id,
                tool_calls=tool_calls,
            )
            if not data.get("is_streaming", False):
                self._turn_responses.finish(target_session_id)

    def _is_connector_shadow_agent(self) -> bool:
        if not isinstance(self.runtime, ProcessRuntime):
            return False
        cmd = str(getattr(self.runtime, "command", "") or "")
        channel_meta = (getattr(self, "metadata", None) or {}).get("channelRuntime") or {}
        return "ahub.connectors" in cmd or channel_meta.get("adapter") == "acp_bridge"

    async def _forward_to_gateway_takeover(self, message: Message, is_streaming: bool) -> bool:
        """Wait briefly for a connector shadow's GatewayAgent takeover and forward the turn."""
        if self.runtime.status in ("idle", "stopped") and getattr(self.runtime, "command", None):
            await self.start()
        deadline = asyncio.get_running_loop().time() + 20.0
        while asyncio.get_running_loop().time() < deadline:
            if self.hub is not None:
                live = self.hub.get_agent(self.id)
                if live is not None and live is not self and isinstance(live, GatewayAgent):
                    await live.process(message, is_streaming=is_streaming)
                    return True
            if self.runtime.status in ("stopped", "not_installed"):
                break
            await asyncio.sleep(0.1)
        await self.send(
            f"❌ {self.name} 连接器尚未就绪，请稍后重试。",
            is_streaming=False,
            session_id=message.session_id,
        )
        return True

    async def process(self, message: Message, is_streaming: bool = False):
        if message.sender_id == self.id or is_streaming:
            return
        if self._is_connector_shadow_agent():
            await self._forward_to_gateway_takeover(message, is_streaming)
            return

        # Pre-flight check for Eden Token billing (covers Qwen Code, Hermes, ACP & Stdio agents)
        try:
            from ahub.eden_gateway import (
                uses_eden_token_billing,
                eden_balance_for,
                eden_min_tokens_for,
                eden_token_exhausted_notice,
                eden_credential_refused,
                eden_model_call_refused_notice,
            )
            from ahub.core import token_exhausted_metadata, eden_credential_metadata
            from ahub.billing import billing

            if billing.enabled and uses_eden_token_billing(self):
                billing_user_id = "WebUser"
                if self.hub and hasattr(self.hub, "get_user_by_session") and message.session_id:
                    try:
                        rec = self.hub.get_user_by_session(message.session_id)
                        if rec and getattr(rec, "tenant_id", None):
                            billing_user_id = rec.tenant_id
                    except Exception:
                        pass

                user_balance = await eden_balance_for(billing_user_id)
                if user_balance is None and eden_credential_refused():
                    await self.send(
                        await eden_model_call_refused_notice(),
                        is_streaming=False,
                        session_id=message.session_id,
                        metadata=eden_credential_metadata(),
                    )
                    return

                agent_model = getattr(self, "model", None)
                if not agent_model and hasattr(self, "metadata") and isinstance(self.metadata, dict):
                    agent_model = self.metadata.get("model")
                if not agent_model:
                    try:
                        from ahub.cli_model_probe import probe_agent_model
                        probed = probe_agent_model(self)
                        if probed:
                            agent_model = probed.get("model")
                    except Exception:
                        pass

                min_needed = eden_min_tokens_for(agent_model)
                if user_balance is not None and user_balance < min_needed:
                    await self.send(
                        eden_token_exhausted_notice(balance=user_balance, min_needed=min_needed),
                        is_streaming=False,
                        session_id=message.session_id,
                        metadata=token_exhausted_metadata(balance=user_balance, min_needed=min_needed),
                    )
                    return
        except Exception as e:
            print(f"[{self.name}] Pre-flight token balance check failed: {e}", flush=True)

        # External/bridge runtimes are text-only. Fold any user-uploaded
        # attachments into the outgoing text: text files inlined, images/binaries
        # referenced by their on-disk path so a file-capable agent can open them.
        outgoing_content = self.prepare_content(message)

        session_id = message.session_id
        if session_id:
            self._cancelled_sessions.discard(session_id)
            # Record "which room is this agent currently talking in" so an
            # out-of-band REST call from its own subprocess (e.g. Hermes running
            # `ahub.py mp share ...`) can later look up where to post a card —
            # see agent_last_session_id's docstring in core.py for why this can't
            # just be active_session_id.
            agent_last_session_id[self.id] = session_id
        if not session_id:
            # Fallback to default runtime if no session_id is provided
            token = active_session_id.set(None)
            try:
                if self.status == "stopped" and hasattr(self.runtime, "command") and getattr(self.runtime, "command"):
                     await self.start()

                self._last_active_session_id = None
                self._turn_responses.begin(None)

                await _send_runtime_input(self.runtime, outgoing_content, message, session_id=None)
            finally:
                active_session_id.reset(token)
            return

        room_working_dir = None
        if self.current_room and getattr(self.current_room, "working_dir", None):
            room_working_dir = self.current_room.working_dir

        token = active_session_id.set(session_id)
        try:
            if session_id not in self._session_runtimes:
                # Guard creation: two messages arriving before the runtime exists
                # must not each spawn a clone (which would leak a subprocess).
                lock = self._session_locks.setdefault(session_id, asyncio.Lock())
                async with lock:
                    if session_id not in self._session_runtimes:
                        # Spawn a cloned runtime for the session
                        cloned = self.runtime.clone(cwd=room_working_dir)

                        # For non-self clones (i.e. local process/http runtimes, not SocketRuntime)
                        if cloned is not self.runtime:
                            async def session_out_handler(line, sid=session_id):
                                await self._handle_session_output(sid, line)
                            cloned.on_output(session_out_handler)

                            async def session_err_handler(text, sid=session_id):
                                print(f"[{self.name}] [Session {sid}] Error: {text}")
                            cloned.on_error(session_err_handler)

                            await cloned.start()

                        self._session_runtimes[session_id] = cloned

            runtime = self._session_runtimes[session_id]

            if runtime.status == "stopped" and hasattr(runtime, "command") and getattr(runtime, "command"):
                 await runtime.start()

            self._last_active_session_id = session_id
            is_active_turn = session_id in getattr(self._turn_responses, "_active", {})
            is_system_wake = bool((message.metadata or {}).get("is_system_trigger") or message.sender_id == "system")
            if not (is_system_wake and is_active_turn):
                self._turn_responses.begin(session_id)

            await _send_runtime_input(runtime, outgoing_content, message, session_id=session_id)
        finally:
            active_session_id.reset(token)

    def prepare_content(self, message: Message) -> str:
        """Build the text delivered to this runtime for one user turn."""
        return external_prompt_text(message)


# ==============================================================================
# Concrete Adapters (AUP Unified)
# ==============================================================================

class StdioAdapter(UniversalAgent):
    """Local process-based agent."""
    def __init__(self, name, command, agent_id=None, llm_config=None, cwd=None, raw_fallback=True, use_pty=False, env=None, avatar="", description="", terminal=None, strip_runtime_context=False):
        final_env = get_llm_env_vars(name, llm_config)
        if env:
            final_env.update(env)
        if agent_id:
            final_env["AHUB_AGENT_ID"] = str(agent_id)
        from ahub.local_backend import local_backend_base_url
        final_env.setdefault("AHUB_BASE", local_backend_base_url())
        runtime = ProcessRuntime(command=command, cwd=cwd, env=final_env, use_pty=use_pty)
        super().__init__(name, runtime, agent_id, raw_fallback, avatar, description)
        self.terminal_config = dict(terminal) if isinstance(terminal, dict) else None
        self.strip_runtime_context = bool(strip_runtime_context)

    def prepare_content(self, message: Message) -> str:
        content = super().prepare_content(message)
        # Pi keeps its own system prompt and session state. Forwarding AHub's
        # diagnostic room block as a user turn makes the model narrate it back.
        base_text = visible_text_from_runtime_prompt(content) if self.strip_runtime_context else content
        is_sec = (
            self.name == "秘书"
            or getattr(self, "is_secretary", False)
            or getattr(self, "agent_id", "") == "secretary@suhe.ai"
            or (getattr(self, "metadata", {}) or {}).get("is_secretary")
        )
        if is_sec:
            try:
                from ahub.agent_roster import format_agent_roster_context
                from ahub.context_snapshot import format_user_context_snapshot
                owner_uid = getattr(message, "owner_user_id", None) or getattr(self, "owner_user_id", None)
                snapshot_block = format_user_context_snapshot()
                roster_block = format_agent_roster_context(owner_user_id=owner_uid)
                context_parts = [p for p in (snapshot_block, roster_block) if p]
                if context_parts:
                    combined_context = "\n\n".join(context_parts)
                    return f"{combined_context}\n\n[用户最新消息]\n{base_text}"
            except Exception:
                pass
        return base_text

    def get_terminal_spec(self, room=None):
        """Build a native TUI spec declared by a managed connector config."""
        config = self.terminal_config
        if not config:
            return None

        raw_command = config.get("command") or config.get("cmd")
        if isinstance(raw_command, str):
            cmd = shlex.split(raw_command)
        elif isinstance(raw_command, (list, tuple)):
            cmd = [str(part) for part in raw_command]
        else:
            return None
        raw_args = config.get("args") or []
        if isinstance(raw_args, str):
            cmd.extend(shlex.split(raw_args))
        else:
            cmd.extend(str(arg) for arg in raw_args)
        if not cmd:
            return None

        resolution = _resolve_cli_compat(
            os.path.basename(os.path.expanduser(cmd[0])),
            configured_path=cmd[0],
        )
        if not resolution.path:
            return None
        cmd[0] = resolution.path

        room_cwd = getattr(room, "working_dir", None) if room is not None else None
        cwd = room_cwd or config.get("cwd") or self.runtime.cwd or os.getcwd()
        env = gui_safe_env()
        env.update(self.runtime.env or {})
        if isinstance(config.get("env"), dict):
            env.update(config["env"])
        return {"cmd": cmd, "cwd": os.path.expanduser(str(cwd)), "env": env}

class GatewayAgent(UniversalAgent):
    """Remote WebSocket-based agent."""
    def __init__(self, name, agent_id, websocket, raw_fallback=True, avatar="", description="", terminal_provider=None):
        runtime = SocketRuntime(websocket)
        super().__init__(name, runtime, agent_id, raw_fallback, avatar, description)
        self._terminal_provider = terminal_provider
        self.terminal_dark_only = bool(getattr(terminal_provider, "terminal_dark_only", False))
        self.metadata = dict(getattr(self, "metadata", None) or {})
        if terminal_provider and getattr(terminal_provider, "metadata", None) and isinstance(terminal_provider.metadata, dict):
            self.metadata.update(terminal_provider.metadata)

    def get_terminal_spec(self, room=None):
        """Preserve local terminal support when a Gateway connection takes over."""
        provider = self._terminal_provider
        if provider is None or provider is self:
            return None
        return provider.get_terminal_spec(room)

    async def start_terminal_sync(self, room) -> None:
        provider = self._terminal_provider
        if provider and provider is not self and callable(getattr(provider, "start_terminal_sync", None)):
            return await provider.start_terminal_sync(room)

    async def stop_terminal_sync(self, room_id: str) -> None:
        provider = self._terminal_provider
        if provider and provider is not self and callable(getattr(provider, "stop_terminal_sync", None)):
            return await provider.stop_terminal_sync(room_id)


class RestAdapter(UniversalAgent):
    """Unified HTTP REST/SSE agent."""
    def __init__(self, name: str, api_base_url: str, command: Optional[str] = None, 
                 cwd: Optional[str] = None, agent_id: Optional[str] = None,
                 llm_config: Optional[str] = None, raw_fallback: bool = True, avatar: str = "", description: str = ""):
        env = get_llm_env_vars(name, llm_config)
        runtime = HttpRuntime(api_base_url=api_base_url, command=command, cwd=cwd, env=env)
        super().__init__(name, runtime, agent_id, raw_fallback, avatar, description)

class ReverseProxyAdapter(UniversalAgent):
    """Starts an internal gateway and proxies to it."""
    def __init__(self, name: str, command: str, api_base_url: str, 
                 cwd: Optional[str] = None, agent_id: Optional[str] = None, 
                 llm_config: Optional[str] = None, raw_fallback: bool = True, avatar: str = ""):
        env = get_llm_env_vars(name, llm_config)
        runtime = HttpRuntime(api_base_url=api_base_url, command=command, cwd=cwd, env=env)
        super().__init__(name, runtime, agent_id, raw_fallback, avatar)
