"""Qwen Code CLI Agent adapter with native terminal transcript projection."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from ahub.agent_adapters.transport import StdioAdapter
from ahub.core import Message
from ahub.terminal_sync import TerminalTranscriptProjector
from ahub.workspace import get_default_workspace_dir


class QwenAdapter(StdioAdapter):
    """ACP-backed Qwen Code adapter with native JSONL terminal sync.

    Runs `qwen --acp` in chat mode, and in terminal mode runs native `qwen` TUI,
    projecting `~/.qwen/projects/<slug>/chats/<uuid>.jsonl` into the chat room.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._terminal_projector = TerminalTranscriptProjector()
        self.working_dir = kwargs.get("cwd") or (args[4] if len(args) > 4 else None) or get_default_workspace_dir()

    def _projects_root(self) -> Path:
        return Path.home() / ".qwen" / "projects"

    def _resolve_qwen_session_file(self, room_id: str) -> Optional[Path]:
        from ahub.server import hub
        room = self.hub.get_room(room_id) if getattr(self, "hub", None) else hub.get_room(room_id)
        cwd = getattr(room, "working_dir", None) or getattr(self, "working_dir", None) or get_default_workspace_dir()
        if not cwd or not os.path.isdir(cwd):
            cwd = get_default_workspace_dir()
        resolved_cwd = str(Path(cwd).resolve())
        slug = resolved_cwd.replace("/", "-")
        chats_dir = self._projects_root() / slug / "chats"

        # 优先从 ~/.qwen/sessions/ 读取匹配当前 cwd 的最新 session 信息
        sessions_dir = Path.home() / ".qwen" / "sessions"
        if sessions_dir.is_dir():
            try:
                session_files = [f for f in sessions_dir.glob("*.json") if f.is_file()]
                session_files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
                for sf in session_files:
                    try:
                        info = json.loads(sf.read_text(encoding="utf-8"))
                        if info.get("cwd") and str(Path(info["cwd"]).resolve()) == resolved_cwd:
                            sid = info.get("sessionId")
                            if sid:
                                chat_file = chats_dir / f"{sid}.jsonl"
                                if chat_file.exists():
                                    return chat_file
                    except Exception:
                        continue
            except Exception:
                pass

        if chats_dir.is_dir():
            try:
                files = [f for f in chats_dir.glob("*.jsonl") if f.is_file()]
                if files:
                    return max(files, key=lambda f: f.stat().st_mtime)
            except OSError:
                pass
        return None

    @classmethod
    def _extract_terminal_visible_message(cls, record: Dict[str, Any]) -> Tuple[str, str]:
        if not isinstance(record, dict):
            return "", ""
        t = record.get("type")
        msg = record.get("message") if isinstance(record.get("message"), dict) else {}
        parts = msg.get("parts") if isinstance(msg.get("parts"), list) else []

        if t == "user":
            texts: List[str] = []
            for p in parts:
                if isinstance(p, dict) and p.get("text"):
                    texts.append(p["text"])
                elif isinstance(p, str):
                    texts.append(p)
            full_text = "\n".join(texts).strip()
            if not full_text:
                return "", ""
            if "[Eden Runtime Context]" in full_text or "[AHub Runtime Context]" in full_text:
                match = re.search(r"\[User Message\]\s*(.*)", full_text, re.DOTALL)
                if match:
                    full_text = match.group(1).strip()
                else:
                    return "", ""
            return "user", full_text

        elif t == "assistant":
            answer_parts: List[str] = []
            for p in parts:
                if isinstance(p, dict):
                    if p.get("thought"):
                        continue
                    txt = p.get("text")
                    if isinstance(txt, str) and txt.strip():
                        answer_parts.append(txt.strip())
                elif isinstance(p, str) and p.strip():
                    answer_parts.append(p.strip())
            return "assistant", "\n\n".join(answer_parts).strip()

        elif t == "tool_result":
            # 兼容终端交互式选项问答（如 ask_user_question）的用户选择反馈
            msg = record.get("message") if isinstance(record.get("message"), dict) else {}
            if msg.get("role") == "user":
                tool_res = record.get("toolCallResult") or {}
                res_display = tool_res.get("resultDisplay") or {}
                if isinstance(res_display, dict) and res_display.get("type") == "ask_user_question_answers":
                    answers = res_display.get("answers") or []
                    user_answers = [a.get("answer", "").strip() for a in answers if isinstance(a, dict) and a.get("answer")]
                    if user_answers:
                        return "user", "\n".join(user_answers).strip()
                for p in parts:
                    if isinstance(p, dict) and "functionResponse" in p:
                        f_resp = p["functionResponse"].get("response") or {}
                        out = f_resp.get("output", "")
                        if "User has provided the following answers:" in out:
                            clean_ans = re.sub(r"User has provided the following answers:\s*", "", out).strip()
                            clean_ans = re.sub(r"\*\*.*?\*\*:\s*", "", clean_ans).strip()
                            if clean_ans:
                                return "user", clean_ans

        return "", ""

    @staticmethod
    def _terminal_record_key(record: Dict[str, Any], text: str) -> str:
        if isinstance(record, dict):
            for key in ("uuid", "id", "timestamp"):
                val = record.get(key)
                if val:
                    return f"{val}:{text}"
        return text

    async def start_terminal_sync(self, room) -> None:
        """Mirror Qwen TUI turns into chat from Qwen's structured chats/*.jsonl."""
        if room is None:
            return
        room_id = getattr(room, "id", None)
        if not room_id:
            return
        await self._terminal_projector.start(
            room_id,
            resolve_source=lambda _state: self._resolve_qwen_session_file(room_id),
            prime=self._prime_terminal_transcript,
            drain=lambda session_file, offset, seen: self._drain_terminal_transcript(
                room_id, session_file, offset, seen
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )

    async def stop_terminal_sync(self, room_id: str) -> None:
        await self._terminal_projector.stop(
            room_id,
            resolve_source=lambda _state: self._resolve_qwen_session_file(room_id),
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
            print(f"[{self.name}] Failed to prime qwen terminal sync: {exc}", flush=True)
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
                print(f"[{self.name}] Failed to mirror qwen terminal record: {exc}", flush=True)
        return offset
