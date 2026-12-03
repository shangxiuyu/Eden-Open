"""
Claude Code Wrapper Agent for Ahub

This agent wraps Claude Code CLI in print mode, resumes sessions dynamically,
and streams the JSON responses in real-time.
"""

import asyncio
import json
import os
import uuid
from pathlib import Path
from typing import Optional, Dict, Any, Callable, List, Set, Tuple
from urllib.parse import urlparse
from .core import (
    Agent,
    Message,
    attachment_text_note,
    favorite_text_note,
    prompt_text_with_runtime_context,
    quote_text_note,
    room_context_text,
    share_text_note,
)
from .agent_runtime_helpers import RuntimeContextInjector


from .cli_resolver import gui_safe_env, missing_cli_message
from .cli_runtime_engine import RuntimeLauncher, RuntimeRunner, builtin_parser_registry
from .cli_runtime_registry import LaunchContext, get_cli_runtime
from .line_stream import LineReader
from .terminal_sync import TerminalTranscriptProjector
from ahub.workspace import get_default_workspace_dir


# cc-switch style: known providers that expose an Anthropic-protocol endpoint,
# so Claude Code (which only speaks the Anthropic API) can be driven by them.
# Providers NOT here (openai/google/openrouter/…) are OpenAI-protocol only and
# cannot drive Claude Code directly — for those we fall back to model-name-only.
ANTHROPIC_ENDPOINTS = {
    "claude": "https://api.anthropic.com",
    "anthropic": "https://api.anthropic.com",
    "deepseek": "https://api.deepseek.com/anthropic",
    "moonshot": "https://api.moonshot.cn/anthropic",
    "kimi": "https://api.moonshot.cn/anthropic",
    "minimax": "https://api.minimaxi.com/anthropic",
    "zhipu": "https://open.bigmodel.cn/api/anthropic",
    "glm": "https://open.bigmodel.cn/api/anthropic",
}

# 同一个 provider id 可能对应互不通用的几套服务：moonshot 既可以是开放平台
# (api.moonshot.cn，sk-… key)，也可以是 Kimi Code 订阅 (api.kimi.com，sk-kimi-… key)，
# 两边的 key 互不认、anthropic 端点也不同路径。所以先按用户实际配的 host 定端点，
# 只有 host 不认识时才退回按 provider 名猜。
ANTHROPIC_ENDPOINTS_BY_HOST = {
    "api.anthropic.com": "https://api.anthropic.com",
    "api.deepseek.com": "https://api.deepseek.com/anthropic",
    "api.moonshot.cn": "https://api.moonshot.cn/anthropic",
    "api.moonshot.ai": "https://api.moonshot.ai/anthropic",
    "api.kimi.com": "https://api.kimi.com/coding",  # Kimi Code：anthropic 协议就挂在 /coding 下
    "api.minimaxi.com": "https://api.minimaxi.com/anthropic",
    "open.bigmodel.cn": "https://open.bigmodel.cn/api/anthropic",
}


def anthropic_base_for(provider: Optional[str], base_url: Optional[str]) -> Optional[str]:
    """Resolve the Anthropic-protocol base URL for a provider switch.

    优先级：显式 anthropic URL > 按配置的 host 定 > 按 provider 名兜底。
    Returns None when nothing matches (so the caller keeps the existing endpoint
    and only swaps the model name).
    """
    if base_url and "anthropic" in base_url.lower():
        return base_url
    host = ""
    if base_url:
        try:
            host = (urlparse(base_url).hostname or "").strip().lower()
        except Exception:
            host = ""
    if host:
        ep = ANTHROPIC_ENDPOINTS_BY_HOST.get(host)
        if ep:
            return ep
    if provider:
        ep = ANTHROPIC_ENDPOINTS.get(provider.strip().lower())
        if ep:
            return ep
    return None


# The credential the local gateway accepts. It authenticates nothing of its own
# -- the gateway is reachable only from this machine and refuses outright in
# hosted mode -- so this is a placeholder shaped like a key, not a secret.
EDEN_GATEWAY_TOKEN = "eden-token"

# The `env` keys an Eden tier takes over, and therefore the ones a snapshot has to
# put back. The tiered defaults are included because leaving one pointing at an
# Eden tier after a switch back to a vendor would break `/model sonnet`.
GATEWAY_OWNED_ENV_KEYS = (
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
)


def _pre_eden_snapshot_path() -> Path:
    """Where the user's own endpoint is parked while an Eden tier owns it.

    Under `~/.eden/runtime/`, which is already Eden's, rather than a marker key
    inside settings.json -- an extra key there risks Claude Code's schema
    validation. Resolved per call so tests can move HOME.
    """
    return Path.home() / ".eden" / "runtime" / "claude-settings.pre-eden.json"


def snapshot_pre_eden_settings(env: Dict[str, Any]) -> None:
    """Park the user's own Anthropic settings before Eden first takes them over.

    Idempotent: once a snapshot exists it is the user's real values, and a second
    Eden switch must not overwrite it with the tier it already wrote.
    """
    path = _pre_eden_snapshot_path()
    if path.exists():
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({k: env.get(k) for k in GATEWAY_OWNED_ENV_KEYS},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:
        print(f"[claude_wrapper] could not snapshot settings: {exc}", flush=True)


def restore_pre_eden_settings(env: Dict[str, Any]) -> bool:
    """Put the user's own endpoint back and consume the snapshot.

    Returns True when a snapshot was found and applied. A key the user never had
    is removed rather than set to an empty string, so Claude Code falls back to
    its own default instead of sending a blank endpoint.
    """
    path = _pre_eden_snapshot_path()
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False
    except Exception as exc:
        print(f"[claude_wrapper] pre-Eden snapshot unreadable: {exc}", flush=True)
        return False
    if not isinstance(saved, dict):
        return False

    for key in GATEWAY_OWNED_ENV_KEYS:
        value = saved.get(key)
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    try:
        path.unlink()
    except Exception as exc:
        print(f"[claude_wrapper] could not consume pre-Eden snapshot: {exc}", flush=True)
    print("[claude_wrapper] restored the pre-Eden Anthropic settings", flush=True)
    return True


def apply_model_to_settings(
    model: str,
    config_dir: Optional[str] = None,
    provider: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Optional[str]:
    """cc-switch style: persist the active provider+model into
    ~/.claude/settings.json's `env` block so BOTH Eden-launched and the user's
    terminal Claude Code use it (Claude Code hot-reloads settings.json).

    Always writes ANTHROPIC_MODEL (+ tiered defaults that already exist). When the
    bound provider has an Anthropic-compatible endpoint AND an api_key is given,
    it ALSO swaps ANTHROPIC_BASE_URL + ANTHROPIC_AUTH_TOKEN — i.e. a real provider
    switch, not just a model-name relabel. A one-time .ahub.bak backup is kept.

    Returns the path written, or None on failure / empty model.
    """
    if not model:
        return None
    base = Path(config_dir or os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))
    path = base / "settings.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(data, dict):
            data = {}
        env = data.get("env")
        if not isinstance(env, dict):
            env = {}
            data["env"] = env
        # Back up the user's original once, before our first edit.
        bak = path.with_name("settings.json.ahub.bak")
        if path.exists() and not bak.exists():
            try:
                bak.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
            except Exception:
                pass
        is_eden = str(model).startswith("eden-") or provider in ("eden", "Eden 官方内置大模型")
        if is_eden:
            # Before the model keys below are overwritten. Taken afterwards, the
            # snapshot would record the Eden tier as the user's own model, and
            # switching back would faithfully restore the tier.
            snapshot_pre_eden_settings(env)

        env["ANTHROPIC_MODEL"] = str(model)
        for k in ("ANTHROPIC_DEFAULT_OPUS_MODEL",
                  "ANTHROPIC_DEFAULT_SONNET_MODEL",
                  "ANTHROPIC_DEFAULT_HAIKU_MODEL"):
            if k in env:
                env[k] = str(model)

        anthropic_base = anthropic_base_for(provider, base_url)
        if is_eden:
            from ahub.local_backend import gateway_anthropic_base_url

            # No trailing `/v1`: the Anthropic SDK appends `/v1/messages` itself.
            env["ANTHROPIC_BASE_URL"] = gateway_anthropic_base_url()
            env["ANTHROPIC_API_KEY"] = EDEN_GATEWAY_TOKEN
            # The SDK sends `x-api-key` for API_KEY but an `Authorization` header
            # for AUTH_TOKEN, and this backend answers a failed bearer with a 401
            # -- which the user sees as the agent going silent. Only the former.
            env.pop("ANTHROPIC_AUTH_TOKEN", None)
            print(f"[claude_wrapper] cc-switch: bound to Eden tier '{model}' via the "
                  f"local gateway", flush=True)
        elif anthropic_base and api_key:
            restore_pre_eden_settings(env)
            env["ANTHROPIC_BASE_URL"] = anthropic_base
            env["ANTHROPIC_AUTH_TOKEN"] = str(api_key)
            env["ANTHROPIC_API_KEY"] = str(api_key)
            print(f"[claude_wrapper] cc-switch: provider={provider} -> {anthropic_base} (model={model})", flush=True)
        elif provider and not anthropic_base:
            # Provider can't drive Claude Code (OpenAI-protocol only). Keep the
            # existing endpoint; only the model name changed, which will mismatch.
            print(f"[claude_wrapper] WARN: provider '{provider}' has no Anthropic endpoint; "
                  f"only wrote ANTHROPIC_MODEL='{model}'. Claude Code still uses the previous "
                  f"endpoint and may not actually serve this model.", flush=True)

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(path)
    except Exception as e:
        print(f"[claude_wrapper] Failed to write model to settings.json: {e}", flush=True)
        return None


# Error codes where retrying *now* cannot help — kill the run instead of letting
# the CLI silently hammer the endpoint (which produced the rate_limit 刷屏).
FATAL_CLAUDE_ERRORS = {
    "rate_limit", "rate_limit_error",
    "authentication_failed", "authentication_error",
    "permission_error", "not_found_error", "invalid_request_error",
    "connection_error",
}


def extract_claude_error_code(err) -> str:
    """Pull the bare error code out of whatever the CLI emitted (string or dict)."""
    if isinstance(err, dict):
        return str(err.get("type") or err.get("code") or err.get("error") or "").strip()
    text = str(err or "").strip()
    lower = text.lower()
    if (
        "unable to connect to api" in lower
        or "connectionrefused" in lower
        or "econnrefused" in lower
        or "enotfound" in lower
        or "resolving timed out" in lower
    ):
        return "connection_error"
    return text


def explain_claude_error(err) -> str:
    """Turn a raw Claude CLI error (string code or dict) into a human-readable
    Chinese message so the user understands *why* it failed and what to do,
    instead of seeing an opaque code like `rate_limit`.
    """
    # The CLI may emit either a bare code string or a structured object.
    code = extract_claude_error_code(err)
    detail = ""
    if isinstance(err, dict):
        detail = str(err.get("message") or "").strip()

    # Known error codes -> (友好说明, 处理建议)
    table = {
        "rate_limit": (
            "已达到用量上限/触发限流（HTTP 429）",
            "若用的是 Claude 订阅，多为 5 小时滚动用量用满，等窗口刷新即可恢复；"
            "若走 API key，则可能是余额/月度上限耗尽或每分钟请求过密（避免一次 @ 多个 AI 同时唤醒）。",
        ),
        "rate_limit_error": (
            "已达到用量上限/触发限流（HTTP 429）",
            "若用的是 Claude 订阅，多为 5 小时滚动用量用满，等窗口刷新即可恢复；"
            "若走 API key，则可能是余额/月度上限耗尽或每分钟请求过密。",
        ),
        "overloaded": (
            "Anthropic 服务端暂时过载（HTTP 529）",
            "这是对方服务繁忙，非你的账号问题，稍等片刻重试即可。",
        ),
        "overloaded_error": (
            "Anthropic 服务端暂时过载（HTTP 529）",
            "这是对方服务繁忙，非你的账号问题，稍等片刻重试即可。",
        ),
        "authentication_failed": (
            "认证失败",
            "可能是后台进程无法访问 macOS Keychain，或登录会话过期。请在前台终端运行 `claude login` 重新登录。",
        ),
        "authentication_error": (
            "认证失败（API key 无效或已失效）",
            "请检查 ANTHROPIC_API_KEY 是否正确、是否被吊销。",
        ),
        "permission_error": (
            "无权限访问该模型或资源（HTTP 403）",
            "当前账号/key 可能没有该模型的访问权限，检查套餐或换可用模型。",
        ),
        "not_found_error": (
            "模型或端点不存在（HTTP 404）",
            "检查模型名是否正确、API base 是否指向了正确的端点。",
        ),
        "invalid_request_error": (
            "请求参数有误（HTTP 400）",
            "通常是上下文过长或参数不合法，可缩短对话或检查配置。",
        ),
        "api_error": (
            "Anthropic API 内部错误（HTTP 500）",
            "对方服务异常，稍后重试。",
        ),
        "connection_error": (
            "无法连接到 Claude Code 当前配置的 API 端点",
            "请检查 ANTHROPIC_BASE_URL 是否可访问、代理/DNS 是否正常，以及 Eden 绑定的模型供应商是否仍可用。"
            "当前常见情况是 Claude Code 被切到第三方 Anthropic 兼容端点，但该端点在本机网络下无法解析或连接。",
        ),
    }

    if code in table:
        title, advice = table[code]
        msg = f"{title}（`{code}`）"
        if detail:
            msg += f"\n> {detail}"
        msg += f"\n💡 {advice}"
        return msg

    # Unknown code: still surface code + any detail we have.
    msg = f"`{code or 'unknown'}`"
    if detail:
        msg += f"\n> {detail}"
    return msg


def append_claude_text(accumulator: str, text: str, *, dedupe_snapshot: bool = False) -> str:
    """Append a Claude text fragment without dropping legitimate later messages.

    Claude Code can emit complete assistant snapshots as well as the final
    result text. The old `text in accumulator` guard was too broad: a new,
    short assistant message can be a substring of earlier content and still be a
    real message. Only collapse exact suffix/prefix overlap, which is what
    duplicated stream snapshots look like.
    """
    text = text or ""
    if not text:
        return accumulator
    if not accumulator:
        return text

    acc_clean = accumulator.rstrip()
    text_clean = text.strip()

    if text.startswith(accumulator) or (acc_clean and text_clean.startswith(acc_clean)):
        return text

    if dedupe_snapshot:
        if acc_clean.endswith(text_clean) or acc_clean == text_clean:
            return accumulator
        pos = acc_clean.rfind(text_clean)
        if pos != -1 and pos + len(text_clean) >= len(acc_clean) - 4:
            return accumulator

    # Try strict overlap first
    max_overlap = min(len(accumulator), len(text))
    if not dedupe_snapshot:
        max_overlap = max(0, max_overlap - 1)
    for overlap in range(max_overlap, 0, -1):
        if accumulator.endswith(text[:overlap]):
            return accumulator + text[overlap:]

    # Try rstrip overlap
    max_overlap_clean = min(len(acc_clean), len(text))
    if not dedupe_snapshot:
        max_overlap_clean = max(0, max_overlap_clean - 1)
    for overlap in range(max_overlap_clean, 0, -1):
        if acc_clean.endswith(text[:overlap]):
            remaining = text[overlap:]
            if not remaining:
                return accumulator
            return acc_clean + remaining

    separator = "" if accumulator.endswith(("\n", " ")) else "\n"
    return accumulator + separator + text


class _ClaudeSessionState:
    """Ownership state for one native Claude transcript session."""

    def __init__(self):
        self.condition = asyncio.Condition()
        self.print_active = False
        self.terminal_active = False
        self.terminal_writer: Optional[Callable[[bytes], bool]] = None
        self.terminal_ready = asyncio.Event()


class ClaudeWrapperAgent(Agent):
    """
    Wrapper for Claude Code CLI.
    Runs on-demand per request in `--print` mode,
    streaming output in real-time.
    """

    def __init__(
        self,
        name: str,
        working_dir: str,
        agent_id: Optional[str] = None,
        claude_path: Optional[str] = None
    ):
        super().__init__(name, agent_id)
        self.metadata = {"cliRuntime": get_cli_runtime("claude-code").public_metadata()}
        self.supports_moment_invites = True
        self.working_dir = working_dir or get_default_workspace_dir()
        self.claude_path = claude_path or "claude"
        self._last_resolution = None
        self._path_warning = None
        self.is_running = False
        # Long Claude Code turns can legitimately spend many minutes inside
        # local commands without producing model output. Keep the whole turn
        # generous, while bounding individual API calls separately below.
        self.turn_timeout_s = int(os.environ.get(
            "AHUB_CLAUDE_TURN_TIMEOUT_S",
            os.environ.get("AHUB_CLAUDE_REQUEST_TIMEOUT_S", "3600"),
        ))
        self.api_timeout_s = int(os.environ.get("AHUB_CLAUDE_API_TIMEOUT_S", "90"))
        self.keepalive_interval_s = int(os.environ.get("AHUB_CLAUDE_KEEPALIVE_INTERVAL_S", "30"))
        self._pending_user_questions: Dict[str, Dict[str, Any]] = {}
        self._terminal_projector = TerminalTranscriptProjector()
        self._recent_chat_outputs: Dict[str, List[str]] = {}
        self._session_states: Dict[str, _ClaudeSessionState] = {}
        self._active_processes: Dict[str, asyncio.subprocess.Process] = {}
        self._terminal_forwarded_inputs: Dict[str, List[str]] = {}
        # Room context is delivered once per Claude session, not every turn.
        self._context_injector = RuntimeContextInjector()

    def _runtime_context_prefix(self, message: Message, session_uuid: Optional[str]) -> str:
        """Room context for this turn, or "" once this Claude session has it.

        Keyed on the resolved session uuid rather than the resume flag: the
        uuid is stable for the life of a room's session, so only a reset
        session — which has no memory of the block — reads as a change.
        """
        metadata = message.metadata if isinstance(message.metadata, dict) else {}
        context = metadata.get("room_context")
        if not isinstance(context, dict) or not context:
            return ""
        block = room_context_text(context, include_capabilities=True)
        if self._context_injector.stage(message.session_id, block, session_uuid):
            return block
        return ""

    def _pending_key(self, session_id: Optional[str], session_uuid: str) -> str:
        return f"{session_id or ''}:{session_uuid}"

    def _room_working_dir(self, room=None) -> str:
        d = None
        if room is not None and getattr(room, "working_dir", None):
            d = room.working_dir
        elif self.current_room and getattr(self.current_room, "working_dir", None):
            d = self.current_room.working_dir
        elif self.working_dir:
            d = self.working_dir
        if not d or not os.path.isdir(d):
            return get_default_workspace_dir()
        return d

    def _session_owner_key(self, session_id: Optional[str], room=None) -> str:
        room_working_dir = self._room_working_dir(room)
        session_key = session_id or f"{self.id}:default"
        session_uuid, _session_file = self._session_uuid_and_file(room_working_dir, session_key)
        return f"{os.path.realpath(room_working_dir)}:{session_uuid}"

    def _session_state(self, key: str) -> _ClaudeSessionState:
        return self._session_states.setdefault(key, _ClaudeSessionState())

    async def reserve_terminal_session(self, room) -> None:
        """Wait for a print turn to finish, then reserve this session for the TUI."""
        room_id = getattr(room, "id", None)
        if not room_id:
            return
        state = self._session_state(self._session_owner_key(room_id, room))
        async with state.condition:
            while state.print_active:
                await state.condition.wait()
            state.terminal_active = True
            state.terminal_writer = None
            state.terminal_ready.clear()

    async def bind_terminal_session(self, room, writer: Callable[[bytes], bool]) -> None:
        """Attach a live PTY writer after the native terminal has started."""
        room_id = getattr(room, "id", None)
        if not room_id:
            return
        state = self._session_state(self._session_owner_key(room_id, room))
        async with state.condition:
            state.terminal_active = True
            state.terminal_writer = writer
            state.terminal_ready.set()

    async def release_terminal_session(self, room_id: str) -> None:
        """Release terminal ownership so the next Eden chat turn may use --print."""
        if not room_id:
            return
        room = self.hub.get_room(room_id) if self.hub else None
        state = self._session_state(self._session_owner_key(room_id, room))
        async with state.condition:
            state.terminal_active = False
            state.terminal_writer = None
            state.terminal_ready.clear()
            state.condition.notify_all()

    def _remember_terminal_forwarded_input(self, room_id: Optional[str], text: str) -> None:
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
            if received == expected or received.startswith(expected):
                expected_inputs.pop(index)
                if not expected_inputs:
                    self._terminal_forwarded_inputs.pop(room_id, None)
                return True
        return False

    def _terminal_prompt(self, message: Message) -> str:
        """Keep native-terminal input natural while retaining Eden attachments."""
        note = (
            attachment_text_note(message.metadata)
            + favorite_text_note(message.metadata)
            + quote_text_note(message.metadata)
            + share_text_note(message.metadata)
        )
        return (message.content or "") + note

    async def _forward_to_live_terminal(self, message: Message, session_key: str) -> bool:
        """Forward a user chat message into an already-owned native PTY.

        Returning true means the session is terminal-owned, even if it is still
        starting. That distinction is important: we must never fall through and
        create a competing ``claude --resume`` process.
        """
        state = self._session_state(session_key)
        async with state.condition:
            terminal_active = state.terminal_active
            writer = state.terminal_writer
        if not terminal_active:
            return False

        if writer is None:
            try:
                await asyncio.wait_for(state.terminal_ready.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                print(f"[{self.name}] Native terminal is still starting; skipping competing print turn.", flush=True)
                return True
            async with state.condition:
                writer = state.terminal_writer

        # Background/system turns must not type into an interactive user's
        # terminal, but they still cannot launch a second owner for this session.
        if message.sender_id != "WebUser" or bool((message.metadata or {}).get("silent")):
            return True
        if not writer:
            return True

        prompt = self._terminal_prompt(message)
        if not prompt.strip():
            return True
        self._remember_terminal_forwarded_input(message.session_id, prompt)
        try:
            writer((prompt + "\r").encode("utf-8"))
        except Exception as exc:
            print(f"[{self.name}] Failed to forward chat input to native terminal: {exc}", flush=True)
        return True

    async def _terminate_active_process(self, session_key: str) -> None:
        proc = self._active_processes.get(session_key)
        if not proc or proc.returncode is not None:
            return
        await RuntimeRunner.stop_process(proc)

    async def cancel_generation(self, session_id: str) -> Dict[str, Any]:
        """Ensure a cancelled Eden turn cannot leave a Claude child process alive."""
        room = self.hub.get_room(session_id) if self.hub else None
        session_key = self._session_owner_key(session_id, room)
        await self._terminate_active_process(session_key)
        return {}

    @staticmethod
    def _is_ask_user_tool(name: str) -> bool:
        normalized = "".join(ch for ch in (name or "").lower() if ch.isalnum())
        return normalized in {"askuserquestion", "askuser", "userquestion"}

    @staticmethod
    def _extract_question(args: Any) -> str:
        if not isinstance(args, dict):
            return ""
        for key in ("question", "prompt", "message", "text", "content"):
            value = args.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        questions = args.get("questions")
        if isinstance(questions, list):
            parts = []
            for item in questions:
                if isinstance(item, str) and item.strip():
                    parts.append(item.strip())
                elif isinstance(item, dict):
                    text = item.get("question") or item.get("prompt") or item.get("text")
                    if isinstance(text, str) and text.strip():
                        parts.append(text.strip())
            if parts:
                return "\n".join(f"{idx + 1}. {part}" for idx, part in enumerate(parts))
        return ""

    @staticmethod
    def _extract_transcript_assistant_text(record: Dict[str, Any]) -> str:
        """Extract visible assistant text from a Claude Code JSONL record."""
        role, text = ClaudeWrapperAgent._extract_transcript_visible_message(record)
        return text if role == "assistant" else ""

    @staticmethod
    def _extract_transcript_visible_message(record: Dict[str, Any]) -> Tuple[str, str]:
        """Extract user/assistant visible text from a Claude Code JSONL record."""
        if not isinstance(record, dict):
            return "", ""
        role = record.get("type")
        if role not in ("user", "assistant"):
            return "", ""

        msg = record.get("message")
        content = msg.get("content") if isinstance(msg, dict) else record.get("content")
        parts: List[str] = []
        if isinstance(content, str) and content.strip():
            parts.append(content.strip())
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, str) and block.strip():
                    parts.append(block.strip())
                    continue
                if not isinstance(block, dict):
                    continue
                block_type = block.get("type")
                if block_type not in ("text", "input_text"):
                    continue
                text = block.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
        return role, "\n".join(parts).strip()

    @staticmethod
    def _transcript_record_key(record: Dict[str, Any], text: str) -> str:
        msg = record.get("message") if isinstance(record, dict) else None
        if isinstance(msg, dict) and msg.get("id"):
            return str(msg.get("id"))
        for key in ("uuid", "id", "message_id"):
            value = record.get(key) if isinstance(record, dict) else None
            if value:
                return str(value)
        return f"{record.get('timestamp') if isinstance(record, dict) else ''}:{text}"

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
        room = self.hub.get_room(room_id) if self.hub else None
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

    def _mark_pending_answer(self, key: str, answer: str) -> Optional[Dict[str, Any]]:
        pending = self._pending_user_questions.get(key)
        if not pending:
            return None
        pending["answer"] = answer
        return pending

    def _clear_pending_question(self, key: str, tool_call_id: Optional[str] = None) -> None:
        pending = self._pending_user_questions.get(key)
        if not pending:
            return
        if tool_call_id and pending.get("toolCallId") != tool_call_id:
            return
        self._pending_user_questions.pop(key, None)

    def _remember_pending_question(
        self,
        key: str,
        *,
        tool_call_id: str,
        question: str,
        arguments: str,
    ) -> Dict[str, Any]:
        pending = {
            "toolCallId": tool_call_id,
            "question": question or "Claude Code 需要你补充信息。",
            "arguments": arguments,
        }
        self._pending_user_questions[key] = pending
        return pending

    def _resolve_claude_path(self) -> Optional[str]:
        configured = self.claude_path if self.claude_path != "claude" else None
        resolution = get_cli_runtime("claude-code").resolve(configured)
        self._last_resolution = resolution
        warnings = []
        if configured and resolution.path and os.path.realpath(configured) != os.path.realpath(resolution.path):
            warnings.append(f"配置中的 Claude 路径不可用，Eden 已自动改用 `{resolution.path}`。")
        if resolution.warning:
            warnings.append(resolution.warning)
        self._path_warning = "\n".join(warnings) if warnings else None
        if self._path_warning:
            print(f"[{self.name}] {self._path_warning}", flush=True)
        return resolution.path

    @property
    def status(self) -> str:
        if not self._resolve_claude_path():
            return "not_installed"
        return "idle" if not self.is_running else "running"

    def _session_uuid_and_file(self, room_working_dir: str, session_key: str):
        """Map an Eden session id to a Claude CLI session uuid + resume flag.

        Claude stores transcripts under ~/.claude/projects/<cwd-slug>/<uuid>.jsonl;
        if that file exists we resume, otherwise we start with a pinned uuid so
        chat mode and terminal mode share the same conversation.
        """
        import re
        try:
            session_uuid = str(uuid.UUID(session_key))
        except ValueError:
            session_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, session_key))
        abs_work = os.path.realpath(room_working_dir)
        cwd_slug = re.sub(r'[^a-zA-Z0-9]', '-', abs_work)
        session_file = Path.home() / ".claude" / "projects" / cwd_slug / f"{session_uuid}.jsonl"
        return session_uuid, session_file

    def _resolve_session(self, room_working_dir: str, session_key: str):
        session_uuid, session_file = self._session_uuid_and_file(room_working_dir, session_key)
        return session_uuid, session_file.exists()

    def _build_env(self, room_working_dir: str) -> dict:
        """Env for the claude CLI: settings.json env vars beat the Keychain."""
        env = gui_safe_env()
        env["PYTHONUNBUFFERED"] = "1"
        # Identity for the bundled eden-system skill bridge: lets the CLI agent
        # attribute articles/moments to itself and reach the local Eden REST API.
        env["AHUB_AGENT_ID"] = self.id
        from ahub.local_backend import gateway_anthropic_base_url, local_backend_base_url

        env.setdefault("AHUB_BASE", local_backend_base_url())
        try:
            settings_paths = [
                Path.home() / ".claude" / "settings.json",
                Path(room_working_dir) / ".claude" / "settings.json"
            ]
            for p in settings_paths:
                if p.exists():
                    with open(p, "r", encoding="utf-8") as f:
                        sdata = json.load(f)
                        if "env" in sdata and isinstance(sdata["env"], dict):
                            for k, v in sdata["env"].items():
                                if v is not None:
                                    env[k] = str(v)
            # Markers of "I am a child of another Claude Code session". Inherited
            # -- Eden launched from a VS Code terminal, say -- they make this
            # build take that session's auth path and ignore ANTHROPIC_API_KEY
            # altogether, so a perfectly good key reports "Not logged in". Eden
            # is the parent here, so the claim is simply false.
            env.pop("CLAUDE_CODE_ENTRYPOINT", None)
            env.pop("CLAUDECODE", None)
            if str(env.get("ANTHROPIC_BASE_URL") or "").rstrip("/") == gateway_anthropic_base_url():
                # Our own gateway. It answers an unverifiable `Authorization:
                # Bearer` with a 401, and the Anthropic SDK only produces that
                # header from AUTH_TOKEN -- so a token surviving the merge above
                # (an older Eden write, or the user's own proxy setup) is exactly
                # the "the agent went silent" failure. It goes; the key stays.
                env.pop("ANTHROPIC_AUTH_TOKEN", None)
                env["ANTHROPIC_API_KEY"] = EDEN_GATEWAY_TOKEN
            elif "ANTHROPIC_AUTH_TOKEN" in env and "ANTHROPIC_API_KEY" not in env:
                env["ANTHROPIC_API_KEY"] = env["ANTHROPIC_AUTH_TOKEN"]
        except Exception as e:
            print(f"[{self.name}] Warning: Failed to load config env: {e}", flush=True)

        # Model + provider for the claude CLI come SOLELY from ~/.claude/settings.json,
        # the single source of truth shared by BOTH switchers:
        #   - CC Switch writes it directly;
        #   - Eden's in-app switch also writes it (apply_model_to_settings -> the
        #     cc-switch full triple: ANTHROPIC_BASE_URL + token + model).
        # We deliberately DON'T re-apply ahub.yaml's persisted metadata.model at launch
        # anymore: that stale model name used to clobber an endpoint a user had just
        # switched in CC Switch (settings.json), leaving the model name pointing at the
        # wrong endpoint/token -> authentication_failed. Inheriting settings.json verbatim
        # keeps the two switchers coherent and the agent always runnable; the model the
        # CLI reports back is what Eden's model card surfaces (本地检测 from settings.json).
        #
        # Do not inherit extremely long third-party API timeouts from
        # ~/.claude/settings.json. In --print mode Eden needs a bounded turn so a
        # broken endpoint cannot leave the chat waiting forever.
        max_api_timeout_ms = max(10_000, self.api_timeout_s * 1000)
        try:
            inherited_timeout = int(env.get("API_TIMEOUT_MS", max_api_timeout_ms))
        except Exception:
            inherited_timeout = max_api_timeout_ms
        env["API_TIMEOUT_MS"] = str(min(inherited_timeout, max_api_timeout_ms))
        return env

    def get_terminal_spec(self, room=None):
        """Terminal mode: launch the native claude TUI on the SAME conversation
        as chat mode (shared session uuid), in the room working dir."""
        room_working_dir = self._room_working_dir(room)
        resolved_claude = self._resolve_claude_path()
        if not resolved_claude:
            return None
        cmd = [resolved_claude]
        if room is not None:
            session_uuid, is_resume = self._resolve_session(room_working_dir, room.id)
            cmd += ["--resume", session_uuid] if is_resume else ["--session-id", session_uuid]
        # Project Eden's central MCP registry (no-op when empty).
        from ahub.mcp_registry import get_mcp_registry
        cmd += get_mcp_registry().claude_terminal_args(self.name)
        return {"cmd": cmd, "cwd": room_working_dir, "env": self._build_env(room_working_dir)}

    async def start_terminal_sync(self, room) -> None:
        """Mirror new Claude Code TUI turns back into the chat room.

        Terminal mode streams raw PTY bytes to xterm.js, bypassing Room.broadcast.
        Rather than scraping ANSI screen output, tail Claude Code's JSONL
        transcript for this shared session and post visible user/assistant text.
        """
        if room is None:
            return
        room_id = getattr(room, "id", None)
        if not room_id:
            return
        room_working_dir = getattr(room, "working_dir", None) or self.working_dir
        _session_uuid, session_file = self._session_uuid_and_file(room_working_dir, room_id)
        await self._terminal_projector.start(
            room_id,
            resolve_source=lambda _state: session_file,
            prime=self._prime_terminal_transcript,
            drain=lambda transcript, offset, seen: self._drain_terminal_transcript(
                room_id, transcript, offset, seen
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )

    async def stop_terminal_sync(self, room_id: str) -> None:
        room = self.hub.get_room(room_id) if self.hub else None
        room_working_dir = getattr(room, "working_dir", None) or self.working_dir
        _session_uuid, session_file = self._session_uuid_and_file(room_working_dir, room_id)
        await self._terminal_projector.stop(
            room_id,
            resolve_source=lambda _state: session_file,
            drain=lambda transcript, offset, seen: self._drain_terminal_transcript(
                room_id, transcript, offset, seen
            ),
            log=lambda message: print(f"[{self.name}] {message}", flush=True),
        )

    def _prime_terminal_transcript(self, session_file: Path, seen: Set[str]) -> int:
        if not session_file.exists():
            return 0
        try:
            for raw in session_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                try:
                    record = json.loads(raw)
                except Exception:
                    continue
                _role, text = self._extract_transcript_visible_message(record)
                if text:
                    seen.add(self._transcript_record_key(record, text))
        except Exception as exc:
            print(f"[{self.name}] Failed to prime terminal transcript sync: {exc}", flush=True)
        return session_file.stat().st_size if session_file.exists() else 0

    async def _mirror_terminal_transcript_record(self, room_id: str, role: str, text: str, record: Dict[str, Any]) -> None:
        if role == "assistant":
            if self._was_recently_shown_in_chat(room_id, text):
                return
            await self.send(
                content=text,
                session_id=room_id,
                metadata={"terminalSync": True},
            )
            self._remember_chat_output(room_id, text)
            return

        if role != "user":
            return
        if self._consume_terminal_forwarded_input(room_id, text):
            return
        room = self.hub.get_room(room_id) if self.hub else None
        if not room:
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
            content=text,
            metadata=metadata,
            session_id=room_id,
        )
        await room.broadcast(msg)

    async def _drain_terminal_transcript(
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
            role, text = self._extract_transcript_visible_message(record)
            if not text:
                continue
            key = self._transcript_record_key(record, text)
            if key in seen:
                continue
            # Reserve before awaiting the room projection: stop_terminal_sync
            # performs a final drain that can otherwise race this tailer.
            seen.add(key)
            await self._mirror_terminal_transcript_record(room_id, role, text, record)
        return offset

    async def start(self):
        """Prepare Claude Code agent"""
        self.is_running = True
        print(f"[{self.name}] Claude Code agent initialized in {self.working_dir}", flush=True)

    async def stop(self):
        """Clean up agent"""
        self.is_running = False
        print(f"[{self.name}] Claude Code agent stopped", flush=True)

    async def process(self, message: Message, is_streaming: bool = False):
        """Serialize print turns and hand messages to an active native TUI."""
        if message.sender_id == self.id or is_streaming:
            return

        room = self.hub.get_room(message.session_id) if self.hub and message.session_id else None
        session_key = self._session_owner_key(message.session_id, room)
        if await self._forward_to_live_terminal(message, session_key):
            return

        state = self._session_state(session_key)
        async with state.condition:
            while state.print_active:
                await state.condition.wait()
            if state.terminal_active:
                use_terminal = True
            else:
                state.print_active = True
                use_terminal = False

        if use_terminal:
            await self._forward_to_live_terminal(message, session_key)
            return

        try:
            await self._process_print_turn(
                message,
                is_streaming=is_streaming,
                session_key=session_key,
                room=room,
            )
        except asyncio.CancelledError:
            await self._terminate_active_process(session_key)
            raise
        finally:
            self._active_processes.pop(session_key, None)
            async with state.condition:
                state.print_active = False
                state.condition.notify_all()

    async def _process_print_turn(
        self,
        message: Message,
        is_streaming: bool = False,
        session_key: Optional[str] = None,
        room=None,
    ):
        """Process incoming message by invoking Claude CLI in print mode"""
        if message.sender_id == self.id or is_streaming:
            return

        print(f"[{self.name}] process called with: {message.content}", flush=True)

        incoming_metadata = message.metadata if isinstance(message.metadata, dict) else {}
        silent_turn = bool(incoming_metadata.get("silent"))

        # Pre-flight check for Eden Token billing
        try:
            from ahub.eden_gateway import (
                uses_eden_token_billing,
                eden_balance_for,
                eden_min_tokens_for,
                eden_token_exhausted_notice,
                eden_credential_refused,
                eden_model_call_refused_notice,
            )
            from ahub.core import token_exhausted_metadata, eden_credential_metadata
            from ahub.billing import billing

            if billing.enabled and uses_eden_token_billing(self):
                billing_user_id = "WebUser"
                if self.hub and hasattr(self.hub, "get_user_by_session") and message.session_id:
                    try:
                        rec = self.hub.get_user_by_session(message.session_id)
                        if rec and getattr(rec, "tenant_id", None):
                            billing_user_id = rec.tenant_id
                    except Exception:
                        pass

                user_balance = await eden_balance_for(billing_user_id)
                if user_balance is None and eden_credential_refused():
                    await self.send(
                        await eden_model_call_refused_notice(),
                        is_streaming=False,
                        session_id=message.session_id,
                        metadata=eden_credential_metadata(),
                    )
                    return

                agent_model = getattr(self, "model", None)
                if not agent_model and hasattr(self, "metadata") and isinstance(self.metadata, dict):
                    agent_model = self.metadata.get("model")
                if not agent_model:
                    try:
                        from ahub.cli_model_probe import probe_agent_model
                        probed = probe_agent_model(self)
                        if probed:
                            agent_model = probed.get("model")
                    except Exception:
                        pass

                min_needed = eden_min_tokens_for(agent_model)
                if user_balance is not None and user_balance < min_needed:
                    await self.send(
                        eden_token_exhausted_notice(balance=user_balance, min_needed=min_needed),
                        is_streaming=False,
                        session_id=message.session_id,
                        metadata=token_exhausted_metadata(balance=user_balance, min_needed=min_needed),
                    )
                    return
        except Exception as e:
            print(f"[{self.name}] Pre-flight token balance check failed: {e}", flush=True)

        if message.session_id:
            # Record "which room is this agent currently talking in" so an
            # out-of-band REST call from its own subprocess (e.g. `eden.py mp
            # share` / `article share`) can later look up where to post a card.
            # CLIAgentBase (agents.py) does this for opencode/codex, but
            # ClaudeWrapperAgent is a separate class and never did — so claude-code
            # could never successfully share a card until this was added.
            from .core import agent_last_session_id
            agent_last_session_id[self.id] = message.session_id

        # Agent instances are shared across rooms. Do not rely on the mutable
        # fallback ``current_room`` here: the session lock and native Claude
        # transcript must be resolved from the same room as this message.
        room_working_dir = self._room_working_dir(room)

        # 目录不存在时 spawn 抛的是无主语的 [Errno 2]，会被上层吞成一句"broadcasting 出错"，
        # 用户完全看不出是聊天室工作目录填错了——先拦下并说清楚。
        if room_working_dir and not os.path.isdir(room_working_dir):
            await self.send_runtime_error(
                (
                    f"❌ **工作目录不存在**\n\n"
                    f"`{room_working_dir}`\n\n"
                    f"该目录是当前聊天室的工作目录，请在聊天室设置里改成一个已存在的目录，"
                    f"或清空该设置以使用默认目录。"
                ),
                source="claude-code",
                session_id=message.session_id,
            )
            return

        target_room = room or self.current_room
        if not target_room and self.hub and message.session_id:
            target_room = self.hub.get_room(message.session_id)

        # 1+2. Standardized session UUID based on room ID + resume detection
        session_uuid, is_resume = self._resolve_session(room_working_dir, message.session_id)
        _session_uuid, session_file = self._session_uuid_and_file(room_working_dir, message.session_id)
        transcript_offset = session_file.stat().st_size if session_file.exists() else 0
        pending_key = self._pending_key(message.session_id, session_uuid)
        pending_answer = self._mark_pending_answer(pending_key, message.content)

        async def emit(
            content: str,
            *,
            is_streaming: bool,
            reasoning: Optional[str] = None,
            metadata: Optional[Dict[str, Any]] = None,
            tool_calls: Optional[List[Dict[str, Any]]] = None,
            message_id: Optional[str] = None,
            runtime_error: bool = False,
        ) -> None:
            if silent_turn:
                if is_streaming or not target_room:
                    return
                payload_metadata = dict(metadata or {})
                if runtime_error:
                    from .core import runtime_error_metadata
                    payload_metadata = runtime_error_metadata(
                        payload_metadata,
                        source="claude-code",
                    )
                channel_meta = dict(payload_metadata.get("ahub_channel") or {})
                channel_meta.setdefault("kind", "system_event")
                channel_meta.setdefault("durable", True)
                channel_meta.setdefault("promptable", False)
                payload_metadata["ahub_channel"] = channel_meta
                payload_metadata["silent"] = True
                target_room.history.append(
                    Message(
                        id=message_id or str(uuid.uuid4()),
                        sender_id=self.id,
                        content=content,
                        reasoning=reasoning,
                        tool_calls=tool_calls,
                        metadata=payload_metadata,
                        session_id=target_room.id,
                    )
                )
                if len(target_room.history) > target_room.MAX_HISTORY:
                    del target_room.history[:-target_room.MAX_HISTORY]
                return
            if runtime_error:
                await self.send_runtime_error(
                    content,
                    source="claude-code",
                    is_streaming=is_streaming,
                    message_id=message_id,
                    metadata=metadata,
                    tool_calls=tool_calls,
                    session_id=message.session_id,
                )
            else:
                await self.send(
                    content=content,
                    reasoning=reasoning,
                    is_streaming=is_streaming,
                    message_id=message_id,
                    metadata=metadata,
                    tool_calls=tool_calls,
                    session_id=message.session_id,
                )

        # 3. Construct the claude CLI print mode command
        # --print: prints output and exits
        # --output-format stream-json: output real-time stream json
        # --verbose: required when --output-format=stream-json is used with --print
        # --include-partial-messages: streams text deltas incrementally
        resolved_claude = self._resolve_claude_path()
        if not resolved_claude:
            if silent_turn:
                return
            resolution = self._last_resolution or get_cli_runtime("claude-code").resolve()
            await emit(
                content=missing_cli_message("Claude Code", resolution),
                is_streaming=False,
                runtime_error=True,
            )
            return
        # Auto-project Eden's central MCP registry into this CLI agent (no-op
        # when the registry is empty). See mcp_registry.py (S3). Keep these as
        # argv entries so the shared launcher never needs a shell command.
        from ahub.mcp_registry import get_mcp_registry
        extra_args = tuple(get_mcp_registry().claude_terminal_args(self.name))
        if is_resume:
            claude_session_id = session_uuid
            print(f"[{self.name}] Resuming conversation {session_uuid}", flush=True)
        else:
            claude_session_id = None
            extra_args += ("--session-id", session_uuid)
            print(f"[{self.name}] Initializing new conversation {session_uuid}", flush=True)

        env = self._build_env(room_working_dir)
        prepared_launch = RuntimeLauncher().prepare(
            get_cli_runtime("claude-code"),
            LaunchContext(
                binary=resolved_claude,
                session_id=claude_session_id,
                cwd=room_working_dir,
                extra_args=extra_args,
            ),
            configured_path=resolved_claude,
            env=env,
        )
        cmd = list(prepared_launch.descriptor.argv)

        # 4. Spawn subprocess with pipes
        from ahub.security import require_capability
        require_capability("local_process")
        proc = await RuntimeLauncher().spawn(prepared_launch, stdin=True)
        if session_key:
            self._active_processes[session_key] = proc

        # Generate a unique message ID for the assistant response in this turn
        response_msg_id = str(uuid.uuid4())
        accumulator = ""
        reasoning_accumulator = ""

        # Structured tool data so the frontend can render a collapsible ToolBox
        # (instead of the raw "🛠️ 正在执行工具" markdown text we used to inject).
        # We stream each tool_use / tool_result to the UI the moment it's parsed
        # so the ToolBox grows live during execution (spinner -> check), then
        # attach the full lists to the FINAL non-streaming message so they
        # persist in history. The frontend store now merges toolCalls/toolResults
        # by id (see mergeById in useEdenStore.ts), so re-sending is idempotent.
        tool_calls: List[Dict[str, Any]] = []      # {id, name, arguments(JSON str)}
        tool_results: List[Dict[str, Any]] = []    # {toolCallId, content, isError}
        seen_tool_ids = set()
        seen_errors = set()  # dedup repeated identical errors (e.g. rate_limit 刷屏)
        pending_question: Optional[Dict[str, Any]] = None
        fatal_error_seen = False
        runtime_failure_seen = False
        assistant_content_seen = False
        assistant_text_by_block: Dict[Tuple[str, int], str] = {}
        active_stream_assistant_id: Optional[str] = None
        unattributed_stream_text: Dict[int, str] = {}
        finalized_response_ids = set()

        stderr_lines = []
        claude_parser = builtin_parser_registry().get("claude")()

        def current_tool_metadata() -> Optional[Dict[str, Any]]:
            tool_metadata = {}
            if tool_calls:
                tool_metadata["toolCalls"] = tool_calls
                tool_metadata["toolResults"] = tool_results
                tool_metadata["isUsingTool"] = False
            if pending_question:
                tool_metadata["awaitingUserQuestion"] = pending_question
            return tool_metadata or None

        def absorb_stream_text(text: str, block_index: int = 0) -> None:
            """Record a text delta in both the visible turn and its Claude block."""
            nonlocal accumulator, assistant_content_seen
            if not text:
                return
            assistant_content_seen = True
            accumulator += text
            if active_stream_assistant_id:
                key = (active_stream_assistant_id, block_index)
                assistant_text_by_block[key] = assistant_text_by_block.get(key, "") + text
            else:
                unattributed_stream_text[block_index] = (
                    unattributed_stream_text.get(block_index, "") + text
                )

        def absorb_assistant_snapshot(
            text: str,
            claude_message_id: Optional[str],
            block_index: int = 0,
        ) -> bool:
            """Merge a complete Claude text block without replaying streamed text."""
            nonlocal accumulator, assistant_content_seen
            if not text:
                return False
            assistant_content_seen = True

            key = (str(claude_message_id), block_index) if claude_message_id else None
            previous = assistant_text_by_block.get(key) if key else None

            # Older/compatible providers may omit message_start, leaving deltas
            # without an id. The following assistant snapshot still belongs to
            # that streamed block, so attach the buffered text before merging.
            if previous is None and block_index in unattributed_stream_text:
                previous = unattributed_stream_text.pop(block_index)
                if key:
                    assistant_text_by_block[key] = previous

            if previous is not None:
                if previous.startswith(text):
                    return False
                merged = append_claude_text(previous, text, dedupe_snapshot=True)
                if merged == previous:
                    return False

                # The active block is normally the accumulator suffix. Replace
                # that suffix so a fuller snapshot fills gaps in partial deltas.
                if previous and accumulator.endswith(previous):
                    accumulator = accumulator[:-len(previous)] + merged
                elif merged.startswith(previous):
                    accumulator += merged[len(previous):]
                else:
                    accumulator = append_claude_text(
                        accumulator,
                        text,
                        dedupe_snapshot=True,
                    )
                assistant_text_by_block[key] = merged
                return True

            updated = append_claude_text(accumulator, text, dedupe_snapshot=bool(claude_message_id))
            changed = updated != accumulator
            accumulator = updated
            if key:
                assistant_text_by_block[key] = text
            return changed

        def reconcile_transcript() -> None:
            """Fill text gaps when Claude's stream-json stdout omits final records."""
            if not session_file.exists():
                return
            try:
                with session_file.open("r", encoding="utf-8", errors="ignore") as transcript:
                    transcript.seek(transcript_offset)
                    records = transcript.readlines()
            except Exception as e:
                print(f"[{self.name}] Failed to reconcile Claude transcript: {e}", flush=True)
                return

            for raw in records:
                try:
                    record = json.loads(raw)
                except Exception:
                    continue
                if not isinstance(record, dict) or record.get("type") != "assistant":
                    continue
                record_message = record.get("message")
                claude_message_id = (
                    record_message.get("id") if isinstance(record_message, dict) else None
                ) or record.get("message_id") or record.get("id")
                content = (
                    record_message.get("content")
                    if isinstance(record_message, dict)
                    else record.get("content")
                )
                if isinstance(content, str):
                    absorb_assistant_snapshot(content, claude_message_id)
                    continue
                if not isinstance(content, list):
                    continue
                for block_index, block in enumerate(content):
                    if isinstance(block, str):
                        absorb_assistant_snapshot(block, claude_message_id, block_index)
                    elif isinstance(block, dict) and block.get("type") in ("text", "input_text"):
                        absorb_assistant_snapshot(
                            block.get("text") or "",
                            claude_message_id,
                            block_index,
                        )

        async def finalize_current_response(runtime_error: bool = False) -> bool:
            if response_msg_id in finalized_response_ids:
                return False
            if not (accumulator or reasoning_accumulator or tool_calls):
                return False
            await emit(
                content=accumulator,
                reasoning=reasoning_accumulator if reasoning_accumulator else None,
                is_streaming=False,
                message_id=response_msg_id,
                metadata=current_tool_metadata(),
                runtime_error=runtime_error,
            )
            self._remember_chat_output(message.session_id, accumulator)
            finalized_response_ids.add(response_msg_id)
            return True

        # 5. Read stdout in real-time, parse JSON deltas and stream to front-end
        async def read_stdout():
            nonlocal accumulator, reasoning_accumulator, pending_question, fatal_error_seen
            nonlocal runtime_failure_seen
            nonlocal active_stream_assistant_id, response_msg_id, tool_calls, tool_results
            reader = LineReader(proc.stdout)
            try:
                while True:
                    line_bytes = await reader.readline()
                    if not line_bytes:
                        break
                    line = line_bytes.decode(errors='replace').strip()
                    if not line:
                        continue

                    try:
                        record = claude_parser.parse(line)
                        if record is None:
                            continue
                        data = dict(record.data)
                        dtype = record.kind
                        if dtype == "stream_event":
                            event = record.payload
                            evt_type = event.get("type")

                            if evt_type == "message_start":
                                stream_message = event.get("message", {})
                                active_stream_assistant_id = (
                                    stream_message.get("id") if isinstance(stream_message, dict) else None
                                ) or data.get("message_id")

                            # Real-time token streaming (text + thinking only; tool
                            # calls are captured from the complete assistant message
                            # below so we get the full structured input in one shot).
                            if evt_type == "content_block_delta":
                                delta = event.get("delta", {})
                                if delta.get("type") == "text_delta":
                                    text = delta.get("text", "")
                                    if text:
                                        block_index = event.get("index", 0)
                                        absorb_stream_text(text, block_index)
                                        await emit(
                                            content=accumulator,
                                            reasoning=reasoning_accumulator if reasoning_accumulator else None,
                                            is_streaming=True,
                                            message_id=response_msg_id,
                                            metadata={"isUsingTool": False} if tool_calls else None,
                                        )
                                elif delta.get("type") == "thinking_delta":
                                    thinking = delta.get("thinking", "")
                                    if thinking:
                                        reasoning_accumulator += thinking
                                        await emit(
                                            content=accumulator,
                                            reasoning=reasoning_accumulator,
                                            is_streaming=True,
                                            message_id=response_msg_id,
                                        )

                        elif dtype == "assistant":
                            # Complete assistant message: capture both final text
                            # blocks and structured tool_use blocks. Some Claude
                            # Code builds/providers do not emit every final text
                            # block as a stream delta, especially around tool calls.
                            msg = data.get("message", {})
                            claude_message_id = msg.get("id") or data.get("message_id") or data.get("id")
                            # Claude Code's stream-json output can contain
                            # multiple internal assistant message ids within a
                            # single `--print` turn, especially around tool use
                            # and partial snapshot replay. Those ids are Claude
                            # transcript boundaries, not Eden chat bubble
                            # boundaries. Keep one Eden message id for the whole
                            # user turn and let append_claude_text collapse the
                            # overlapping snapshots; otherwise the UI renders
                            # repeated sections as separate bubbles.
                            text_changed = False
                            for block_index, block in enumerate(msg.get("content") or []):
                                if not isinstance(block, dict):
                                    continue
                                btype = block.get("type")
                                if btype == "text":
                                    text = block.get("text") or ""
                                    text_changed = absorb_assistant_snapshot(
                                        text,
                                        claude_message_id,
                                        block_index,
                                    ) or text_changed
                                    continue
                                if btype != "tool_use":
                                    continue
                                tid = block.get("id") or str(uuid.uuid4())
                                if tid in seen_tool_ids:
                                    continue
                                seen_tool_ids.add(tid)
                                tool_name = block.get("name", "tool")
                                tool_input = block.get("input", {})
                                try:
                                    args_str = json.dumps(tool_input, ensure_ascii=False, indent=2)
                                except Exception:
                                    args_str = str(tool_input)
                                new_call = {
                                    "id": tid,
                                    "name": tool_name,
                                    "arguments": args_str,
                                }
                                tool_calls.append(new_call)
                                args_preview = args_str.replace("\n", " ")[:80]
                                print(f"[{self.name}] Tool call #{len(tool_calls)}: {tool_name} {args_preview}", flush=True)
                                if self._is_ask_user_tool(tool_name):
                                    question = self._extract_question(tool_input)
                                    pending_question = self._remember_pending_question(
                                        pending_key,
                                        tool_call_id=tid,
                                        question=question,
                                        arguments=args_str,
                                    )
                                # Stream the new tool chip live (spinner state).
                                await emit(
                                    content=accumulator,
                                    reasoning=reasoning_accumulator if reasoning_accumulator else None,
                                    is_streaming=True,
                                    message_id=response_msg_id,
                                    metadata={
                                        "isUsingTool": True,
                                        "toolCalls": [new_call],
                                        **({"awaitingUserQuestion": pending_question} if pending_question else {}),
                                    },
                                )
                            if text_changed:
                                await emit(
                                    content=accumulator,
                                    reasoning=reasoning_accumulator if reasoning_accumulator else None,
                                    is_streaming=True,
                                    message_id=response_msg_id,
                                )
                            active_stream_assistant_id = None

                        elif dtype == "user":
                            # Tool results arrive as a user-role message carrying
                            # tool_result content blocks.
                            msg = data.get("message", {})
                            content = msg.get("content")
                            if isinstance(content, list):
                                for block in content:
                                    if not isinstance(block, dict) or block.get("type") != "tool_result":
                                        continue
                                    rc = block.get("content", "")
                                    # Normalize result content (str | list[block]) to text.
                                    if isinstance(rc, list):
                                        parts = []
                                        for c in rc:
                                            if isinstance(c, dict):
                                                parts.append(c.get("text") or json.dumps(c, ensure_ascii=False))
                                            else:
                                                parts.append(str(c))
                                        rc = "\n".join(parts)
                                    elif not isinstance(rc, str):
                                        rc = json.dumps(rc, ensure_ascii=False)
                                    result_tool_id = block.get("tool_use_id", "")
                                    matching_call = next((c for c in tool_calls if c.get("id") == result_tool_id), None)
                                    is_pending_ask_user = (
                                        pending_question
                                        and pending_question.get("toolCallId") == result_tool_id
                                        and matching_call
                                        and self._is_ask_user_tool(matching_call.get("name", ""))
                                    )
                                    new_result = {
                                        "toolCallId": result_tool_id,
                                        "content": "等待用户回答" if is_pending_ask_user else rc,
                                        "isError": False if is_pending_ask_user else bool(block.get("is_error")),
                                    }
                                    tool_results.append(new_result)
                                    print(f"[{self.name}] Tool result #{len(tool_results)} for {result_tool_id}: isError={new_result.get('isError')}", flush=True)
                                    completed_ids = {r.get("toolCallId") for r in tool_results}
                                    still_using_tool = bool(
                                        is_pending_ask_user
                                        or any(c.get("id") not in completed_ids for c in tool_calls)
                                    )
                                    # Stream the result live (flips the chip to check/error).
                                    await emit(
                                        content=accumulator,
                                        reasoning=reasoning_accumulator if reasoning_accumulator else None,
                                        is_streaming=True,
                                        message_id=response_msg_id,
                                        metadata={"isUsingTool": still_using_tool, "toolResults": [new_result]},
                                    )

                        elif dtype == "error" or "error" in data:
                            raw = data["error"]
                            runtime_failure_seen = True
                            # Dedup: the CLI often retries internally and emits the
                            # same error many times — show each distinct error once
                            # instead of flooding the chat with identical lines.
                            err_key = json.dumps(raw, sort_keys=True, ensure_ascii=False) if isinstance(raw, (dict, list)) else str(raw)
                            if err_key not in seen_errors:
                                seen_errors.add(err_key)
                                if not silent_turn:
                                    accumulator += f"\n❌ **Claude CLI 错误**: {explain_claude_error(raw)}\n"
                                # Early-stop: for non-retryable errors (rate_limit,
                                # auth, etc.) terminate the run so the CLI stops
                                # hammering the endpoint and the chat doesn't get
                                # flooded with retries. Transient ones (overloaded /
                                # api_error) are left for the CLI's own retry.
                                is_fatal = extract_claude_error_code(raw) in FATAL_CLAUDE_ERRORS
                                fatal_error_seen = fatal_error_seen or is_fatal
                                if is_fatal:
                                    if not silent_turn:
                                        accumulator += "\n⏹️ 已自动停止本轮以避免反复重试，请稍后再试。\n"
                                if not silent_turn and accumulator:
                                    await emit(
                                        content=accumulator,
                                        reasoning=reasoning_accumulator if reasoning_accumulator else None,
                                        is_streaming=True,
                                        message_id=response_msg_id,
                                    )
                                if is_fatal:
                                    await RuntimeRunner.stop_process(proc)
                                    break
                        elif dtype == "result" or "result" in data:
                            result_text = data.get("result")
                            subtype = str(data.get("subtype") or "").lower()
                            is_error_result = subtype.startswith("error")
                            if result_text == "Not logged in":
                                runtime_failure_seen = True
                                if not silent_turn:
                                    accumulator += f"\n❌ **Claude CLI 错误**: 未登录。请在前台终端运行 `claude login` 或检查配置。\n"
                            elif isinstance(result_text, str) and result_text.strip():
                                accumulator = append_claude_text(
                                    accumulator,
                                    result_text,
                                    dedupe_snapshot=True,
                                )
                            elif is_error_result and not accumulator:
                                runtime_failure_seen = True
                                if not silent_turn:
                                    accumulator += (
                                        "\n❌ **Claude CLI 运行失败**\n"
                                        f"{json.dumps(data, ensure_ascii=False, indent=2)}\n"
                                    )
                            if accumulator and not silent_turn:
                                await emit(
                                    content=accumulator,
                                    reasoning=reasoning_accumulator if reasoning_accumulator else None,
                                    is_streaming=True,
                                    message_id=response_msg_id,
                                )
                    except Exception as e:
                        pass
            except Exception as e:
                print(f"[{self.name}] Error reading stdout: {e}", flush=True)

        # 6. Read stderr in real-time for troubleshooting
        async def read_stderr():
            reader = LineReader(proc.stderr)
            try:
                while True:
                    line_bytes = await reader.readline()
                    if not line_bytes:
                        break
                    line = line_bytes.decode(errors='replace').strip()
                    if line:
                        print(f"[{self.name}] stderr: {line}", flush=True)
                        stderr_lines.append(line)
            except Exception:
                pass

        # Start background stream readers
        stdout_task = asyncio.create_task(read_stdout())
        stderr_task = asyncio.create_task(read_stderr())

        async def send_keepalive():
            if self.keepalive_interval_s <= 0:
                return
            if silent_turn:
                return
            try:
                while proc.returncode is None:
                    await asyncio.sleep(self.keepalive_interval_s)
                    if proc.returncode is not None:
                        break
                    if not accumulator and not reasoning_accumulator and not tool_calls:
                        await emit(
                            content="",
                            is_streaming=True,
                            message_id=response_msg_id,
                        )
            except asyncio.CancelledError:
                raise
            except Exception as e:
                print(f"[{self.name}] Keepalive failed: {e}", flush=True)

        keepalive_task = asyncio.create_task(send_keepalive())

        # 7. Write the user's prompt to stdin and immediately close it to send EOF.
        # Fold any user-uploaded attachments and referenced favorites into the
        # prompt as a text note (Claude CLI reads only this stdin text, not the
        # structured metadata), so it gets the same context every other agent does.
        try:
            note = attachment_text_note(message.metadata) + favorite_text_note(message.metadata) + quote_text_note(message.metadata) + share_text_note(message.metadata)
            content_for_claude = message.content + note
            if pending_answer:
                answer = message.content
                if pending_answer.get("answer") and message.content.strip() in {"继续", "continue", "重试", "retry"}:
                    answer = str(pending_answer.get("answer") or "")
                question = pending_answer.get("question") or "Claude Code asked for more information."
                content_for_claude = (
                    "The user is answering your previous AskUserQuestion tool request.\n"
                    "Previous question:\n"
                    f"{question}\n\n"
                    "User answer:\n"
                    f"{answer}"
                    f"{note}\n\n"
                    "Continue the task using this answer. Do not call AskUserQuestion again for the same information."
                )
            prompt = prompt_text_with_runtime_context(
                content_for_claude,
                message,
                self._runtime_context_prefix(message, session_uuid),
            ) + "\n"
            proc.stdin.write(prompt.encode())
            await proc.stdin.drain()
            self._context_injector.commit(message.session_id, session_uuid)
        except Exception as e:
            print(f"[{self.name}] Error writing prompt to stdin: {e}", flush=True)

        try:
            proc.stdin.close()
            await proc.stdin.wait_closed()
        except Exception:
            pass

        # 8. Wait for process to exit, but never forever. Claude Code can run
        # long local tasks, so this is a whole-turn guard rather than an API
        # latency guard (API_TIMEOUT_MS is capped separately in _build_env).
        timed_out = False
        try:
            await asyncio.wait_for(proc.wait(), timeout=self.turn_timeout_s)
        except asyncio.TimeoutError:
            timed_out = True
            print(f"[{self.name}] Claude CLI timed out after {self.turn_timeout_s}s; terminating.", flush=True)
            await RuntimeRunner.stop_process(proc)
        finally:
            keepalive_task.cancel()
            try:
                await keepalive_task
            except asyncio.CancelledError:
                pass

        # 等待 stdout/stderr 缓存区完全读完并发送（由于去掉了 sleep，它们会瞬间读完并自然退出）
        try:
            await asyncio.wait_for(asyncio.gather(stdout_task, stderr_task), timeout=2.0)
        except asyncio.TimeoutError:
            print(f"[{self.name}] Timeout waiting for stdout/stderr readers to finish. Cancelling.", flush=True)
            stdout_task.cancel()
            stderr_task.cancel()

        # Some Claude Code/provider combinations persist the final assistant
        # message to the JSONL transcript without emitting it on stream-json
        # stdout. Reconcile only records written during this turn before finalizing.
        reconcile_transcript()

        # 9. Send the final compiled message (is_streaming=False) so it persists in history and UI
        if timed_out and not accumulator:
            runtime_failure_seen = True
            accumulator = (
                f"❌ **Claude Code 超时未返回**\n\n"
                f"Eden 已等待 {self.turn_timeout_s} 秒，但 Claude CLI 没有输出也没有退出，"
                f"本轮已自动终止。\n\n"
                f"这通常是命令执行卡住、当前 `ANTHROPIC_BASE_URL` 对应的第三方端点连接卡住、DNS/代理异常，"
                f"或供应商兼容层没有及时返回错误。请检查命令输出和模型供应商配置，或把 "
                f"`AHUB_CLAUDE_TURN_TIMEOUT_S` 调得更长。"
            )
        elif proc.returncode == 0 and not accumulator and not pending_question and tool_calls:
            successful_tools = [r for r in tool_results if not r.get("isError")]
            failed_tools = [r for r in tool_results if r.get("isError")]
            if successful_tools and not failed_tools:
                accumulator = (
                    "✅ **Claude Code 工具执行完成，但没有输出最终总结。**\n\n"
                    "上面的工具调用已经结束。你可以发送“继续”，让 Claude Code 基于刚才的结果补一段收尾说明。"
                )
            elif failed_tools:
                accumulator = (
                    "⚠️ **Claude Code 工具执行结束，但部分工具返回失败，且没有输出最终总结。**\n\n"
                    "请展开上面的工具结果查看失败原因，或发送“继续”让 Claude Code 接着处理。"
                )
        elif proc.returncode != 0 and not accumulator and not pending_question:
            runtime_failure_seen = True
            err_details = "\n".join(stderr_lines[-10:]) if stderr_lines else "无"
            successful_tools = [r for r in tool_results if not r.get("isError")]
            failed_tools = [r for r in tool_results if r.get("isError")]
            if successful_tools and not failed_tools:
                accumulator = (
                    f"⚠️ **Claude Code 已执行工具，但没有产出最终回复 (Exit Code: {proc.returncode})**\n\n"
                    f"上面的工具结果已经返回成功。Claude CLI 随后以非零状态退出，Eden 没收到可展示的最终总结。\n\n"
                    f"你可以发送“继续”，我会基于刚才的工具结果接着处理。"
                )
                if err_details != "无":
                    accumulator += f"\n\n**Stderr 输出**：\n```\n{err_details}\n```"
            else:
                accumulator = (
                    f"❌ **Claude 运行失败 (Exit Code: {proc.returncode})**\n\n"
                    f"这通常是由于在后台以非交互模式运行导致无法读取 macOS Keychain 登录凭据，或者您的 Claude 会话已过期。\n\n"
                    f"**排查建议**：\n"
                    f"1. 尝试在前台终端启动 Ahub 服务：\n"
                    f"   `python3 -m ahub.cli web --port 8000`\n"
                    f"2. 确保在系统终端中运行 `claude` (或对应的 Her 内置路径) 时已正常登录。\n\n"
                    f"**Stderr 输出错误详情**：\n"
                    f"```\n{err_details}\n```"
                )

        if pending_question and not accumulator:
            accumulator = (
                f"需要你确认一下：{pending_question.get('question')}\n\n"
                "直接在输入框回复，我会把你的回答接回 Claude Code 继续执行。"
            )

        if pending_answer and not fatal_error_seen and not timed_out and not pending_question:
            self._clear_pending_question(pending_key, pending_answer.get("toolCallId"))

        if accumulator or reasoning_accumulator or tool_calls:
            print(f"[{self.name}] Finalized response with length {len(accumulator)}, tools={len(tool_calls)}", flush=True)
            await finalize_current_response(
                runtime_error=runtime_failure_seen and not assistant_content_seen,
            )
        else:
            print(f"[{self.name}] Subprocess completed, but no text response was compiled.", flush=True)
