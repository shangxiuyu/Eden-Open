"""Session-aware CLI Agent adapters (Hermes and Codex)."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from ahub.agent_runtime_helpers import external_prompt_text, get_llm_env_vars
from ahub.cli_agent_base import CLIAgentBase
from ahub.cli_codecs import RawStreamCodec
from ahub.cli_resolver import gui_safe_env
from ahub.cli_runtime_registry import LaunchContext, get_cli_runtime
from ahub.core import (
    Message,
    attachment_text_note,
    eden_capabilities_section,
    favorite_text_note,
    prompt_text_with_runtime_context,
    quote_text_note,
    runtime_context_block,
    share_text_note,
    visible_text_from_runtime_prompt,
)
from ahub.terminal_sync import TerminalTranscriptProjector
from ahub.workspace import get_default_workspace_dir


class HermesAgent(CLIAgentBase):
    """Hermes CLI: oneshot mode with first-line session-id capture for
    multi-turn resume. Prompt is passed as a CLI arg (no stdin)."""

    env_scope = None          # Hermes does not consume AHub LLM env vars
    pipe_stdin = False        # prompt is a CLI arg
    mapping_filename = "hermes_sessions.json"
    runtime_id = "hermes"
    use_runtime_launcher = True

    def __init__(self, name: str, agent_id: Optional[str] = None, avatar: str = "", description: str = ""):
        super().__init__(name, agent_id, llm_config=None, cwd=None, avatar=avatar, description=description)
        self._hermes_path_override: Optional[str] = None
        self._terminal_pre_start_sids: Dict[str, Set[str]] = {}
        self._last_visible_user_text: Dict[str, str] = {}
        self._terminal_projector = TerminalTranscriptProjector()

    @property
    def hermes_path(self) -> str:
        if self._hermes_path_override:
            return self._hermes_path_override
        runtime = get_cli_runtime("hermes")
        resolution = runtime.resolve()
        return resolution.path or runtime.fallback_path() or runtime.bin

    @property
    def status(self) -> str:
        return "idle" if os.path.exists(self.hermes_path) else "not_installed"

    @staticmethod
    def _hermes_home() -> Path:
        return Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")

    @classmethod
    def _hermes_state_db_path(cls) -> Path:
        return cls._hermes_home() / "state.db"

    def _hermes_session_file_for_sid(self, sid: Optional[str]) -> Optional[Path]:
        if not sid:
            return None
        sessions_dir = self._hermes_home() / "sessions"
        direct = sessions_dir / f"session_{sid}.json"
        if direct.exists():
            return direct
        alt = sessions_dir / f"{sid}.json"
        if alt.exists():
            return alt
        try:
            matches = list(sessions_dir.glob(f"*{sid}*.json"))
        except OSError:
            return None
        if not matches:
            return None
        return max(matches, key=lambda path: path.stat().st_mtime if path.exists() else 0)

    def _scan_hermes_session_ids(self) -> Dict[str, float]:
        found: Dict[str, float] = {}
        # 1. State DB (Hermes >= 0.14 / 0.21 SQLite schema)
        db_path = self._hermes_state_db_path()
        if db_path.exists():
            try:
                with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.5) as conn:
                    cursor = conn.cursor()
                    cursor.execute("SELECT id, started_at FROM sessions")
                    for sid, started_at in cursor.fetchall():
                        if sid:
                            found[str(sid)] = float(started_at or 0)
            except Exception:
                pass

        # 2. Filesystem sessions (Hermes <= 0.13 or JSON caches)
        sessions_dir = self._hermes_home() / "sessions"
        if sessions_dir.is_dir():
            try:
                for path in sessions_dir.glob("session_*.json"):
                    sid = path.stem[len("session_"):]
                    if not sid:
                        continue
                    try:
                        mtime = path.stat().st_mtime
                        if sid not in found or mtime > found[sid]:
                            found[sid] = mtime
                    except OSError:
                        pass
                for path in sessions_dir.glob("*.json"):
                    sid = path.stem
                    if sid.startswith("session_") or sid == "sessions":
                        continue
                    try:
                        mtime = path.stat().st_mtime
                        if sid not in found or mtime > found[sid]:
                            found[sid] = mtime
                    except OSError:
                        pass
            except OSError:
                pass
        return found

    def _new_terminal_hermes_sid(self, room_id: str) -> Optional[str]:
        before = self._terminal_pre_start_sids.get(room_id, set())
        new = {
            sid: updated
            for sid, updated in self._scan_hermes_session_ids().items()
            if sid not in before
        }
        if not new:
            return None
        return max(new, key=new.get)

    def _resolve_terminal_hermes_file_once(self, room_id: str) -> Optional[Path]:
        sid = self.session_mappings.get(room_id)
        session_file = self._hermes_session_file_for_sid(sid)
        if session_file:
            return session_file

        sid = self._new_terminal_hermes_sid(room_id)
        if sid:
            self.set_session(room_id, sid)
            return self._hermes_session_file_for_sid(sid)
        return None

    def _resolve_terminal_hermes_source_once(self, room_id: str) -> Optional[Any]:
        sid = self.session_mappings.get(room_id)
        if not sid:
            sid = self._new_terminal_hermes_sid(room_id)
            if sid:
                self.set_session(room_id, sid)
        if not sid:
            return None

        db_path = self._hermes_state_db_path()
        session_file = self._hermes_session_file_for_sid(sid)
        if db_path.exists():
            return {
                "sid": sid,
                "db_path": db_path,
                "session_file": session_file,
            }
        return session_file

    @staticmethod
    def _clean_room_history_messages(room, agent_id: str, limit: int = 40) -> List[Dict[str, str]]:
        try:
            from ahub.core import message_is_transcript_context
            source = [m for m in (getattr(room, "history", None) or []) if message_is_transcript_context(m)]
        except Exception:
            source = list(getattr(room, "history", None) or [])

        messages: List[Dict[str, str]] = []
        for msg in source[-limit:]:
            metadata = msg.metadata or {}
            if msg.sender_id == "ws-bridge" or metadata.get("terminalTranscript"):
                continue
            content = (msg.content or "").strip()
            if not content:
                continue
            if msg.sender_id == "WebUser":
                messages.append({"role": "user", "content": content})
            elif msg.sender_id == agent_id:
                messages.append({"role": "assistant", "content": content})
        return messages

    def _get_hermes_session_messages(self, sid: str) -> Optional[List[Dict[str, str]]]:
        db_path = self._hermes_state_db_path()
        if db_path.exists():
            try:
                with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.5) as conn:
                    cursor = conn.cursor()
                    cursor.execute(
                        "SELECT role, content FROM messages WHERE session_id = ? AND active = 1 ORDER BY id ASC",
                        (sid,)
                    )
                    rows = cursor.fetchall()
                    if rows:
                        return [{"role": str(r[0]), "content": str(r[1] or "")} for r in rows]
            except Exception:
                pass
        session_file = self._hermes_session_file_for_sid(sid)
        if session_file and session_file.exists():
            try:
                data = json.loads(session_file.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(data, dict) and isinstance(data.get("messages"), list):
                    return data.get("messages")
            except Exception:
                pass
        return None

    def _rewrite_hermes_session_messages(self, sid: str, messages: List[Dict[str, str]]) -> bool:
        if not messages:
            return False
        db_path = self._hermes_state_db_path()
        db_success = False
        if db_path.exists():
            try:
                with sqlite3.connect(db_path, timeout=5.0) as conn:
                    cursor = conn.cursor()
                    cursor.execute("SELECT id FROM sessions WHERE id = ?", (sid,))
                    if not cursor.fetchone():
                        cursor.execute(
                            "INSERT INTO sessions (id, source, started_at, message_count) VALUES (?, 'eden', ?, ?)",
                            (sid, time.time(), len(messages))
                        )
                    else:
                        cursor.execute("UPDATE sessions SET message_count = ? WHERE id = ?", (len(messages), sid))
                    cursor.execute("DELETE FROM messages WHERE session_id = ?", (sid,))
                    now = time.time()
                    for idx, msg in enumerate(messages):
                        cursor.execute(
                            "INSERT INTO messages (session_id, role, content, timestamp, active) VALUES (?, ?, ?, ?, 1)",
                            (sid, msg.get("role", "user"), msg.get("content", ""), now + idx * 0.001)
                        )
                    conn.commit()
                    db_success = True
            except Exception as e:
                print(f"[{self.name}] Failed to rewrite Hermes session in state.db: {e}", flush=True)

        session_file = self._hermes_session_file_for_sid(sid)
        json_success = False
        if session_file and session_file.exists():
            try:
                data = json.loads(session_file.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(data, dict):
                    data["messages"] = messages
                    data["message_count"] = len(messages)
                    data["last_updated"] = datetime.now().isoformat()
                    session_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                    json_success = True
            except Exception as e:
                print(f"[{self.name}] Failed to rewrite Hermes session transcript json: {e}", flush=True)

        return db_success or json_success

    def _refresh_hermes_session_from_room(self, room, sid: Optional[str]) -> bool:
        if room is None or not sid:
            return False
        messages = self._clean_room_history_messages(room, self.id)
        if not messages:
            return False
        existing = self._get_hermes_session_messages(sid)
        if existing == messages:
            return False
        return self._rewrite_hermes_session_messages(sid, messages)

    def _sanitize_last_hermes_user_message(self, room_id: str, sid: str) -> None:
        visible_text = (self._last_visible_user_text.get(room_id) or "").strip()
        if not visible_text:
            return

        db_path = self._hermes_state_db_path()
        if db_path.exists():
            try:
                with sqlite3.connect(db_path, timeout=5.0) as conn:
                    cursor = conn.cursor()
                    cursor.execute(
                        "SELECT id, content FROM messages WHERE session_id = ? AND role = 'user' AND active = 1 ORDER BY id DESC LIMIT 1",
                        (sid,)
                    )
                    row = cursor.fetchone()
                    if row:
                        msg_id, content = row
                        if content != visible_text and ("[AHub Runtime Context]" in (content or "") or "[User Message]" in (content or "")):
                            cursor.execute("UPDATE messages SET content = ? WHERE id = ?", (visible_text, msg_id))
                            conn.commit()
            except Exception as e:
                print(f"[{self.name}] Failed to sanitize Hermes session in state.db: {e}", flush=True)

        session_file = self._hermes_session_file_for_sid(sid)
        if not session_file or not session_file.exists():
            return
        try:
            data = json.loads(session_file.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            return
        if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
            return
        for record in reversed(data["messages"]):
            if not isinstance(record, dict) or record.get("role") != "user":
                continue
            content = record.get("content")
            if not isinstance(content, str):
                return
            if content == visible_text:
                return
            if "[AHub Runtime Context]" in content or "[User Message]" in content:
                record["content"] = visible_text
                data["last_updated"] = datetime.now().isoformat()
                try:
                    session_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception as e:
                    print(f"[{self.name}] Failed to sanitize Hermes session prompt: {e}", flush=True)
                return
            return

    def _terminal_seed_prompt(self, room, limit: int = 20, max_chars: int = 12000) -> str:
        history = getattr(room, "history", None) or []
        if not history:
            return ""
        try:
            from ahub.core import message_is_transcript_context
            valid_history = [m for m in history if message_is_transcript_context(m)]
        except Exception:
            valid_history = list(history)

        lines: List[str] = []
        for msg in valid_history[-limit:]:
            if msg.sender_id == "ws-bridge":
                continue
            metadata = msg.metadata or {}
            if metadata.get("terminalTranscript"):
                continue
            content = (msg.content or "").strip()
            if not content:
                continue
            if len(content) > 2000:
                content = content[:2000] + "\n[...已截断...]"
            if msg.sender_id == "WebUser":
                sender_name = "User"
            elif msg.sender_id == self.id:
                sender_name = self.name
            else:
                sender = getattr(room, "agents", {}).get(msg.sender_id)
                sender_name = getattr(sender, "name", None) or metadata.get("sender_name") or msg.sender_id
            lines.append(f"[{sender_name}]: {content}")

        transcript = "\n\n".join(lines).strip()
        if not transcript:
            return ""
        if len(transcript) > max_chars:
            transcript = "[前面历史已截断]\n" + transcript[-max_chars:]
        return (
            "[AHub Runtime Context]\n"
            "你正在从 Eden 聊天模式切换到 Hermes 终端模式。下面是这个 Eden 房间最近的可见聊天记录，"
            "请把它作为后续终端会话的上下文。\n"
            "不要执行工具、不要修改文件、不要开启新任务；只需回复一句“上下文已同步”。\n\n"
            "--- Eden 聊天记录 ---\n"
            f"{transcript}\n"
            "--- 记录结束 ---"
        )

    def _ensure_terminal_seed_session(self, room, room_working_dir: str) -> Optional[str]:
        from ahub.security import require_capability
        require_capability("local_process")
        if room is None or self.session_mappings.get(room.id):
            return self.session_mappings.get(getattr(room, "id", ""))
        seed_prompt = self._terminal_seed_prompt(room)
        if not seed_prompt:
            return None
        cmd = [self.hermes_path, "chat", "-Q", "--source", "tool", "-q", seed_prompt]
        try:
            result = subprocess.run(
                cmd,
                cwd=room_working_dir,
                env=gui_safe_env(),
                text=True,
                capture_output=True,
                timeout=180,
                check=False,
            )
        except Exception as e:
            print(f"[{self.name}] Failed to seed Hermes terminal session: {e}", flush=True)
            return None

        sid = None
        for raw_line in ((result.stdout or "") + "\n" + (result.stderr or "")).splitlines():
            line = raw_line.strip()
            if line.startswith("session_id:"):
                sid = line.split("session_id:", 1)[1].strip()
                if sid:
                    break
        if not sid:
            sid = self._new_terminal_hermes_sid(room.id)
        if sid:
            self.set_session(room.id, sid)
            self._rewrite_hermes_session_messages(sid, self._clean_room_history_messages(room, self.id))
            return sid
        if result.returncode != 0:
            tail = (result.stderr or "").strip()[-1000:]
            print(f"[{self.name}] Hermes terminal seed failed ({result.returncode}): {tail}", flush=True)
        return None

    def get_terminal_spec(self, room=None):
        """Terminal mode: interactive `hermes --tui`, resuming the chat-mode
        session when we have one mapped for this room."""
        if not os.path.exists(self.hermes_path):
            return None
        room_working_dir = get_default_workspace_dir()
        if room is not None and getattr(room, "working_dir", None):
            room_working_dir = room.working_dir
        cmd = [self.hermes_path, "--tui"]
        if room is not None:
            hermes_sid = self.session_mappings.get(room.id)
            refreshed = False
            if hermes_sid:
                refreshed = self._refresh_hermes_session_from_room(room, hermes_sid)
            else:
                hermes_sid = self._ensure_terminal_seed_session(room, room_working_dir)
                refreshed = bool(hermes_sid)
            if hermes_sid:
                cmd += ["--resume", hermes_sid]
            else:
                self._terminal_pre_start_sids[room.id] = set(self._scan_hermes_session_ids())
        spec = {"cmd": cmd, "cwd": room_working_dir, "env": gui_safe_env()}
        if room is not None and refreshed:
            spec["forceRestart"] = True
        return spec

    @staticmethod
    def _extract_hermes_terminal_visible_message(record: Dict[str, Any]) -> Tuple[str, str]:
        if not isinstance(record, dict):
            return "", ""
        role = record.get("role")
        if role not in ("user", "assistant"):
            return "", ""
        content = record.get("content")
        if isinstance(content, str):
            return role, content.strip()
        if isinstance(content, list):
            parts: List[str] = []
            for block in content:
                if isinstance(block, str) and block.strip():
                    parts.append(block.strip())
                elif isinstance(block, dict):
                    text = block.get("text") or block.get("content")
                    if isinstance(text, str) and text.strip():
                        parts.append(text.strip())
            return role, "\n".join(parts).strip()
        return "", ""

    @staticmethod
    def _hermes_terminal_record_key(session_file: Path, index: int, role: str, text: str) -> str:
        return f"{session_file.name}:{index}:{role}:{uuid.uuid5(uuid.NAMESPACE_URL, text)}"

    @staticmethod
    def _normalize_visible_text(text: str) -> str:
        return " ".join((text or "").split())

    def _was_recently_shown_in_room(self, room_id: str, sender_id: str, text: str) -> bool:
        target = self._normalize_visible_text(text)
        if not target:
            return True
        room = self.hub.get_room(room_id) if self.hub else self.current_room
        if not room:
            return False
        for msg in reversed((getattr(room, "history", None) or [])[-30:]):
            if getattr(msg, "sender_id", None) != sender_id:
                continue
            shown = self._normalize_visible_text(getattr(msg, "content", "") or "")
            if not shown:
                continue
            if target == shown or target in shown or shown in target:
                return True
        return False

    async def start_terminal_sync(self, room) -> None:
        """Mirror Hermes TUI turns into chat from Hermes' SQLite/JSON session store."""
        if room is None:
            return
        room_id = getattr(room, "id", None)
        if not room_id:
            return
        await self._terminal_projector.start(
            room_id,
            resolve_source=lambda _state: self._resolve_terminal_hermes_source_once(room_id),
            prime=self._prime_hermes_terminal_transcript,
            drain=lambda source, cursor, seen: self._drain_hermes_terminal_transcript(
                room_id, source, seen=seen, cursor=cursor
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )

    async def stop_terminal_sync(self, room_id: str) -> None:
        await self._terminal_projector.stop(
            room_id,
            resolve_source=lambda _state: self._resolve_terminal_hermes_source_once(room_id),
            drain=lambda source, cursor, seen: self._drain_hermes_terminal_transcript(
                room_id, source, seen=seen, cursor=cursor
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )
        self._terminal_pre_start_sids.pop(room_id, None)

    @staticmethod
    def _hermes_terminal_db_key(sid: str, row_id: int, role: str, text: str) -> str:
        return f"db:{sid}:{row_id}:{role}:{uuid.uuid5(uuid.NAMESPACE_URL, text)}"

    def _prime_hermes_terminal_transcript(self, source: Any, seen: Set[str]) -> Any:
        if isinstance(source, dict) and source.get("db_path") and source["db_path"].exists():
            db_path = source["db_path"]
            sid = source.get("sid")
            if sid:
                try:
                    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0) as conn:
                        cursor = conn.cursor()
                        cursor.execute(
                            "SELECT id, role, content FROM messages WHERE session_id = ? AND active = 1 ORDER BY id ASC",
                            (sid,)
                        )
                        max_id = 0
                        for row_id, role, content in cursor.fetchall():
                            max_id = max(max_id, row_id)
                            role_str, text_str = self._extract_hermes_terminal_visible_message(
                                {"role": role, "content": content}
                            )
                            if text_str:
                                seen.add(self._hermes_terminal_db_key(sid, row_id, role_str, text_str))
                        return max_id
                except Exception as exc:
                    print(f"[{self.name}] Failed to prime Hermes terminal sync from db: {exc}", flush=True)

        session_file = source if isinstance(source, Path) else (source.get("session_file") if isinstance(source, dict) else None)
        if session_file and session_file.exists():
            try:
                data = json.loads(session_file.read_text(encoding="utf-8", errors="ignore"))
                messages = data.get("messages") if isinstance(data, dict) else []
                if isinstance(messages, list):
                    for idx, record in enumerate(messages):
                        role, text = self._extract_hermes_terminal_visible_message(record)
                        if text:
                            seen.add(self._hermes_terminal_record_key(session_file, idx, role, text))
            except Exception as exc:
                print(f"[{self.name}] Failed to prime Hermes terminal sync: {exc}", flush=True)
        return None

    async def _mirror_hermes_terminal_record(self, room_id: str, role: str, text: str, key: str) -> None:
        text = visible_text_from_runtime_prompt(text)
        if not text:
            return
        if role == "assistant":
            if self._was_recently_shown_in_room(room_id, self.id, text):
                return
            await self.send(
                content=text,
                session_id=room_id,
                metadata={"terminalSync": True},
            )
            return
        if role != "user":
            return
        if self._was_recently_shown_in_room(room_id, "WebUser", text):
            return
        room = self.hub.get_room(room_id) if self.hub else self.current_room
        if not room:
            return
        msg = Message(
            id=key,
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

    async def _drain_hermes_terminal_transcript(
        self, room_id: str, source: Any, seen: Optional[Set[str]] = None, cursor: Any = None
    ) -> Any:
        seen = seen if seen is not None else self._terminal_projector.state(room_id).seen

        if isinstance(source, dict) and source.get("db_path") and source["db_path"].exists():
            db_path = source["db_path"]
            sid = source.get("sid")
            if sid:
                last_id = cursor or 0
                try:
                    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0) as conn:
                        c = conn.cursor()
                        c.execute(
                            "SELECT id, role, content FROM messages WHERE session_id = ? AND id > ? AND active = 1 ORDER BY id ASC",
                            (sid, last_id)
                        )
                        for row_id, role, content in c.fetchall():
                            last_id = max(last_id, row_id)
                            role_str, text_str = self._extract_hermes_terminal_visible_message(
                                {"role": role, "content": content}
                            )
                            if not text_str:
                                continue
                            key = self._hermes_terminal_db_key(sid, row_id, role_str, text_str)
                            if key in seen:
                                continue
                            seen.add(key)
                            await self._mirror_hermes_terminal_record(room_id, role_str, text_str, key)
                    return last_id
                except Exception as exc:
                    print(f"[{self.name}] Failed to drain Hermes terminal sync from db: {exc}", flush=True)
                    return cursor

        session_file = source if isinstance(source, Path) else (source.get("session_file") if isinstance(source, dict) else None)
        if not session_file or not session_file.exists():
            return cursor
        try:
            data = json.loads(session_file.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            return cursor
        messages = data.get("messages") if isinstance(data, dict) else []
        if not isinstance(messages, list):
            return cursor
        for idx, record in enumerate(messages):
            role, text = self._extract_hermes_terminal_visible_message(record)
            if not text:
                continue
            key = self._hermes_terminal_record_key(session_file, idx, role, text)
            if key in seen:
                continue
            # The background tailer and close-time drain can overlap. Reserve
            # the record before awaiting a room broadcast so only one path
            # mirrors this upstream turn.
            seen.add(key)
            await self._mirror_hermes_terminal_record(room_id, role, text, key)
        return cursor

    def prepare_content(self, message: Message) -> str:
        if message.session_id:
            self._last_visible_user_text[message.session_id] = message.content
        # Hermes owns a native session file that is also rendered by `--tui`.
        # Keep that transcript user-visible; do not persist AHub's runtime
        # routing wrapper as if the user typed it.
        content = message.content
        # Path 2 (non-skill external agent): if the user mentioned an AHub
        # mini-program, prepend a short, relevance-gated context block.
        try:
            from ahub.miniprogram_api import build_mention_injection
            inj = build_mention_injection(message.content)
            if inj:
                content = inj + "\n\n---\n\n" + message.content
        except Exception as e:
            print(f"[{self.name}] mini-program injection skipped: {e}")
        return prompt_text_with_runtime_context(
            (
                content
                + attachment_text_note(message.metadata)
                + favorite_text_note(message.metadata)
                + quote_text_note(message.metadata)
                + share_text_note(message.metadata)
            ),
            message,
            self._capabilities_prefix(message),
        )

    def _capabilities_prefix(self, message: Message) -> str:
        """The Eden capability brief, once per backing session.

        Hermes sends bare text so its own `--tui` transcript stays readable,
        which also left it with no idea what Eden can do. The brief rides in
        the standard envelope so the existing strippers — this adapter's
        session sanitizer included — still recognise and remove it.
        """
        room_id = message.session_id
        block = runtime_context_block(eden_capabilities_section())
        if not block:
            return ""
        if self._context_injector.stage(room_id, block, self.session_mappings.get(room_id)):
            return block
        return ""

    def build_command(self, content: str, room_id: str, room) -> Optional[list]:
        hermes_sid = self.session_mappings.get(room_id)
        descriptor = get_cli_runtime("hermes").prepare(
            LaunchContext(binary=self.hermes_path, prompt=content, session_id=hermes_sid)
        )
        # `chat -Q -q` prints a session id on its first run. A resume stays on
        # the same native transcript rather than switching to `--oneshot`.
        return list(descriptor.argv)

    def build_runtime_context(self, content: str, room_id: str, room, cwd: str) -> LaunchContext:
        return LaunchContext(
            binary=self.hermes_path,
            prompt=content,
            session_id=self.session_mappings.get(room_id),
            cwd=cwd,
        )

    def make_codec(self, room_id: str):
        return RawStreamCodec(
            strip_ansi_output=False,
            capture_session_first_line=True,
            discard_line_prefixes=("↻ Resumed session ", "Resumed session "),
        )

    async def after_turn(self, room_id: str, returncode: int) -> None:
        sid = self.session_mappings.get(room_id)
        for line in self._last_stderr_lines:
            if line.startswith("session_id:"):
                captured = line.split("session_id:", 1)[1].strip()
                if captured:
                    sid = captured
                    if self.session_mappings.get(room_id) != sid:
                        self.set_session(room_id, sid)
                    break
        if not sid:
            new_sid = self._new_terminal_hermes_sid(room_id)
            if new_sid:
                sid = new_sid
                self.set_session(room_id, sid)
        if sid:
            self._sanitize_last_hermes_user_message(room_id, sid)



class CodexAdapter(CLIAgentBase):
    """OpenAI Codex CLI: non-interactive `exec --json` mode, JSONL event stream,
    thread-id capture for resume. Prompt is read from stdin (`-`)."""

    env_scope = "cli"
    mapping_filename = "codex_sessions.json"
    runtime_id = "codex"
    use_runtime_launcher = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._terminal_pre_start_tids: Dict[str, Set[str]] = {}
        self._terminal_projector = TerminalTranscriptProjector()

    @property
    def codex_path(self) -> str:
        runtime = get_cli_runtime("codex")
        resolution = runtime.resolve()
        return resolution.path or runtime.fallback_path() or runtime.bin

    @staticmethod
    def _codex_home() -> Path:
        return Path(os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"))

    def _scan_codex_thread_ids(self) -> Dict[str, float]:
        found: Dict[str, float] = {}
        index_file = self._codex_home() / "session_index.jsonl"
        if index_file.exists():
            try:
                for raw in index_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                    try:
                        record = json.loads(raw)
                    except Exception:
                        continue
                    tid = record.get("id")
                    if not isinstance(tid, str) or not tid:
                        continue
                    updated = record.get("updated_at") or ""
                    found[tid] = max(found.get(tid, 0.0), os.path.getmtime(index_file))
                    if isinstance(updated, str) and updated:
                        try:
                            from datetime import datetime
                            found[tid] = datetime.fromisoformat(updated.replace("Z", "+00:00")).timestamp()
                        except Exception:
                            pass
            except OSError:
                pass

        sessions_root = self._codex_home() / "sessions"
        if sessions_root.is_dir():
            try:
                for path in sessions_root.rglob("rollout-*.jsonl"):
                    match = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl$", path.name)
                    if not match:
                        continue
                    tid = match.group(1)
                    try:
                        found[tid] = max(found.get(tid, 0.0), path.stat().st_mtime)
                    except OSError:
                        pass
            except OSError:
                pass
        return found

    def _codex_session_file_for_tid(self, tid: Optional[str]) -> Optional[Path]:
        if not tid:
            return None
        sessions_root = self._codex_home() / "sessions"
        if not sessions_root.is_dir():
            return None
        try:
            matches = list(sessions_root.rglob(f"*{tid}.jsonl"))
        except OSError:
            return None
        if not matches:
            return None
        return max(matches, key=lambda path: path.stat().st_mtime if path.exists() else 0)

    def _new_terminal_codex_tid(self, room_id: str) -> Optional[str]:
        before = self._terminal_pre_start_tids.get(room_id, set())
        new = {
            tid: updated
            for tid, updated in self._scan_codex_thread_ids().items()
            if tid not in before
        }
        if not new:
            return None
        return max(new, key=new.get)

    def _resolve_terminal_codex_file_once(self, room_id: str) -> Optional[Path]:
        tid = self.session_mappings.get(room_id)
        session_file = self._codex_session_file_for_tid(tid)
        if session_file:
            return session_file

        tid = self._new_terminal_codex_tid(room_id)
        if tid:
            self.set_session(room_id, tid)
            return self._codex_session_file_for_tid(tid)
        return None

    @staticmethod
    def _codex_text_from_blocks(role: str, content: Any) -> str:
        if isinstance(content, str):
            return content.strip()
        if not isinstance(content, list):
            return ""
        accepted = {"user": {"input_text", "text"}, "assistant": {"output_text", "text"}}
        parts: List[str] = []
        for block in content:
            if isinstance(block, str) and block.strip():
                parts.append(block.strip())
                continue
            if not isinstance(block, dict):
                continue
            if block.get("type") not in accepted.get(role, set()):
                continue
            text = block.get("text")
            if isinstance(text, str) and text.strip():
                parts.append(text.strip())
        return "\n".join(parts).strip()

    @staticmethod
    def _is_codex_internal_user_text(text: str) -> bool:
        stripped = (text or "").lstrip()
        return stripped.startswith((
            "<environment_context>",
            "<permissions instructions>",
            "<app-context>",
            "<collaboration_mode>",
            "<skills_instructions>",
        ))

    @staticmethod
    def _extract_codex_terminal_visible_message(record: Dict[str, Any]) -> Tuple[str, str]:
        if not isinstance(record, dict) or record.get("type") != "response_item":
            return "", ""
        payload = record.get("payload")
        if not isinstance(payload, dict) or payload.get("type") != "message":
            return "", ""
        role = payload.get("role")
        if role not in ("user", "assistant"):
            return "", ""
        text = CodexAdapter._codex_text_from_blocks(role, payload.get("content"))
        if role == "user" and CodexAdapter._is_codex_internal_user_text(text):
            return "", ""
        return role, text

    @staticmethod
    def _codex_terminal_record_key(record: Dict[str, Any], text: str) -> str:
        payload = record.get("payload") if isinstance(record, dict) else None
        if isinstance(payload, dict) and payload.get("id"):
            return str(payload.get("id"))
        return f"{record.get('timestamp') if isinstance(record, dict) else ''}:{text}"

    async def start_terminal_sync(self, room) -> None:
        """Mirror Codex TUI turns into chat from Codex rollout JSONL."""
        if room is None:
            return
        room_id = getattr(room, "id", None)
        if not room_id:
            return
        await self._terminal_projector.start(
            room_id,
            resolve_source=lambda _state: self._resolve_terminal_codex_file_once(room_id),
            prime=self._prime_codex_terminal_transcript,
            drain=lambda session_file, offset, seen: self._drain_codex_terminal_transcript(
                room_id, session_file, offset, seen
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )

    async def stop_terminal_sync(self, room_id: str) -> None:
        await self._terminal_projector.stop(
            room_id,
            resolve_source=lambda _state: self._resolve_terminal_codex_file_once(room_id),
            drain=lambda session_file, offset, seen: self._drain_codex_terminal_transcript(
                room_id, session_file, offset, seen
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )
        self._terminal_pre_start_tids.pop(room_id, None)

    def _prime_codex_terminal_transcript(self, session_file: Path, seen: Set[str]) -> int:
        try:
            for raw in session_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                try:
                    record = json.loads(raw)
                except Exception:
                    continue
                _role, text = self._extract_codex_terminal_visible_message(record)
                if text:
                    seen.add(self._codex_terminal_record_key(record, text))
        except Exception as exc:
            print(f"[{self.name}] Failed to prime Codex terminal sync: {exc}", flush=True)
        return session_file.stat().st_size if session_file.exists() else 0

    async def _mirror_codex_terminal_record(self, room_id: str, role: str, text: str, record: Dict[str, Any]) -> None:
        text = visible_text_from_runtime_prompt(text)
        if not text:
            return
        if role == "assistant":
            await self.send(
                content=text,
                session_id=room_id,
                metadata={"terminalSync": True},
            )
            return
        if role != "user":
            return
        room = self.hub.get_room(room_id) if self.hub else self.current_room
        if not room:
            return
        msg = Message(
            id=self._codex_terminal_record_key(record, text),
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

    async def _drain_codex_terminal_transcript(
        self,
        room_id: str,
        session_file: Path,
        offset: Optional[int],
        seen: Optional[Set[str]] = None,
    ) -> int:
        offset = offset or 0
        seen = seen if seen is not None else self._terminal_projector.state(room_id).seen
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
            role, text = self._extract_codex_terminal_visible_message(record)
            if not text:
                continue
            key = self._codex_terminal_record_key(record, text)
            if key in seen:
                continue
            # See the Hermes bridge above: reserve before the awaited send to
            # avoid duplicate transcript messages during terminal shutdown.
            seen.add(key)
            await self._mirror_codex_terminal_record(room_id, role, text, record)
        return offset

    def get_terminal_spec(self, room=None):
        """Terminal mode: native codex TUI, resuming the chat-mode thread when
        we have one mapped for this room."""
        room_working_dir = self.working_dir
        if room is not None and getattr(room, "working_dir", None):
            room_working_dir = room.working_dir
        runtime = get_cli_runtime("codex")
        session_id = self.session_mappings.get(room.id) if room is not None else None
        cmd = list(runtime.build_terminal_command(LaunchContext(
            binary=self.codex_path,
            session_id=session_id,
            cwd=room_working_dir,
        )) or (self.codex_path,))
        if room is not None:
            if not session_id:
                self._terminal_pre_start_tids[room.id] = set(self._scan_codex_thread_ids())
        env = os.environ.copy()
        env.update(get_llm_env_vars(self.name, self.llm_config, scope="cli"))
        return {"cmd": cmd, "cwd": room_working_dir, "env": env}
    @property
    def status(self) -> str:
        if not os.path.exists(self.codex_path):
            return "not_installed"
        return "idle"

    def build_command(self, content: str, room_id: str, room) -> Optional[list]:
        # '-' reads the prompt from stdin. The registry preserves Codex's
        # create-only invocation form and its distinct native resume form.
        descriptor = get_cli_runtime("codex").prepare(
            LaunchContext(binary=self.codex_path, session_id=self.session_mappings.get(room_id))
        )
        return list(descriptor.argv)

    def build_runtime_context(self, content: str, room_id: str, room, cwd: str) -> LaunchContext:
        return LaunchContext(
            binary=self.codex_path,
            session_id=self.session_mappings.get(room_id),
            cwd=cwd,
        )

    def _ensure_codex_config_synced(self) -> None:
        try:
            from ahub.llm_config import get_llm_config_manager
            from ahub.cli_model_apply import apply_codex
            from ahub.cli_model_probe import probe_codex

            if not getattr(self, "llm_config", None):
                return
            config_name = str(self.llm_config).strip()
            if config_name.lower() in ("eden", "eden 官方内置大模型".lower()):
                return

            mgr = get_llm_config_manager()
            bound = mgr.get_config(config_name)
            if not bound:
                return

            probed = probe_codex(self)
            current_model = probed.get("model") if probed else None
            wanted_model = getattr(self, "model", None) or bound.model
            expected_target = f"{bound.provider}/{wanted_model}" if bound.provider else wanted_model

            if current_model != expected_target and current_model != wanted_model:
                apply_codex(wanted_model, provider=bound.provider, base_url=bound.base_url)
        except Exception as exc:
            print(f"[{self.name}] _ensure_codex_config_synced failed: {exc}", flush=True)

    def prepare_runtime_launch(
        self,
        content: str,
        room_id: str,
        room,
        cwd: str,
        env: Dict[str, str],
    ):
        self._ensure_codex_config_synced()
        return super().prepare_runtime_launch(content, room_id, room, cwd, env)

    def make_codec(self, room_id: str):
        return super().make_codec(room_id)


# ==============================================================================
# Alice Agent Integration
# ==============================================================================

from ahub.agent_adapters.alice import AliceAdapter

# Antigravity Agent Adapter
# ==============================================================================

from ahub.agent_adapters.cli_simple import (
    AntigravityAdapter,
    GeminiCLIAdapter,
    KratosAdapter,
)
