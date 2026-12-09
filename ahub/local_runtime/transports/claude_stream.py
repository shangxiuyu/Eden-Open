"""Persistent bidirectional stream-json transport for Claude Code CLI (L2).

Inspired by Orca's `claude-stream-json-connection.ts`:
  - Keeps one live `claude --input-format stream-json --output-format stream-json`
    process per room so follow-up turns skip CLI cold-start completely.
  - Handles `control_request` (`can_use_tool`) interactively through Eden's
    `InteractionGate`, returning structured `control_response` envelopes on stdin.
  - Supports graceful turn interruption without killing the session process.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Mapping, Optional, Tuple

from ..context_usage import (
    ContextUsageSnapshot,
    get_context_usage_store,
    parse_claude_context_report,
)
from ..events import (
    EventKind,
    NormalizedAgentEvent,
    PermissionOption,
    PermissionRequest,
)
from ..interaction_gate import InteractionGate, classify_tool_read_only, get_interaction_gate
from ..spec import RuntimeSpec
from .base import AgentTransport, AgentTransportError, EventSink


@dataclass
class _ClaudeLiveSession:
    room_id: str
    proc: Any
    reader_task: asyncio.Task[None]
    stderr_task: Optional[asyncio.Task[None]] = None
    session_id: str = ""
    current_sink: Optional[EventSink] = None
    turn_future: Optional[asyncio.Future[None]] = None
    saw_stream_text: bool = False
    saw_stream_thinking: bool = False
    pending_control_calls: Dict[str, asyncio.Future[Any]] = field(default_factory=dict)
    write_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    closed: bool = False


ProcessFactory = Callable[[Tuple[str, ...], str, Dict[str, str]], Awaitable[Any]]


class ClaudeStreamTransport(AgentTransport):
    """Drives Claude Code CLI over persistent bidirectional stream-json."""

    def __init__(
        self,
        *,
        spec: RuntimeSpec,
        binary_path: str,
        agent_id: str,
        cwd: Optional[str] = None,
        env: Optional[Mapping[str, str]] = None,
        model: Optional[str] = None,
        account_dir: Optional[str] = None,
        gate: Optional[InteractionGate] = None,
        process_factory: Optional[ProcessFactory] = None,
    ) -> None:
        self.spec = spec
        self.binary_path = binary_path
        self.agent_id = agent_id
        self.default_cwd = cwd or os.getcwd()
        self._base_env = dict(env or {})
        self.model = model
        self.account_dir = account_dir
        self._gate = gate or get_interaction_gate()
        self._process_factory = process_factory
        self._sessions: Dict[str, _ClaudeLiveSession] = {}
        self._room_turn_locks: Dict[str, asyncio.Lock] = {}

    def _turn_lock_for(self, room_id: str) -> asyncio.Lock:
        lock = self._room_turn_locks.get(room_id)
        if lock is None:
            lock = asyncio.Lock()
            self._room_turn_locks[room_id] = lock
        return lock

    @staticmethod
    async def _drain_stderr(stream: Any) -> None:
        try:
            while True:
                chunk = await stream.read(4096)
                if not chunk:
                    break
        except (asyncio.CancelledError, Exception):
            return

    def _build_launch(
        self,
        *,
        durable_session_id: Optional[str],
    ) -> Tuple[Tuple[str, ...], Dict[str, str]]:
        env = self.spec.build_env(self._base_env, account_dir=self.account_dir)
        args = list(self.spec.build_command(self.binary_path, env))
        if "--include-partial-messages" not in args:
            args.append("--include-partial-messages")
        if "--permission-prompt-tool" not in args:
            args.extend(["--permission-prompt-tool", "stdio"])
        if self.model:
            args.extend(["--model", self.model])
        if durable_session_id:
            args.extend(["--resume", durable_session_id])
        return tuple(args), env

    async def _ensure_session(
        self,
        *,
        room_id: str,
        cwd: str,
        durable_session_id: Optional[str],
    ) -> _ClaudeLiveSession:
        existing = self._sessions.get(room_id)
        if existing is not None and not existing.closed and existing.proc.returncode is None:
            return existing

        cmd, env = self._build_launch(durable_session_id=durable_session_id)
        if self._process_factory is not None:
            proc = await self._process_factory(cmd, cwd, env)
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
                cwd=cwd,
                env=sanitized,
                limit=16 * 1024 * 1024,
            )

        session = _ClaudeLiveSession(
            room_id=room_id,
            proc=proc,
            reader_task=asyncio.create_task(self._read_loop_placeholder()),
            session_id=durable_session_id or "",
        )
        session.reader_task.cancel()
        session.reader_task = asyncio.create_task(self._read_loop(session))
        if getattr(proc, "stderr", None) is not None:
            session.stderr_task = asyncio.create_task(self._drain_stderr(proc.stderr))
        self._sessions[room_id] = session
        return session

    @staticmethod
    async def _read_loop_placeholder() -> None:
        return None

    async def _write_json(self, session: _ClaudeLiveSession, payload: Mapping[str, Any]) -> None:
        if session.proc.stdin is None:
            raise AgentTransportError("Claude stream process stdin is not available")
        line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        async with session.write_lock:
            session.proc.stdin.write(line)
            await session.proc.stdin.drain()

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
            session = await self._ensure_session(
                room_id=room_id,
                cwd=effective_cwd,
                durable_session_id=durable_session_id,
            )
            loop = asyncio.get_running_loop()
            turn_fut: asyncio.Future[None] = loop.create_future()
            session.current_sink = on_event
            session.turn_future = turn_fut
            session.saw_stream_text = False
            session.saw_stream_thinking = False

            await self._emit(
                on_event,
                NormalizedAgentEvent(
                    kind=EventKind.TURN_START,
                    room_id=room_id,
                    session_id=session.session_id,
                ),
            )

            try:
                await self._write_json(
                    session,
                    {
                        "type": "user",
                        "message": {
                            "role": "user",
                            "content": [{"type": "text", "text": prompt}],
                        },
                    },
                )
                await turn_fut
                await self._emit(
                    on_event,
                    NormalizedAgentEvent(
                        kind=EventKind.TURN_END,
                        room_id=room_id,
                        session_id=session.session_id,
                    ),
                )
                return session.session_id or durable_session_id
            except Exception as exc:
                await self._emit(
                    on_event,
                    NormalizedAgentEvent(
                        kind=EventKind.ERROR,
                        room_id=room_id,
                        session_id=session.session_id,
                        text=str(exc),
                    ),
                )
                raise
            finally:
                if session.turn_future is turn_fut:
                    session.turn_future = None
                session.current_sink = None

    async def set_model(self, model_id: Optional[str]) -> None:
        self.model = (model_id or "").strip() or None
        if not self.model:
            return
        for session in list(self._sessions.values()):
            if session.closed or session.proc.returncode is not None:
                continue
            try:
                await self._write_json(
                    session,
                    {
                        "type": "control_request",
                        "request_id": f"mdl_{uuid.uuid4().hex[:10]}",
                        "request": {"subtype": "set_model", "model": self.model},
                    },
                )
            except Exception:
                pass

    async def refresh_context_usage(self, room_id: str, *, timeout_s: float = 4.0) -> Optional[Dict[str, Any]]:
        """Query Claude CLI `get_context_usage` control_request for exact category breakdown."""
        session = self._sessions.get(room_id)
        if session is None or session.closed or session.proc.returncode is not None:
            return None
        req_id = f"ctx_{uuid.uuid4().hex[:10]}"
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        session.pending_control_calls[req_id] = fut
        try:
            await self._write_json(
                session,
                {
                    "type": "control_request",
                    "request_id": req_id,
                    "request": {"subtype": "get_context_usage"},
                },
            )
            payload = await asyncio.wait_for(fut, timeout=timeout_s)
            if isinstance(payload, dict):
                snap = parse_claude_context_report(room_id, payload, runtime_id=self.spec.runtime_id)
                if snap is not None:
                    get_context_usage_store().update(snap)
                    return snap.to_dict()
        except Exception:
            return None
        finally:
            session.pending_control_calls.pop(req_id, None)
        return None

    async def cancel_turn(self, room_id: str) -> None:
        self._gate.cancel_room(room_id)
        session = self._sessions.get(room_id)
        if session is None or session.closed:
            return
        try:
            await self._write_json(
                session,
                {
                    "type": "control_request",
                    "request_id": f"int_{uuid.uuid4().hex[:10]}",
                    "request": {"subtype": "interrupt"},
                },
            )
        except Exception:
            pass
        if session.turn_future is not None and not session.turn_future.done():
            session.turn_future.set_result(None)

    async def close(self) -> None:
        for room_id, session in list(self._sessions.items()):
            self._gate.cancel_room(room_id)
            session.closed = True
            session.reader_task.cancel()
            if session.stderr_task is not None:
                session.stderr_task.cancel()
            try:
                if session.proc.returncode is None:
                    session.proc.terminate()
            except Exception:
                pass
        self._sessions.clear()

    async def _read_loop(self, session: _ClaudeLiveSession) -> None:
        stdout = session.proc.stdout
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
                await self._dispatch_message(session, msg)
        except asyncio.CancelledError:
            return
        finally:
            session.closed = True
            if session.turn_future is not None and not session.turn_future.done():
                session.turn_future.set_exception(
                    AgentTransportError("Claude stream process exited before completing turn")
                )

    async def _dispatch_message(self, session: _ClaudeLiveSession, msg: Dict[str, Any]) -> None:
        msg_type = str(msg.get("type") or "")
        sink = session.current_sink

        sid = msg.get("session_id")
        if isinstance(sid, str) and sid and sid != session.session_id:
            session.session_id = sid
            if sink is not None:
                await self._emit(
                    sink,
                    NormalizedAgentEvent(
                        kind=EventKind.SESSION_BOUND,
                        room_id=session.room_id,
                        session_id=sid,
                    ),
                )

        if msg_type == "control_response":
            resp_obj = msg.get("response") if isinstance(msg.get("response"), dict) else {}
            req_id = str(resp_obj.get("request_id") or "")
            fut = session.pending_control_calls.get(req_id)
            if fut is not None and not fut.done():
                fut.set_result(resp_obj.get("response"))
            return

        if msg_type == "control_request":
            asyncio.create_task(self._handle_control_request(session, msg))
            return

        if msg_type == "assistant":
            message_obj = msg.get("message") or {}
            usage = message_obj.get("usage") if isinstance(message_obj.get("usage"), dict) else None
            if usage:
                used = (
                    int(usage.get("input_tokens") or 0)
                    + int(usage.get("cache_creation_input_tokens") or 0)
                    + int(usage.get("cache_read_input_tokens") or 0)
                    + int(usage.get("output_tokens") or 0)
                )
                if used > 0:
                    model_name = str(message_obj.get("model") or self.model or "")
                    window_hint = 1_000_000 if model_name.lower().endswith("[1m]") else 200_000
                    get_context_usage_store().update(
                        ContextUsageSnapshot(
                            room_id=session.room_id,
                            runtime_id=self.spec.runtime_id,
                            used_tokens=used,
                            max_tokens=window_hint,
                            model=model_name,
                        )
                    )
            for block in message_obj.get("content") or ():
                if not isinstance(block, dict) or sink is None:
                    continue
                btype = block.get("type")
                if btype == "text" and block.get("text") and not session.saw_stream_text:
                    await self._emit(
                        sink,
                        NormalizedAgentEvent(
                            kind=EventKind.TEXT_DELTA,
                            room_id=session.room_id,
                            session_id=session.session_id,
                            text=str(block["text"]),
                        ),
                    )
                elif btype == "thinking" and block.get("thinking") and not session.saw_stream_thinking:
                    await self._emit(
                        sink,
                        NormalizedAgentEvent(
                            kind=EventKind.THINKING_DELTA,
                            room_id=session.room_id,
                            session_id=session.session_id,
                            text=str(block["thinking"]),
                        ),
                    )
                elif btype == "tool_use":
                    await self._emit(
                        sink,
                        NormalizedAgentEvent(
                            kind=EventKind.TOOL_CALL,
                            room_id=session.room_id,
                            session_id=session.session_id,
                            tool_call_id=str(block.get("id") or ""),
                            tool_name=str(block.get("name") or "tool"),
                            tool_status="running",
                        ),
                    )
            session.saw_stream_text = False
            session.saw_stream_thinking = False
            return

        if msg_type == "stream_event":
            event = msg.get("event") or {}
            delta = event.get("delta") or {}
            if sink is not None and isinstance(delta, dict):
                dtype = delta.get("type")
                if dtype == "text_delta" and delta.get("text"):
                    session.saw_stream_text = True
                    await self._emit(
                        sink,
                        NormalizedAgentEvent(
                            kind=EventKind.TEXT_DELTA,
                            room_id=session.room_id,
                            session_id=session.session_id,
                            text=str(delta["text"]),
                        ),
                    )
                elif dtype == "thinking_delta" and delta.get("thinking"):
                    session.saw_stream_thinking = True
                    await self._emit(
                        sink,
                        NormalizedAgentEvent(
                            kind=EventKind.THINKING_DELTA,
                            room_id=session.room_id,
                            session_id=session.session_id,
                            text=str(delta["thinking"]),
                        ),
                    )
            return

        if msg_type == "result":
            model_usage = msg.get("modelUsage") if isinstance(msg.get("modelUsage"), dict) else {}
            usage = msg.get("usage") if isinstance(msg.get("usage"), dict) else {}
            if model_usage or usage:
                window = 0
                model_name = str(self.model or "")
                for mkey, mval in model_usage.items():
                    if isinstance(mval, dict):
                        cw = int(mval.get("contextWindow") or 0)
                        if cw > 0:
                            window = cw
                            model_name = str(mkey)
                            break
                used = (
                    int(usage.get("input_tokens") or 0)
                    + int(usage.get("cache_creation_input_tokens") or 0)
                    + int(usage.get("cache_read_input_tokens") or 0)
                    + int(usage.get("output_tokens") or 0)
                )
                if used > 0:
                    get_context_usage_store().update(
                        ContextUsageSnapshot(
                            room_id=session.room_id,
                            runtime_id=self.spec.runtime_id,
                            used_tokens=used,
                            max_tokens=window or 200_000,
                            model=model_name,
                        )
                    )
            asyncio.create_task(self.refresh_context_usage(session.room_id))
            is_error = bool(msg.get("is_error"))
            if session.turn_future is not None and not session.turn_future.done():
                if is_error:
                    session.turn_future.set_exception(
                        AgentTransportError(str(msg.get("result") or "Claude turn failed"))
                    )
                else:
                    session.turn_future.set_result(None)

    async def _handle_control_request(
        self, session: _ClaudeLiveSession, msg: Dict[str, Any]
    ) -> None:
        request_id = str(msg.get("request_id") or "")
        req_body = msg.get("request") or {}
        subtype = str(req_body.get("subtype") or "")
        if subtype != "can_use_tool":
            return

        tool_name = str(req_body.get("tool_name") or "tool")
        tool_input = req_body.get("input") if isinstance(req_body.get("input"), dict) else {}
        summary = str(tool_input.get("command") or tool_input.get("file_path") or tool_name)

        perm_req = PermissionRequest(
            request_id=request_id or f"perm_{uuid.uuid4().hex[:10]}",
            room_id=session.room_id,
            agent_id=self.agent_id,
            runtime_id=self.spec.runtime_id,
            tool_name=tool_name,
            summary=summary,
            raw_input=tool_input,
            options=(
                PermissionOption("allow", "Allow", "allow_once"),
                PermissionOption("deny", "Deny", "reject_once"),
            ),
            is_read_only=classify_tool_read_only(tool_name, summary),
        )

        async def _emit_pending(pending_req: PermissionRequest) -> None:
            if session.current_sink is not None:
                await self._emit(
                    session.current_sink,
                    NormalizedAgentEvent(
                        kind=EventKind.PERMISSION_REQUEST,
                        room_id=session.room_id,
                        session_id=session.session_id,
                        tool_name=tool_name,
                        permission=pending_req,
                    ),
                )

        decision = await self._gate.request_permission(perm_req, on_pending=_emit_pending)
        if decision.approved:
            response_body: Dict[str, Any] = {
                "behavior": "allow",
                "updatedInput": tool_input,
            }
        else:
            response_body = {
                "behavior": "deny",
                "message": decision.reason or "Denied by user",
            }

        await self._write_json(
            session,
            {
                "type": "control_response",
                "response": {
                    "subtype": "success",
                    "request_id": request_id,
                    "response": response_body,
                },
            },
        )

    @staticmethod
    async def _emit(sink: EventSink, event: NormalizedAgentEvent) -> None:
        res = sink(event)
        if inspect.isawaitable(res):
            await res
