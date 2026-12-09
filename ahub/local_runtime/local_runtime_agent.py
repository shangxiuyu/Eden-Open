"""Thin Eden Room bridge (L4) for all next-generation local agent runtimes.

Replaces sprawling per-CLI Agent subclasses with a single ~200-line adapter
that delegates process pooling, ACP/stream protocols, and permission gating to
L2/L3 while owning only Eden-specific Room messaging and session persistence.
"""

from __future__ import annotations

import os
import uuid
from typing import Any, Dict, List, Optional

from ahub.agent_runtime_helpers import RuntimeContextInjector, external_prompt_text
from ahub.cli_runtime_engine import RuntimeSessionStore
from ahub.core import Agent, Message, room_context_text, visible_text_from_runtime_prompt
from ahub.terminal_sync import TerminalTranscriptProjector
from ahub.workspace import get_default_workspace_dir, get_session_mapping_file

from .events import EventKind, NormalizedAgentEvent
from .interaction_gate import InteractionGate, get_interaction_gate
from .spec import RuntimeSpec
from .surface.transcript_sync import (
    prime_jsonl_transcript,
    read_new_jsonl_records,
    resolve_transcript_file,
)
from .transports.base import AgentTransport


class LocalRuntimeAgent(Agent):
    """Unified Eden Agent backed by any L2 `AgentTransport`."""

    def __init__(
        self,
        *,
        name: str,
        spec: RuntimeSpec,
        transport: AgentTransport,
        binary_path: str,
        agent_id: Optional[str] = None,
        cwd: Optional[str] = None,
        avatar: str = "",
        description: str = "",
        gate: Optional[InteractionGate] = None,
        installed: bool = True,
        mapping_filename: Optional[str] = None,
    ) -> None:
        super().__init__(name=name, agent_id=agent_id, avatar=avatar, description=description)
        self.spec = spec
        self.runtime_id = spec.runtime_id
        self.transport = transport
        self.binary_path = binary_path
        self.working_dir = cwd or get_default_workspace_dir()
        self.gate = gate or get_interaction_gate()
        self._installed = installed
        self.supports_moment_invites = True
        self._context_injector = RuntimeContextInjector()
        self._terminal_projector = TerminalTranscriptProjector()

        filename = mapping_filename or f"{spec.runtime_id}_v2_sessions.json"
        self.mapping_file = get_session_mapping_file(filename, legacy_dir=self.working_dir)
        self.session_store = RuntimeSessionStore(
            self.mapping_file,
            runtime_id=spec.runtime_id,
            legacy_flat=True,
        )
        self.session_mappings: Dict[str, str] = self.session_store.room_mappings()

        self.metadata = {
            "channelRuntime": {
                "kind": spec.runtime_id,
                "adapter": "local_runtime_v2",
                "transport": spec.transport.value,
                "poolable": spec.poolable,
            },
            "cliRuntime": {
                "transcriptSync": True,
            },
        }

    @property
    def status(self) -> str:
        if not self._installed:
            return "not_installed"
        return "idle"

    def get_session(self, room_id: str) -> Optional[str]:
        return self.session_mappings.get(room_id)

    def set_session(self, room_id: str, durable_session_id: str) -> None:
        if not durable_session_id:
            return
        self.session_mappings[room_id] = durable_session_id
        self.session_store.set(None, room_id, self.runtime_id, durable_session_id)

    def get_terminal_spec(self, room=None) -> Optional[Dict[str, Any]]:
        if not self._installed:
            return None
        room_working_dir = self.working_dir
        if room is not None and getattr(room, "working_dir", None):
            room_working_dir = room.working_dir
        session_id = self.get_session(room.id) if room is not None else None

        cmd: Optional[List[str]] = None
        try:
            from ahub.cli_runtime_registry import LaunchContext, get_cli_runtime

            runtime = get_cli_runtime(self.spec.runtime_id)
            built = runtime.build_terminal_command(
                LaunchContext(
                    binary=self.binary_path,
                    session_id=session_id,
                    cwd=room_working_dir,
                )
            )
            if built:
                cmd = list(built)
        except Exception:
            cmd = None

        if not cmd:
            cmd = [self.binary_path, *self.spec.terminal_args]
            if session_id:
                if self.spec.runtime_id == "codex":
                    cmd.extend(["resume", session_id])
                elif self.spec.runtime_id in ("claude", "hermes"):
                    cmd.extend(["--resume", session_id])

        try:
            from ahub.cli_resolver import gui_safe_env

            env = gui_safe_env()
        except Exception:
            env = os.environ.copy()

        return {
            "cmd": cmd,
            "cwd": room_working_dir,
            "env": env,
        }

    async def start_terminal_sync(self, room) -> None:
        if room is None:
            return
        room_id = getattr(room, "id", None)
        if not room_id:
            return
        await self._terminal_projector.start(
            room_id,
            resolve_source=lambda _state: resolve_transcript_file(
                self.spec.runtime_id, self.get_session(room_id)
            ),
            prime=lambda path, seen: prime_jsonl_transcript(self.spec.runtime_id, path, seen),
            drain=lambda path, offset, seen: self._drain_terminal_transcript(
                room_id, path, offset, seen
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )

    async def stop_terminal_sync(self, room_id: str) -> None:
        await self._terminal_projector.stop(
            room_id,
            resolve_source=lambda _state: resolve_transcript_file(
                self.spec.runtime_id, self.get_session(room_id)
            ),
            drain=lambda path, offset, seen: self._drain_terminal_transcript(
                room_id, path, offset, seen
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )

    async def _drain_terminal_transcript(self, room_id: str, path, offset: int, seen: set) -> int:
        new_offset, records = read_new_jsonl_records(self.spec.runtime_id, path, offset, seen)
        for role, raw_text in records:
            text = visible_text_from_runtime_prompt(raw_text).strip()
            if not text:
                continue
            if role == "assistant":
                await self.send(
                    content=text,
                    session_id=room_id,
                    metadata={"terminalSync": True},
                )
            elif role == "user":
                room = self.hub.get_room(room_id) if self.hub else self.current_room
                if room is not None:
                    msg = Message(
                        sender_id="WebUser",
                        content=text,
                        session_id=room_id,
                        metadata={
                            "terminalSync": True,
                            "ahub_channel": {
                                "kind": "user_message",
                                "durable": True,
                                "promptable": False,
                            },
                        },
                    )
                    await room.broadcast(msg, is_streaming=False)
        return new_offset

    def _build_prompt(self, message: Message) -> str:
        room_id = message.session_id or (self.current_room.id if self.current_room else "default")
        room = self.hub.get_room(room_id) if (self.hub and room_id) else self.current_room
        prefix = ""
        if room is not None and hasattr(room, "get_room_context"):
            try:
                ctx = room.get_room_context(self)
                rendered = room_context_text(ctx, include_capabilities=True)
                prefix = self._context_injector.prefix_for_turn(room_id, rendered)
            except Exception:
                prefix = ""
        return external_prompt_text(message, prefix=prefix)

    async def process(self, message: Message, is_streaming: bool = False):
        room_id = message.session_id or (self.current_room.id if self.current_room else "default")
        if not self._installed:
            await self.send_runtime_error(
                f"{self.spec.display_name} CLI (`{self.spec.binary}`) 未安装或未找到，请先安装后重试。",
                code="cli_not_installed",
                session_id=room_id,
            )
            return

        prompt = self._build_prompt(message)
        message_id = str(uuid.uuid4())
        text_parts: List[str] = []
        thinking_parts: List[str] = []
        tool_calls: Dict[str, Dict[str, Any]] = {}

        async def _on_event(event: NormalizedAgentEvent) -> None:
            if event.kind is EventKind.SESSION_BOUND and event.session_id:
                self.set_session(room_id, event.session_id)
                return

            if event.kind is EventKind.TEXT_DELTA and event.text:
                text_parts.append(event.text)
                await self.send(
                    "".join(text_parts),
                    is_streaming=True,
                    message_id=message_id,
                    reasoning="".join(thinking_parts) or None,
                    tool_calls=list(tool_calls.values()) or None,
                    session_id=room_id,
                )
                return

            if event.kind is EventKind.THINKING_DELTA and event.text:
                thinking_parts.append(event.text)
                await self.send(
                    "".join(text_parts),
                    is_streaming=True,
                    message_id=message_id,
                    reasoning="".join(thinking_parts) or None,
                    tool_calls=list(tool_calls.values()) or None,
                    session_id=room_id,
                )
                return

            if event.kind in (EventKind.TOOL_CALL, EventKind.TOOL_RESULT):
                tc_id = event.tool_call_id or f"tc_{len(tool_calls) + 1}"
                tool_calls[tc_id] = {
                    "id": tc_id,
                    "name": event.tool_name or "tool",
                    "status": event.tool_status or ("completed" if event.kind is EventKind.TOOL_RESULT else "running"),
                }
                await self.send(
                    "".join(text_parts),
                    is_streaming=True,
                    message_id=message_id,
                    reasoning="".join(thinking_parts) or None,
                    tool_calls=list(tool_calls.values()),
                    session_id=room_id,
                )
                return

            if event.kind is EventKind.PERMISSION_REQUEST and event.permission is not None:
                req = event.permission
                await self._publish_approval_memo(room_id, req)
                return

        try:
            durable_sid = await self.transport.send_turn(
                room_id=room_id,
                prompt=prompt,
                on_event=_on_event,
                durable_session_id=self.get_session(room_id),
                cwd=self.working_dir,
            )
            if durable_sid:
                self.set_session(room_id, durable_sid)

            final_text = "".join(text_parts).strip()
            final_reasoning = "".join(thinking_parts).strip() or None
            if final_text or final_reasoning or tool_calls:
                await self.send(
                    final_text or "（已完成）",
                    is_streaming=False,
                    message_id=message_id,
                    reasoning=final_reasoning,
                    tool_calls=list(tool_calls.values()) or None,
                    session_id=room_id,
                )
        except Exception as exc:
            await self.send_runtime_error(
                f"{self.spec.display_name} 执行失败：{exc}",
                code="local_runtime_error",
                session_id=room_id,
            )

    async def _publish_approval_memo(self, room_id: str, req: Any) -> None:
        """Write pending permission request into Eden's built-in `approval` memo.

        If `room_id` is a child task session, also mark it blocked in TaskSupervisor
        (pausing the timeout watchdog) and bubble the same approval memo up to the
        parent room so the user can approve directly from the main chat.
        """
        import json as _json

        parent_session_id: Optional[str] = None
        task_title = ""
        try:
            from ahub.task_supervisor import task_supervisor

            task_rec = task_supervisor.get_task(room_id)
            if task_rec is not None:
                parent_session_id = task_rec.parent_session_id
                task_title = task_rec.title
                task_supervisor.mark_blocked(room_id, f"等待权限审批：{req.tool_name}")
        except Exception:
            pass

        if not parent_session_id:
            room = self.hub.get_room(room_id) if self.hub else self.current_room
            room_meta = getattr(room, "metadata", None) if room is not None else None
            if isinstance(room_meta, dict) and room_meta.get("parent_session_id"):
                parent_session_id = str(room_meta["parent_session_id"])
                task_title = str(getattr(room, "name", "") or room_id)

        def _build_payload(*, bubbled_from: Optional[str] = None) -> str:
            prefix = f"【支线「{task_title}」】" if bubbled_from else ""
            payload = {
                "question": f"{prefix}权限审批：{self.name} 请求执行 {req.tool_name}",
                "detail": f"```text\n{req.summary or req.tool_name}\n```",
                "options": [
                    {"id": "allow_once", "label": "✅ 允许本次执行", "isRecommended": True},
                    {"id": "allow_all", "label": "🛡️ 允许并开启本会话全放行"},
                    {"id": "deny", "label": "❌ 拒绝执行"},
                ],
                "localRuntimeApprovalRequestId": req.request_id,
                "toolName": req.tool_name,
                "runtimeId": req.runtime_id,
                **({"sourceRoomId": bubbled_from} if bubbled_from else {}),
            }
            return _json.dumps(payload, ensure_ascii=False, indent=2)

        try:
            from ahub.memo_manager import MemoManager

            mm = MemoManager.get_instance()
            await mm.save_memo(
                session_id=room_id,
                memo_id="eden.builtin.question",
                content=_build_payload(),
                name="审批",
                content_type="application/json",
                mode="overwrite",
                updated_by=self.name,
            )
            if parent_session_id and parent_session_id != room_id:
                await mm.save_memo(
                    session_id=parent_session_id,
                    memo_id="eden.builtin.question",
                    content=_build_payload(bubbled_from=room_id),
                    name="审批",
                    content_type="application/json",
                    mode="overwrite",
                    updated_by=self.name,
                )
        except Exception as exc:
            print(f"[{self.name}] Failed to publish approval memo for {room_id}: {exc}", flush=True)

    async def set_model(self, model_id: str) -> None:
        cleaned = (model_id or "").strip()
        if not cleaned:
            return
        setter = getattr(self.transport, "set_model", None)
        if callable(setter):
            await setter(cleaned)
        self.metadata["model"] = cleaned
        self.metadata["localModel"] = cleaned
        self.metadata["llm_config"] = "__native__"
        try:
            self.model = cleaned
            self.llm_config = "__native__"
        except Exception:
            pass

    async def stop(self) -> None:
        """Stop underlying transport so updated CLI config files take effect on next turn."""
        if hasattr(self.transport, "model"):
            try:
                self.transport.model = None
            except Exception:
                pass
        await self.close()

    async def cancel_generation(self, room_id: Optional[str] = None) -> None:
        target_room_id = room_id or (self.current_room.id if self.current_room else None)
        if target_room_id:
            await self.transport.cancel_turn(target_room_id)

    async def close(self) -> None:
        await self.transport.close()
