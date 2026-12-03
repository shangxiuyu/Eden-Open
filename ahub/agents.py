import asyncio
import sys
import json
import os
import re
import socket
import subprocess
import time
import uuid
from datetime import datetime
from dataclasses import replace
from enum import Enum
from pathlib import Path
from typing import Optional, Dict, Any, List, Set, Tuple
from ahub.core import (
    Agent,
    Message,
    active_session_id,
    agent_last_session_id,
    attachment_text_note,
    contains_exact_mention,
    extract_mentions,
    favorite_text_note,
    prompt_text_with_runtime_context,
    quote_text_note,
    share_text_note,
    visible_text_from_runtime_prompt,
)
import aiohttp
import shlex
from ahub.runtime.process_runtime import ProcessRuntime, strip_ansi
from ahub.runtime.socket_runtime import SocketRuntime
from ahub.runtime.http_runtime import HttpRuntime
from ahub.runtime.base import BaseRuntime
from ahub.cli_codecs import RawStreamCodec, JsonContentCodec, CodexEventCodec, KimiStreamCodec
from ahub.cli_events import CliEvent, CliEventKind
from ahub.cli_turn_state import CliTurnState
from ahub.cli_resolver import gui_safe_env, missing_cli_message, resolve_cli
from ahub.cli_runtime_registry import LaunchContext, get_cli_runtime
from ahub.cli_runtime_engine import (
    ManagedRuntimeTransport,
    RuntimeLauncher,
    RuntimeSessionStore,
    builtin_parser_registry,
)
from ahub.workspace import get_default_workspace_dir, get_session_mapping_file
from ahub.terminal_sync import TerminalTranscriptProjector
from ahub.turn_response import TurnResponseTracker


from ahub.agent_runtime_helpers import (
    _send_runtime_input,
    external_prompt_text,
    get_llm_env_vars,
)
from ahub.cli_agent_base import CLIAgentBase
from ahub.agent_adapters.adam import AdamAdapter
from ahub.agent_adapters.alice import AliceAdapter
from ahub.agent_adapters.eve import EveAdapter
from ahub.agent_adapters.cli_simple import (
    AntigravityAdapter,
    GeminiCLIAdapter,
    KratosAdapter,
)
from ahub.agent_adapters.generic_agent import GenericAgentAdapter

# Note: strip_ansi is imported from .runtime.process_runtime


# ==============================================================================
# Base Agents
# ==============================================================================

# Shadow bridge (M1 Claude, M4 multi-site): which WebAgent sites can answer in
# group chats via a hidden Electron session (ahub-desktop/main.js
# SHADOW_SITES). Keyword match on name is name-based (not metadata.url) since
# that's populated reliably. keyword -> site id (must match a SHADOW_SITES
# key in main.js); add an entry here + a SHADOW_SITES entry there per site.
_SHADOW_SITES = {
    "claude": "claude",
    "chatgpt": "chatgpt",
    "deepseek": "deepseek",
    "gemini": "gemini",
    "kimi": "kimi",
    "月之暗面": "kimi",
    "通义": "qwen",
    "千问": "qwen",
    "qwen": "qwen",
    "元宝": "yuanbao",
    "yuanbao": "yuanbao",
    "豆包": "doubao",
    "doubao": "doubao",
    "小红书": "xiaohongshu",
    "点点": "xiaohongshu",
}
_SHADOW_EXCLUDE_KEYWORDS = ("code",)  # don't hijack claude-code / claude_wrapper CLI agents


class ShadowContextPolicy:
    """Build the text sent to a reused native web shadow session.

    The hidden official web chat remembers the turns we typed into it and its
    own replies, but it cannot see interleaved AHub group discussion. This
    policy keeps that bookkeeping independent from WebAgent's routing and image
    handling, so every shadow-capable web agent uses the same delta rule.
    """

    def __init__(self, agent: Agent):
        self.agent = agent
        self._last_forwarded_message_ids: Dict[str, str] = {}

    @staticmethod
    def raw_message_text(message: Message) -> str:
        metadata = message.metadata if isinstance(message.metadata, dict) else {}
        return metadata.get("raw_content") or message.content

    def mark_forwarded(self, room_id: str, message_id: str) -> None:
        if room_id and message_id:
            self._last_forwarded_message_ids[room_id] = message_id

    def _sender_label(self, room, msg: Message) -> str:
        if msg.sender_id == "WebUser":
            return "User"
        sender_agent = room.agents.get(msg.sender_id) if room else None
        if sender_agent:
            return sender_agent.name or msg.sender_id
        metadata = msg.metadata if isinstance(msg.metadata, dict) else {}
        return metadata.get("sender_name") or msg.sender_id

    def _last_known_index(self, room, history: List[Message]) -> int:
        for idx in range(len(history) - 1, -1, -1):
            if history[idx].sender_id == self.agent.id:
                return idx

        last_forwarded_id = self._last_forwarded_message_ids.get(room.id)
        if last_forwarded_id:
            for idx in range(len(history) - 1, -1, -1):
                if history[idx].id == last_forwarded_id:
                    return idx
        return -1

    def delta_text(self, room, message: Message) -> str:
        history = list(getattr(room, "history", None) or [])
        raw_text = self.raw_message_text(message)
        if not history:
            return raw_text

        start_index = self._last_known_index(room, history)
        if start_index < 0:
            return raw_text

        pending_turns = [
            msg for msg in history[start_index + 1:]
            if getattr(msg, "type", "chat") == "chat"
            and msg.sender_id != "ws-bridge"
            and msg.sender_id != self.agent.id
        ]
        if not pending_turns:
            return raw_text

        lines = [
            "以下是你上次在 Eden 群聊中可见发言之后发生的新增对话，请把它当作连续上下文，然后回答最后一条消息：",
            "",
        ]
        for msg in pending_turns[-20:]:
            label = self._sender_label(room, msg)
            content = self.raw_message_text(msg).strip()
            if content:
                lines.append(f"[{label}]: {content}")
        return "\n".join(lines).strip() or raw_text


class WebAgent(Agent):
    """An agent that represents a web page (like official Chatbots) displayed via iframe in the UI."""
    def __init__(self, name: str, agent_id: Optional[str] = None, avatar: str = "", description: str = "", url: str = ""):
        super().__init__(name, agent_id, avatar, description)
        self.type = 'web'
        self.metadata = {"url": url}
        # Room ids where this agent has actually opened a shadow session.
        # Only used to skip close_shadow() for rooms that never bridged.
        self._shadow_active_rooms: set = set()
        self._shadow_context = ShadowContextPolicy(self)

    def _shadow_site(self) -> Optional[str]:
        n = (self.name or "").lower()
        if any(x in n for x in _SHADOW_EXCLUDE_KEYWORDS):
            return None
        for keyword, site in _SHADOW_SITES.items():
            if keyword in n:
                return site
        return None

    def _is_explicitly_mentioned(self, content: str) -> bool:
        name = (self.name or "").lower()
        agent_id = (self.id or "").lower()
        if name and contains_exact_mention(content, name):
            return True
        mentions = extract_mentions(content)
        for mention in mentions:
            m = mention.lower()
            if m == name or m == agent_id:
                return True
        return False

    def _shadow_delta_text(self, room, message: Message) -> str:
        return self._shadow_context.delta_text(room, message)

    async def process(self, message: Message, is_streaming: bool = False):
        # Direct chats: the frontend renders the live site itself in an embedded
        # browser (WeChatLayout isOfficialAgent), so the backend stays silent.
        # Real multi-member group chats don't get that embedded view (excluded
        # by the same frontend check), so a shadow-capable web agent bridges
        # through the hidden Electron session instead of sitting mute forever.
        room = self.current_room
        active = [
            a for a in (room.agents.values() if room else [])
            if a.id != "ws-bridge" and a.name != "ws-bridge"
            and a.__class__.__name__ != "WebSocketBridgeAgent"
        ]
        site = self._shadow_site()
        explicitly_mentioned = self._is_explicitly_mentioned(message.content)
        if not room or not site or (len(active) <= 1 and not explicitly_mentioned):
            return
        # Unlike stateless CLI/API agents, the shadow session is a real logged-in
        # browser tab on the target site with its own native chat memory — the
        # site itself already remembers every prior round. Re-sending the full
        # group-context banner + replayed history (core.py's group dispatch
        # builds this for every cognitive agent) on *every* turn is therefore
        # both redundant and, empirically, actively harmful: the banner grows
        # with room history each round, and on 点点 specifically a long enough
        # injected text makes its Enter-to-submit action silently stop firing
        # (confirmed live: round 1 at ~150 chars submits fine, round 2 at
        # ~1000+ chars fails 6/6 retries, so the reply never comes back).
        # main.js's shadowAsk() knows definitively whether this round's browser
        # window/session is brand new (freshly (re)created, no memory yet) or a
        # reused one (has memory of every prior round) — that's ground truth,
        # not something worth guessing at from here. So we hand over both texts
        # and let main.js pick: the full banner for a fresh window, or just the
        # raw new message for a reused one.
        full_text = message.content
        delta_text = self._shadow_delta_text(room, message)
        from ahub.shadow_bridge import ask_shadow, ShadowBridgeError
        try:
            result = await ask_shadow(room.id, site, full_text, delta_text)
        except ShadowBridgeError as e:
            print(f"[{self.name}] shadow bridge failed: {e}", flush=True)
            await self.send(str(e))
            return
        answer = str(result.get("answer") or "").strip()
        self._shadow_context.mark_forwarded(room.id, message.id)
        attachments = []
        image_files = []
        for index, image in enumerate(result.get("images") or []):
            match = re.match(r"^data:(image/[a-zA-Z0-9.+-]+);base64,([A-Za-z0-9+/=]+)$", str(image or ""))
            if not match:
                continue
            mime, payload = match.groups()
            ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}.get(mime, "png")
            image_files.append({
                "name": f"{site}-image-{index + 1}.{ext}",
                "type": mime,
                "content": payload,
                "encoding": "base64",
            })
        if image_files:
            upload_error = False
            try:
                from ahub.services.uploads import save_uploaded_files
                attachments = await save_uploaded_files(
                    room.id,
                    image_files,
                    getattr(room, "owner_user_id", None),
                    strict=True,
                )
            except Exception as e:
                upload_error = True
                print(f"[{self.name}] shadow image save failed: {e}", flush=True)
        else:
            upload_error = False
        if not answer and attachments:
            answer = "已生成图片"
        elif upload_error:
            answer = (
                f"{answer}\n（图片已生成，但附件保存失败，请重试）"
                if answer else "图片已生成，但附件保存失败，请重试"
            )
        if not answer:
            print(f"[{self.name}] shadow returned no text or image", flush=True)
            return
        self._shadow_active_rooms.add(room.id)
        await self.send(answer, metadata={"attachments": attachments} if attachments else None)

    async def close_session(self, session_id: str):
        # Room deleted: called by server.py's delete_session handler (it already
        # calls close_session on every agent that defines one). Without this the
        # hidden claude.ai BrowserWindow for that room (ahub-desktop/main.js
        # shadowSessions) would leak forever — nothing else ever tells Electron
        # a room is gone.
        if session_id not in self._shadow_active_rooms:
            return
        self._shadow_active_rooms.discard(session_id)
        from ahub.shadow_bridge import close_shadow
        try:
            await close_shadow(session_id)
        except Exception as e:
            print(f"[{self.name}] shadow close_session failed: {e}", flush=True)


class EchoAgent(Agent):
    """A simple agent that echoes back messages."""
    def __init__(self, name: str, agent_id: Optional[str] = None, avatar: str = "", description: str = ""):
        super().__init__(name, agent_id, avatar, description)

    async def process(self, message: Message, is_streaming: bool = False):
        if message.sender_id == self.id:
            return
        response = f"Echo: {message.content}"
        await asyncio.sleep(0.5)
        await self.send(response)


class MCPAgent(Agent):
    """A standalone agent backed by one MCP server."""

    def __init__(self, name: str, spec: Dict[str, Any], agent_id: Optional[str] = None, avatar: str = "", description: str = ""):
        super().__init__(name, agent_id, avatar or "🔌", description or "MCP 工具 Agent")
        self.type = "mcp"
        self.spec = dict(spec)
        self.metadata = {
            "transport": "http" if self.spec.get("url") else "stdio",
            "mcp": {k: v for k, v in self.spec.items() if k not in ("env", "headers")},
        }

    async def _tools(self) -> List[Dict[str, Any]]:
        from .mcp_client import discover_tools
        return await discover_tools(self.spec)

    async def process(self, message: Message, is_streaming: bool = False):
        if message.sender_id == self.id:
            return

        try:
            tools = await self._tools()
        except Exception as e:
            await self.send(f"MCP Agent 连接失败：{e}")
            return

        if not tools:
            await self.send("这个 MCP Agent 暂时没有发现可用工具。")
            return

        content = (message.content or "").strip()
        parsed = None
        if content.startswith("{"):
            try:
                parsed = json.loads(content)
            except Exception:
                parsed = None

        if isinstance(parsed, dict) and parsed.get("tool"):
            tool_name = str(parsed.get("tool"))
            arguments = parsed.get("arguments") if isinstance(parsed.get("arguments"), dict) else {}
            if tool_name not in {t.get("name") for t in tools}:
                await self.send(f"未找到工具：{tool_name}")
                return
            from .mcp_client import call_tool
            result = await call_tool(self.spec, tool_name, arguments)
            await self.send(result)
            return

        if len(tools) == 1:
            tool = tools[0]
            schema = tool.get("inputSchema") or {}
            props = schema.get("properties") if isinstance(schema, dict) else {}
            required = schema.get("required") if isinstance(schema, dict) else []
            if not props and not required:
                from .mcp_client import call_tool
                result = await call_tool(self.spec, tool["name"], {})
                await self.send(result)
                return

        names = "、".join(t.get("name", "") for t in tools if t.get("name"))
        await self.send(
            "这是一个 MCP 工具 Agent。可用工具："
            f"{names}\n\n"
            "要调用工具，请发送 JSON，例如：\n"
            '{"tool":"工具名","arguments":{}}'
        )


from ahub.agent_adapters.transport import (
    GatewayAgent,
    RestAdapter,
    ReverseProxyAdapter,
    StdioAdapter,
    UniversalAgent,
)


class OpenCodeAdapter(Agent):
    """Adapter for OpenCode-protocol agents (serve mode + REST/SSE).

    Also covers OpenCode forks that keep the same server protocol —
    parameterize `binary`/`fallback_bin`.
    """
    def __init__(self, name: str, api_base_url: str, command: Optional[str] = None,
                 cwd: Optional[str] = None, agent_id: Optional[str] = None,
                 llm_config: Optional[str] = None,
                 avatar: str = "", description: str = "",
                 binary: str = "opencode",
                 fallback_bin: str = "~/.opencode/bin/opencode",
        terminal_dark_only: bool = False):
        super().__init__(name, agent_id, avatar, description)
        self.type = binary
        self.supports_moment_invites = True
        self.api_base_url = api_base_url.rstrip("/")
        self.command = command
        self.cwd = cwd
        self.llm_config = llm_config
        self.binary = binary
        self.fallback_bin = os.path.expanduser(fallback_bin)
        self.metadata = {"cliRuntime": self._runtime_definition().public_metadata()}
        # TUIs with an immature light palette (e.g. MiMo: dark-first brand
        # design, unreadable light mode) render in a dark terminal regardless
        # of the app theme.
        self.terminal_dark_only = terminal_dark_only
        self.session = None
        self.real_session_id = None
        self.session_mappings: Dict[str, str] = {}
        self.mapping_file = get_session_mapping_file(f"{self.binary}_sessions.json", legacy_dir=self.cwd or os.getcwd())
        self.session_store = RuntimeSessionStore(
            self.mapping_file,
            runtime_id=self.binary,
            legacy_flat=True,
        )
        self.session_mappings = self.session_store.room_mappings()
        self.sse_task = None
        self.is_running = False
        self._process = None
        self._runtime_source = "stopped"
        self._runtime_warning = None
        self._last_resolution = None
        self._startup_api_base_url = self.api_base_url
        self._managed_port = None
        # Process-group id of the serve process we spawned. The CLI wrappers
        # (`node .../opencode serve`) fork the real listener as a child, so the
        # listening pid is not enough to reap the pair once `_process` is gone.
        self._managed_group_pid: Optional[int] = None
        # Streaming state for the current turn.
        self._response_accumulator = None
        self._parts = {}          # partID -> {"type", "text", "messageID"}
        self._part_order = []     # partIDs in arrival order
        self._msg_roles = {}      # messageID -> role ("user"/"assistant")
        self._current_response_msg_id = None
        self._current_session_id = None
        self._last_session_error = None
        self._cancelled_session_ids = set()
        self._terminal_pre_start_sessions: Dict[str, Set[str]] = {}
        self._terminal_sync_cwds: Dict[str, str] = {}
        self._terminal_projector = TerminalTranscriptProjector()
        self._managed_transport = ManagedRuntimeTransport(
            stop_listener=self._stop_managed_listener,
        )

    def _runtime_definition(self):
        """Return the declared runtime for OpenCode-compatible agents.

        Forks share the serve/SSE transport but may have independent detection,
        session, MCP, and diagnostics profiles. Keep custom forks compatible by
        deriving a private definition only when no registered runtime exists.
        """
        try:
            return get_cli_runtime(self.binary)
        except KeyError:
            definition = get_cli_runtime("opencode")
        return replace(
            definition,
            id=self.binary,
            display_name=self.name,
            bin=self.binary,
            fallback_bins=(),
            fallback_paths=(self.fallback_bin,),
        )

    def _load_session_mappings(self) -> Dict[str, str]:
        try:
            with open(self.mapping_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items() if k and v}
        except Exception:
            pass
        return {}

    def _save_session_mappings(self) -> None:
        if self.session_store is not None:
            self.session_store.replace_room_mappings(self.session_mappings)
            return
        try:
            os.makedirs(os.path.dirname(self.mapping_file), exist_ok=True)
            with open(self.mapping_file, "w", encoding="utf-8") as f:
                json.dump(self.session_mappings, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[{self.name}] Error saving session mappings: {e}", flush=True)

    def _set_room_session(self, room_id: str, session_id: str) -> None:
        self.session_mappings[room_id] = session_id
        self.real_session_id = session_id
        self._terminal_projector.bind_source(room_id, session_id)
        self._save_session_mappings()
        print(f"[{self.name}] Bound Eden room {room_id} to {self.binary} session {session_id}", flush=True)

    async def _create_room_session(self, room_id: str) -> Optional[str]:
        if not self.session:
            return None
        try:
            async with self.session.post(f"{self.api_base_url}/session", json={}) as res:
                if res.status in (200, 201):
                    body = await res.json()
                    sid = body.get("id")
                    if sid:
                        self._set_room_session(room_id, str(sid))
                        return str(sid)
                print(f"[{self.name}] Failed to create {self.binary} session for {room_id}: HTTP {res.status}", flush=True)
        except Exception as e:
            print(f"[{self.name}] Failed to create {self.binary} session for {room_id}: {e}", flush=True)
        return None

    async def _ensure_room_session(self, room_id: str) -> Optional[str]:
        sid = self.session_mappings.get(room_id)
        if sid:
            self.real_session_id = sid
            self._terminal_projector.bind_source(room_id, sid)
            return sid
        return await self._create_room_session(room_id)

    def _forget_room_session(self, room_id: str, session_id: Optional[str] = None) -> None:
        current = self.session_mappings.get(room_id)
        if current and (session_id is None or current == session_id):
            self.session_mappings.pop(room_id, None)
            self._save_session_mappings()
        if self.real_session_id == current:
            self.real_session_id = None
        self._terminal_projector.clear_source(room_id, current)

    @property
    def port(self) -> int:
        from urllib.parse import urlparse
        return urlparse(self.api_base_url).port or 4096

    def _is_loopback_url(self) -> bool:
        from urllib.parse import urlparse
        host = urlparse(self.api_base_url).hostname
        return host in (None, "", "localhost", "127.0.0.1", "::1")

    def _api_base_with_port(self, port: int) -> str:
        from urllib.parse import urlparse, urlunparse
        parsed = urlparse(self.api_base_url)
        host = parsed.hostname or "127.0.0.1"
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        netloc = f"{host}:{port}"
        return urlunparse((parsed.scheme or "http", netloc, parsed.path, "", "", ""))

    def _port_is_open(self, port: Optional[int] = None) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", port or self.port), timeout=0.2):
                return True
        except OSError:
            return False

    def _find_free_port(self) -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])

    def _listening_pids_for_port(self, port: int) -> List[int]:
        from ahub.security import require_capability
        require_capability("local_process")
        import subprocess
        lsof_bin = "/usr/sbin/lsof" if os.path.exists("/usr/sbin/lsof") else "lsof"
        try:
            proc = subprocess.run(
                [lsof_bin, "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=2,
                check=False,
            )
        except Exception:
            return []
        pids = []
        for line in proc.stdout.splitlines():
            try:
                pids.append(int(line.strip()))
            except ValueError:
                pass
        return pids

    async def _reap_managed_group(self) -> None:
        """Kill the serve process group this adapter spawned.

        The launcher starts the CLI with ``start_new_session``, so the pid it
        returns is also the process-group id and a single ``killpg`` reaches
        both the wrapper and the listener that wrapper forked. Reaping by
        listening pid alone leaves the wrapper behind, and that wrapper is what
        keeps the port bound after the listener is gone.

        ``killpg(pgid, 0)`` is the existence probe rather than ``getpgid``: once
        the wrapper exits, its pid is gone but the group still holds the
        listener, and ``getpgid`` would report nothing to do.
        """
        group = self._managed_group_pid
        self._managed_group_pid = None
        if not group:
            return
        try:
            os.killpg(group, 0)
        except OSError:
            return
        for sig in (15, 9):
            try:
                os.killpg(group, sig)
            except OSError as e:
                print(f"[{self.name}] Failed to signal managed group {group}: {e}")
                return
            for _ in range(10):
                await asyncio.sleep(0.05)
                try:
                    os.killpg(group, 0)
                except OSError:
                    return

    async def _stop_managed_listener(self):
        await self._reap_managed_group()
        if not self._managed_port:
            return
        if not self._port_is_open(self._managed_port):
            self._managed_port = None
            return
        for pid in self._listening_pids_for_port(self._managed_port):
            try:
                os.kill(pid, 15)
            except ProcessLookupError:
                pass
            except Exception as e:
                print(f"[{self.name}] Failed to terminate managed listener {pid}: {e}")
        for _ in range(20):
            if not self._port_is_open(self._managed_port):
                break
            await asyncio.sleep(0.1)
        if self._port_is_open(self._managed_port):
            for pid in self._listening_pids_for_port(self._managed_port):
                try:
                    os.kill(pid, 9)
                except ProcessLookupError:
                    pass
                except Exception as e:
                    print(f"[{self.name}] Failed to kill managed listener {pid}: {e}")
        self._managed_port = None

    @property
    def runtime_source(self) -> str:
        return self._runtime_source

    @property
    def runtime_warning(self) -> Optional[str]:
        return self._runtime_warning

    def resolve_binary(self) -> Optional[str]:
        """Locate the CLI binary, repairing GUI-launched PATH when possible."""
        if self.binary == "opencode":
            resolution = get_cli_runtime("opencode").resolve()
            self._last_resolution = resolution
            if resolution.warning:
                self._runtime_warning = resolution.warning
                print(f"[{self.name}] {resolution.warning}", flush=True)
            return resolution.path
        env_name = f"AHUB_{re.sub(r'[^A-Za-z0-9]+', '_', self.binary).upper()}_BIN"
        resolution = resolve_cli(
            self.binary,
            configured_path=None,
            env_var=env_name,
            fallback_paths=(self.fallback_bin,),
        )
        self._last_resolution = resolution
        if resolution.warning:
            self._runtime_warning = resolution.warning
            print(f"[{self.name}] {resolution.warning}", flush=True)
        return resolution.path

    def _opencode_db_path(self) -> Optional[Path]:
        data_home = Path(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"))
        candidates = []
        candidates.extend([
            data_home / self.binary / f"{self.binary}.db",
            data_home / self.binary / "opencode.db",
        ])
        if self.binary != "opencode":
            candidates.extend([
                data_home / "opencode" / "opencode.db",
                data_home / "opencode" / f"{self.binary}.db",
            ])
        for path in candidates:
            if path.exists():
                return path
        return None

    def _open_opencode_db(self):
        db_path = self._opencode_db_path()
        if not db_path:
            return None
        import sqlite3
        return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.0)

    def _scan_opencode_sessions(self, cwd: Optional[str]) -> Dict[str, int]:
        conn = self._open_opencode_db()
        if not conn:
            return {}
        try:
            if cwd:
                rows = conn.execute(
                    "select id, time_updated from session where directory = ? order by time_updated",
                    (cwd,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "select id, time_updated from session order by time_updated",
                ).fetchall()
            return {str(row[0]): int(row[1] or 0) for row in rows}
        except Exception as e:
            print(f"[{self.name}] OpenCode session scan failed: {e}", flush=True)
            return {}
        finally:
            conn.close()

    def _resolve_terminal_opencode_session_once(self, room_id: str) -> Optional[str]:
        sid = self._terminal_projector.source(room_id)
        if sid:
            return sid
        before = self._terminal_pre_start_sessions.get(room_id, set())
        cwd = self._terminal_sync_cwds.get(room_id) or self.cwd
        new = {
            sid: updated
            for sid, updated in self._scan_opencode_sessions(cwd).items()
            if sid not in before
        }
        if not new:
            return None
        sid = max(new, key=new.get)
        self._terminal_projector.bind_source(room_id, sid)
        print(f"[{self.name}] Captured OpenCode terminal session for {room_id}: {sid}", flush=True)
        return sid

    @staticmethod
    def _opencode_record_key(part_id: str, text: str) -> str:
        return part_id or text

    @staticmethod
    def _extract_opencode_part(role: str, part_data: str) -> Tuple[str, str]:
        if role not in ("user", "assistant"):
            return "", ""
        try:
            data = json.loads(part_data)
        except Exception:
            return "", ""
        if not isinstance(data, dict) or data.get("type") != "text":
            return "", ""
        text = data.get("text")
        return role, text.strip() if isinstance(text, str) else ""

    def _opencode_terminal_parts_after(self, session_id: str, cursor: Tuple[int, str]) -> List[Tuple[str, str, int, str, str]]:
        conn = self._open_opencode_db()
        if not conn:
            return []
        last_time, last_id = cursor
        try:
            return [
                (str(row[0]), str(row[1]), int(row[2] or 0), str(row[3]), str(row[4]))
                for row in conn.execute(
                    """
                    select p.id, p.message_id, p.time_created, p.data, m.data
                    from part p
                    join message m on m.id = p.message_id
                    where p.session_id = ?
                      and (p.time_created > ? or (p.time_created = ? and p.id > ?))
                    order by p.time_created, p.id
                    """,
                    (session_id, last_time, last_time, last_id),
                ).fetchall()
            ]
        except Exception as e:
            print(f"[{self.name}] OpenCode transcript query failed: {e}", flush=True)
            return []
        finally:
            conn.close()

    async def start_terminal_sync(self, room) -> None:
        """Mirror OpenCode TUI turns into chat from its SQLite transcript."""
        if room is None:
            return
        room_id = getattr(room, "id", None)
        if not room_id:
            return
        room_working_dir = getattr(room, "working_dir", None) or self.cwd or get_default_workspace_dir()
        self._terminal_sync_cwds[room_id] = room_working_dir
        await self._terminal_projector.start(
            room_id,
            resolve_source=lambda _state: self._resolve_terminal_opencode_session_once(room_id),
            prime=self._prime_opencode_terminal_transcript,
            drain=lambda sid, cursor, seen: self._drain_opencode_terminal_transcript(
                room_id, sid, cursor, seen
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )

    async def stop_terminal_sync(self, room_id: str) -> None:
        await self._terminal_projector.stop(
            room_id,
            resolve_source=lambda _state: self._resolve_terminal_opencode_session_once(room_id),
            drain=lambda sid, cursor, seen: self._drain_opencode_terminal_transcript(
                room_id, sid, cursor, seen
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )
        self._terminal_pre_start_sessions.pop(room_id, None)
        self._terminal_sync_cwds.pop(room_id, None)

    def _prime_opencode_terminal_transcript(
        self, session_id: str, seen: Set[str]
    ) -> Tuple[int, str]:
        """Skip history when attaching to an already existing TUI session."""
        cursor = (0, "")
        for part_id, _message_id, created, part_data, message_data in self._opencode_terminal_parts_after(session_id, cursor):
            try:
                role = json.loads(message_data).get("role")
            except Exception:
                role = ""
            _role, text = self._extract_opencode_part(role, part_data)
            if text:
                seen.add(self._opencode_record_key(part_id, text))
            cursor = (created, part_id)
        return cursor

    async def _mirror_opencode_terminal_record(self, room_id: str, role: str, text: str, part_id: str) -> None:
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
            id=self._opencode_record_key(part_id, text),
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

    async def _drain_opencode_terminal_transcript(
        self,
        room_id: str,
        session_id: str,
        cursor: Optional[Tuple[int, str]],
        seen: Set[str],
    ) -> Tuple[int, str]:
        cursor = cursor or (0, "")
        for part_id, _message_id, created, part_data, message_data in self._opencode_terminal_parts_after(session_id, cursor):
            cursor = (created, part_id)
            try:
                role = json.loads(message_data).get("role")
            except Exception:
                continue
            role, text = self._extract_opencode_part(role, part_data)
            if not text:
                continue
            key = self._opencode_record_key(part_id, text)
            if key in seen:
                continue
            await self._mirror_opencode_terminal_record(room_id, role, text, part_id)
            seen.add(key)
        return cursor

    def get_terminal_spec(self, room=None):
        """Terminal mode: native opencode TUI in the room working dir.
        Sessions live in the serve-mode server, the TUI runs standalone — no
        cross-process resume, so the terminal starts its own conversation."""
        bin_path = self.resolve_binary()
        if not bin_path:
            return None
        room_working_dir = self.cwd or get_default_workspace_dir()
        if room is not None and getattr(room, "working_dir", None):
            room_working_dir = room.working_dir
        if room is not None and getattr(room, "id", None):
            self._terminal_sync_cwds[room.id] = room_working_dir
            # OpenCode's standalone TUI creates its own native conversation.
            # Do not let a prior chat-mode REST session masquerade as that
            # terminal source; capture only sessions created after PTY launch.
            self._terminal_projector.clear_source(room.id)
            self._terminal_pre_start_sessions[room.id] = set(
                self._scan_opencode_sessions(room_working_dir).keys()
            )
        env = gui_safe_env()
        env.update(get_llm_env_vars(self.name, self.llm_config, scope="cli"))
        command = self._runtime_definition().build_terminal_command(
            LaunchContext(binary=bin_path, cwd=room_working_dir)
        ) or (bin_path,)
        return {"cmd": list(command), "cwd": room_working_dir, "env": env}

    def _effective_command(self) -> Optional[str]:
        if self.command:
            return self.command
        # Resolved lazily so a fresh install works without restarting AHub.
        bin_path = self.resolve_binary()
        if bin_path:
            return f"{shlex.quote(bin_path)} serve --port {self.port}"
        return None

    def _ensure_mcp_projected(self) -> None:
        """Project the declared MCP policy before the managed server starts.

        The OpenCode/MiMo server reads its MCP configuration at startup. Doing
        this before spawning keeps chat and terminal mode on the same tool
        surface and avoids a per-turn configuration race.
        """
        try:
            provider = self._runtime_definition().mcp_policy.provider
            if not provider:
                return
            from ahub.mcp_registry import get_mcp_registry
            get_mcp_registry().project_into_provider(provider, self.name)
        except Exception as exc:
            print(f"[{self.name}] MCP projection skipped: {exc}", flush=True)

    @property
    def status(self) -> str:
        if not self.resolve_binary():
            return "not_installed"

        if self._port_is_open():
            return "idle"
        return "stopped"

    async def start(self):
        if self.is_running:
            return
        from ahub.security import require_capability
        require_capability("local_process")
        self._runtime_warning = None
        self._runtime_source = "starting"
        self._ensure_mcp_projected()

        # 工作目录不存在时 spawn 只会抛一句无主语的 [Errno 2]，看不出是目录的问题。
        # 提前拦下并指名道姓，否则每个 CLI agent 都会以各自的方式误报（连不上/超时）。
        if self.cwd and not os.path.isdir(self.cwd):
            self._runtime_warning = (
                f"❌ **工作目录不存在**\n\n"
                f"`{self.cwd}`\n\n"
                f"该目录是当前聊天室的工作目录，请在聊天室设置里改成一个已存在的目录，"
                f"或清空该设置以使用默认目录。"
            )
            print(f"[{self.name}] {self._runtime_warning}", flush=True)
            self._runtime_source = "stopped"
            return

        # 1. Start subprocess if a command is configured or the binary resolves
        launch_cmd = self._effective_command()
        port_was_open = self._port_is_open()
        if launch_cmd and port_was_open:
            if self.llm_config and not self.command and self._is_loopback_url():
                old_port = self.port
                new_port = self._find_free_port()
                self.api_base_url = self._api_base_with_port(new_port)
                self._managed_port = new_port
                launch_cmd = self._effective_command()
                self._runtime_warning = (
                    f"端口 {old_port} 已有外部 {self.binary} 服务，"
                    f"AHub 已改用 {new_port} 启动独立实例以应用模型配置。"
                )
                print(f"[{self.name}] {self._runtime_warning}")
            else:
                self._runtime_source = "external"
                self._runtime_warning = (
                    f"端口 {self.port} 已有外部服务，AHub 将连接该服务；"
                    "当前页面绑定的模型配置可能不会对这个外部进程生效。"
                )
                print(f"[{self.name}] {self._runtime_warning}")
                launch_cmd = None

        if launch_cmd:
            try:
                # Inherit environment variables and inject LLM keys!
                env = gui_safe_env()
                llm_name = self.llm_config
                if not llm_name:
                    # Fallback to the default LLM config in LLM Config Manager
                    try:
                        from ahub.llm_config import get_llm_config_manager
                        default_config = get_llm_config_manager().get_config(None)
                        if default_config:
                            llm_name = default_config.name
                    except Exception:
                        pass
                
                env.update(get_llm_env_vars(self.name, llm_name, scope="cli"))
                env["PYTHONUNBUFFERED"] = "1"
                if not self.command:
                    bin_path = self.resolve_binary()
                    definition = self._runtime_definition()
                    prepared = RuntimeLauncher().prepare(
                        definition,
                        LaunchContext(
                            binary=bin_path or definition.bin,
                            cwd=self.cwd,
                            extra_args=("--port", str(self.port)),
                        ),
                        configured_path=bin_path,
                        env=env,
                    )
                    start_result = await self._managed_transport.start(
                        prepared=prepared,
                        startup_delay_s=5,
                    )
                    self._process = start_result.process
                    launch_cmd = start_result.command
                else:
                    # User-supplied legacy commands may contain shell syntax;
                    # preserve that compatibility path while the built-in
                    # runtime uses the argv-safe launcher above.
                    start_result = await self._managed_transport.start(
                        legacy_shell_command=launch_cmd,
                        env=env,
                        cwd=self.cwd,
                        startup_delay_s=5,
                    )
                    self._process = start_result.process
                    launch_cmd = start_result.command
                # Capture the group before the early-exit branch drops the
                # handle: a wrapper that dies on startup leaves its listener
                # running, and the group is the only way left to reach it.
                spawned = start_result.process
                self._managed_group_pid = spawned.pid if spawned is not None else None
                print(f"[{self.name}] Started subprocess with injected environment keys: {launch_cmd}")
                if self._process and self._process.returncode is not None:
                    stderr_text = start_result.early_exit_stderr
                    print(f"[{self.name}] Subprocess exited early with code {self._process.returncode}")
                    self._runtime_warning = (
                        f"❌ **{self.binary} 服务启动后立即退出**\n\n"
                        f"命令：`{launch_cmd}`\n"
                        f"退出码：`{self._process.returncode}`"
                    )
                    if stderr_text:
                        self._runtime_warning += f"\n\n**错误输出**：\n```\n{stderr_text[-2000:]}\n```"
                    self._process = None
                if self._managed_port is None:
                    self._managed_port = self.port
            except Exception as e:
                print(f"[{self.name}] Failed to start subprocess: {e}")
        elif not port_was_open:
            resolution = self._last_resolution or resolve_cli(
                self.binary,
                env_var=f"AHUB_{re.sub(r'[^A-Za-z0-9]+', '_', self.binary).upper()}_BIN",
                fallback_paths=(self.fallback_bin,),
            )
            self._last_resolution = resolution
            self._runtime_warning = missing_cli_message(self.binary, resolution)
            print(f"[{self.name}] {self._runtime_warning}", flush=True)

        # 2. Establish HTTP Session
        self.session = aiohttp.ClientSession()

        # 3. Connect to SSE. Real OpenCode/MiMo sessions are created lazily per
        # Eden room in process(), so unrelated rooms do not share one native chat.
        if self._port_is_open():
            self.is_running = True
            if self._process:
                self._runtime_source = "managed"
            elif self._runtime_source != "external":
                self._runtime_source = "external"
            self.sse_task = asyncio.create_task(self._listen_sse())
        else:
            self.is_running = False
            if self.session:
                await self.session.close()
                self.session = None
            await self._managed_transport.stop()
            self._process = None
            self._runtime_source = "stopped"

    def _rebuild_streams(self) -> tuple:
        """Assemble the visible answer and the reasoning track from per-part
        buffers. OpenCode/MiMo emit `text` parts (the answer) and `reasoning`
        parts (chain-of-thought) interleaved in time — they must NOT share a
        buffer or the thinking tokens splice into the answer. Only assistant
        parts count (a `text` part also exists for the echoed user message)."""
        content_chunks, reasoning_chunks = [], []
        for pid in self._part_order:
            part = self._parts.get(pid, {})
            if self._msg_roles.get(part.get("messageID")) != "assistant":
                continue
            if part.get("type") == "text":
                content_chunks.append(part.get("text", ""))
            elif part.get("type") == "reasoning":
                reasoning_chunks.append(part.get("text", ""))
        return "".join(content_chunks), "".join(reasoning_chunks)

    def _touch_part(self, pid: str, ptype: Optional[str] = None, message_id: Optional[str] = None):
        if pid not in self._parts:
            self._parts[pid] = {"type": ptype, "text": "", "messageID": message_id}
            self._part_order.append(pid)
        else:
            if ptype:
                self._parts[pid]["type"] = ptype
            if message_id:
                self._parts[pid]["messageID"] = message_id
        return self._parts[pid]

    def _format_session_error(self, props: Dict[str, Any]) -> str:
        err = props.get("error") or props.get("data") or props
        if isinstance(err, dict) and isinstance(err.get("error"), dict):
            err = err["error"]
        
        detail = ""
        code = "error"
        if isinstance(err, dict):
            code = str(err.get("type") or err.get("code") or err.get("name") or "error")
            data_field = err.get("data")
            if isinstance(data_field, dict):
                detail = str(data_field.get("message") or data_field.get("responseBody") or "")
                if not detail and data_field.get("statusCode"):
                    detail = f"HTTP {data_field.get('statusCode')}"
            if not detail:
                detail = str(err.get("message") or err.get("responseBody") or "").strip()
        else:
            code = "error"
            detail = str(err or "").strip()
            
        lower = f"{code} {detail}".lower()
        if "insufficient balance" in lower or "402" in lower:
            title = f"{self.name} 底层模型服务商余额不足"
            advice = "当前选用的底层模型服务商（如 DeepSeek）账户余额不足（402 Insufficient Balance）。请为该服务商充值，或在右上角切换为其他可用模型（如 MiMo-v2.5-free 或 MiniMax）。"
        elif "invalid api key" in lower or "authentication" in lower or "401" in lower:
            title = f"{self.name} 模型认证失败：API Key 无效或已过期"
            advice = "请检查 AHub 模型配置中当前绑定供应商的 API Key，或切回其他可用模型。"
        else:
            title = f"{self.name} 模型调用失败"
            advice = f"请检查 {self.name} 日志或当前模型供应商配置。"
        msg = f"❌ **{title}**\n\n错误类型：`{code}`"
        if detail:
            msg += f"\n\n错误详情：\n```\n{detail[-2000:]}\n```"
        msg += f"\n\n{advice}"
        return msg

    async def _listen_sse(self):
        sse_url = f"{self.api_base_url}/event"
        opencode_parser = builtin_parser_registry().get("opencode")()
        while self.is_running:
            try:
                if not self.session or self.session.closed:
                    self.session = aiohttp.ClientSession()
                async with self.session.get(sse_url) as sse_response:
                    async for line in sse_response.content:
                        if not self.is_running:
                            break
                        line_str = line.decode('utf-8').strip()
                        if not line_str or not line_str.startswith('data: '):
                            continue
                        try:
                            data_str = line_str[6:]
                            event = json.loads(data_str)

                            record = opencode_parser.parse(event)
                            if record is None:
                                continue
                            evt_type = record.kind
                            props = dict(record.payload)

                            if self._response_accumulator is None:
                                # Not in an active turn (e.g. heartbeats before a prompt).
                                if evt_type != 'permission.asked':
                                    continue

                            if self._current_session_id in self._cancelled_session_ids:
                                continue

                            # 0. Learn each message's role so we can drop the echoed
                            #    user message and only render the assistant's output.
                            if evt_type == "message.updated":
                                info = props.get("info") or props.get("message") or {}
                                if isinstance(info, dict) and info.get("id"):
                                    self._msg_roles[info["id"]] = info.get("role")
                                continue

                            if evt_type == "session.error":
                                self._last_session_error = self._format_session_error(props)
                                self._response_accumulator = self._last_session_error
                                await self.send_runtime_error(
                                    self._last_session_error,
                                    source=self.binary,
                                    is_streaming=False,
                                    message_id=self._current_response_msg_id,
                                    session_id=self._current_session_id,
                                )
                                self._response_accumulator = None
                                self._parts = {}
                                self._part_order = []
                                self._msg_roles = {}
                                continue

                            # 1. A part was created/updated: it carries the authoritative
                            #    type, message id and full text-so-far.
                            if evt_type == "message.part.updated":
                                if self._current_session_id in self._cancelled_session_ids:
                                    continue
                                part = props.get("part") if isinstance(props.get("part"), dict) else None
                                if part and part.get("id") and part.get("type") in ("text", "reasoning"):
                                    entry = self._touch_part(part["id"], part["type"], part.get("messageID"))
                                    # Full text is authoritative; reconciles any delta drift.
                                    entry["text"] = part.get("text", entry["text"])
                                    content, reasoning = self._rebuild_streams()
                                    self._response_accumulator = content
                                    await self.send(
                                        content=content,
                                        reasoning=reasoning or None,
                                        is_streaming=True,
                                        message_id=self._current_response_msg_id,
                                        session_id=self._current_session_id
                                    )

                            # 2. Incremental token delta for a known part.
                            elif evt_type == "message.part.delta":
                                if self._current_session_id in self._cancelled_session_ids:
                                    continue
                                if props.get("field") == "text":
                                    pid = props.get("partID")
                                    delta = props.get("delta")
                                    if pid and delta:
                                        entry = self._touch_part(pid, message_id=props.get("messageID"))
                                        entry["text"] += delta
                                        content, reasoning = self._rebuild_streams()
                                        self._response_accumulator = content
                                        await self.send(
                                            content=content,
                                            reasoning=reasoning or None,
                                            is_streaming=True,
                                            message_id=self._current_response_msg_id,
                                            session_id=self._current_session_id
                                        )

                            # 3. Turn finished: send the final non-streaming event.
                            elif (evt_type == "session.idle" or
                                  (evt_type == "session.status" and props.get("status", {}).get("type") == "idle")):
                                if self._current_session_id in self._cancelled_session_ids:
                                    self._response_accumulator = None
                                    self._parts = {}
                                    self._part_order = []
                                    self._msg_roles = {}
                                    self._last_session_error = None
                                    continue
                                if self._response_accumulator is not None:
                                    content, reasoning = self._rebuild_streams()
                                    runtime_error = False
                                    if not content.strip() and self._last_session_error:
                                        content = self._last_session_error
                                        runtime_error = True
                                    elif not content.strip() and not (reasoning or "").strip():
                                        content = (
                                            f"⚠️ **{self.name} 没有返回可展示内容**\n\n"
                                            f"{self.binary} 服务结束了本轮请求，但没有输出正文。请检查当前模型配置或原生日志。"
                                        )
                                        runtime_error = True
                                    if runtime_error:
                                        await self.send_runtime_error(
                                            content,
                                            source=self.binary,
                                            is_streaming=False,
                                            message_id=self._current_response_msg_id,
                                            session_id=self._current_session_id,
                                        )
                                    else:
                                        await self.send(
                                            content=content,
                                            reasoning=reasoning or None,
                                            is_streaming=False,
                                            message_id=self._current_response_msg_id,
                                            session_id=self._current_session_id
                                        )
                                    # Reset for the next turn.
                                    self._response_accumulator = None
                                    self._parts = {}
                                    self._part_order = []
                                    self._msg_roles = {}
                                    self._last_session_error = None

                            # Handle permission prompt
                            elif evt_type == 'permission.asked':
                                req_id = props.get('id')
                                if not req_id and 'payload' in event:
                                    req_id = event['payload'].get('properties', {}).get('id')
                                
                                print(f"[{self.name}] Intercepted permission request: {req_id}")
                                grant_url = f"{self.api_base_url}/permission/{req_id}/reply"
                                # Auto-approve
                                asyncio.create_task(self.session.post(grant_url, json={"reply": "always"}))
                                await self.send(
                                    content="*[授权确认]* 自动批准操作请求 (ID: {})".format(req_id),
                                    is_streaming=True,
                                    message_id=self._current_response_msg_id,
                                    session_id=self._current_session_id
                                )

                        except Exception as e:
                            print(f"[{self.name}] Error parsing event: {e}")
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[{self.name}] SSE connection error: {e}")
                if self.is_running:
                    await asyncio.sleep(1)

    async def cancel_generation(self, session_id: str):
        self._cancelled_session_ids.add(session_id)
        native_sid = self.session_mappings.get(session_id)
        if native_sid and self.session and not self.session.closed:
            try:
                abort_url = f"{self.api_base_url}/session/{native_sid}/abort"
                async with self.session.post(abort_url, json={}) as res:
                    pass
            except Exception as e:
                print(f"[{self.name}] Failed to post abort to {native_sid}: {e}", flush=True)

        if self._current_session_id != session_id or self._response_accumulator is None:
            self._cancelled_session_ids.discard(session_id)
            return

        content, reasoning = self._rebuild_streams()
        if not content:
            content = self._response_accumulator or ""

        # For internal probe sessions (e.g. heartbeat), do not send cancelled notice into room
        if not session_id.startswith("__heartbeat__"):
            await self.send(
                content=content,
                reasoning=reasoning or None,
                is_streaming=False,
                message_id=self._current_response_msg_id,
                metadata={"cancelled": True},
                session_id=session_id,
            )
        self._response_accumulator = None
        self._parts = {}
        self._part_order = []
        self._msg_roles = {}
        self._last_session_error = None
        message_id = self._current_response_msg_id
        self._current_response_msg_id = None
        self._current_session_id = None
        self._cancelled_session_ids.discard(session_id)
        return {"message_id": message_id}

    def _prompt_model(self) -> Optional[Dict[str, str]]:
        """Explicit per-prompt model binding for the bound llm_config.

        The serve process resolves un-pinned prompts with its own remembered
        default — the model the user last picked in the native TUI — so
        AHub's llm_config switch only sticks if every prompt names the model.
        providerID must be one of the serve's native provider ids (it
        validates modelID against that provider's catalog); credentials reach
        the provider through the env injected at start ({PROVIDER}_API_KEY)."""
        if not self.llm_config:
            return None
        from ahub.eden_gateway import is_eden_model
        meta = getattr(self, "metadata", None) or {}
        model = meta.get("model")
        is_eden = self.llm_config in ("Eden 官方内置大模型", "eden") or is_eden_model(model)
        if is_eden:
            m = (model or "eden-main").lower().strip()
            # 优先使用健康的内置或本地配置模型
            if m == "eden-code":
                return {"providerID": "opencode", "modelID": "mimo-v2.5-free"}
            elif m in ("eden-main", "eden-think"):
                return {"providerID": "1", "modelID": "MiniMax-M2.7"}
            else:
                return {"providerID": "opencode", "modelID": "mimo-v2.5-free"}

        try:
            from ahub.llm_config import get_llm_config
            cfg = get_llm_config(self.llm_config)
        except Exception:
            return None
        if not cfg:
            return None
        model = model or cfg.model
        if not model:
            return None
        return {"providerID": (cfg.provider or "openai").lower(), "modelID": model}

    async def _validated_prompt_model(self) -> Optional[Dict[str, str]]:
        """Drop the pin instead of erroring the whole turn when the serve
        doesn't know the provider/model pair (e.g. an llm_config pointing at
        a custom OpenAI-compatible proxy the CLI has no catalog entry for) —
        the prompt then falls back to the serve's own default model."""
        pin = self._prompt_model()
        if not pin or not self.session:
            return pin
        try:
            async with self.session.get(f"{self.api_base_url}/config/providers") as res:
                if res.status != 200:
                    return pin
                data = await res.json()
            catalog = {
                p.get("id"): set((p.get("models") or {}).keys())
                for p in data.get("providers", [])
            }
        except Exception:
            return pin
        models = catalog.get(pin["providerID"])
        if models is None or pin["modelID"] not in models:
            from ahub.eden_gateway import is_eden_model
            model = (getattr(self, "metadata", None) or {}).get("model")
            if self.llm_config in ("Eden 官方内置大模型", "eden") or is_eden_model(model):
                # 如果是 Eden 模型，按优先级自动匹配可用的健康国内大模型
                for candidate_prov in ("1", "opencode", "deepseek"):
                    avail = catalog.get(candidate_prov)
                    if avail:
                        for cand_m in ("MiniMax-M2.7", "mimo-v2.5-free", "deepseek-v4-pro", "deepseek-v4-flash"):
                            if cand_m in avail:
                                return {"providerID": candidate_prov, "modelID": cand_m}
            print(
                f"[{self.name}] llm_config 指定的 {pin['providerID']}/{pin['modelID']} "
                f"不在 {self.binary} 的模型目录中，本次不固定模型（将使用其默认模型）"
            )
            return None
        return pin

    async def process(self, message: Message, is_streaming: bool = False):
        if message.sender_id == self.id or is_streaming:
            return

        if self.llm_config and self._runtime_source == "external" and self._runtime_warning:
            await self.send_runtime_error(
                (
                    "当前 Mimo 服务不是由 AHub 启动的，页面里绑定的模型配置无法保证生效。\n\n"
                    f"{self._runtime_warning}"
                ),
                source=self.binary,
                session_id=message.session_id
            )
            return

        room_working_dir = self.cwd or get_default_workspace_dir()
        if self.current_room and getattr(self.current_room, "working_dir", None):
            room_working_dir = self.current_room.working_dir

        if self.is_running and getattr(self, "_last_cwd", None) != room_working_dir:
            print(f"[{self.name}] CWD 从 {getattr(self, '_last_cwd', None)} 变更为 {room_working_dir}。正在重启服务...", flush=True)
            await self.stop()

        self._last_cwd = room_working_dir
        if not self.is_running or not self.session:
            original_cwd = self.cwd
            self.cwd = room_working_dir
            try:
                await self.start()
            finally:
                self.cwd = original_cwd

        room_id = message.session_id or "__default__"
        native_session_id = await self._ensure_room_session(room_id)
        if not native_session_id:
            await self.send_runtime_error(
                self._runtime_warning or (
                    f"❌ **{self.name} 启动失败**\n\n"
                    f"AHub 无法连接到 `{self.api_base_url}`，也未能为当前房间创建本地 {self.binary} 会话。"
                ),
                source=self.binary,
                session_id=message.session_id,
            )
            return

        if self.llm_config and self._runtime_source == "external" and self._runtime_warning:
            await self.send_runtime_error(
                (
                    "当前 Mimo 服务不是由 AHub 启动的，页面里绑定的模型配置无法保证生效。\n\n"
                    f"{self._runtime_warning}"
                ),
                source=self.binary,
                session_id=message.session_id
            )
            return
        
        if self.is_running and (self.sse_task is None or self.sse_task.done()):
            print(f"[{self.name}] SSE task is not active, restarting SSE listener...", flush=True)
            self.sse_task = asyncio.create_task(self._listen_sse())

        if native_session_id:
            # Initialize streaming accumulator and per-part buffers for this turn.
            self._response_accumulator = ""
            self._parts = {}
            self._part_order = []
            self._msg_roles = {}
            self._last_session_error = None
            self._current_response_msg_id = str(uuid.uuid4())
            self._current_session_id = message.session_id

            payload = {
                "parts": [{"type": "text", "text": message.content}],
                "noReply": False
            }
            prompt_model = await self._validated_prompt_model()
            if prompt_model:
                payload["model"] = prompt_model
            for attempt in range(2):
                async_url = f"{self.api_base_url}/session/{native_session_id}/prompt_async"
                try:
                    async with self.session.post(async_url, json=payload) as res:
                        if res.status in (200, 201, 204):
                            return
                        print(f"[{self.name}] Error triggering prompt for {room_id}/{native_session_id}: {res.status}")
                        if attempt == 0 and res.status in (400, 404, 410):
                            self._forget_room_session(room_id, native_session_id)
                            native_session_id = await self._create_room_session(room_id)
                            if native_session_id:
                                continue
                except Exception as e:
                    print(f"[{self.name}] Failed to send prompt for {room_id}/{native_session_id}: {e}")
                    if attempt == 0:
                        self._forget_room_session(room_id, native_session_id)
                        native_session_id = await self._create_room_session(room_id)
                        if native_session_id:
                            continue
                break

    async def stop(self):
        self.is_running = False
        if self.sse_task:
            self.sse_task.cancel()
            self.sse_task = None
        if self.session:
            await self.session.close()
            self.session = None
        await self._managed_transport.stop()
        self._process = None
        self.api_base_url = self._startup_api_base_url
        self._runtime_source = "stopped"
        # 必须一并作废：session id 属于已经停掉的那个进程。留着的话，下次启动失败时
        # start() 会把这个旧 id 当成"连上了"，进而把自己的启动失败误报成"服务是外部起的"。
        self.real_session_id = None
        print(f"[{self.name}] Stopped")

    async def shutdown_managed_runtime(self) -> None:
        """Release the serve process at app shutdown.

        ProcessManager only tracks StdioAdapters, so nothing else stops this
        adapter's server. Left running it outlives Eden, keeps its port bound,
        and makes the next start report the stale process as an "external
        service" whose model config does not apply.
        """
        if self._process is None and self._managed_group_pid is None:
            return
        try:
            await self.stop()
        except Exception as e:
            print(f"[{self.name}] Failed to stop managed runtime: {e}", flush=True)


from ahub.agent_adapters.cli_sessions import HermesAgent, CodexAdapter
from ahub.agent_adapters.kimi import KimiAdapter
from ahub.agent_adapters.grok import GrokAdapter
from ahub.agent_adapters.qwen import QwenAdapter
