"""Native Pi Coding Agent integration for AHub.

Pi's RPC mode is stateful: one process owns one native conversation.  Treating
it as a generic stdio adapter loses that ownership boundary and lets concurrent
Eden messages race the same Pi turn.  This adapter mirrors the Claude Code and
ACP integrations: AHub maps a room to one native session and serializes turns
within that session.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from .core import (
    Agent,
    Message,
    active_session_id,
    agent_last_session_id,
    eden_capabilities_section,
    prompt_text_with_room_announcement,
    prompt_text_with_runtime_context,
    room_announcement_prompt,
    runtime_context_block,
    visible_text_from_runtime_prompt,
)
from .agent_runtime_helpers import RuntimeContextInjector
from .agents import external_prompt_text
from .cli_runtime_engine import RuntimeLauncher, RuntimeRunner
from .cli_runtime_registry import LaunchContext, get_cli_runtime
from .line_stream import LineReader
from .security import require_capability
from .terminal_sync import TerminalTranscriptProjector


# The bridge classifies why a turn died; a spent Eden wallet is the one kind the
# platform answers itself rather than passing the model's own error through.
EDEN_BALANCE_REFUSAL_CODE = "insufficient_balance"

# The other kind Eden answers itself. A refusal on the official-model path is
# never about a model key the user configured -- there is no such key on that
# path -- so the bridge marks it and Eden says what it actually was. Kept in step
# with ahub/pi_runtime/turn_failure.mjs:EDEN_SESSION_REJECTED_CODE.
EDEN_SESSION_REJECTED_CODE = "eden_session_rejected"


DEFAULT_PI_CODING_SYSTEM_PROMPT = """你是 Pi，一个专注完成实际任务的开发 Agent。
默认使用中文回答。直接处理用户当前请求，不要主动介绍或复述 Eden/AHub 的运行时、配置路径、环境变量、会话目录或内部实现。只有用户明确询问时，才简洁说明与任务有关的工作目录或工具细节。对代码和文件操作保持谨慎：先理解，再执行；完成后说明结果。"""


@dataclass
class _PiSession:
    room_id: str
    workspace: str
    process: Optional[asyncio.subprocess.Process] = None
    stdout_task: Optional[asyncio.Task] = None
    stderr_task: Optional[asyncio.Task] = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    turn_done: Optional[asyncio.Future] = None
    response_id: Optional[str] = None
    content: str = ""
    reasoning: str = ""
    stopping: bool = False


@dataclass
class _PiTerminalState:
    condition: asyncio.Condition = field(default_factory=asyncio.Condition)
    active: bool = False
    writer: Optional[Any] = None
    ready: asyncio.Event = field(default_factory=asyncio.Event)


class PiCodingAgent(Agent):
    """A room-scoped native Pi RPC adapter."""

    def __init__(
        self,
        name: str,
        *,
        node_binary: str,
        bridge_script: str,
        working_dir: Optional[str] = None,
        runtime_env: Optional[Dict[str, str]] = None,
        agent_id: Optional[str] = None,
        avatar: str = "",
        description: str = "",
    ):
        super().__init__(name, agent_id, avatar, description)
        self.supports_moment_invites = True
        self.node_binary = node_binary
        self.bridge_script = bridge_script
        self.working_dir = working_dir or ""
        self.runtime_env = dict(runtime_env or {})
        self.metadata = {"cliRuntime": get_cli_runtime("pi-coding").public_metadata()}
        self._sessions: Dict[str, _PiSession] = {}
        self._terminal_states: Dict[str, _PiTerminalState] = {}
        self._terminal_projector = TerminalTranscriptProjector()
        self._recent_chat_outputs: Dict[str, List[str]] = {}
        self._terminal_forwarded_inputs: Dict[str, List[str]] = {}
        self._is_running = False
        # Eden's capability brief goes out once per room session. The room
        # routing banner deliberately stays out — see _build_turn_prompt.
        self._context_injector = RuntimeContextInjector()

    @property
    def status(self) -> str:
        return "running" if any(
            session.process and session.process.returncode is None
            for session in self._sessions.values()
        ) else ("idle" if self._is_running else "stopped")

    async def start(self) -> None:
        self._is_running = True

    async def stop(self) -> None:
        self._is_running = False
        for room_id in list(self._sessions):
            await self.close_session(room_id)

    @staticmethod
    def _safe_room_name(room_id: str) -> str:
        return re.sub(r"[^A-Za-z0-9._-]", "-", room_id or "default")

    def _room_workspace(self, room_id: str, room=None) -> str:
        configured = ""
        if room is not None:
            configured = str(getattr(room, "working_dir", "") or "").strip()
        if not configured:
            configured = self.working_dir.strip()
        if configured:
            return os.path.realpath(os.path.expanduser(configured))

        # A chat with no project must never grant Pi the desktop app/config
        # directory merely because that is the backend process CWD.
        root = Path(os.environ.get("AHUB_PI_WORKSPACE_ROOT", Path.home() / ".ahub" / "pi-workspaces"))
        return str(root / self._safe_room_name(room_id))

    def _session_dir(self, workspace: str, room_id: str) -> str:
        """Keep native Pi transcripts isolated even when rooms share a project."""
        return str(
            Path(workspace)
            / ".pi"
            / "eden-sessions"
            / self._safe_room_name(room_id)
        )

    def _stage_skill_context(self, session_dir: str) -> str:
        """Stage equipped skills in the room-owned Pi session directory."""
        raw = self.runtime_env.get("PI_CODING_SKILLS_JSON", "")
        if not raw:
            return ""
        try:
            skills = json.loads(raw)
        except (TypeError, ValueError):
            return ""
        if not isinstance(skills, list):
            return ""

        sections: list[str] = []
        names: list[str] = []
        for skill in skills:
            if not isinstance(skill, dict):
                continue
            name = str(skill.get("name") or "").strip()
            instructions = str(skill.get("instructions") or "").strip()
            if not name:
                continue
            names.append(name)
            suffix = "\n\nInstructions were truncated; inspect the selected Skill only when needed." if skill.get("truncated") else ""
            sections.append(f"## {name}\n\n{instructions or 'No additional instructions.'}{suffix}")
        if not sections:
            return ""

        staged_path = Path(session_dir) / "eden-skills.md"
        try:
            staged_path.parent.mkdir(parents=True, exist_ok=True)
            staged_path.write_text("# Eden Equipped Skills\n\n" + "\n\n".join(sections) + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"[{self.name}] Failed to stage Pi skills: {exc}", flush=True)
            return ""
        return (
            "Eden equipped the following local Skills for this room: "
            f"{', '.join(names)}. Read `{staged_path}` before using their workflow; "
            "these instructions apply in both chat and terminal mode."
        )

    def _system_prompt_for_session(self, session_dir: str, room=None) -> str:
        parts = [self.runtime_env.get("PI_CODING_SYSTEM_PROMPT", "").strip()]
        skill_context = self._stage_skill_context(session_dir)
        if skill_context:
            parts.append(skill_context)
        if room is not None:
            parts.append(room_announcement_prompt(
                {"announcement": getattr(room, "description", "") or ""}
            ))
        try:
            from ahub.eden_instructions import load_eden_instructions
            eden_md = load_eden_instructions()
            if eden_md:
                parts.append(f"[Eden 全局指令 (~/.eden/EDEN.md)]\n{eden_md}")
        except Exception:
            pass
        if self.id == "secretary@suhe.ai" or self.name == "秘书" or (getattr(self, "metadata", {}) or {}).get("is_secretary"):
            try:
                from ahub.agent_roster import format_agent_roster_context
                roster_text = format_agent_roster_context(hub=getattr(self, "hub", None) or getattr(room, "hub", None))
                if roster_text:
                    parts.append(roster_text)
            except Exception:
                pass
        return "\n\n".join(part for part in parts if part)

    def _terminal_state(self, room_id: str) -> _PiTerminalState:
        return self._terminal_states.setdefault(room_id, _PiTerminalState())

    def get_terminal_spec(self, room=None) -> Optional[Dict[str, Any]]:
        """Launch Pi's native interactive TUI for the room's Pi transcript."""
        room_id = getattr(room, "id", None) or f"{self.id}:default"
        workspace = self._room_workspace(room_id, room)
        session_dir = self._session_dir(workspace, room_id)
        bridge_dir = Path(self.bridge_script).parent
        adam_bridge = bridge_dir / "adam_terminal_bridge.mjs"
        default_cli = bridge_dir / "node_modules" / "@earendil-works" / "pi-coding-agent" / "dist" / "cli.js"
        if adam_bridge.is_file() and ("adam" in self.id.lower() or "adam" in self.name.lower()):
            coding_cli = adam_bridge
        else:
            coding_cli = default_cli
        if not coding_cli.is_file():
            return None

        Path(session_dir).mkdir(parents=True, exist_ok=True)
        terminal_args = [
            str(coding_cli),
            "--session-dir",
            session_dir,
            "--continue",
        ]
        if self.runtime_env.get("PI_CODING_PROVIDER"):
            terminal_args.extend(("--provider", self.runtime_env["PI_CODING_PROVIDER"]))
        if self.runtime_env.get("PI_CODING_MODEL"):
            terminal_args.extend(("--model", self.runtime_env["PI_CODING_MODEL"]))
        if self.runtime_env.get("PI_CODING_API_KEY"):
            terminal_args.extend(("--api-key", self.runtime_env["PI_CODING_API_KEY"]))
        if self.runtime_env.get("PI_CODING_THINKING"):
            terminal_args.extend(("--thinking", self.runtime_env["PI_CODING_THINKING"]))
        if self.runtime_env.get("PI_CODING_TOOLS"):
            terminal_args.extend(("--tools", self.runtime_env["PI_CODING_TOOLS"]))
        system_prompt = self._system_prompt_for_session(session_dir, room)
        if system_prompt:
            terminal_args.extend(("--append-system-prompt", system_prompt))

        from .cli_resolver import gui_safe_env
        env = os.environ.copy()
        env.update(self.runtime_env)
        env = gui_safe_env(env)
        env["AHUB_AGENT_ID"] = self.id
        env["AHUB_SESSION_ID"] = room_id
        from ahub.local_backend import local_backend_base_url
        env.setdefault("AHUB_BASE", local_backend_base_url())
        env["PI_CODING_SESSION_DIR"] = session_dir
        env["PI_SKIP_VERSION_CHECK"] = "1"
        env["PI_OFFLINE"] = "1"
        runtime = get_cli_runtime("pi-coding")
        command = runtime.build_terminal_command(LaunchContext(
            binary=self.node_binary,
            cwd=workspace,
            extra_args=tuple(terminal_args),
        ))
        return {
            "cmd": list(command or (self.node_binary, *terminal_args)),
            "cwd": workspace,
            "env": env,
        }

    async def reserve_terminal_session(self, room) -> None:
        """Give the native TUI exclusive ownership of this room's Pi session."""
        room_id = getattr(room, "id", None)
        if not room_id:
            return
        state = self._terminal_state(room_id)
        async with state.condition:
            state.active = True
            state.writer = None
            state.ready.clear()

        session = self._sessions.get(room_id)
        if not session:
            return
        async with session.lock:
            if self._sessions.get(room_id) is session:
                self._sessions.pop(room_id, None)
                await self._stop_session(session)

    async def bind_terminal_session(self, room, writer) -> None:
        room_id = getattr(room, "id", None)
        if not room_id:
            return
        state = self._terminal_state(room_id)
        async with state.condition:
            state.active = True
            state.writer = writer
            state.ready.set()

    async def release_terminal_session(self, room_id: str) -> None:
        state = self._terminal_states.get(room_id)
        if not state:
            return
        async with state.condition:
            state.active = False
            state.writer = None
            state.ready.clear()
            state.condition.notify_all()

    async def _forward_to_live_terminal(self, message: Message, room_id: str) -> bool:
        """Forward chat input to the room's active native Pi TUI."""
        state = self._terminal_states.get(room_id)
        if not state:
            return False
        async with state.condition:
            active = state.active
            writer = state.writer
        if not active:
            return False
        if writer is None:
            try:
                await asyncio.wait_for(state.ready.wait(), timeout=5)
            except asyncio.TimeoutError:
                return True
            async with state.condition:
                writer = state.writer
        if message.sender_id != "WebUser" or bool((message.metadata or {}).get("silent")):
            return True
        prompt = self._build_turn_prompt(message)
        if not prompt.strip() or not writer:
            return True
        try:
            writer((prompt + "\r").encode("utf-8"))
            self._remember_forwarded_input(room_id, prompt)
            self._context_injector.commit(room_id, self._session_token(room_id))
        except Exception as exc:
            print(f"[{self.name}] Failed to forward Pi chat input to terminal: {exc}", flush=True)
        return True

    @staticmethod
    def _normalize_visible_text(text: str) -> str:
        return " ".join((text or "").split())

    def _remember_chat_output(self, room_id: Optional[str], text: str) -> None:
        if not room_id or not text.strip():
            return
        recent = self._recent_chat_outputs.setdefault(room_id, [])
        recent.append(text)
        del recent[:-20]

    def _was_recently_shown_in_chat(self, room_id: str, text: str) -> bool:
        target = self._normalize_visible_text(text)
        if not target:
            return True
        candidates = list(self._recent_chat_outputs.get(room_id, []))
        room = self.hub.get_room(room_id) if getattr(self, "hub", None) else None
        if room:
            for msg in reversed(getattr(room, "history", [])[-20:]):
                if getattr(msg, "sender_id", None) == self.id:
                    candidates.append(getattr(msg, "content", "") or "")
        for candidate in candidates:
            shown = self._normalize_visible_text(candidate)
            if not shown:
                continue
            if target == shown or target in shown or shown in target:
                return True
        return False

    def _remember_forwarded_input(self, room_id: str, text: str) -> None:
        if not room_id or not text.strip():
            return
        pending = self._terminal_forwarded_inputs.setdefault(room_id, [])
        pending.append(self._normalize_visible_text(text))
        del pending[:-20]

    def _consume_terminal_forwarded_input(self, room_id: str, text: str) -> bool:
        expected_inputs = self._terminal_forwarded_inputs.get(room_id)
        if not expected_inputs:
            return False
        received = self._normalize_visible_text(text)
        for index, expected in enumerate(expected_inputs):
            if received == expected or received.startswith(expected) or expected.startswith(received):
                expected_inputs.pop(index)
                if not expected_inputs:
                    self._terminal_forwarded_inputs.pop(room_id, None)
                return True
        return False

    def _resolve_session_file(self, room_id: str, room=None) -> Optional[Path]:
        workspace = self._room_workspace(room_id, room)
        session_dir = Path(self._session_dir(workspace, room_id))
        if not session_dir.is_dir():
            return None
        files = [f for f in session_dir.glob("*.jsonl") if f.is_file()]
        if not files:
            return None
        files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
        return files[0]

    @staticmethod
    def _extract_transcript_visible_message(record: Dict[str, Any]) -> tuple[str, str, Optional[str]]:
        if not isinstance(record, dict) or record.get("type") != "message":
            return "", "", None
        msg = record.get("message")
        if not isinstance(msg, dict):
            return "", "", None
        role = msg.get("role") or ""
        if role not in ("user", "assistant"):
            return "", "", None
        content = msg.get("content")
        text_parts: List[str] = []
        reasoning_parts: List[str] = []
        if isinstance(content, str) and content.strip():
            text_parts.append(content.strip())
        elif isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "text":
                    t = block.get("text")
                    if isinstance(t, str) and t.strip():
                        text_parts.append(t.strip())
                elif btype == "thinking":
                    th = block.get("thinking")
                    if isinstance(th, str) and th.strip():
                        reasoning_parts.append(th.strip())
        text = "\n".join(text_parts).strip()
        reasoning = "\n".join(reasoning_parts).strip() if reasoning_parts else None
        return role, text, reasoning

    @staticmethod
    def _transcript_record_key(record: Dict[str, Any], text: str) -> str:
        if isinstance(record, dict) and record.get("id"):
            return str(record.get("id"))
        msg = record.get("message") if isinstance(record, dict) else None
        if isinstance(msg, dict) and msg.get("id"):
            return str(msg.get("id"))
        return f"{record.get('timestamp') if isinstance(record, dict) else ''}:{text}"

    def _prime_terminal_transcript(self, session_file: Optional[Path], seen: Set[str]) -> int:
        if not session_file or not session_file.exists():
            return 0
        try:
            for raw in session_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                if not raw.strip():
                    continue
                try:
                    record = json.loads(raw)
                except Exception:
                    continue
                role, text, _reasoning = self._extract_transcript_visible_message(record)
                if text:
                    seen.add(self._transcript_record_key(record, text))
        except Exception as exc:
            print(f"[{self.name}] Failed to prime terminal transcript sync: {exc}", flush=True)
        return session_file.stat().st_size if session_file.exists() else 0

    async def _mirror_terminal_transcript_record(
        self, room_id: str, role: str, text: str, reasoning: Optional[str], record: Dict[str, Any]
    ) -> None:
        if role == "assistant":
            if self._was_recently_shown_in_chat(room_id, text):
                return
            await self.send(
                content=text,
                reasoning=reasoning,
                session_id=room_id,
                metadata={"terminalSync": True},
            )
            self._remember_chat_output(room_id, text)
            return

        if role != "user":
            return
        if self._consume_terminal_forwarded_input(room_id, text):
            return
        room = self.hub.get_room(room_id) if getattr(self, "hub", None) else None
        if not room:
            return
        # Pi stores the delivered prompt verbatim, so Eden's capability
        # envelope would otherwise be mirrored back as the user's own words.
        visible = visible_text_from_runtime_prompt(text)
        target = self._normalize_visible_text(visible)
        for msg in reversed(getattr(room, "history", [])[-10:]):
            if getattr(msg, "sender_id", None) == "WebUser":
                if self._normalize_visible_text(getattr(msg, "content", "")) == target:
                    return
        metadata = {
            "terminalSync": True,
            "ahub_channel": {
                "kind": "user_message",
                "durable": True,
                "promptable": False,
            },
        }
        msg = Message(
            id=self._transcript_record_key(record, text),
            sender_id="WebUser",
            content=visible,
            metadata=metadata,
            session_id=room_id,
        )
        await room.broadcast(msg)

    async def _drain_terminal_transcript(
        self,
        room_id: str,
        session_file: Optional[Path],
        offset: Optional[int],
        seen: Optional[Set[str]] = None,
    ) -> int:
        offset = offset or 0
        seen = seen if seen is not None else self._terminal_projector.state(room_id).seen
        if not session_file or not session_file.exists():
            return offset
        size = session_file.stat().st_size
        if size < offset:
            offset = 0
        if size == offset:
            return offset
        with session_file.open("r", encoding="utf-8", errors="ignore") as f:
            f.seek(offset)
            lines = f.readlines()
            offset = f.tell()
        for raw in lines:
            if not raw.strip():
                continue
            try:
                record = json.loads(raw)
            except Exception:
                continue
            role, text, reasoning = self._extract_transcript_visible_message(record)
            if not text:
                continue
            key = self._transcript_record_key(record, text)
            if key in seen:
                continue
            seen.add(key)
            await self._mirror_terminal_transcript_record(room_id, role, text, reasoning, record)
        return offset

    async def start_terminal_sync(self, room) -> None:
        """Mirror native Pi terminal turns back into the chat room."""
        if room is None:
            return
        room_id = getattr(room, "id", None)
        if not room_id:
            return
        await self._terminal_projector.start(
            room_id,
            resolve_source=lambda _state: self._resolve_session_file(room_id, room),
            prime=self._prime_terminal_transcript,
            drain=lambda session_file, offset, seen: self._drain_terminal_transcript(
                room_id, session_file, offset, seen
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )

    async def stop_terminal_sync(self, room_id: str) -> None:
        room = self.hub.get_room(room_id) if getattr(self, "hub", None) else None
        await self._terminal_projector.stop(
            room_id,
            resolve_source=lambda _state: self._resolve_session_file(room_id, room),
            drain=lambda session_file, offset, seen: self._drain_terminal_transcript(
                room_id, session_file, offset, seen
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )

    async def _ensure_session(self, room_id: str, room=None) -> _PiSession:
        workspace = self._room_workspace(room_id, room)
        session = self._sessions.get(room_id)
        if session and session.workspace == workspace and session.process and session.process.returncode is None:
            return session
        if session:
            await self._stop_session(session)

        Path(workspace).mkdir(parents=True, exist_ok=True)
        from .cli_resolver import gui_safe_env
        env = os.environ.copy()
        env.update(self.runtime_env)
        env = gui_safe_env(env)
        env["AHUB_AGENT_ID"] = self.id
        env["AHUB_SESSION_ID"] = room_id
        from ahub.local_backend import local_backend_base_url
        env.setdefault("AHUB_BASE", local_backend_base_url())
        session_dir = self._session_dir(workspace, room_id)
        env["PI_CODING_SESSION_DIR"] = session_dir
        system_prompt = self._system_prompt_for_session(session_dir, room)
        if system_prompt:
            env["PI_CODING_SYSTEM_PROMPT"] = system_prompt
        require_capability("local_process")
        from ahub.pi_plugins import (
            PI_RUNTIME_DIR,
            active_pi_runtime_dir,
            ensure_pi_runtime_ready,
            external_pi_runtime_dir,
        )

        bridge_dir = Path(self.bridge_script).resolve().parent
        managed_dirs = {PI_RUNTIME_DIR.resolve(), external_pi_runtime_dir().resolve()}
        if bridge_dir in managed_dirs and not (
            bridge_dir / "node_modules" / "@earendil-works" / "pi-coding-agent" / "dist" / "cli.js"
        ).is_file():
            ready_dir = await ensure_pi_runtime_ready()
            candidate_bridge = ready_dir / Path(self.bridge_script).name
            if candidate_bridge.is_file():
                self.bridge_script = str(candidate_bridge)
        elif bridge_dir in managed_dirs:
            active_pi_runtime_dir()
        prepared = RuntimeLauncher().prepare(
            get_cli_runtime("pi-coding"),
            LaunchContext(
                binary=self.node_binary,
                cwd=workspace,
                extra_args=(self.bridge_script,),
            ),
            configured_path=self.node_binary,
            env=env,
        )
        process = await RuntimeLauncher().spawn(prepared, stdin=True)
        session = _PiSession(room_id=room_id, workspace=workspace, process=process)
        session.stdout_task = asyncio.create_task(self._read_stdout(session))
        session.stderr_task = asyncio.create_task(self._read_stderr(session))
        self._sessions[room_id] = session
        return session

    def _build_turn_prompt(self, message: Message) -> str:
        """The announcement and content, plus Eden's capability brief once.

        The room routing banner stays out on purpose: Pi already gets its
        workspace from the native process CWD, and that banner made it narrate
        Eden internals instead of answering the user. The capability brief is a
        different thing — what Pi can *do* — and rides in the standard envelope
        so the existing strippers still recognise it.
        """
        visible_content = visible_text_from_runtime_prompt(
            external_prompt_text(message, base_content=message.content)
        )
        if self.id == "secretary@suhe.ai" or self.name == "秘书" or (getattr(self, "metadata", {}) or {}).get("is_secretary"):
            try:
                from ahub.agent_roster import format_agent_roster_context
                roster_block = format_agent_roster_context(hub=getattr(self, "hub", None))
                if roster_block:
                    visible_content = f"{roster_block}\n\n[用户最新消息]\n{visible_content}"
            except Exception:
                pass
        prompt = prompt_text_with_room_announcement(visible_content, message)
        return prompt_text_with_runtime_context(prompt, message, self._capabilities_prefix(message))

    def _session_token(self, room_id: Optional[str]) -> Optional[str]:
        """Identity of the Pi session backing this room.

        Pi resumes with ``--continue`` against a per-room session directory, so
        that directory — not the live process, which respawns freely — is what
        decides whether the agent still remembers being told.
        """
        if not room_id:
            return None
        try:
            return self._session_dir(self._room_workspace(room_id, self.current_room), room_id)
        except Exception:
            return None

    def _capabilities_prefix(self, message: Message) -> str:
        """The capability brief, once per room session, or "" once delivered."""
        room_id = message.session_id
        block = runtime_context_block(eden_capabilities_section())
        if not block:
            return ""
        if self._context_injector.stage(room_id, block, self._session_token(room_id)):
            return block
        return ""

    async def _read_stdout(self, session: _PiSession) -> None:
        process = session.process
        if not process or not process.stdout:
            return
        try:
            reader = LineReader(process.stdout)
            while line := await reader.readline():
                try:
                    event = json.loads(line.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                await self._handle_event(session, event)
        except asyncio.CancelledError:
            raise
        finally:
            if not session.stopping and session.turn_done and not session.turn_done.done():
                await self._finish_turn(
                    session,
                    content="Pi Coding Agent 已退出，本轮任务没有完成。",
                    runtime_error=True,
                )

    async def _read_stderr(self, session: _PiSession) -> None:
        process = session.process
        if not process or not process.stderr:
            return
        try:
            reader = LineReader(process.stderr)
            while line := await reader.readline():
                text = line.decode("utf-8", errors="replace").strip()
                if text:
                    print(f"[{self.name}] [Pi {session.room_id}] {text}", flush=True)
        except asyncio.CancelledError:
            raise

    async def _handle_event(self, session: _PiSession, event: Dict[str, Any]) -> None:
        event_type = event.get("type")
        if event_type == "chat":
            session.content = str(event.get("content") or session.content)
            session.reasoning = str(event.get("reasoning") or session.reasoning)
            tool_calls = event.get("toolCalls")
            tool_results = event.get("toolResults")
            is_streaming = bool(event.get("is_streaming", False))
            is_using_tool = bool(event.get("isUsingTool", False)) if is_streaming else False
            meta: Dict[str, Any] = {
                "isUsingTool": is_using_tool,
            }
            if tool_results:
                meta["toolResults"] = tool_results

            if is_streaming:
                if session.content or session.reasoning or tool_calls or is_using_tool:
                    await self.send(
                        session.content,
                        reasoning=session.reasoning or None,
                        tool_calls=tool_calls,
                        metadata=meta,
                        is_streaming=True,
                        message_id=session.response_id,
                        session_id=session.room_id,
                    )
            else:
                await self._finish_turn(
                    session,
                    content=session.content or "本轮未生成可显示的回复。",
                    reasoning=session.reasoning or None,
                    tool_calls=tool_calls,
                    metadata=meta,
                )
        elif event_type == "error":
            # The Pi child sees the model's refusal as an SDK status line, so a
            # spent Eden wallet reaches this adapter as an opaque runtime error
            # while the same failure renders as a recharge card on Eve's path.
            # The bridge tags the kind, and Eden answers in its own words.
            code = str(event.get("code") or "")
            if code == EDEN_BALANCE_REFUSAL_CODE:
                from .core import token_exhausted_metadata
                from .eden_gateway import eden_token_exhausted_notice

                await self._finish_turn(
                    session,
                    content=eden_token_exhausted_notice(),
                    runtime_error=True,
                    error_code=code,
                    error_metadata=token_exhausted_metadata(),
                )
                return
            if code == EDEN_SESSION_REJECTED_CODE:
                # Eden asks its own hub what the refusal was before saying
                # anything: "check your API Key" is what a device pointed at the
                # wrong cloud was told, and it was never true.
                from .core import eden_credential_metadata
                from .eden_gateway import eden_model_call_refused_notice

                await self._finish_turn(
                    session,
                    content=await eden_model_call_refused_notice(),
                    runtime_error=True,
                    error_code=code,
                    error_metadata=eden_credential_metadata(),
                )
                return
            await self._finish_turn(
                session,
                content=str(event.get("content") or "Pi Coding Agent 执行失败。"),
                runtime_error=True,
                error_code=code or None,
            )

    async def _finish_turn(
        self,
        session: _PiSession,
        *,
        content: str,
        reasoning: Optional[str] = None,
        tool_calls: Optional[List[Dict[str, Any]]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        runtime_error: bool = False,
        error_code: Optional[str] = None,
        error_metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        if not session.turn_done or session.turn_done.done():
            return
        if runtime_error:
            err_meta = {"isUsingTool": False, **(error_metadata or {})}
            await self.send_runtime_error(
                content,
                source="pi-coding",
                code=error_code,
                metadata=err_meta,
                is_streaming=False,
                message_id=session.response_id,
                session_id=session.room_id,
            )
        else:
            merged_meta = {"isUsingTool": False, **(metadata or {})}
            await self.send(
                content,
                reasoning=reasoning,
                tool_calls=tool_calls,
                metadata=merged_meta,
                is_streaming=False,
                message_id=session.response_id,
                session_id=session.room_id,
            )
            self._remember_chat_output(session.room_id, content)
        session.turn_done.set_result(None)

    async def _stop_session(self, session: _PiSession) -> None:
        session.stopping = True
        process = session.process
        if process and process.returncode is None:
            if process.stdin:
                try:
                    process.stdin.write(b'{"type":"abort"}\n')
                    await process.stdin.drain()
                except (BrokenPipeError, ConnectionResetError):
                    pass
            await RuntimeRunner.stop_process(process)
        for task in (session.stdout_task, session.stderr_task):
            if task and not task.done():
                task.cancel()
        if session.turn_done and not session.turn_done.done():
            session.turn_done.set_result(None)

    async def close_session(self, session_id: str) -> None:
        session = self._sessions.pop(session_id, None)
        if session:
            await self._stop_session(session)

    async def cancel_generation(self, session_id: str) -> Dict[str, Any]:
        session = self._sessions.get(session_id)
        if not session:
            return {}
        await self._stop_session(session)
        return {}

    async def process(self, message: Message, is_streaming: bool = False):
        if message.sender_id == self.id or is_streaming:
            return
        if message.content.startswith("(Error:") or message.content.startswith("⚠️"):
            return

        # Pre-flight check: Token balance guard (prevent negative overdraft)
        try:
            from .billing import billing
            from .eden_gateway import uses_eden_token_billing
            if billing.enabled and uses_eden_token_billing(self):
                room = self.hub.get_room(message.session_id) if self.hub and message.session_id else self.current_room
                billing_user_id = (
                    getattr(room, "owner_user_id", None)
                    or getattr(room, "tenant_id", None)
                    or getattr(self, "owner_user_id", None)
                    or getattr(self, "tenant_id", None)
                )
                if not billing_user_id and message.session_id:
                    try:
                        from ahub.persistence import db_manager, RoomRecord
                        async with db_manager.async_session() as s:
                            rec = await s.get(RoomRecord, message.session_id)
                            if rec:
                                billing_user_id = rec.tenant_id
                    except Exception:
                        pass
                billing_user_id = billing_user_id or "WebUser"
                # Official models bill the hub, so the hub's balance gates the
                # call; the local ledger is a different account.
                from .eden_gateway import eden_balance_for, eden_credential_refused
                user_balance = await eden_balance_for(billing_user_id)
                if user_balance is None and eden_credential_refused():
                    # A hub that refused this device is not a hub that stayed
                    # quiet. Pi's own refusal path reaches the same wording when
                    # the cloud rejects the model call; this catches the case
                    # where the balance read is what discovered it, so the turn
                    # does not start on a fallback provider instead.
                    from .core import eden_credential_metadata
                    from .eden_gateway import eden_model_call_refused_notice

                    await self.send(
                        await eden_model_call_refused_notice(),
                        is_streaming=False,
                        session_id=message.session_id,
                        metadata=eden_credential_metadata(),
                    )
                    return
                m_name = getattr(self, "model", None) or self.runtime_env.get("PI_CODING_MODEL") or ""
                m_lower = m_name.lower()
                if "reasoner" in m_lower or "r1" in m_lower or "think" in m_lower:
                    min_needed = 500
                elif "pro" in m_lower or "code" in m_lower or "k2.7" in m_lower or "v4" in m_lower:
                    min_needed = 150
                else:
                    min_needed = 50

                if user_balance is not None and user_balance < min_needed:
                    from .eden_gateway import eden_token_exhausted_notice

                    notice = eden_token_exhausted_notice(balance=user_balance, min_needed=min_needed)
                    await self.send(
                        notice,
                        is_streaming=False,
                        session_id=message.session_id,
                        metadata={
                            "is_token_exhausted": True,
                            "token_error": True,
                            "is_system_notice": True,
                            "ahub_channel": {
                                "kind": "system_notice",
                                "durable": True,
                                "promptable": False,
                            },
                            "balance": user_balance,
                            "min_needed": min_needed,
                        },
                    )
                    return
        except Exception as e:
            print(f"[{self.name}] Pre-flight balance check skipped: {e}")

        room_id = message.session_id or f"{self.id}:default"
        room = self.hub.get_room(message.session_id) if self.hub and message.session_id else self.current_room
        if await self._forward_to_live_terminal(message, room_id):
            return
        session = await self._ensure_session(room_id, room)
        async with session.lock:
            # A previous cancellation may have stopped the child while this
            # message waited in the room queue.
            session = await self._ensure_session(room_id, room)
            if message.session_id:
                agent_last_session_id[self.id] = message.session_id

            loop = asyncio.get_running_loop()
            session.turn_done = loop.create_future()
            session.response_id = str(uuid.uuid4())
            session.content = ""
            session.reasoning = ""
            # Pi already receives its workspace from the native process CWD.
            # Do not prepend AHub's generic runtime banner; it prompted Pi to
            # narrate Eden internals instead of answering a simple chat turn.
            prompt = self._build_turn_prompt(message)
            if not session.process or not session.process.stdin:
                await self._finish_turn(session, content="Pi Coding Agent 未能启动。")
                return

            token = active_session_id.set(message.session_id)
            turn_timeout = max(5.0, float(os.environ.get("AHUB_PI_TURN_TIMEOUT_SEC", "600")))
            try:
                session.process.stdin.write(
                    (json.dumps({"type": "prompt", "message": prompt}, ensure_ascii=False) + "\n").encode("utf-8")
                )
                await session.process.stdin.drain()
                await asyncio.wait_for(session.turn_done, timeout=turn_timeout)
                self._context_injector.commit(message.session_id, self._session_token(message.session_id))
            except asyncio.TimeoutError:
                if self._sessions.get(room_id) is session:
                    self._sessions.pop(room_id, None)
                await self._stop_session(session)
                await self.send(
                    f"(Error: Pi Coding Agent 响应超时（>{int(turn_timeout)}s），已自动重置会话。)",
                    is_streaming=False,
                    message_id=session.response_id,
                    session_id=session.room_id,
                )
            except (BrokenPipeError, ConnectionResetError):
                await self._finish_turn(session, content="Pi Coding Agent 连接已中断。")
            finally:
                active_session_id.reset(token)
