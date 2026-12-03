"""Tenant-aware local terminal commands for the chat WebSocket.

The chat transport delegates this isolated command group here so PTY lifecycle
and its local-only policy are not embedded in the composition root.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable
from typing import Any

from ahub.security import CapabilityDenied, require_capability


Send = Callable[[Any, dict[str, Any]], Awaitable[None]]
OwnsRoom = Callable[[Any, str | None], bool]
PersistTranscript = Callable[[str, bytes], Awaitable[None]]
CloseRoomSync = Callable[[str], Awaitable[None]]
ReleaseOwner = Callable[[str], Awaitable[None]]
PublishRoom = Callable[[str, dict[str, Any]], Awaitable[int]]
RecordInput = Callable[[str, bytes], None]
ResetState = Callable[[str], None]


class TerminalCommandHandler:
    """Execute the four terminal commands after checking local capability."""

    command_names = frozenset({
        "terminal_start", "terminal_input", "terminal_resize", "terminal_close",
    })

    def __init__(
        self,
        *,
        hub: Any,
        terminal_manager: Any,
        send: Send,
        owns_room: OwnsRoom,
        persist_transcript: PersistTranscript,
        stop_room_sync: CloseRoomSync,
        release_owner: ReleaseOwner,
        publish_room: PublishRoom,
        record_input: RecordInput,
        reset_state: ResetState,
        b64encode: Callable[[bytes], str],
        b64decode: Callable[[str], bytes],
    ):
        self._hub = hub
        self._terminal_manager = terminal_manager
        self._send = send
        self._owns_room = owns_room
        self._persist_transcript = persist_transcript
        self._stop_room_sync = stop_room_sync
        self._release_owner = release_owner
        self._publish_room = publish_room
        self._record_input = record_input
        self._reset_state = reset_state
        self._b64encode = b64encode
        self._b64decode = b64decode

    async def handle(self, websocket: Any, user_id: str | None, name: str, raw: dict[str, Any]) -> bool:
        if name not in self.command_names:
            return False
        try:
            require_capability("local_terminal")
        except CapabilityDenied:
            if name == "terminal_start":
                payload = raw.get("data") or {}
                await self._send(websocket, {
                    "type": "terminal_error",
                    "data": {
                        "sessionId": payload.get("sessionId"),
                        "error": "Terminal access is disabled in hosted mode",
                    },
                })
            return True

        payload = raw.get("data") or {}
        session_id = payload.get("sessionId")
        room = self._hub.get_room(session_id) if session_id else None
        if name == "terminal_start":
            await self._start(websocket, user_id, session_id, room, payload)
        elif name == "terminal_input":
            await self._input(session_id, room, user_id, payload)
        elif name == "terminal_resize":
            await self._resize(session_id, room, user_id, payload)
        else:
            await self._close(session_id, room, user_id)
        return True

    async def _start(self, websocket: Any, user_id: str | None, session_id: str | None, room: Any, payload: dict[str, Any]) -> None:
        if not room or not self._owns_room(room, user_id):
            await self._send(websocket, {
                "type": "terminal_error",
                "data": {"sessionId": session_id, "error": "Session not found"},
            })
            return
        target = None
        for agent in room.agents.values():
            if agent.id == "ws-bridge" or agent.name == "ws-bridge":
                continue
            try:
                spec = agent.get_terminal_spec(room)
            except Exception as exc:
                print(f"[Terminal] get_terminal_spec failed for {agent.name}: {exc}", flush=True)
                spec = None
            if spec:
                target = (agent, spec)
                break
        if not target:
            await self._send(websocket, {
                "type": "terminal_error",
                "data": {"sessionId": session_id, "error": "该会话的 Agent 不支持终端模式"},
            })
            return

        agent, spec = target
        env = dict(spec.get("env") or os.environ)
        env["COLORFGBG"] = "15;0" if payload.get("dark", True) else "0;15"
        spec["env"] = env
        reserved = False
        try:
            reserve = getattr(agent, "reserve_terminal_session", None)
            if callable(reserve):
                await reserve(room)
                reserved = True
            terminal, attached = await self._terminal_manager.start_or_attach(
                session_id, spec, payload.get("cols") or 120, payload.get("rows") or 32
            )
            bind = getattr(agent, "bind_terminal_session", None)
            if callable(bind):
                def write_to_terminal(data: bytes, current=terminal) -> bool:
                    if not current.alive:
                        return False
                    current.write(data)
                    return True
                await bind(room, write_to_terminal)
            if not attached:
                self._reset_state(session_id)
            from ahub.core import agent_last_session_id
            agent_last_session_id[agent.id] = session_id
            start_sync = getattr(agent, "start_terminal_sync", None)
            if callable(start_sync):
                try:
                    await start_sync(room)
                except Exception as exc:
                    print(f"[Terminal] transcript sync failed for {agent.name}: {exc}", flush=True)
            await self._send(websocket, {
                "type": "terminal_started",
                "data": {
                    "sessionId": session_id,
                    "attached": attached,
                    "agentName": agent.name,
                    "buffer": self._b64encode(bytes(terminal.buffer)) if attached and terminal.buffer else "",
                },
            })
        except Exception as exc:
            if reserved:
                release = getattr(agent, "release_terminal_session", None)
                if callable(release):
                    try:
                        await release(session_id)
                    except Exception as release_error:
                        print(f"[Terminal] release failed after start error: {release_error}", flush=True)
            print(f"[Terminal] start failed for session {session_id}: {exc}", flush=True)
            await self._send(websocket, {
                "type": "terminal_error",
                "data": {"sessionId": session_id, "error": f"启动终端失败: {exc}"},
            })

    async def _input(self, session_id: str | None, room: Any, user_id: str | None, payload: dict[str, Any]) -> None:
        if not session_id or not room or not self._owns_room(room, user_id):
            return
        terminal = self._terminal_manager.get(session_id)
        if terminal:
            data = self._b64decode(payload.get("data", ""))
            self._record_input(session_id, data)
            terminal.write(data)

    async def _resize(self, session_id: str | None, room: Any, user_id: str | None, payload: dict[str, Any]) -> None:
        if not session_id or not room or not self._owns_room(room, user_id):
            return
        terminal = self._terminal_manager.get(session_id)
        if terminal:
            terminal.resize(payload.get("cols") or 120, payload.get("rows") or 32)

    async def _close(self, session_id: str | None, room: Any, user_id: str | None) -> None:
        if not session_id or not room or not self._owns_room(room, user_id):
            return
        terminal = self._terminal_manager.get(session_id)
        if terminal and terminal.buffer:
            try:
                await self._persist_transcript(session_id, bytes(terminal.buffer))
            except Exception as exc:
                print(f"[Terminal] persist transcript failed for {session_id}: {exc}", flush=True)
        await self._terminal_manager.close(session_id)
        await self._stop_room_sync(session_id)
        await self._release_owner(session_id)
        await self._publish_room(session_id, {
            "type": "terminal_exit",
            "data": {"sessionId": session_id, "exitCode": None, "closed": True},
        })
