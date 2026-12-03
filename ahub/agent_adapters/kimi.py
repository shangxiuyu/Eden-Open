"""Moonshot Kimi Code CLI Agent adapter."""

from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from ahub.agent_runtime_helpers import get_llm_env_vars
from ahub.cli_agent_base import CLIAgentBase
from ahub.cli_runtime_registry import LaunchContext, get_cli_runtime
from ahub.core import Message, visible_text_from_runtime_prompt
from ahub.terminal_sync import TerminalTranscriptProjector


class KimiAdapter(CLIAgentBase):
    """Moonshot Kimi Code CLI: non-interactive `-p` mode with role-keyed
    stream-json output and per-room session resume.

    Two behaviours of `kimi -p` (v0.26) shape this adapter, both verified against
    the binary rather than the docs:

      - `-p` rejects `-y`/`--auto` ("Cannot combine --prompt with --yolo"), so
        prompt mode carries its own non-interactive approval policy and we pass
        neither.
      - `-S <id>` only *resumes*; an unknown id is a hard error ("Session ...
        not found"), so an id cannot be minted up front. kimi also never prints
        its session id, so the first turn runs id-less and the id is read back
        from kimi's own session store afterwards.

    If capture ever fails, the room simply keeps starting fresh sessions: replies
    still work, only cross-turn memory is lost.
    """

    env_scope = "cli"
    env_extra = {"TERM": "dumb"}
    writes_prompt = False         # prompt is a `-p` arg; stdin is just closed
    strip_ansi_stderr = True
    mapping_filename = "kimi_sessions.json"
    runtime_id = "kimi"
    use_runtime_launcher = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pre_turn_sids: set = set()
        self._terminal_pre_start_sids: Dict[str, Set[str]] = {}
        self._terminal_projector = TerminalTranscriptProjector()

    @property
    def kimi_bin(self) -> str:
        runtime = get_cli_runtime("kimi")
        resolution = runtime.resolve()
        return resolution.path or runtime.fallback_path() or runtime.bin

    @property
    def status(self) -> str:
        return "idle" if os.path.exists(self.kimi_bin) else "not_installed"

    @staticmethod
    def _sessions_root() -> str:
        home = os.environ.get("KIMI_CODE_HOME") or os.path.expanduser("~/.kimi-code")
        return os.path.join(home, "sessions")

    def _scan_session_ids(self) -> Dict[str, float]:
        """Existing kimi session ids -> mtime.

        Layout is `<home>/sessions/<workspaceId>/<sid>/state.json`; the workspace
        level is skipped so a room is matched by session id alone.
        """
        found: Dict[str, float] = {}
        root = self._sessions_root()
        if not os.path.isdir(root):
            return found
        try:
            for workspace in os.scandir(root):
                if not workspace.is_dir():
                    continue
                for session in os.scandir(workspace.path):
                    if session.is_dir():
                        try:
                            found[session.name] = session.stat().st_mtime
                        except OSError:
                            continue
        except OSError:
            pass
        return found

    def _wire_file_for_sid(self, sid: Optional[str]) -> Optional[Path]:
        if not sid:
            return None
        root = Path(self._sessions_root())
        if not root.is_dir():
            return None
        try:
            for workspace in root.iterdir():
                if not workspace.is_dir():
                    continue
                session_dir = workspace / sid
                wire_file = session_dir / "agents" / "main" / "wire.jsonl"
                if wire_file.exists():
                    return wire_file
        except OSError:
            return None
        return None

    def _new_terminal_session_id(self, room_id: str) -> Optional[str]:
        before = self._terminal_pre_start_sids.get(room_id, set())
        new = {
            sid: mtime
            for sid, mtime in self._scan_session_ids().items()
            if sid not in before
        }
        if not new:
            return None
        return max(new, key=new.get)

    def _resolve_terminal_wire_file_once(self, room_id: str) -> Optional[Path]:
        sid = self.session_mappings.get(room_id)
        wire_file = self._wire_file_for_sid(sid)
        if wire_file:
            return wire_file

        sid = self._new_terminal_session_id(room_id)
        if sid:
            self.set_session(room_id, sid)
            return self._wire_file_for_sid(sid)
        return None

    async def _wire_file_for_terminal_room(self, room_id: str) -> Optional[Path]:
        for _ in range(40):
            wire_file = self._resolve_terminal_wire_file_once(room_id)
            if wire_file:
                return wire_file
            await asyncio.sleep(0.25)
        return None

    @staticmethod
    def _kimi_text_from_blocks(value: Any) -> str:
        if isinstance(value, str):
            return value.strip()
        if not isinstance(value, list):
            return ""
        parts: List[str] = []
        for block in value:
            if isinstance(block, str) and block.strip():
                parts.append(block.strip())
                continue
            if not isinstance(block, dict):
                continue
            if block.get("type") not in ("text", "input_text"):
                continue
            text = block.get("text")
            if isinstance(text, str) and text.strip():
                parts.append(text.strip())
        return "\n".join(parts).strip()

    @staticmethod
    def _extract_terminal_visible_message(record: Dict[str, Any]) -> Tuple[str, str]:
        if not isinstance(record, dict):
            return "", ""

        if record.get("type") == "turn.prompt":
            return "user", KimiAdapter._kimi_text_from_blocks(record.get("input"))

        if record.get("type") != "context.append_loop_event":
            return "", ""
        event = record.get("event")
        if not isinstance(event, dict) or event.get("type") != "content.part":
            return "", ""
        part = event.get("part")
        if not isinstance(part, dict) or part.get("type") != "text":
            return "", ""
        text = part.get("text")
        return "assistant", text.strip() if isinstance(text, str) else ""

    @staticmethod
    def _terminal_record_key(record: Dict[str, Any], text: str) -> str:
        if isinstance(record, dict):
            event = record.get("event")
            if isinstance(event, dict):
                for key in ("uuid", "id", "messageId"):
                    value = event.get(key)
                    if value:
                        return str(value)
            for key in ("uuid", "id", "message_id", "time"):
                value = record.get(key)
                if value:
                    return f"{value}:{text}"
        return text

    async def start_terminal_sync(self, room) -> None:
        """Mirror Kimi TUI turns into chat from Kimi's structured wire log."""
        if room is None:
            return
        room_id = getattr(room, "id", None)
        if not room_id:
            return
        await self._terminal_projector.start(
            room_id,
            resolve_source=lambda _state: self._resolve_terminal_wire_file_once(room_id),
            prime=self._prime_terminal_transcript,
            drain=lambda wire_file, offset, seen: self._drain_terminal_transcript(
                room_id, wire_file, offset, seen
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )

    async def stop_terminal_sync(self, room_id: str) -> None:
        await self._terminal_projector.stop(
            room_id,
            resolve_source=lambda _state: self._resolve_terminal_wire_file_once(room_id),
            drain=lambda wire_file, offset, seen: self._drain_terminal_transcript(
                room_id, wire_file, offset, seen
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )
        self._terminal_pre_start_sids.pop(room_id, None)

    def _prime_terminal_transcript(self, wire_file: Path, seen: Set[str]) -> int:
        try:
            for raw in wire_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                try:
                    record = json.loads(raw)
                except Exception:
                    continue
                _role, text = self._extract_terminal_visible_message(record)
                if text:
                    seen.add(self._terminal_record_key(record, text))
        except Exception as exc:
            print(f"[{self.name}] Failed to prime Kimi terminal sync: {exc}", flush=True)
        return wire_file.stat().st_size if wire_file.exists() else 0

    async def _mirror_terminal_record(self, room_id: str, role: str, text: str, record: Dict[str, Any]) -> None:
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
        room = self.hub.get_room(room_id) if self.hub else None
        if not room:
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
        wire_file: Path,
        offset: Optional[int],
        seen: Set[str],
    ) -> int:
        offset = offset or 0
        if not wire_file.exists():
            return offset
        size = wire_file.stat().st_size
        if size < offset:
            offset = 0
        if size == offset:
            return offset
        with wire_file.open("r", encoding="utf-8", errors="ignore") as f:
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
            # Background sync and final drain may read the same record. Mark
            # it before awaiting the broadcast to make the projection idempotent.
            seen.add(key)
            await self._mirror_terminal_record(room_id, role, text, record)
        return offset

    def _bound_model(self) -> Optional[str]:
        """AHub-bound model, or None to let kimi use its own default_model.

        `-m` takes a kimi *alias* defined by login/`kimi provider`, not a raw
        vendor model name, so a wrong value fails the whole turn. Only pass one
        the user explicitly bound in AHub.
        """
        model = (getattr(self, "metadata", None) or {}).get("model")
        if not isinstance(model, str) or not model.strip():
            return None
        alias = model.strip()
        aliases = self._configured_model_aliases()
        if aliases and alias.lower() in aliases:
            return alias
        print(
            f"[{self.name}] Skipping Kimi model override '{alias}': not configured "
            "in ~/.kimi-code/config.toml; using Kimi Code default_model.",
            flush=True,
        )
        return None

    @staticmethod
    def _configured_model_aliases() -> set:
        home = os.environ.get("KIMI_CODE_HOME") or os.path.expanduser("~/.kimi-code")
        config_path = os.path.join(home, "config.toml")
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                text = f.read()
        except OSError:
            return set()
        aliases = set()
        for match in re.finditer(r'^\s*\[models\.(?:"([^"]+)"|([A-Za-z0-9_.-]+))\]\s*$', text, re.M):
            alias = match.group(1) or match.group(2)
            if alias:
                aliases.add(alias.lower())
        return aliases

    def _kimi_provider_type(self, provider: str, base_url: str) -> str:
        p = (provider or "").lower()
        base = (base_url or "").lower()
        if p in ("kimi", "moonshot") or "kimi.com" in base or "moonshot." in base:
            return "kimi"
        if p in ("anthropic", "claude"):
            return "anthropic"
        return "openai"

    def _eden_tier(self) -> Optional[str]:
        """The Eden tier this agent is bound to, or None when it is not."""
        from ahub.eden_gateway import is_eden_model

        model = (getattr(self, "metadata", None) or {}).get("model")
        if self.llm_config in ("Eden 官方内置大模型", "eden") or is_eden_model(model):
            return str(model or "eden-main")
        return None

    def _inject_eden_tier_env(self, env: dict, tier: str) -> dict:
        """Point Kimi Code at Eden's gateway through the KIMI_MODEL_* channel.

        This channel is the only one that reaches it: verified against the
        installed binary (0.42.0), which honours KIMI_MODEL_* with no login and
        no config.toml at all, and posts the tier name to `<base>/chat/completions`
        -- so the base carries the `/v1` the client expects to sit under. The
        gateway resolves the tier itself, which is why the tier, not a backend
        model name, is what goes in.
        """
        from ahub.local_backend import gateway_base_url

        env["KIMI_MODEL_NAME"] = tier
        env["KIMI_MODEL_API_KEY"] = "eden-token"
        env["KIMI_MODEL_BASE_URL"] = gateway_base_url()
        env["KIMI_MODEL_PROVIDER_TYPE"] = "openai"
        env.setdefault("KIMI_MODEL_MAX_CONTEXT_SIZE", "262144")
        env.setdefault("KIMI_MODEL_CAPABILITIES", "image_in,thinking")
        return env

    def _inject_kimi_model_env(self, env: dict) -> dict:
        """Let Kimi Code synthesize an in-memory model from AHub's LLM binding.

        Kimi Code does not read ordinary KIMI_API_KEY/MOONSHOT_API_KEY process
        variables for provider credentials. The explicit KIMI_MODEL_* channel is
        designed for this runtime-bound use case and avoids editing config.toml.
        """
        tier = self._eden_tier()
        if tier:
            return self._inject_eden_tier_env(env, tier)
        if not self.llm_config:
            return env
        try:
            from ahub.llm_config import get_llm_config
            cfg = get_llm_config(self.llm_config)
        except Exception:
            cfg = None
        if not cfg or not getattr(cfg, "api_key", None) or not getattr(cfg, "model", None):
            return env
        env["KIMI_MODEL_NAME"] = str(cfg.model)
        env["KIMI_MODEL_API_KEY"] = str(cfg.api_key)
        if getattr(cfg, "base_url", None):
            env["KIMI_MODEL_BASE_URL"] = str(cfg.base_url)
        env["KIMI_MODEL_PROVIDER_TYPE"] = self._kimi_provider_type(
            getattr(cfg, "provider", ""), getattr(cfg, "base_url", "")
        )
        env.setdefault("KIMI_MODEL_MAX_CONTEXT_SIZE", "262144")
        env.setdefault("KIMI_MODEL_CAPABILITIES", "image_in,thinking")
        return env

    def _build_env(self) -> dict:
        return self._inject_kimi_model_env(super()._build_env())

    def local_model_probe_env(self) -> Dict[str, str]:
        """The KIMI_MODEL_* values this adapter will launch the CLI with.

        Exposed for the model probe. An Eden switch for Kimi Code is carried by
        this environment and nothing else, so it is the only place that can say
        which model the CLI will really call -- reading config.toml instead
        would report the user's own model and make a switch that did land look
        like it failed.
        """
        try:
            return dict(self._inject_kimi_model_env({}))
        except Exception:
            return {}

    def build_command(self, content: str, room_id: str, room) -> Optional[list]:
        sid = self.session_mappings.get(room_id)
        if sid:
            self._pre_turn_sids = set()
        else:
            # First turn for this room: let kimi mint the session, and remember
            # what existed so `after_turn` can tell which one is new.
            self._pre_turn_sids = set(self._scan_session_ids())
        model = self._bound_model()
        descriptor = get_cli_runtime("kimi").prepare(
            LaunchContext(binary=self.kimi_bin, prompt=content, session_id=sid, model=model)
        )
        return list(descriptor.argv)

    def build_runtime_context(self, content: str, room_id: str, room, cwd: str) -> LaunchContext:
        sid = self.session_mappings.get(room_id)
        if sid:
            self._pre_turn_sids = set()
        else:
            self._pre_turn_sids = set(self._scan_session_ids())
        return LaunchContext(
            binary=self.kimi_bin,
            prompt=content,
            session_id=sid,
            model=self._bound_model(),
            cwd=cwd,
        )

    async def after_turn(self, room_id: str, returncode: int) -> None:
        if returncode != 0 or self.session_mappings.get(room_id):
            return
        new = {
            sid: mtime
            for sid, mtime in self._scan_session_ids().items()
            if sid not in self._pre_turn_sids
        }
        if not new:
            print(f"[{self.name}] No new kimi session found; {room_id} will start "
                  f"fresh next turn.", flush=True)
            return
        # Concurrent turns in other rooms could add more than one; newest wins.
        self.set_session(room_id, max(new, key=new.get))

    def make_codec(self, room_id: str):
        return super().make_codec(room_id)

    def get_terminal_spec(self, room=None):
        """Terminal mode: native kimi TUI, resuming this room's session once the
        chat has created one (otherwise a fresh TUI session)."""
        room_working_dir = self.working_dir
        if room is not None and getattr(room, "working_dir", None):
            room_working_dir = room.working_dir
        runtime = get_cli_runtime("kimi")
        session_id = self.session_mappings.get(room.id) if room is not None else None
        cmd = list(runtime.build_terminal_command(LaunchContext(
            binary=self.kimi_bin,
            session_id=session_id,
            cwd=room_working_dir,
        )) or (self.kimi_bin,))
        if room is not None:
            if not session_id:
                self._terminal_pre_start_sids[room.id] = set(self._scan_session_ids())
        env = os.environ.copy()
        env.update(get_llm_env_vars(self.name, self.llm_config, scope="cli"))
        env.update(self.env_extra)
        env = self._inject_kimi_model_env(env)
        return {"cmd": cmd, "cwd": room_working_dir, "env": env}
