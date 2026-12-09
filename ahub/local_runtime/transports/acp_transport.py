"""Pooled ACP-over-stdio transport with dialect hooks and InteractionGate approvals.

Bridges `SharedAcpPool` + `AcpDialect` + `InteractionGate` into the uniform
`AgentTransport` contract. Supports injectable connection factories for
deterministic testing without spawning real binaries.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import uuid
from contextlib import AsyncExitStack
from typing import Any, Awaitable, Callable, Dict, Mapping, Optional, Sequence, Tuple

from ..context_usage import ContextUsageSnapshot, get_context_usage_store
from ..dialects.base import AcpDialect, get_acp_dialect
from ..events import (
    DecisionOutcome,
    EventKind,
    NormalizedAgentEvent,
    PermissionOption,
    PermissionRequest,
)
from ..interaction_gate import InteractionGate, classify_tool_read_only, get_interaction_gate
from ..spec import RuntimeSpec
from .acp_pool import AcpPoolKey, AcpServerLease, ServerFactory, SharedAcpPool, get_shared_acp_pool
from .base import AgentTransport, AgentTransportError, EventSink


def _extract_attr_or_key(obj: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(obj, Mapping) and name in obj:
            return obj[name]
        if hasattr(obj, name):
            val = getattr(obj, name)
            if val is not None:
                return val
    return default


def _parse_permission_options(raw_options: Any) -> Tuple[PermissionOption, ...]:
    parsed = []
    for item in raw_options or ():
        opt_id = str(_extract_attr_or_key(item, "option_id", "optionId", default="") or "").strip()
        if not opt_id:
            continue
        label = str(_extract_attr_or_key(item, "name", "label", default=opt_id) or opt_id)
        kind = str(_extract_attr_or_key(item, "kind", default="allow_once") or "allow_once")
        parsed.append(PermissionOption(option_id=opt_id, label=label, kind=kind))
    return tuple(parsed)


class _PooledAcpRouter:
    """Multiplexes session_update and request_permission callbacks across rooms on one ACP server."""

    def __init__(
        self,
        *,
        runtime_id: str,
        agent_id: str,
        gate: InteractionGate,
        acp_module: Any = None,
    ) -> None:
        self.runtime_id = runtime_id
        self.agent_id = agent_id
        self.gate = gate
        self.acp_module = acp_module
        self._session_to_room: Dict[str, str] = {}
        self._room_to_session: Dict[str, str] = {}
        self._room_sinks: Dict[str, EventSink] = {}
        self._room_locks: Dict[str, asyncio.Lock] = {}

    def bind_room_session(self, room_id: str, acp_session_id: str) -> None:
        self._room_to_session[room_id] = acp_session_id
        self._session_to_room[acp_session_id] = room_id

    def get_session(self, room_id: str) -> Optional[str]:
        return self._room_to_session.get(room_id)

    def set_sink(self, room_id: str, sink: Optional[EventSink]) -> None:
        if sink is None:
            self._room_sinks.pop(room_id, None)
        else:
            self._room_sinks[room_id] = sink

    def lock_for(self, room_id: str) -> asyncio.Lock:
        lock = self._room_locks.get(room_id)
        if lock is None:
            lock = asyncio.Lock()
            self._room_locks[room_id] = lock
        return lock

    async def handle_session_update(self, session_id: str, update: Any, **kwargs: Any) -> None:
        room_id = self._session_to_room.get(session_id)
        if not room_id:
            return
        sink = self._room_sinks.get(room_id)
        if sink is None:
            return
        events = self._normalize_update(room_id, session_id, update)
        async with self.lock_for(room_id):
            for evt in events:
                res = sink(evt)
                if inspect.isawaitable(res):
                    await res

    async def handle_permission_request(
        self,
        options: Any,
        session_id: str,
        tool_call: Any,
        **kwargs: Any,
    ) -> Any:
        room_id = self._session_to_room.get(session_id, "")
        parsed_options = _parse_permission_options(options)
        tool_name = str(
            _extract_attr_or_key(tool_call, "title", "name", "tool_name", "kind", default="tool")
            or "tool"
        )
        tool_call_id = str(
            _extract_attr_or_key(tool_call, "tool_call_id", "toolCallId", "id", default="") or ""
        )
        raw_input = _extract_attr_or_key(tool_call, "raw_input", "rawInput", "input", default={})
        if not isinstance(raw_input, Mapping):
            raw_input = {"raw": str(raw_input)}
        summary = str(_extract_attr_or_key(tool_call, "summary", "title", default=tool_name) or tool_name)

        req = PermissionRequest(
            request_id=f"perm_{uuid.uuid4().hex[:12]}",
            room_id=room_id,
            agent_id=self.agent_id,
            runtime_id=self.runtime_id,
            tool_name=tool_name,
            tool_call_id=tool_call_id,
            summary=summary,
            raw_input=dict(raw_input),
            options=parsed_options,
            is_read_only=classify_tool_read_only(tool_name, summary),
        )

        sink = self._room_sinks.get(room_id)

        async def _emit_pending(pending_req: PermissionRequest) -> None:
            if sink is not None:
                res = sink(
                    NormalizedAgentEvent(
                        kind=EventKind.PERMISSION_REQUEST,
                        room_id=room_id,
                        session_id=session_id,
                        tool_call_id=tool_call_id,
                        tool_name=tool_name,
                        permission=pending_req,
                    )
                )
                if inspect.isawaitable(res):
                    await res

        decision = await self.gate.request_permission(req, on_pending=_emit_pending)
        return self._build_permission_response(decision)

    def _build_permission_response(self, decision) -> Any:
        if self.acp_module is not None:
            schema = self.acp_module.schema
            if decision.outcome is DecisionOutcome.SELECTED and decision.option_id:
                return schema.RequestPermissionResponse(
                    outcome=schema.AllowedOutcome(
                        outcome="selected",
                        option_id=decision.option_id,
                    )
                )
            cancelled_cls = getattr(schema, "DeniedOutcome", None) or getattr(
                schema, "CancelledOutcome", None
            )
            if cancelled_cls is not None:
                return schema.RequestPermissionResponse(outcome=cancelled_cls(outcome="cancelled"))
            return schema.RequestPermissionResponse(outcome={"outcome": "cancelled"})

        if decision.outcome is DecisionOutcome.SELECTED and decision.option_id:
            return {"outcome": {"outcome": "selected", "optionId": decision.option_id}}
        return {"outcome": {"outcome": "cancelled"}}

    @staticmethod
    def _normalize_update(
        room_id: str,
        session_id: str,
        update: Any,
    ) -> Tuple[NormalizedAgentEvent, ...]:
        kind = str(
            _extract_attr_or_key(update, "session_update", "sessionUpdate", "type", default="") or ""
        )
        content = _extract_attr_or_key(update, "content", default=None)
        text = ""
        if isinstance(content, str):
            text = content
        elif content is not None:
            text = str(_extract_attr_or_key(content, "text", default="") or "")
        elif hasattr(update, "text"):
            text = str(getattr(update, "text") or "")

        if kind in ("agent_message_chunk", "message_chunk", "text"):
            if not text:
                return ()
            return (
                NormalizedAgentEvent(
                    kind=EventKind.TEXT_DELTA,
                    room_id=room_id,
                    session_id=session_id,
                    text=text,
                ),
            )

        if kind in ("agent_thought_chunk", "thought_chunk", "thinking"):
            if not text:
                return ()
            return (
                NormalizedAgentEvent(
                    kind=EventKind.THINKING_DELTA,
                    room_id=room_id,
                    session_id=session_id,
                    text=text,
                ),
            )

        if kind in ("tool_call", "tool_call_update"):
            tool_call_id = str(
                _extract_attr_or_key(update, "tool_call_id", "toolCallId", "id", default="") or ""
            )
            tool_name = str(
                _extract_attr_or_key(update, "title", "name", "tool_name", "kind", default="tool")
                or "tool"
            )
            status = str(_extract_attr_or_key(update, "status", default="") or "")
            evt_kind = (
                EventKind.TOOL_RESULT
                if status.lower() in ("completed", "failed", "cancelled", "done")
                else EventKind.TOOL_CALL
            )
            return (
                NormalizedAgentEvent(
                    kind=evt_kind,
                    room_id=room_id,
                    session_id=session_id,
                    tool_call_id=tool_call_id,
                    tool_name=tool_name,
                    tool_status=status,
                    text=text,
                ),
            )

        if kind in ("usage_update", "context_usage"):
            used = int(_extract_attr_or_key(update, "used", "used_tokens", "usedTokens", default=0) or 0)
            size = int(_extract_attr_or_key(update, "size", "max_tokens", "maxTokens", "contextWindow", default=0) or 0)
            pct = float(_extract_attr_or_key(update, "usagePercentage", "percentage", default=0.0) or 0.0)
            if used > 0 or size > 0 or pct > 0:
                get_context_usage_store().update(
                    ContextUsageSnapshot(
                        room_id=room_id,
                        runtime_id="acp",
                        used_tokens=used,
                        max_tokens=size,
                        percentage=pct * 100.0 if 0 < pct <= 1.0 else pct,
                    )
                )
            return ()

        return ()


class AcpTransport(AgentTransport):
    """Drives any ACP-compatible local CLI via SharedAcpPool + InteractionGate."""

    def __init__(
        self,
        *,
        spec: RuntimeSpec,
        binary_path: str,
        agent_id: str,
        cwd: Optional[str] = None,
        env: Optional[Mapping[str, str]] = None,
        account_key: str = "default",
        account_dir: Optional[str] = None,
        pool: Optional[SharedAcpPool] = None,
        gate: Optional[InteractionGate] = None,
        dialect: Optional[AcpDialect] = None,
        mcp_server_specs: Optional[Sequence[Mapping[str, Any]]] = None,
        connection_factory: Optional[
            Callable[[AcpPoolKey, _PooledAcpRouter], Awaitable[Tuple[Any, Callable[[], Awaitable[None]]]]]
        ] = None,
    ) -> None:
        self.spec = spec
        self.binary_path = binary_path
        self.agent_id = agent_id
        self.default_cwd = cwd or os.getcwd()
        self.account_key = account_key
        self.account_dir = account_dir
        self._base_env = dict(env or {})
        self._pool = pool or get_shared_acp_pool()
        self._gate = gate or get_interaction_gate()
        self._dialect = dialect or get_acp_dialect(spec.dialect_id)
        self._mcp_server_specs = tuple(dict(s) for s in (mcp_server_specs or ()))
        self._connection_factory = connection_factory
        self.model: Optional[str] = None
        self._active_leases: Dict[str, AcpServerLease] = {}
        self._room_turn_locks: Dict[str, asyncio.Lock] = {}

    @staticmethod
    def _infer_context_window(model: str) -> int:
        m = (model or "").lower()
        if "gemini" in m or "1m" in m:
            return 1_000_000
        if "gpt-5" in m or "codex" in m:
            return 272_000
        if "claude" in m or "sonnet" in m or "opus" in m or "haiku" in m:
            return 200_000
        if "deepseek" in m or "qwen" in m or "glm" in m:
            return 128_000
        return 200_000

    def _capture_prompt_usage(self, room_id: str, prompt_res: Any) -> None:
        if prompt_res is None:
            return
        usage = _extract_attr_or_key(prompt_res, "usage", default=None)
        if usage is None:
            meta = _extract_attr_or_key(prompt_res, "field_meta", "_meta", default=None)
            if isinstance(meta, dict):
                usage = meta.get("usage") or meta.get("tokenUsage")
        if usage is None:
            return
        total = int(_extract_attr_or_key(usage, "total_tokens", "totalTokens", default=0) or 0)
        inp = int(_extract_attr_or_key(usage, "input_tokens", "inputTokens", default=0) or 0)
        out = int(_extract_attr_or_key(usage, "output_tokens", "outputTokens", default=0) or 0)
        cached = int(_extract_attr_or_key(usage, "cached_read_tokens", "cachedReadTokens", default=0) or 0)
        used = total or (inp + out + cached)
        if used <= 0:
            return
        max_tokens = int(
            _extract_attr_or_key(usage, "context_window", "contextWindow", "max_tokens", "maxTokens", "size", default=0)
            or 0
        )
        if max_tokens <= 0:
            max_tokens = self._infer_context_window(self.model or self.spec.runtime_id)
        get_context_usage_store().update(
            ContextUsageSnapshot(
                room_id=room_id,
                runtime_id=self.spec.runtime_id,
                used_tokens=used,
                max_tokens=max_tokens,
                model=self.model or "",
            )
        )

    async def set_model(self, model_id: Optional[str]) -> None:
        self.model = (model_id or "").strip() or None
        if not self.model:
            return
        for room_id, lease in list(self._active_leases.items()):
            conn, router = lease.connection
            sid = router.get_session(room_id)
            if sid:
                await self._apply_session_model(conn, sid, self.model)

    @staticmethod
    async def _apply_session_model(conn: Any, session_id: str, model_id: str) -> None:
        if hasattr(conn, "set_session_model"):
            try:
                await conn.set_session_model(session_id=session_id, model_id=model_id)
                return
            except Exception:
                pass
        if hasattr(conn, "set_config_option"):
            try:
                await conn.set_config_option(session_id=session_id, config_id="model", value=model_id)
            except Exception:
                pass

    async def probe_session_models(self, cwd: Optional[str] = None) -> Dict[str, Any]:
        """Inspect available models & current model from the live ACP server."""
        effective_cwd = cwd or self.default_cwd
        key, env = self._build_key(effective_cwd)
        lease = await self._pool.acquire(
            key,
            self._make_server_factory(env),
            idle_stop_s=self.spec.idle_stop_s,
        )
        try:
            conn, _router = lease.connection
            created = await asyncio.wait_for(
                conn.new_session(cwd=effective_cwd, mcp_servers=[]),
                timeout=15.0,
            )
            models_block = _extract_attr_or_key(created, "models", default=None)
            config_options = _extract_attr_or_key(created, "config_options", "configOptions", default=None)
            current_model = ""
            choices: list[Dict[str, str]] = []

            if models_block is not None:
                current_model = str(
                    _extract_attr_or_key(models_block, "current_model_id", "currentModelId", default="") or ""
                )
                raw_list = _extract_attr_or_key(models_block, "available_models", "availableModels", default=()) or ()
                for item in raw_list:
                    mid = str(_extract_attr_or_key(item, "model_id", "modelId", "id", default="") or "").strip()
                    if not mid:
                        continue
                    label = str(_extract_attr_or_key(item, "name", "label", default=mid) or mid)
                    desc = str(_extract_attr_or_key(item, "description", default="") or "")
                    choices.append({"id": mid, "label": label, "description": desc})

            if not choices and config_options:
                for opt in config_options:
                    cid = str(_extract_attr_or_key(opt, "id", "config_id", "configId", default="") or "").lower()
                    cat = str(_extract_attr_or_key(opt, "category", default="") or "").lower()
                    if cid == "model" or cat == "model":
                        current_model = current_model or str(
                            _extract_attr_or_key(opt, "current_value", "currentValue", default="") or ""
                        )
                        for choice in _extract_attr_or_key(opt, "options", default=()) or ():
                            mid = str(_extract_attr_or_key(choice, "value", "id", default="") or "").strip()
                            if not mid:
                                continue
                            label = str(_extract_attr_or_key(choice, "name", "label", default=mid) or mid)
                            desc = str(_extract_attr_or_key(choice, "description", default="") or "")
                            choices.append({"id": mid, "label": label, "description": desc})

            sid = _extract_attr_or_key(created, "session_id", "sessionId", default="")
            if sid and hasattr(conn, "delete_session"):
                try:
                    await conn.delete_session(session_id=str(sid))
                except Exception:
                    pass

            return {
                "currentModel": self.model or current_model,
                "models": choices,
            }
        finally:
            await lease.release()

    def _turn_lock_for(self, room_id: str) -> asyncio.Lock:
        lock = self._room_turn_locks.get(room_id)
        if lock is None:
            lock = asyncio.Lock()
            self._room_turn_locks[room_id] = lock
        return lock

    def _build_key(self, cwd: str) -> Tuple[AcpPoolKey, Dict[str, str]]:
        merged_env = self.spec.build_env(self._base_env, account_dir=self.account_dir)
        prepared_env = self._dialect.prepare_env(merged_env)
        cmd: Optional[Tuple[str, ...]] = None

        # Reuse Eden's cli_runtime_registry launch descriptor for specialized ACP hosts
        # (e.g. WorkBuddy's Electron credential bootstrap script, DeepSeek Harness `--profile acp`).
        if self._connection_factory is None and self.spec.runtime_id in ("workbuddy", "deepseek-harness"):
            try:
                from ahub.cli_runtime_engine import RuntimeLauncher
                from ahub.cli_runtime_registry import LaunchContext, get_cli_runtime

                rt = get_cli_runtime(self.spec.runtime_id)
                prep = RuntimeLauncher().prepare(
                    rt,
                    LaunchContext(binary=self.binary_path, cwd=cwd),
                    configured_path=self.binary_path,
                    env=prepared_env,
                )
                if prep.descriptor.argv:
                    cmd = tuple(prep.descriptor.argv)
                if prep.descriptor.env:
                    prepared_env = {**dict(prep.descriptor.env), **prepared_env}
            except Exception:
                cmd = None

        if cmd is None:
            raw_cmd = self.spec.build_command(self.binary_path, prepared_env)
            cmd = (raw_cmd[0], *self._dialect.prepare_args(raw_cmd[1:]))

        key = AcpPoolKey.build(
            runtime_id=self.spec.runtime_id,
            command=cmd,
            cwd=cwd,
            account_key=self.account_key,
            env=prepared_env,
        )
        return key, prepared_env

    def _make_server_factory(self, env: Dict[str, str]) -> ServerFactory:
        async def _factory(key: AcpPoolKey) -> Tuple[Any, Callable[[], Awaitable[None]]]:
            if self._connection_factory is not None:
                router = _PooledAcpRouter(
                    runtime_id=self.spec.runtime_id,
                    agent_id=self.agent_id,
                    gate=self._gate,
                    acp_module=None,
                )
                conn, close_fn = await self._connection_factory(key, router)
                return (conn, router), close_fn

            try:
                import acp
            except ImportError as exc:
                raise AgentTransportError(
                    "ACP transport requires the `agent-client-protocol` package"
                ) from exc

            router = _PooledAcpRouter(
                runtime_id=self.spec.runtime_id,
                agent_id=self.agent_id,
                gate=self._gate,
                acp_module=acp,
            )

            class _AcpClient:
                async def session_update(self, session_id: str, update: Any, **kwargs: Any) -> None:
                    await router.handle_session_update(session_id, update, **kwargs)

                async def request_permission(
                    self, options: Any, session_id: str, tool_call: Any, **kwargs: Any
                ) -> Any:
                    return await router.handle_permission_request(
                        options, session_id, tool_call, **kwargs
                    )

            stack = AsyncExitStack()
            try:
                from ahub.env_utils import get_clean_subprocess_env

                sanitized_env = get_clean_subprocess_env(env)
            except Exception:
                sanitized_env = dict(os.environ)
                sanitized_env.update(env)

            try:
                conn, _proc = await stack.enter_async_context(
                    acp.spawn_agent_process(
                        _AcpClient(),
                        key.command[0],
                        *key.command[1:],
                        env=sanitized_env,
                        cwd=key.cwd,
                        transport_kwargs={"limit": 32 * 1024 * 1024},
                    )
                )
                version = getattr(acp, "PROTOCOL_VERSION", 1)
                await asyncio.wait_for(conn.initialize(protocol_version=version), timeout=20.0)
            except Exception as exc:
                await stack.aclose()
                raise AgentTransportError(
                    f"Failed to initialize ACP server `{self.spec.runtime_id}`: {exc}"
                ) from exc

            async def _close() -> None:
                await stack.aclose()

            return (conn, router), _close

        return _factory

    async def send_turn(
        self,
        *,
        room_id: str,
        prompt: str,
        on_event: EventSink,
        durable_session_id: Optional[str] = None,
        cwd: Optional[str] = None,
    ) -> Optional[str]:
        async with self._turn_lock_for(room_id):
            effective_cwd = cwd or self.default_cwd
            key, env = self._build_key(effective_cwd)
            lease = await self._pool.acquire(
                key,
                self._make_server_factory(env),
                idle_stop_s=self.spec.idle_stop_s,
            )
            self._active_leases[room_id] = lease
            conn, router = lease.connection
            router.set_sink(room_id, on_event)
            failed = False

            try:
                acp_session_id = router.get_session(room_id)
                if not acp_session_id:
                    acp_session_id = await self._open_or_load_session(
                        conn=conn,
                        cwd=effective_cwd,
                        durable_session_id=durable_session_id,
                    )
                    router.bind_room_session(room_id, acp_session_id)
                    if self.model:
                        await self._apply_session_model(conn, acp_session_id, self.model)
                    await self._emit(
                        on_event,
                        NormalizedAgentEvent(
                            kind=EventKind.SESSION_BOUND,
                            room_id=room_id,
                            session_id=acp_session_id,
                        ),
                    )

                await self._emit(
                    on_event,
                    NormalizedAgentEvent(
                        kind=EventKind.TURN_START,
                        room_id=room_id,
                        session_id=acp_session_id,
                    ),
                )

                blocks = self._build_prompt_blocks(router.acp_module, prompt)
                prompt_res = await conn.prompt(session_id=acp_session_id, prompt=blocks)
                self._capture_prompt_usage(room_id, prompt_res)

                # Drain queued python-acp SDK notification tasks before clearing sink or finalizing turn.
                await self._drain_pending_notifications(conn)
                async with router.lock_for(room_id):
                    await asyncio.sleep(0)

                await self._emit(
                    on_event,
                    NormalizedAgentEvent(
                        kind=EventKind.TURN_END,
                        room_id=room_id,
                        session_id=acp_session_id,
                    ),
                )
                return acp_session_id
            except Exception as exc:
                failed = True
                category = self._dialect.classify_error(str(exc))
                await self._emit(
                    on_event,
                    NormalizedAgentEvent(
                        kind=EventKind.ERROR,
                        room_id=room_id,
                        session_id=router.get_session(room_id) or "",
                        text=str(exc),
                        payload={"category": category} if category else {},
                    ),
                )
                raise
            finally:
                router.set_sink(room_id, None)
                self._active_leases.pop(room_id, None)
                await lease.release()
                if failed:
                    await self._pool.retire_key(key)

    async def cancel_turn(self, room_id: str) -> None:
        self._gate.cancel_room(room_id)
        lease = self._active_leases.get(room_id)
        if lease is None:
            return
        conn, router = lease.connection
        session_id = router.get_session(room_id)
        if session_id and hasattr(conn, "cancel"):
            try:
                await conn.cancel(session_id=session_id)
            except Exception:
                pass

    async def close(self) -> None:
        for room_id in list(self._active_leases.keys()):
            await self.cancel_turn(room_id)

    async def _open_or_load_session(
        self,
        *,
        conn: Any,
        cwd: str,
        durable_session_id: Optional[str],
    ) -> str:
        if durable_session_id and self._dialect.supports_session_load and hasattr(conn, "load_session"):
            try:
                loaded = await conn.load_session(
                    cwd=cwd,
                    session_id=durable_session_id,
                    mcp_servers=list(self._mcp_server_specs),
                )
                sid = _extract_attr_or_key(loaded, "session_id", "sessionId", default=durable_session_id)
                if sid:
                    return str(sid)
            except Exception:
                pass

        created = await conn.new_session(
            cwd=cwd,
            mcp_servers=list(self._mcp_server_specs),
        )
        sid = _extract_attr_or_key(created, "session_id", "sessionId", default="")
        if not sid:
            raise AgentTransportError(f"ACP server `{self.spec.runtime_id}` returned empty session_id")
        return str(sid)

    @staticmethod
    async def _drain_pending_notifications(conn: Any, timeout_s: float = 2.0) -> None:
        """Wait for python `acp` SDK queued `session/update` notifications to finish."""
        inner = getattr(conn, "_conn", None)
        queue = getattr(inner, "_queue", None) if inner is not None else None
        supervisor = getattr(inner, "_tasks", None) if inner is not None else None
        if queue is None and supervisor is None:
            await asyncio.sleep(0)
            return

        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.05, timeout_s)
        current = asyncio.current_task()
        for _ in range(32):
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            if queue is not None and hasattr(queue, "join"):
                try:
                    await asyncio.wait_for(queue.join(), timeout=remaining)
                except (asyncio.TimeoutError, Exception):
                    break

            pending: list[asyncio.Task[Any]] = []
            if supervisor is not None:
                tasks = getattr(supervisor, "_tasks", None) or ()
                for task in list(tasks):
                    if (
                        isinstance(task, asyncio.Task)
                        and task is not current
                        and not task.done()
                        and task.get_name() == "acp.Dispatcher.notification"
                    ):
                        pending.append(task)
            if not pending:
                break

            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            try:
                await asyncio.wait_for(
                    asyncio.gather(*pending, return_exceptions=True),
                    timeout=remaining,
                )
            except asyncio.TimeoutError:
                break

    @staticmethod
    def _build_prompt_blocks(acp_module: Any, text: str) -> list[Any]:
        if acp_module is not None and hasattr(acp_module, "text_block"):
            return [acp_module.text_block(text)]
        return [{"type": "text", "text": text}]

    @staticmethod
    async def _emit(on_event: EventSink, event: NormalizedAgentEvent) -> None:
        res = on_event(event)
        if inspect.isawaitable(res):
            await res
