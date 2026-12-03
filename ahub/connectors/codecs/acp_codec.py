"""ACP codec — drives any agent that speaks the Agent Client Protocol.

Uses the standard ``agent-client-protocol`` package as the *client* side:
spawn the agent (e.g. ``hermes acp``), ``initialize`` once, open one ACP
session per AHub session_id, and ``prompt`` per turn. Streaming replies arrive
as ``session_update`` notifications and are forwarded to AHub.

Because it targets the protocol (not a specific agent), the same codec works
for hermes today and any future ACP agent — just change ``--command``.

Requires ``agent-client-protocol`` in the connector's Python env, and the
target agent must expose an ACP entry point (hermes: ``pip install -e .[acp]``
then ``hermes acp``).
"""

from __future__ import annotations

import asyncio
import hashlib
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from ahub.acp_runtime import AcpEvent, AcpRuntimeTransport
from ahub.cli_runtime_engine import RuntimeSessionStore
from ahub.connectors.codecs.base import AgentChunk, AgentCodec, EmitFn


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


class AcpCodec(AgentCodec):
    name = "acp"

    def __init__(self, command: str, cwd: Optional[str] = None,
                 env: Optional[dict] = None,
                 transport: Optional[AcpRuntimeTransport] = None,
                 session_store: Optional[RuntimeSessionStore] = None,
                 runtime_id: Optional[str] = None,
                 runtime_path: Optional[str] = None,
                 runtime_extra_args: Optional[list[str]] = None,
                 agent_name: Optional[str] = None,
                 segment_idle_s: float = 1.5):
        super().__init__(command, cwd, env)
        self._emitters: Dict[str, EmitFn] = {}
        self._proactive_emit: Optional[EmitFn] = None
        self._accum: Dict[str, str] = {}
        self._thought_accum: Dict[str, str] = {}
        self._segment_idle_s = max(0.0, float(segment_idle_s))
        self._segment_timers: Dict[str, asyncio.Task] = {}
        self._segmented_sessions: set[str] = set()
        self._state_locks: Dict[str, asyncio.Lock] = {}
        if transport is not None:
            self.transport = transport
        elif runtime_id:
            from ahub.cli_runtime_engine import RuntimeLauncher
            from ahub.cli_runtime_registry import LaunchContext, get_cli_runtime
            self.transport = RuntimeLauncher().prepare_acp_transport(
                get_cli_runtime(runtime_id),
                LaunchContext(
                    binary=runtime_path or "",
                    cwd=cwd,
                    extra_args=tuple(runtime_extra_args or ()),
                ),
                configured_path=runtime_path,
                env=env,
                agent_name=agent_name,
            )
        else:
            self.transport = AcpRuntimeTransport(
                command,
                cwd=cwd,
                env=env,
                on_event=self._on_event,
                auto_approve_permissions=True,
            )
        self.transport.on_event = self._on_event
        if transport is not None:
            # Test/embedding callers may supply a prebuilt connection, but the
            # codec remains the owner of the connector working-directory
            # contract used for both session creation and reload.
            self.transport.cwd = str(cwd) if cwd is not None else self.transport.cwd
        # ACP wrapper session ids are process-local. Persist only the durable
        # native handle, namespaced by the exact native command so two ACP
        # agents sharing a connector working directory cannot resume each
        # other's conversation after a reconnect.
        runtime_hash = hashlib.sha256(command.encode("utf-8")).hexdigest()[:16]
        self._runtime_id = f"acp-{runtime_hash}"
        self._session_store = session_store or RuntimeSessionStore(
            Path(cwd or ".") / ".ahub" / "acp-runtime-sessions.json"
        )

        self._session_locks: Dict[str, asyncio.Lock] = {}
        self._cancelled_sessions: set[str] = set()

    def _lock_for(self, session_id: str) -> asyncio.Lock:
        if session_id not in self._session_locks:
            self._session_locks[session_id] = asyncio.Lock()
        return self._session_locks[session_id]

    def _state_lock_for(self, session_id: str) -> asyncio.Lock:
        if session_id not in self._state_locks:
            self._state_locks[session_id] = asyncio.Lock()
        return self._state_locks[session_id]

    def set_proactive_emit(self, emit: Optional[EmitFn]) -> None:
        self._proactive_emit = emit

    def _cancel_segment_timer(self, session_id: str) -> None:
        task = self._segment_timers.pop(session_id, None)
        if task is not None and not task.done():
            task.cancel()

    def _schedule_segment_finalize(self, session_id: str) -> None:
        self._cancel_segment_timer(session_id)
        if self._segment_idle_s <= 0:
            return
        if not self._accum.get(session_id):
            return

        async def _delayed_finalize() -> None:
            try:
                await asyncio.sleep(self._segment_idle_s)
                await self._finalize_current_segment(session_id)
            except asyncio.CancelledError:
                return
            except Exception as exc:
                log(f"[acp] segment finalize error for {session_id}: {exc}")
            finally:
                if self._segment_timers.get(session_id) is asyncio.current_task():
                    self._segment_timers.pop(session_id, None)

        self._segment_timers[session_id] = asyncio.create_task(_delayed_finalize())

    async def _finalize_current_segment(self, session_id: str) -> None:
        async with self._state_lock_for(session_id):
            if session_id in self._cancelled_sessions:
                return
            emit = self._emitters.get(session_id) or self._proactive_emit
            if emit is None:
                return
            final_text = self._accum.pop(session_id, "")
            final_thought = self._thought_accum.pop(session_id, "")
            if not final_text and not final_thought:
                return
            if session_id in self._emitters:
                self._segmented_sessions.add(session_id)
            await emit(AgentChunk(
                session_id=session_id,
                text=final_text,
                reasoning=final_thought or None,
                final=True,
            ))

    async def cancel(self, session_id: str) -> None:
        log(f"[acp] cancelling turn for session {session_id}")
        self._cancelled_sessions.add(session_id)
        self._cancel_segment_timer(session_id)
        if hasattr(self.transport, "cancel"):
            try:
                await self.transport.cancel(session_id)
            except Exception as e:
                log(f"[acp] transport.cancel error for {session_id}: {e}")

    async def start(self) -> None:
        log(f"[acp] spawning agent: {self.command}")
        await self.transport.start()
        log("[acp] initialized")

    async def _ensure_session(self, session_id: str, metadata: Optional[dict[str, Any]] = None) -> str:
        existing = self._session_store.get("desktop", session_id, self._runtime_id)
        acp_sid = await self.transport.ensure_session(
            session_id,
            existing_session_id=existing,
            metadata=metadata,
        )
        binding = self.transport.session_binding(session_id)
        if binding is not None:
            self._session_store.set(
                "desktop",
                session_id,
                self._runtime_id,
                binding.durable_session_id,
                source="acp_load" if existing else "acp_new",
                metadata={"acpSessionId": binding.acp_session_id},
            )
        log(f"[acp] session {session_id} → {acp_sid}")
        return acp_sid

    async def _on_event(self, event: AcpEvent) -> None:
        room_id = event.room_id
        if room_id in self._cancelled_sessions:
            return
        in_active_turn = room_id in self._emitters
        emit = self._emitters.get(room_id) or self._proactive_emit
        if emit is None:
            return

        async with self._state_lock_for(room_id):
            if room_id in self._cancelled_sessions:
                return
            emit = self._emitters.get(room_id) or self._proactive_emit
            if emit is None:
                return
            in_active_turn = room_id in self._emitters

            if event.kind == "agent_message_chunk" and event.text:
                self._cancel_segment_timer(room_id)
                chunk_text = event.text
                if not self._accum.get(room_id) and (
                    room_id in self._segmented_sessions or not in_active_turn
                ):
                    chunk_text = chunk_text.lstrip("\n")
                    if not chunk_text:
                        return
                self._accum[room_id] = self._accum.get(room_id, "") + chunk_text
                await emit(AgentChunk(session_id=room_id, text=self._accum[room_id]))
                if not in_active_turn:
                    self._schedule_segment_finalize(room_id)
            elif event.kind == "agent_thought_chunk" and event.text:
                self._cancel_segment_timer(room_id)
                self._thought_accum[room_id] = self._thought_accum.get(room_id, "") + event.text
                await emit(AgentChunk(session_id=room_id, reasoning=self._thought_accum[room_id]))
            elif event.kind == "tool_call":
                # A newly started tool call means the agent is actively working on
                # the next step rather than parked waiting on a background timer.
                self._cancel_segment_timer(room_id)
            elif event.kind == "usage_update":
                if self._accum.get(room_id):
                    self._schedule_segment_finalize(room_id)
            elif event.kind == "turn.completed":
                self._cancel_segment_timer(room_id)

    async def send(
        self,
        session_id: str,
        content: str,
        emit: EmitFn,
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        async with self._lock_for(session_id):
            await self._ensure_session(session_id, metadata=metadata)
            async with self._state_lock_for(session_id):
                self._cancel_segment_timer(session_id)
                self._emitters[session_id] = emit
                self._accum[session_id] = ""
                self._thought_accum[session_id] = ""
                self._segmented_sessions.discard(session_id)
                self._cancelled_sessions.discard(session_id)
            try:
                await self.transport.prompt(session_id, content, metadata=metadata)
            finally:
                self._cancel_segment_timer(session_id)
                async with self._state_lock_for(session_id):
                    is_cancelled = session_id in self._cancelled_sessions
                    self._emitters.pop(session_id, None)
                    self._segmented_sessions.discard(session_id)
                    final_text = self._accum.pop(session_id, "")
                    final_thought = self._thought_accum.pop(session_id, "")
                    if not is_cancelled:
                        if final_text:
                            await emit(AgentChunk(session_id=session_id, text=final_text, reasoning=final_thought or None, final=True))
                        elif final_thought:
                            await emit(AgentChunk(session_id=session_id, reasoning=final_thought, final=True))

    async def stop(self) -> None:
        for session_id in list(self._segment_timers.keys()):
            self._cancel_segment_timer(session_id)
        try:
            await self.transport.stop()
        except Exception as e:
            log(f"[acp] stop error: {e}")
