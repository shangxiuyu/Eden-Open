"""xAI Grok Build CLI Agent adapter."""

from __future__ import annotations

import json
import os
import re
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from ahub.cli_agent_base import CLIAgentBase
from ahub.cli_runtime_registry import LaunchContext, get_cli_runtime
from ahub.core import Message, visible_text_from_runtime_prompt
from ahub.terminal_sync import TerminalTranscriptProjector


class GrokAdapter(CLIAgentBase):
    """xAI Grok Build CLI: headless `-p` streaming-json mode with native terminal sync.

    Simpler than the kimi adapter because grok's session lifecycle is fully
    explicit (verified against grok 1.0.5):

      - A new conversation accepts a pre-minted UUID via `--session-id`; the
        runtime builder mints it, so no post-turn session-store scanning.
      - Continuation is `--resume <id>`; resume never replays the transcript.
      - The stream's terminal `end` record always carries `sessionId`, which
        the codec surfaces as a SESSION_ID event for `set_session`.
      - Terminal mode: native Grok TUI logs structured chat turns into
        ~/.grok/sessions/<encoded_cwd>/<session_id>/chat_history.jsonl, projected
        into chat via TerminalTranscriptProjector.
    """

    env_scope = None              # grok authenticates via `grok login` OAuth, not API keys
    env_extra = {"TERM": "dumb"}
    writes_prompt = False         # prompt is a `-p` arg; stdin is just closed
    strip_ansi_stderr = True
    mapping_filename = "grok_sessions.json"
    runtime_id = "grok"
    use_runtime_launcher = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._terminal_projector = TerminalTranscriptProjector()

    @property
    def grok_bin(self) -> str:
        runtime = get_cli_runtime("grok")
        resolution = runtime.resolve()
        return resolution.path or runtime.fallback_path() or runtime.bin

    @property
    def status(self) -> str:
        return "idle" if os.path.exists(self.grok_bin) else "not_installed"

    def build_runtime_context(self, content: str, room_id: str, room, cwd: str) -> LaunchContext:
        return LaunchContext(
            binary=self.grok_bin,
            prompt=content,
            session_id=self.session_mappings.get(room_id),
            cwd=cwd,
        )

    def build_command(self, content: str, room_id: str, room) -> Optional[list]:
        context = self.build_runtime_context(content, room_id, room, self._room_cwd())
        return list(get_cli_runtime("grok").prepare(context).argv)

    def _sessions_root(self) -> Path:
        return Path.home() / ".grok" / "sessions"

    def _resolve_grok_session_file(self, room_id: str) -> Optional[Path]:
        sid = self.session_mappings.get(room_id)
        cwd = self._room_cwd()
        encoded_cwd = urllib.parse.quote(str(Path(cwd).resolve()), safe="")
        session_root = self._sessions_root() / encoded_cwd
        if not session_root.is_dir():
            return None

        if sid:
            candidate = session_root / sid / "chat_history.jsonl"
            if candidate.exists():
                return candidate

        # 若当前无 session 映射，查找该项目目录下最新修改的带有 chat_history.jsonl 的子目录
        try:
            subdirs = [
                d for d in session_root.iterdir()
                if d.is_dir() and (d / "chat_history.jsonl").exists()
            ]
            if subdirs:
                latest = max(subdirs, key=lambda d: d.stat().st_mtime)
                self.set_session(room_id, latest.name)
                return latest / "chat_history.jsonl"
        except OSError:
            pass
        return None

    @staticmethod
    def _extract_text(value: Any) -> str:
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, list):
            parts: List[str] = []
            for item in value:
                if isinstance(item, str) and item.strip():
                    parts.append(item.strip())
                elif isinstance(item, dict) and item.get("type") == "text":
                    txt = item.get("text")
                    if isinstance(txt, str) and txt.strip():
                        parts.append(txt.strip())
            return "\n".join(parts).strip()
        return ""

    @classmethod
    def _extract_terminal_visible_message(cls, record: Dict[str, Any]) -> Tuple[str, str]:
        if not isinstance(record, dict):
            return "", ""
        t = record.get("type")
        content = record.get("content")
        text = cls._extract_text(content)
        if not text:
            return "", ""

        if t == "user":
            # 过滤内部系统提示注入与 user_query 标签
            if "<user_query>" in text:
                match = re.search(r"<user_query>\s*(.*?)(?:</user_query>|$)", text, re.DOTALL)
                if match:
                    text = match.group(1).strip()
                elif "<user_info>" in text or "<system-reminder>" in text:
                    return "", ""
            elif "<user_info>" in text or "<system-reminder>" in text:
                return "", ""
            # grok stores the delivered prompt verbatim in its session log, so
            # Eden's routing wrapper would otherwise be mirrored back into the
            # room as if the user had typed it.
            text = visible_text_from_runtime_prompt(text)
            if not text:
                return "", ""
            return "user", text
        elif t == "assistant":
            return "assistant", text
        return "", ""

    @staticmethod
    def _terminal_record_key(record: Dict[str, Any], text: str) -> str:
        if isinstance(record, dict):
            for key in ("id", "uuid", "message_id", "timestamp", "ts"):
                val = record.get(key)
                if val:
                    return f"{val}:{text}"
        return text

    async def start_terminal_sync(self, room) -> None:
        """Mirror Grok TUI turns into chat from Grok's structured chat_history.jsonl."""
        if room is None:
            return
        room_id = getattr(room, "id", None)
        if not room_id:
            return
        await self._terminal_projector.start(
            room_id,
            resolve_source=lambda _state: self._resolve_grok_session_file(room_id),
            prime=self._prime_terminal_transcript,
            drain=lambda session_file, offset, seen: self._drain_terminal_transcript(
                room_id, session_file, offset, seen
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )

    async def stop_terminal_sync(self, room_id: str) -> None:
        await self._terminal_projector.stop(
            room_id,
            resolve_source=lambda _state: self._resolve_grok_session_file(room_id),
            drain=lambda session_file, offset, seen: self._drain_terminal_transcript(
                room_id, session_file, offset, seen
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )

    def _prime_terminal_transcript(self, session_file: Path, seen: Set[str]) -> int:
        try:
            for raw in session_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                try:
                    record = json.loads(raw)
                except Exception:
                    continue
                _role, text = self._extract_terminal_visible_message(record)
                if text:
                    seen.add(self._terminal_record_key(record, text))
        except Exception as exc:
            print(f"[{self.name}] Failed to prime grok terminal sync: {exc}", flush=True)
        return session_file.stat().st_size if session_file.exists() else 0

    async def _mirror_terminal_record(self, room_id: str, role: str, text: str, record: Dict[str, Any]) -> None:
        from ahub.server import hub
        room = self.hub.get_room(room_id) if getattr(self, "hub", None) else hub.get_room(room_id)
        if not room:
            return

        if role == "assistant":
            msg = Message(
                id=self._terminal_record_key(record, text),
                sender_id=self.id,
                content=text,
                metadata={"terminalSync": True},
                session_id=room_id,
            )
            await room.broadcast(msg)
            return

        if role != "user":
            return

        msg = Message(
            id=self._terminal_record_key(record, text),
            sender_id="WebUser",
            content=text,
            metadata={
                "terminalSync": True,
                "ahub_channel": {
                    "kind": "user_message",
                    "durable": True,
                    "promptable": False,
                },
            },
            session_id=room_id,
        )
        await room.broadcast(msg)

    async def _drain_terminal_transcript(
        self,
        room_id: str,
        session_file: Path,
        offset: Optional[int],
        seen: Set[str],
    ) -> int:
        offset = offset or 0
        if not session_file.exists():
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
            try:
                record = json.loads(raw)
            except Exception:
                continue
            role, text = self._extract_terminal_visible_message(record)
            if not text:
                continue
            key = self._terminal_record_key(record, text)
            if key in seen:
                continue
            seen.add(key)
            try:
                await self._mirror_terminal_record(room_id, role, text, record)
            except Exception as exc:
                print(f"[{self.name}] Failed to mirror grok terminal record: {exc}", flush=True)
        return offset

    def get_terminal_spec(self, room=None):
        """Terminal mode: native grok TUI, resuming this room's session once the
        chat has created one (otherwise a fresh TUI session)."""
        room_working_dir = self.working_dir
        if room is not None and getattr(room, "working_dir", None):
            room_working_dir = room.working_dir
        runtime = get_cli_runtime("grok")
        session_id = self.session_mappings.get(room.id) if room is not None else None
        cmd = list(runtime.build_terminal_command(LaunchContext(
            binary=self.grok_bin,
            session_id=session_id,
            cwd=room_working_dir,
        )) or (self.grok_bin,))
        env = os.environ.copy()
        env["AHUB_AGENT_ID"] = self.id
        from ahub.local_backend import local_backend_base_url

        env.setdefault("AHUB_BASE", local_backend_base_url())
        env.update(self.env_extra)
        return {"cmd": cmd, "cwd": room_working_dir, "env": env}
