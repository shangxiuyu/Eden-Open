"""Persistent JSON-RPC transport for `codex app-server` (L2).

Inspired by Orca's `codex/app-server/`:
  - Pools one `codex app-server` process per `(cwd, account_key)` via `SharedAcpPool`,
    multiplexing many Eden rooms onto independent Codex threads.
  - Speaks newline-delimited JSON-RPC 2.0 (`initialize`, `initialized`,
    `thread/start`, `thread/resume`, `turn/start`, `turn/interrupt`).
  - Routes command/file approval server-requests through Eden's `InteractionGate`.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import uuid
from typing import Any, Awaitable, Callable, Dict, Mapping, Optional, Tuple

from ..context_usage import ContextUsageSnapshot, get_context_usage_store
from ..events import (
    EventKind,
    NormalizedAgentEvent,
    PermissionOption,
    PermissionRequest,
)
from ..interaction_gate import InteractionGate, classify_tool_read_only, get_interaction_gate
from ..spec import RuntimeSpec
from .acp_pool import AcpPoolKey, AcpServerLease, SharedAcpPool, get_shared_acp_pool
from .base import AgentTransport, AgentTransportError, EventSink


ProcessFactory = Callable[[Tuple[str, ...], str, Dict[str, str]], Awaitable[Any]]


class _CodexRpcPeer:
    """Line-delimited JSON-RPC 2.0 client/router over one `codex app-server` process."""

    def __init__(
        self,
        *,
        proc: Any,
        runtime_id: str,
        agent_id: str,
        gate: InteractionGate,
    ) -> None:
        self.proc = proc
        self.runtime_id = runtime_id
        self.agent_id = agent_id
        self.gate = gate
        self._next_id = 1
        self._pending: Dict[int, asyncio.Future[Any]] = {}
        self._thread_to_room: Dict[str, str] = {}
        self._room_to_thread: Dict[str, str] = {}
        self._room_sinks: Dict[str, EventSink] = {}
        self._thread_turn_futures: Dict[str, asyncio.Future[None]] = {}
        self._write_lock = asyncio.Lock()
        self._reader_task = asyncio.create_task(self._read_loop())
        self._stderr_task: Optional[asyncio.Task[None]] = (
            asyncio.create_task(self._drain_stderr(proc.stderr))
            if getattr(proc, "stderr", None) is not None
            else None
        )

    @staticmethod
    async def _drain_stderr(stream: Any) -> None:
        try:
            while True:
                chunk = await stream.read(4096)
                if not chunk:
                    break
        except (asyncio.CancelledError, Exception):
            return

    def bind_thread(self, room_id: str, thread_id: str) -> None:
        self._room_to_thread[room_id] = thread_id
        self._thread_to_room[thread_id] = room_id

    def get_thread(self, room_id: str) -> Optional[str]:
        return self._room_to_thread.get(room_id)

    def set_sink(self, room_id: str, sink: Optional[EventSink]) -> None:
        if sink is None:
            self._room_sinks.pop(room_id, None)
        else:
            self._room_sinks[room_id] = sink

    async def _send_raw(self, payload: Mapping[str, Any]) -> None:
        if self.proc.stdin is None:
            raise AgentTransportError("codex app-server stdin is closed")
        line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        async with self._write_lock:
            self.proc.stdin.write(line)
            await self.proc.stdin.drain()

    async def call(self, method: str, params: Optional[Mapping[str, Any]] = None, *, timeout_s: float = 30.0) -> Any:
        req_id = self._next_id
        self._next_id += 1
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        self._pending[req_id] = fut
        await self._send_raw({"jsonrpc": "2.0", "id": req_id, "method": method, "params": dict(params or {})})
        try:
            return await asyncio.wait_for(fut, timeout=timeout_s)
        finally:
            self._pending.pop(req_id, None)

    async def notify(self, method: str, params: Optional[Mapping[str, Any]] = None) -> None:
        await self._send_raw({"jsonrpc": "2.0", "method": method, "params": dict(params or {})})

    def open_turn_future(self, thread_id: str) -> asyncio.Future[None]:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[None] = loop.create_future()
        self._thread_turn_futures[thread_id] = fut
        return fut

    def clear_turn_future(self, thread_id: str, fut: asyncio.Future[None]) -> None:
        if self._thread_turn_futures.get(thread_id) is fut:
            self._thread_turn_futures.pop(thread_id, None)

    async def close(self) -> None:
        self._reader_task.cancel()
        if self._stderr_task is not None:
            self._stderr_task.cancel()
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_exception(AgentTransportError("codex app-server closed"))
        self._pending.clear()
        for fut in list(self._thread_turn_futures.values()):
            if not fut.done():
                fut.set_exception(AgentTransportError("codex app-server closed"))
        self._thread_turn_futures.clear()
        try:
            if self.proc.returncode is None:
                self.proc.terminate()
        except Exception:
            pass

    async def _read_loop(self) -> None:
        stdout = self.proc.stdout
        if stdout is None:
            return
        try:
            while True:
                raw = await stdout.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    continue
                await self._handle_frame(msg)
        except asyncio.CancelledError:
            return
        finally:
            for fut in list(self._pending.values()):
                if not fut.done():
                    fut.set_exception(AgentTransportError("codex app-server process exited"))
            for fut in list(self._thread_turn_futures.values()):
                if not fut.done():
                    fut.set_exception(AgentTransportError("codex app-server exited mid-turn"))

    async def _handle_frame(self, msg: Dict[str, Any]) -> None:
        # 1. Response to our outgoing RPC call
        if "id" in msg and "method" not in msg:
            req_id = msg.get("id")
            fut = self._pending.get(req_id)
            if fut is not None and not fut.done():
                if "error" in msg and msg["error"] is not None:
                    err = msg["error"]
                    text = err.get("message") if isinstance(err, dict) else str(err)
                    fut.set_exception(AgentTransportError(str(text)))
                else:
                    fut.set_result(msg.get("result"))
            return

        method = str(msg.get("method") or "")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

        # 2. Server-initiated request (e.g. approval)
        if "id" in msg and method:
            asyncio.create_task(self._handle_server_request(msg["id"], method, params))
            return

        # 3. Server notification
        thread_id = str(params.get("threadId") or params.get("thread_id") or "")
        room_id = self._thread_to_room.get(thread_id, "")
        sink = self._room_sinks.get(room_id)

        if method == "item/agentMessage/delta":
            delta = str(params.get("delta") or "")
            if delta and sink is not None:
                await self._emit(
                    sink,
                    NormalizedAgentEvent(
                        kind=EventKind.TEXT_DELTA,
                        room_id=room_id,
                        session_id=thread_id,
                        text=delta,
                    ),
                )
            return

        if method in ("item/reasoning/textDelta", "item/reasoning/summaryTextDelta"):
            delta = str(params.get("delta") or "")
            if delta and sink is not None:
                await self._emit(
                    sink,
                    NormalizedAgentEvent(
                        kind=EventKind.THINKING_DELTA,
                        room_id=room_id,
                        session_id=thread_id,
                        text=delta,
                    ),
                )
            return

        if method in ("item/started", "item/completed"):
            item = params.get("item") if isinstance(params.get("item"), dict) else {}
            item_type = str(item.get("type") or "")
            if item_type in ("commandExecution", "fileChange", "mcpToolCall") and sink is not None:
                await self._emit(
                    sink,
                    NormalizedAgentEvent(
                        kind=EventKind.TOOL_RESULT if method == "item/completed" else EventKind.TOOL_CALL,
                        room_id=room_id,
                        session_id=thread_id,
                        tool_call_id=str(item.get("id") or ""),
                        tool_name=str(item.get("tool") or item_type),
                        tool_status="completed" if method == "item/completed" else "running",
                    ),
                )
            return

        if method == "thread/tokenUsage/updated":
            token_usage = params.get("tokenUsage") if isinstance(params.get("tokenUsage"), dict) else params
            last = token_usage.get("last") if isinstance(token_usage.get("last"), dict) else {}
            total = token_usage.get("total") if isinstance(token_usage.get("total"), dict) else {}
            src = last if last else total
            used = int(
                src.get("totalTokens")
                or (
                    int(src.get("inputTokens") or 0)
                    + int(src.get("cachedInputTokens") or 0)
                    + int(src.get("outputTokens") or 0)
                )
            )
            max_window = int(
                token_usage.get("modelContextWindow")
                or params.get("modelContextWindow")
                or 0
            )
            if room_id and (used > 0 or max_window > 0):
                get_context_usage_store().update(
                    ContextUsageSnapshot(
                        room_id=room_id,
                        runtime_id=self.runtime_id,
                        used_tokens=used,
                        max_tokens=max_window or 200_000,
                    )
                )
            return

        if method == "turn/completed":
            fut = self._thread_turn_futures.get(thread_id)
            if fut is not None and not fut.done():
                turn_obj = params.get("turn") if isinstance(params.get("turn"), dict) else {}
                status = str(turn_obj.get("status") or "completed").lower()
                if status == "failed":
                    err_obj = turn_obj.get("error") or {}
                    err_msg = err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)
                    fut.set_exception(AgentTransportError(str(err_msg or "Codex turn failed")))
                else:
                    fut.set_result(None)

    async def _handle_server_request(
        self, rpc_id: Any, method: str, params: Dict[str, Any]
    ) -> None:
        if "requestApproval" not in method:
            await self._send_raw({"jsonrpc": "2.0", "id": rpc_id, "result": {}})
            return

        thread_id = str(params.get("threadId") or params.get("thread_id") or "")
        room_id = self._thread_to_room.get(thread_id, "")
        tool_name = "command_execution" if "command" in method.lower() else "file_change"
        summary = str(params.get("command") or params.get("reason") or tool_name)

        req = PermissionRequest(
            request_id=f"codex_{uuid.uuid4().hex[:10]}",
            room_id=room_id,
            agent_id=self.agent_id,
            runtime_id=self.runtime_id,
            tool_name=tool_name,
            tool_call_id=str(params.get("itemId") or ""),
            summary=summary,
            raw_input=params,
            options=(
                PermissionOption("accept", "Allow", "allow_once"),
                PermissionOption("decline", "Deny", "reject_once"),
            ),
            is_read_only=classify_tool_read_only(tool_name, summary),
        )

        sink = self._room_sinks.get(room_id)

        async def _emit_pending(pending_req: PermissionRequest) -> None:
            if sink is not None:
                await self._emit(
                    sink,
                    NormalizedAgentEvent(
                        kind=EventKind.PERMISSION_REQUEST,
                        room_id=room_id,
                        session_id=thread_id,
                        tool_name=tool_name,
                        permission=pending_req,
                    ),
                )

        decision = await self.gate.request_permission(req, on_pending=_emit_pending)
        verdict = "accept" if decision.approved else "decline"
        await self._send_raw({"jsonrpc": "2.0", "id": rpc_id, "result": {"decision": verdict}})

    @staticmethod
    async def _emit(sink: EventSink, event: NormalizedAgentEvent) -> None:
        res = sink(event)
        if inspect.isawaitable(res):
            await res


class CodexAppServerTransport(AgentTransport):
    """Drives Codex CLI via pooled `codex app-server` JSON-RPC connections."""

    def __init__(
        self,
        *,
        spec: RuntimeSpec,
        binary_path: str,
        agent_id: str,
        cwd: Optional[str] = None,
        env: Optional[Mapping[str, str]] = None,
        model: Optional[str] = None,
        account_key: str = "default",
        account_dir: Optional[str] = None,
        pool: Optional[SharedAcpPool] = None,
        gate: Optional[InteractionGate] = None,
        process_factory: Optional[ProcessFactory] = None,
    ) -> None:
        self.spec = spec
        self.binary_path = binary_path
        self.agent_id = agent_id
        self.default_cwd = cwd or os.getcwd()
        self._base_env = dict(env or {})
        self.model = model
        self.account_key = account_key
        self.account_dir = account_dir
        self._pool = pool or get_shared_acp_pool()
        self._gate = gate or get_interaction_gate()
        self._process_factory = process_factory
        self._active_leases: Dict[str, AcpServerLease] = {}
        self._room_turn_locks: Dict[str, asyncio.Lock] = {}

    def _turn_lock_for(self, room_id: str) -> asyncio.Lock:
        lock = self._room_turn_locks.get(room_id)
        if lock is None:
            lock = asyncio.Lock()
            self._room_turn_locks[room_id] = lock
        return lock

    async def send_turn(
        self,
        *,
        room_id: str,
        prompt: str,
        on_event: EventSink,
        durable_session_id: Optional[str] = None,
        cwd: Optional[str] = None,
    ) -> Optional[str]:
        effective_cwd = cwd or self.default_cwd
        env = self.spec.build_env(self._base_env, account_dir=self.account_dir)
        cmd = self.spec.build_command(self.binary_path, env)
        key = AcpPoolKey.build(
            runtime_id=self.spec.runtime_id,
            command=cmd,
            cwd=effective_cwd,
            account_key=self.account_key,
            env=env,
        )

        async def _factory(_k: AcpPoolKey) -> Tuple[Any, Callable[[], Awaitable[None]]]:
            if self._process_factory is not None:
                proc = await self._process_factory(cmd, effective_cwd, env)
            else:
                try:
                    from ahub.env_utils import get_clean_subprocess_env

                    sanitized = get_clean_subprocess_env(env)
                except Exception:
                    sanitized = dict(os.environ)
                    sanitized.update(env)
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=effective_cwd,
                    env=sanitized,
                    limit=16 * 1024 * 1024,
                )
            peer = _CodexRpcPeer(
                proc=proc,
                runtime_id=self.spec.runtime_id,
                agent_id=self.agent_id,
                gate=self._gate,
            )
            try:
                await peer.call(
                    "initialize",
                    {"clientInfo": {"name": "eden", "version": "2.0.0"}},
                )
                await peer.notify("initialized")
            except Exception:
                await peer.close()
                raise
            return peer, peer.close

        async with self._turn_lock_for(room_id):
            lease = await self._pool.acquire(key, _factory, idle_stop_s=self.spec.idle_stop_s)
            self._active_leases[room_id] = lease
            peer: _CodexRpcPeer = lease.connection
            peer.set_sink(room_id, on_event)
            failed = False

            try:
                thread_id = peer.get_thread(room_id)
                if not thread_id:
                    thread_id = await self._open_or_resume_thread(peer, effective_cwd, durable_session_id)
                    peer.bind_thread(room_id, thread_id)
                    await _CodexRpcPeer._emit(
                        on_event,
                        NormalizedAgentEvent(
                            kind=EventKind.SESSION_BOUND,
                            room_id=room_id,
                            session_id=thread_id,
                        ),
                    )

                await _CodexRpcPeer._emit(
                    on_event,
                    NormalizedAgentEvent(
                        kind=EventKind.TURN_START,
                        room_id=room_id,
                        session_id=thread_id,
                    ),
                )

                turn_fut = peer.open_turn_future(thread_id)
                try:
                    turn_params: Dict[str, Any] = {
                        "threadId": thread_id,
                        "input": [{"type": "text", "text": prompt}],
                    }
                    if self.model:
                        turn_params["model"] = self.model
                    await peer.call("turn/start", turn_params)
                    await turn_fut
                finally:
                    peer.clear_turn_future(thread_id, turn_fut)

                await _CodexRpcPeer._emit(
                    on_event,
                    NormalizedAgentEvent(
                        kind=EventKind.TURN_END,
                        room_id=room_id,
                        session_id=thread_id,
                    ),
                )
                return thread_id
            except Exception as exc:
                failed = True
                await _CodexRpcPeer._emit(
                    on_event,
                    NormalizedAgentEvent(
                        kind=EventKind.ERROR,
                        room_id=room_id,
                        session_id=peer.get_thread(room_id) or "",
                        text=str(exc),
                    ),
                )
                raise
            finally:
                peer.set_sink(room_id, None)
                self._active_leases.pop(room_id, None)
                await lease.release()
                if failed:
                    await self._pool.retire_key(key)

    async def set_model(self, model_id: Optional[str]) -> None:
        self.model = (model_id or "").strip() or None

    async def probe_models(self, cwd: Optional[str] = None) -> Dict[str, Any]:
        """Query `model/list` directly from the live `codex app-server`."""
        effective_cwd = cwd or self.default_cwd
        env = self.spec.build_env(self._base_env, account_dir=self.account_dir)
        cmd = self.spec.build_command(self.binary_path, env)
        key = AcpPoolKey.build(
            runtime_id=self.spec.runtime_id,
            command=cmd,
            cwd=effective_cwd,
            account_key=self.account_key,
            env=env,
        )

        async def _factory(_k: AcpPoolKey) -> Tuple[Any, Callable[[], Awaitable[None]]]:
            if self._process_factory is not None:
                proc = await self._process_factory(cmd, effective_cwd, env)
            else:
                try:
                    from ahub.env_utils import get_clean_subprocess_env

                    sanitized = get_clean_subprocess_env(env)
                except Exception:
                    sanitized = dict(os.environ)
                    sanitized.update(env)
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=effective_cwd,
                    env=sanitized,
                    limit=16 * 1024 * 1024,
                )
            peer = _CodexRpcPeer(
                proc=proc,
                runtime_id=self.spec.runtime_id,
                agent_id=self.agent_id,
                gate=self._gate,
            )
            try:
                await peer.call("initialize", {"clientInfo": {"name": "eden", "version": "2.0.0"}})
                await peer.notify("initialized")
            except Exception:
                await peer.close()
                raise
            return peer, peer.close

        lease = await self._pool.acquire(key, _factory, idle_stop_s=self.spec.idle_stop_s)
        try:
            peer: _CodexRpcPeer = lease.connection
            res = await peer.call("model/list", {}, timeout_s=10.0)
            raw_models = (res or {}).get("data") or (res or {}).get("models") or []
            choices: list[Dict[str, str]] = []
            default_model = ""
            for item in raw_models:
                if not isinstance(item, dict):
                    continue
                mid = str(item.get("model") or item.get("id") or "").strip()
                if not mid:
                    continue
                if item.get("isDefault") and not default_model:
                    default_model = mid
                label = str(item.get("displayName") or item.get("name") or mid)
                desc = str(item.get("description") or "")
                choices.append({"id": mid, "label": label, "description": desc})
            return {
                "currentModel": self.model or default_model or (choices[0]["id"] if choices else ""),
                "models": choices,
            }
        finally:
            await lease.release()

    async def cancel_turn(self, room_id: str) -> None:
        self._gate.cancel_room(room_id)
        lease = self._active_leases.get(room_id)
        if lease is None:
            return
        peer: _CodexRpcPeer = lease.connection
        thread_id = peer.get_thread(room_id)
        if thread_id:
            try:
                await peer.call("turn/interrupt", {"threadId": thread_id}, timeout_s=5.0)
            except Exception:
                pass

    async def close(self) -> None:
        for room_id in list(self._active_leases.keys()):
            await self.cancel_turn(room_id)

    async def _open_or_resume_thread(
        self,
        peer: _CodexRpcPeer,
        cwd: str,
        durable_session_id: Optional[str],
    ) -> str:
        if durable_session_id:
            try:
                res = await peer.call("thread/resume", {"threadId": durable_session_id, "cwd": cwd})
                tid = (res or {}).get("thread", {}).get("id") or (res or {}).get("threadId") or durable_session_id
                if tid:
                    return str(tid)
            except Exception:
                pass

        res = await peer.call("thread/start", {"cwd": cwd})
        tid = (res or {}).get("thread", {}).get("id") or (res or {}).get("threadId") or ""
        if not tid:
            raise AgentTransportError("codex app-server returned empty threadId")
        return str(tid)
