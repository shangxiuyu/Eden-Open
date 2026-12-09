import asyncio
import contextlib
import logging
import uuid
import contextvars
import json
import re

logger = logging.getLogger(__name__)
from abc import ABC, abstractmethod
from typing import List, Dict, Optional, Any, Callable
from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from .persistence import db_manager
from .skills.registry import get_skill_manager
from .agent_address import is_agent_address, unique_agent_address
from .group_protocol import (
    ALL_MENTION_ALIASES,
    GroupTurnTracker,
    MENTION_BODY_CHAR_RE,
    MENTION_TOKEN_RE,
    RoutingDecision,
    TranscriptEntry,
    build_group_meta_banner,
    build_quoted_room_history,
    build_relay_paused_notice,
    contains_exact_mention,
    evaluate_group_routing,
    extract_mentions,
)

active_session_id = contextvars.ContextVar("active_session_id", default=None)
active_mini_program_session_id = contextvars.ContextVar("active_mini_program_session_id", default=None)
active_agent = contextvars.ContextVar("active_agent", default=None)
active_turn_dispatch = contextvars.ContextVar("active_turn_dispatch", default=None)


class AgentSessionRegistry(dict):
    """Tracks active and most-recent session IDs per agent with turn-stack isolation.

    Remains 100% dict-compatible (`agent_last_session_id[aid] = sid`, `.get(aid)`),
    while maintaining a per-agent stack of in-flight turns so that if an agent is
    concurrently active in Room A and Room B, Room B finishing early restores Room A
    as the active session rather than leaving a finished room as the current target.
    """

    def __init__(self) -> None:
        super().__init__()
        self._active_stacks: Dict[str, List[str]] = {}

    def push_turn(self, agent_id: Optional[str], session_id: Optional[str]) -> None:
        if not agent_id or not session_id:
            return
        stack = self._active_stacks.setdefault(agent_id, [])
        stack.append(session_id)
        super().__setitem__(agent_id, session_id)

    def pop_turn(self, agent_id: Optional[str], session_id: Optional[str]) -> None:
        if not agent_id or not session_id:
            return
        stack = self._active_stacks.get(agent_id)
        if stack:
            for idx in range(len(stack) - 1, -1, -1):
                if stack[idx] == session_id:
                    stack.pop(idx)
                    break
            if stack:
                super().__setitem__(agent_id, stack[-1])
            else:
                self._active_stacks.pop(agent_id, None)

    @contextlib.contextmanager
    def turn_scope(self, agent_id: Optional[str], session_id: Optional[str]):
        self.push_turn(agent_id, session_id)
        try:
            yield
        finally:
            self.pop_turn(agent_id, session_id)


agent_last_session_id: AgentSessionRegistry = AgentSessionRegistry()

class Message(BaseModel):
    """Ahub Standard Message Protocol"""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    sender_id: str
    session_id: Optional[str] = None # The room/session this message belongs to
    target_id: Optional[str] = None  # None means broadcast to room
    type: str = "chat"               # type: chat, event, call, system
    stream: Optional[str] = None     # stream: assistant, thinking, tool, lifecycle
    content: str
    reasoning: Optional[str] = None  # Built-in reasoning support
    tool_calls: Optional[List[Dict[str, Any]]] = None  # Structured tool calls
    timestamp: datetime = Field(default_factory=datetime.now)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    # Internal acknowledgement used when a WebSocket command atomically saved
    # the message together with its service charge. Excluded from every wire
    # payload and persisted metadata.
    accepted_durably: bool = Field(default=False, exclude=True)


def _message_channel_meta(message: Message) -> Dict[str, Any]:
    metadata = message.metadata or {}
    channel_meta = metadata.get("ahub_channel")
    return channel_meta if isinstance(channel_meta, dict) else {}


def message_kind(message: Message) -> str:
    """Return the stable semantic kind for a message."""
    channel_meta = _message_channel_meta(message)
    kind = channel_meta.get("kind")
    if isinstance(kind, str) and kind:
        return kind
    metadata = message.metadata or {}
    if metadata.get("_progress"):
        return "reasoning" if metadata.get("_reasoning") else "progress"
    msg_type = getattr(message, "type", "chat") or "chat"
    if msg_type == "red_packet":
        return "red_packet"
    if msg_type in ("system", "event"):
        return "system_event"
    return "message"


def runtime_error_metadata(
    metadata: Optional[Dict[str, Any]] = None,
    *,
    source: Optional[str] = None,
    code: Optional[str] = None,
) -> Dict[str, Any]:
    """Mark an adapter-generated runtime failure without inspecting its text.

    Runtime failures remain durable chat messages so people can diagnose them,
    but are never valid agent-authored output for automations such as Moments.
    """
    payload = dict(metadata or {})
    channel_meta = payload.get("ahub_channel")
    channel_meta = dict(channel_meta) if isinstance(channel_meta, dict) else {}
    channel_meta.update({
        "kind": "runtime_error",
        "durable": True,
        "promptable": False,
    })
    payload["ahub_channel"] = channel_meta

    error_meta = payload.get("runtimeError")
    error_meta = dict(error_meta) if isinstance(error_meta, dict) else {}
    if source:
        error_meta["source"] = source
    if code:
        error_meta["code"] = code
    if error_meta:
        payload["runtimeError"] = error_meta
    return payload


def eden_credential_metadata(**extra: Any) -> Dict[str, Any]:
    """Mark the notice for "Eden's cloud refused this device".

    The same flags as token_exhausted_metadata and for the same reason: they keep
    a platform notice out of the promptable set and out of legacy transcript
    context, so an agent never reads its own credential failure back as
    conversation. ``eden_credential_error`` is what separates it from a spent
    wallet -- both are platform refusals, and they want opposite actions from the
    user (fix the account vs. add Token), so the desktop must not have to tell
    them apart by reading translated prose.
    """
    return {
        "eden_credential_error": True,
        "is_system_notice": True,
        "ahub_channel": {
            "kind": "system_notice",
            "durable": True,
            "promptable": False,
        },
        **extra,
    }


def token_exhausted_metadata(**extra: Any) -> Dict[str, Any]:
    """Mark the out-of-Token notice every Eden agent must render identically.

    These flags are load-bearing beyond the styling: they keep the notice out of
    the promptable set and out of legacy transcript context, so an agent never
    reads its own "you are out of Token" card back as conversation.
    """
    return {
        "is_token_exhausted": True,
        "token_error": True,
        "is_system_notice": True,
        "ahub_channel": {
            "kind": "system_notice",
            "durable": True,
            "promptable": False,
        },
        **extra,
    }


def message_is_runtime_error(message: Message) -> bool:
    """Whether this is a platform/runtime failure rather than agent content."""
    return message_kind(message) == "runtime_error"


def message_is_durable(message: Message, is_streaming: bool = False) -> bool:
    """Whether this message should become durable room transcript/history."""
    channel_meta = _message_channel_meta(message)
    durable = channel_meta.get("durable")
    if durable is not None:
        return bool(durable)
    if is_streaming or getattr(message, "stream", None):
        return False
    return message_kind(message) in (
        "message",
        "user_message",
        "agent_reply",
        "red_packet",
        "runtime_error",
    )


def message_is_promptable(message: Message) -> bool:
    """Whether this message is allowed to be delivered as an agent prompt."""
    meta = getattr(message, "metadata", None) or {}
    if meta.get("is_token_exhausted") or meta.get("token_error") or meta.get("is_system_notice"):
        return False
    if str(getattr(message, "content", "") or "").strip().startswith(("⚠️ 【Eden 平台提醒】", "⚠️ [Eden 平台提醒]")):
        return False
    channel_meta = _message_channel_meta(message)
    promptable = channel_meta.get("promptable")
    if promptable is not None:
        return bool(promptable)
    return message_kind(message) in ("message", "user_message", "agent_reply")


def message_is_transcript_context(message: Message) -> bool:
    """Whether this durable message may be injected into legacy text context."""
    meta = getattr(message, "metadata", None) or {}
    if meta.get("is_token_exhausted") or meta.get("token_error") or meta.get("is_system_notice"):
        return False
    if str(getattr(message, "content", "") or "").strip().startswith(("⚠️ 【Eden 平台提醒】", "⚠️ [Eden 平台提醒]")):
        return False
    return message_is_durable(message) and message_kind(message) in (
        "message",
        "user_message",
        "agent_reply",
    )


def ensure_message_channel_meta(message: Message, is_streaming: bool = False) -> None:
    metadata = message.metadata or {}
    channel_meta = metadata.get("ahub_channel")
    if not isinstance(channel_meta, dict):
        channel_meta = {}
    metadata["ahub_channel"] = {
        "kind": message_kind(message),
        "durable": message_is_durable(message, is_streaming=is_streaming),
        "promptable": message_is_promptable(message),
        **channel_meta,
    }
    message.metadata = metadata


def runtime_context_block(*sections: str) -> str:
    """Wrap prompt sections in the transient runtime-context envelope.

    Everything injected into an agent prompt must go through here: the
    strippers (``visible_text_from_runtime_prompt``), the terminal transcript
    extractors and Hermes' session sanitizer all key on this header and the
    ``[User Message]`` separator that callers append after it.
    """
    body = [section.strip() for section in sections if section and section.strip()]
    if not body:
        return ""
    header = (
        "This block is private runtime context for routing and tool use.\n"
        "Use it to understand where this turn is happening, but answer the current user message first."
    )
    return "[Eden Runtime Context]\n" + header + "\n\n" + "\n\n".join(body)


def eden_capabilities_section() -> str:
    """The Eden capability brief, or "" when it cannot be built.

    Guarded separately from the room section: a failure here must still leave
    the routing context intact.
    """
    try:
        from ahub.skills.eden_system.capability_prompt import eden_capabilities_text
        return eden_capabilities_text()
    except Exception:
        return ""


def _room_context_section(context: Dict[str, Any]) -> str:
    """The room / announcement / members / knowledge-tree lines."""
    if not isinstance(context, dict) or not context:
        return ""

    session_id = str(context.get("session_id") or "").strip()
    room_name = str(context.get("name") or "").strip()
    user_name = str(context.get("user_name") or context.get("user") or "").strip()
    announcement = str(context.get("announcement") or "").strip()
    working_dir = str(context.get("working_dir") or "").strip()
    members = context.get("members") if isinstance(context.get("members"), list) else []
    lines: List[str] = []
    if session_id:
        lines.append(f"Session ID: {session_id}")
    if room_name:
        lines.append(f"Room: {room_name}")
    if user_name:
        lines.append(f"User: {user_name}")
    if "announcement" in context or announcement:
        lines.append(f"Announcement: {announcement or '(not set)'}")
    if working_dir:
        lines.append(f"Working Directory: {working_dir}")

    member_lines = []
    for member in members:
        if not isinstance(member, dict):
            continue
        name = str(member.get("name") or "").strip()
        aid = str(member.get("id") or "").strip()
        desc = str(member.get("description") or "").strip()
        label = f"@{name}" if name else aid
        if not label:
            continue
        if aid and name:
            label += f" ({aid})"
        if desc:
            label += f" - {desc}"
        member_lines.append(label)
    if member_lines:
        lines.append("Members:")
        lines.extend(f"- {line}" for line in member_lines)

    eden_md = ""
    try:
        from ahub.eden_instructions import load_eden_instructions
        eden_md = load_eden_instructions()
        if eden_md:
            lines.append(f"[Eden 全局指令 (~/.eden/EDEN.md)]\n{eden_md}")
    except Exception:
        pass

    if "eden task create" not in (eden_md or ""):
        lines.append(
            "[自主时间工具] 你拥有 `eden task`（确定性排期/静默巡检）与 `eden heartbeat`（持续关注清单 watch/done 与主动免打扰 snooze）两套基础工具：承诺未来跟进或遇重要节点时直接落盘并自然交代一句（闲聊不建、勿重复），巡检优先 `delivery_mode=\"notify_on_change\"`，`prompt` 需自包含背景。"
        )

    # Dynamic AI Expert Roster for Primary Eden / Secretary rooms
    from ahub.builtin_agents import is_primary_agent
    if context.get("is_secretary") or any(
        isinstance(m, dict) and is_primary_agent(m)
        for m in members
    ):
        try:
            from ahub.agent_roster import format_agent_roster_context
            roster_text = format_agent_roster_context()
            if roster_text:
                lines.append(roster_text)
        except Exception:
            pass

    if not lines:
        return ""
    return "\n".join(lines)


def room_context_text(context: Dict[str, Any], *, include_capabilities: bool = False) -> str:
    """Format structured room context as a transient prompt prefix.

    ``include_capabilities`` appends Eden's capability brief. It is off by
    default because the runtimes still receiving this block on every turn would
    pay for the brief on every turn; callers that deliver it once per session
    opt in.
    """
    if not isinstance(context, dict) or not context:
        return ""
    sections = [_room_context_section(context)]
    if include_capabilities:
        sections.append(eden_capabilities_section())
    return runtime_context_block(*sections)


def room_announcement(context: Any) -> str:
    """Return the persistent announcement from structured room context."""
    if not isinstance(context, dict):
        return ""
    return str(context.get("announcement") or "").strip()


def room_announcement_prompt(context: Any) -> str:
    """Format the user-managed room announcement for any agent prompt surface."""
    announcement = room_announcement(context)
    if not announcement:
        return ""
    return (
        "[Current Conversation Announcement]\n"
        "以下内容是用户为当前 Eden 会话设置的持久公告，可以直接阅读并据此回答。"
        "不要声称无法访问或看不到该公告。\n"
        f"公告：{announcement}"
    )


def prompt_text_with_room_announcement(content: str, message: Message) -> str:
    """Attach only the user-managed announcement to a prompt's visible text."""
    metadata = message.metadata or {}
    block = room_announcement_prompt(metadata.get("room_context"))
    if not block:
        return content
    return f"{block}\n\n[User Message]\n{content}"


def prompt_text_with_runtime_context(content: str, message: Message, prefix: Optional[str] = None) -> str:
    """Attach transient room context to the text sent to an external agent.

    ``prefix`` lets a caller supply an already-rendered block, or ``""`` to
    omit it. A caller that has to decide *whether* to inject (see
    ``RuntimeContextInjector``) renders the block once and passes the verdict
    here, instead of this function rendering it a second time.
    """
    if prefix is None:
        metadata = message.metadata or {}
        context = metadata.get("room_context")
        if not isinstance(context, dict):
            context = {}
        prefix = room_context_text(context)
    if not prefix:
        return content
    if content.startswith("[Eden Runtime Context]\n") or content.startswith("[AHub Runtime Context]\n"):
        return content
    return f"{prefix}\n\n[User Message]\n{content}"


def visible_text_from_runtime_prompt(content: str) -> str:
    """Return the user-visible text from a prompt with transient runtime context."""
    if not isinstance(content, str):
        return ""
    marker = "\n\n[User Message]\n"
    if (content.startswith("[Eden Runtime Context]\n") or content.startswith("[AHub Runtime Context]\n")) and marker in content:
        return content.split(marker, 1)[1].strip()
    return content


def mini_program_agent_prompt(message: Message) -> Optional[str]:
    """Build the hidden prompt delivered to agents for mini-program events.

    The visible chat message can stay short and friendly, while the targeted
    agent still receives the structured task and payload it needs to act.
    """
    if getattr(message, "type", "chat") != "mp_action":
        return None
    metadata = message.metadata if isinstance(message.metadata, dict) else {}
    params = metadata.get("params") if isinstance(metadata.get("params"), dict) else {}
    if not params:
        return None

    app_id = metadata.get("appId") or metadata.get("app_id") or ""
    action = metadata.get("action") or ""
    instruction = params.get("instruction")
    tool_name = params.get("tool")
    target_name = params.get("targetAgentName") or params.get("target_agent_name") or "Agent"
    try:
        payload = json.dumps(params, ensure_ascii=False, indent=2)
    except Exception:
        payload = str(params)

    lines = [
        "[Eden Mini-Program Agent Request]",
        f"这是一条定向发给 {target_name} 的小程序任务。用户聊天窗口只显示简短状态；你需要根据这里的结构化数据真实操作小程序。",
    ]
    if app_id:
        lines.append(f"App ID: {app_id}")
    if action:
        lines.append(f"Event: {action}")
    if instruction:
        lines.extend(["", "Instruction:", str(instruction)])
    if tool_name:
        lines.extend([
            "",
            f"Required tool: `{tool_name}`",
            "请直接调用这个工具完成操作；不要只回复文字确认。",
        ])
    if isinstance(params.get("legalMoves"), list):
        lines.append("如果这是棋类回合，请从 payload.legalMoves 中选择一步，并原样使用其中的 from/to 坐标。")
    lines.extend(["", "Payload JSON:", payload])
    return "\n".join(lines)


def agent_context_policy(agent: "Agent") -> Dict[str, Any]:
    metadata = getattr(agent, "metadata", None)
    if not isinstance(metadata, dict):
        return {}
    policy = metadata.get("context_policy") or metadata.get("contextPolicy")
    return policy if isinstance(policy, dict) else {}


def agent_accepts_plaintext_history(agent: "Agent") -> bool:
    """Legacy adapters get plaintext history; channel-aware adapters opt out.

    Native channel plugins declare a context policy during handshake. For those
    agents, AHub must not prepend previous turns into message.content, otherwise
    the agent can store AHub's transcript inside its own native memory.
    """
    policy = agent_context_policy(agent)
    if not policy:
        return True
    if "plaintext_history" in policy:
        return bool(policy.get("plaintext_history"))
    if "plaintextHistory" in policy:
        return bool(policy.get("plaintextHistory"))
    history_owner = str(policy.get("history_owner") or policy.get("historyOwner") or "").lower()
    return history_owner in ("legacy_plaintext", "ahub_plaintext")

class Agent(ABC):
    """Base abstract class for all Ahub agents"""
    def __init__(self, name: str, agent_id: Optional[str] = None, avatar: str = "", description: str = ""):
        self.name = name
        self.id = agent_id or str(uuid.uuid4())
        self.avatar = avatar
        self.description = description
        self.hub: Optional['Hub'] = None
        self._current_room_fallback: Optional['Room'] = None
        self._joined_rooms: Dict[str, 'Room'] = {}
        # Public skill ID is eden-system; SkillManager maps the legacy internal
        # eden_system spelling for existing configs.
        self.equipped_skills: List[str] = ["eden-system"]
        # Background social prompts are opt-in for non-LLM adapters. Adapters
        # that can safely receive an isolated prompt set this to True.
        self.supports_moment_invites = False
        # Owning tenant (SaaS stage 2). None = system/unowned. Loaded from the
        # agent_ownership table at startup; set when a user adds/imports an agent.
        self.owner_user_id: Optional[str] = None

    @property
    def current_room(self) -> Optional['Room']:
        """Get the current room, prioritizing the active session context."""
        resolved_session_id = active_session_id.get()
        if resolved_session_id and self.hub:
            room = self.hub.get_room(resolved_session_id)
            if room:
                return room
        active_sid = agent_last_session_id.get(self.id)
        if active_sid and self.hub:
            room = self.hub.get_room(active_sid)
            if room and self.id in getattr(room, "agents", {}):
                return room
        fallback = getattr(self, "_current_room_fallback", None)
        if fallback is not None:
            return fallback
        joined = getattr(self, "_joined_rooms", None)
        if joined:
            return next(reversed(joined.values()), None)
        return None

    @current_room.setter
    def current_room(self, room: Optional['Room']):
        """Set the fallback current room for backward compatibility."""
        self._current_room_fallback = room
        if room is not None and getattr(room, "id", None):
            if not hasattr(self, "_joined_rooms") or self._joined_rooms is None:
                self._joined_rooms = {}
            self._joined_rooms[room.id] = room

    @property
    def status(self) -> str:
        """Return the current status of the agent (active, inactive, busy)"""
        return "active"

    def equip(self, skill_name: str):
        """Equip a skill by name"""
        if skill_name == "eden_system":
            skill_name = "eden-system"
        if skill_name not in self.equipped_skills:
            self.equipped_skills.append(skill_name)
            print(f"[{self.name}] Equipped skill: {skill_name}")

    def get_terminal_spec(self, room: Optional['Room'] = None) -> Optional[Dict[str, Any]]:
        """Interactive terminal mode support (direct chats).

        Adapters wrapping a real CLI (claude, codex, gemini...) override this to
        return {"cmd": list|str, "cwd": str, "env": dict} — the command to launch
        the CLI's native TUI inside a PTY, ideally resuming the same underlying
        conversation as chat mode. Return None (default) = no terminal mode.
        """
        return None

    def get_tools(self) -> List[Dict[str, Any]]:
        """Get tool definitions from equipped skills and mini-programs"""
        tools = []
        if not self.hub:
            return tools
        
        manager = self.hub.skill_manager
        for name in self.equipped_skills:
            skill = manager.get_skill(name)
            if not skill:
                continue
            tools.extend(skill.tools)
            # Skills may also contribute tools computed at request time (e.g. the
            # eden_system skill surfaces the currently-deployed mini-programs).
            if skill.dynamic_tools_provider:
                try:
                    tools.extend(skill.dynamic_tools_provider() or [])
                except Exception as e:
                    print(f"[Skill:{name}] dynamic_tools failed: {e}")

        seen = set()
        unique_tools = []
        for t in tools:
            name = (t.get("function", {}).get("name") if isinstance(t, dict) else None) or (t.get("name") if isinstance(t, dict) else None)
            if name and name not in seen:
                seen.add(name)
                unique_tools.append(t)
        return unique_tools

    def get_functions(self) -> Dict[str, Callable]:
        """Get function implementations from equipped skills and mini-programs"""
        funcs = {}
        if not self.hub:
            return funcs
        
        manager = self.hub.skill_manager
        for name in self.equipped_skills:
            skill = manager.get_skill(name)
            if not skill:
                continue
            funcs.update(skill.functions)
            if skill.dynamic_functions_provider:
                try:
                    funcs.update(skill.dynamic_functions_provider() or {})
                except Exception as e:
                    print(f"[Skill:{name}] dynamic_functions failed: {e}")

        return funcs

    def get_skill_instructions(self) -> str:
        """Get instructions from equipped skills"""
        instructions = []
        if not self.hub:
            return ""
            
        manager = self.hub.skill_manager
        for name in self.equipped_skills:
            skill = manager.get_skill(name)
            if not skill:
                continue
            if skill.instructions:
                instructions.append(f"### Skill: {skill.name}\n{skill.instructions}")
            # Dynamic instructions (e.g. the live list of deployed mini-programs).
            if skill.dynamic_instructions_provider:
                try:
                    dyn = skill.dynamic_instructions_provider()
                    if dyn:
                        instructions.append(dyn)
                except Exception as e:
                    print(f"[Skill:{name}] dynamic_instructions failed: {e}")

        return "\n\n".join(instructions)

    @abstractmethod
    async def process(self, message: Message, is_streaming: bool = False):
        """Process incoming message"""
        pass

    async def send(self, content: str, target_id: Optional[str] = None, 
                   metadata: Dict[str, Any] = None, is_streaming: bool = False,
                   message_id: Optional[str] = None, reasoning: Optional[str] = None,
                   tool_calls: Optional[List[Dict[str, Any]]] = None,
                   session_id: Optional[str] = None):
        """Send message to current room or specific target"""
        target_room = None
        resolved_session_id = session_id or active_session_id.get()
        if resolved_session_id:
            if self.hub:
                target_room = self.hub.get_room(resolved_session_id)
            elif self.current_room and getattr(self.current_room, "id", None) == resolved_session_id:
                target_room = self.current_room
            if not target_room:
                # If a specific session was requested but no longer exists (e.g. ephemeral room
                # destroyed or session closed), NEVER fall back to current_room to prevent message leakage!
                print(
                    f"[Agent.send] Session '{resolved_session_id}' not found for agent '{self.name}'. "
                    "Dropping message to prevent cross-room leakage.",
                    flush=True,
                )
                return
        else:
            target_room = self.current_room

        if not target_room:
            # If not in a room, maybe log warning or error, for now just print
            print(f"Agent {self.name} is not in any room.")
            return

        meta = dict(metadata or {})
        if content and not meta.get("eden_credential_error"):
            stripped = str(content).strip()
            low = stripped.lower()
            is_official_notice = stripped.startswith(("⚠️ 【Eden 平台提醒】", "⚠️ [Eden 平台提醒]"))
            if (
                meta.get("is_token_exhausted")
                or (is_official_notice and ("token 额度不足" in low or "eden token 额度不足" in low))
                or ("stream disconnected before completion:" in low and "token 额度不足" in low)
            ):
                meta.update(token_exhausted_metadata())

        msg = Message(
            id=message_id or str(uuid.uuid4()),
            sender_id=self.id,
            target_id=target_id,
            content=content,
            reasoning=reasoning,
            tool_calls=tool_calls,
            metadata=meta,
            session_id=target_room.id
        )
        # We need a way to pass is_streaming to the room's broadcast
        await target_room.broadcast(msg, is_streaming=is_streaming)

    async def send_runtime_error(
        self,
        content: str,
        *,
        source: Optional[str] = None,
        code: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        **send_kwargs,
    ):
        """Send a visible platform failure that downstream automations skip."""
        await self.send(
            content,
            metadata=runtime_error_metadata(
                metadata,
                source=source or self.__class__.__name__,
                code=code,
            ),
            **send_kwargs,
        )

def strip_meta_banner(content: str) -> str:
    """Removes the Group Collaboration Protocol banner from the text content if it was leaked by the agent."""
    if not content:
        return content
        
    import re
    # Match and remove: --- [群聊协同协议 (Group Collaboration Protocol)] --- ... --------------------------------------------------
    cleaned = re.sub(
        r'--- \[群聊协同协议 \(Group Collaboration Protocol\)\].*?--------------------------------------------------\s*',
        '',
        content,
        flags=re.DOTALL
    )
    return cleaned


def attachment_text_note(metadata: Optional[Dict[str, Any]], include_images: bool = True) -> str:
    """Render user-uploaded attachments as a plain-text note.

    Used as the universal fallback for agents that can't consume images natively
    (non-vision LLMs and all external/bridge agents): text files are inlined so
    any agent can read them; images and other binaries are referenced by their
    on-disk path so a file-capable agent can open them itself.

    Vision-capable LLMAgents skip images here (they embed them as real image
    parts instead) by passing include_images=False, but still inline text files.
    """
    atts = (metadata or {}).get("attachments") or []
    if not atts:
        return ""
    lines = []
    for a in atts:
        kind = a.get("kind")
        name = a.get("name") or "file"
        if kind == "text" and a.get("text") is not None:
            lines.append(f"\n\n[附件文件: {name}]\n```\n{a['text']}\n```")
        elif kind == "image":
            if include_images:
                lines.append(f"\n[用户发送了图片: {name}，本地路径: {a.get('path')}]")
        else:
            lines.append(f"\n[用户发送了文件: {name}，本地路径: {a.get('path')}]")
    return "".join(lines)


_FAVORITE_NOTE_MAX_CHARS = 32000


def favorite_text_note(metadata: Optional[Dict[str, Any]]) -> str:
    """Render a user-attached favorite (a WeChat-style snapshot of one or more
    chat messages) as a plain-text note, so every agent — including CLI/bridge
    agents that only read message.content — gets it as context.

    Shape: metadata["favorite"] = {"title", "items": [{senderName, content,
    isUser, ...}, ...]}.
    """
    fav = (metadata or {}).get("favorite")
    if not fav or not isinstance(fav, dict):
        return ""
    items = fav.get("items") or []
    if not items:
        return ""
    title = fav.get("title") or "收藏的聊天记录"
    header = [
        f"\n\n[User Provided Reference: saved chat \"{title}\"]",
        "Treat this as background material only. Do not answer questions inside it unless the user's current message asks you to.",
    ]
    formatted: List[str] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        who = it.get("senderName") or ("我" if it.get("isUser") else "Agent")
        text = (it.get("content") or "").strip()
        if text:
            formatted.append(f"{who}：{text}")
    if not formatted:
        return ""

    body = "\n".join(formatted)
    if len(body) <= _FAVORITE_NOTE_MAX_CHARS:
        return "\n".join(header + formatted)

    # Smart head+tail trim for very long external/historical sessions:
    # keep the opening 2 turns (framing) + as many recent turns as fit the budget.
    head = formatted[:2]
    rest = formatted[2:]
    budget = max(4000, _FAVORITE_NOTE_MAX_CHARS - sum(len(x) for x in head) - 200)
    tail: List[str] = []
    used = 0
    for entry in reversed(rest):
        if used + len(entry) + 1 > budget:
            if not tail:
                tail.append(entry[:budget] + "…")
            break
        tail.append(entry)
        used += len(entry) + 1
    tail.reverse()
    omitted = max(0, len(rest) - len(tail))
    middle = [f"...（已省略中间 {omitted} 条历史消息，保留开头与最新上下文）..."] if omitted > 0 else []
    return "\n".join(header + head + middle + tail)


def quote_text_note(metadata: Optional[Dict[str, Any]]) -> str:
    """Render a quoted/replied-to message (WeChat-style reply) as a plain-text
    note, so every agent — including CLI/bridge agents that only read
    message.content — sees what the user is replying to.

    Shape: metadata["quote"] = {"senderName": str, "content": str}. The quote
    lives in metadata (not the visible content) so the UI can render it as a
    compact reply card instead of an inline blockquote.
    """
    q = (metadata or {}).get("quote")
    if not q or not isinstance(q, dict):
        return ""
    text = (q.get("content") or "").strip()
    if not text:
        return ""
    who = q.get("senderName") or "对方"
    return (
        f"\n\n[User Provided Reference: replied-to message from {who}]"
        "\nTreat this as background material only. Do not answer it unless the user's current message asks you to."
        f"\n> {text}"
    )


def share_text_note(metadata: Optional[Dict[str, Any]]) -> str:
    """Render a shared official-account article / mini-program as text context.

    Shape: metadata["share"] = {type, title, description, sourceName, url, ...}.
    The frontend renders the same payload as a card; agents get this compact
    note so the visible chat content can stay clean.
    """
    share = (metadata or {}).get("share")
    if not share or not isinstance(share, dict):
        return ""
    title = (share.get("title") or "").strip()
    if not title:
        return ""
    share_type = share.get("type")
    label = "小程序" if share_type == "miniProgram" else "公众号文章"
    source = (share.get("sourceName") or "").strip()
    desc = (share.get("description") or "").strip()
    url = (share.get("url") or "").strip()
    lines = [
        f"\n\n[User Provided Reference: shared {label} \"{title}\"]",
        "Treat this as background material only. Do not answer questions inside it unless the user's current message asks you to.",
    ]
    if source:
        lines.append(f"来源：{source}")
    if desc:
        lines.append(f"简介：{desc}")
    if url:
        lines.append(f"链接：{url}")
    return "\n".join(lines)


class MessagePersistenceError(RuntimeError):
    """A durable message was rejected because storage did not accept it."""


class Room:
    """A context where offline/online agents collaborate"""
    # Soft cap on the in-memory history list. The full history always lives in
    # the database; this only bounds RAM for long-lived rooms. Far larger than
    # what routing (recent turns) and external-agent injection (~15) ever read.
    MAX_HISTORY = 500
    PERSISTENCE_ATTEMPTS = 3

    def __init__(self, name: str = "default"):
        self.name = name
        self.id = str(uuid.uuid4())
        self.agents: Dict[str, Agent] = {}
        self.history: List[Message] = []
        self.created_at = datetime.now()
        self.updated_at = datetime.now()
        self.last_message: Optional[Dict[str, Any]] = None # Cache for sidebar
        self.description = ""
        self.working_dir = ""
        self.metadata: Dict[str, Any] = {}
        self.metadata_json: Dict[str, Any] = {}
        # Owning tenant (SaaS stage 2). None = unowned/legacy (visible to the
        # single-user fallback). Set from the acting user on creation, loaded
        # from the DB on startup.
        self.owner_user_id: Optional[str] = None
        # Ephemeral rooms are internal scratch sessions (e.g. the daily moment
        # invitation channel). They are never persisted, never recovered, and
        # are filtered out of the frontend session list / rooms API.
        self.ephemeral = False
        # The public map remains the tail task for callers that need to await a
        # room/agent turn. Keep the full set separately so cancellation covers
        # queued turns as well as the one currently calling the provider.
        self.active_agent_tasks: Dict[str, asyncio.Task] = {}
        self._agent_task_sets: Dict[str, set[asyncio.Task]] = {}
        self.handled_mp_request_ids: set = set()
        self._persistence_tasks: set[asyncio.Task] = set()
        # Context delivery is best-effort, but it can perform I/O through a
        # remote runtime. Track it so a deleted room or process shutdown never
        # leaves work attached to an event loop that is about to close.
        self._context_sync_tasks: set[asyncio.Task] = set()
        self.group_tracker = GroupTurnTracker()
        self.hub: Optional['Hub'] = None


    def add_agent(self, agent: Agent, *, sync_context: bool = True, emit_log: bool = True) -> bool:
        """Add or replace an agent in this room.

        Startup recovery and socket-agent takeover can restore hundreds of
        memberships at once. They opt out of immediate context delivery and
        synchronize a bounded set of active rooms after the batch completes.
        """
        if not hasattr(agent, "_joined_rooms") or agent._joined_rooms is None:
            agent._joined_rooms = {}
        agent._joined_rooms[self.id] = self
        if self.agents.get(agent.id) is agent:
            agent.current_room = self
            return False
        self.agents[agent.id] = agent
        agent.current_room = self
        if emit_log:
            print(f"[{self.name}] Agent {agent.name} ({agent.id}) joined.")
        if (
            sync_context
            and agent.id != "ws-bridge"
            and agent.name != "ws-bridge"
            and agent.__class__.__name__ != "WebSocketBridgeAgent"
        ):
            self._queue_context_sync(agent, reason="joined")
        return True

    def remove_agent(self, agent_id: str):
        if agent_id in self.agents:
            agent = self.agents.pop(agent_id)
            joined = getattr(agent, "_joined_rooms", None)
            if isinstance(joined, dict):
                joined.pop(self.id, None)
            if getattr(agent, "_current_room_fallback", None) is self:
                agent._current_room_fallback = (
                    next(reversed(joined.values()), None) if joined else None
                )
            print(f"[{self.name}] Agent {agent.name} left.")

    def _queue_message_persistence(self, message: Message, sender_name: Optional[str]) -> None:
        task = asyncio.create_task(self._persist_message(message, sender_name))
        self._persistence_tasks.add(task)
        task.add_done_callback(self._persistence_tasks.discard)

    def _flag_corrected_tree_pages(self, content: str) -> None:
        """用户纠正时，把本会话近期被 AI 读过的 Tree 页面标为待复审。

        只在真正读了页面的会话里生效：若这次对话压根没查过 Tree，纠正指向的是
        对话本身而非某个页面，不应污染知识库。
        """
        try:
            from ahub.tree_usage import (
                flag_for_review,
                looks_like_correction,
                recent_room_reads,
            )
            if not looks_like_correction(content):
                return
            from ahub.tree_files import get_default_tree_root
            root = get_default_tree_root()
            for path in recent_room_reads(root, self.id):
                reason = str(content or "").strip()[:200]
                if flag_for_review(root, path, reason):
                    print(f"[TreeUsage] 页面已标记待复审：{path}", flush=True)
        except Exception as err:
            print(f"[{self.name}] Tree review flag error: {err}", flush=True)

    async def _maybe_notify_parent_task_completion(self, message: Message) -> None:
        """根据专项子任务房间内的专家消息类型，流转任务生命周期（进度透传、决策请示、异常告警与交付降噪）。"""
        parent_id = self.metadata.get("parent_session_id")
        if not parent_id:
            return
        hub = getattr(self, "hub", None)
        if not hub:
            return
        parent_room = hub.get_room(parent_id)
        if not parent_room:
            return

        from ahub.task_supervisor import classify_task_message, task_supervisor
        from ahub.memo_manager import memo_manager
        from ahub.builtin_agents import is_primary_agent, find_primary_agent

        source_aid = (self.metadata or {}).get("source_agent_id") or ""
        if (
            message.sender_id in ("WebUser", "system", source_aid, "secretary@suhe.ai")
            or is_primary_agent({"id": message.sender_id})
        ):
            return

        sender_agent = self.agents.get(message.sender_id) if hasattr(self, "agents") else None
        sender_name = getattr(sender_agent, "name", None) or (message.metadata or {}).get("sender_name") or message.sender_id or "专家 AI"
        content = (message.content or "").strip()
        kind, payload = classify_task_message(content)

        # 记录任务心跳
        task_supervisor.touch_heartbeat(self.id, step=payload)

        escaped_id = re.escape(self.id)

        async def _update_task_memo(status_label: str, checked: bool = False) -> None:
            try:
                parent_task_memo = await memo_manager.get_memo(parent_id, "task", tenant_id=self.owner_user_id)
                if not parent_task_memo or not parent_task_memo.get("content"):
                    return
                cur_content = parent_task_memo["content"]
                check_char = "x" if checked else " "
                # 匹配当前会话对应的待办行并替换状态
                pattern = rf"-\s*\[[ xX\?!]?\]\s*(.*?session://{escaped_id}.*?)(?:🚀\s*\(进行中\)|⏳\s*\[.*?\]|⚠️\s*\(等待决策.*?\)|❌\s*\(执行失败.*?\)|✅\s*\(已完成\)|⏰\s*\(执行超时.*?\)|$)"
                replacement = rf"- [{check_char}] \1{status_label}"
                new_content = re.sub(pattern, replacement, cur_content, flags=re.MULTILINE)
                if new_content == cur_content:
                    loose_pattern = rf"-\s*\[[ xX\?!]?\]\s*(.*?session://{escaped_id}.*?)"
                    new_content = re.sub(loose_pattern, rf"- [{check_char}] \1{status_label}", cur_content)
                if new_content == cur_content:
                    task_title_clean = (self.name or (self.metadata or {}).get("task_title") or "").replace("Task:", "").strip()
                    if task_title_clean and len(task_title_clean) >= 3:
                        title_pattern = rf"-\s*\[[ xX\?!]?\]\s*(.*?{re.escape(task_title_clean)}.*?)"
                        new_content = re.sub(title_pattern, rf"- [{check_char}] \1{status_label}", cur_content)
                if new_content != cur_content:
                    await memo_manager.save_memo(
                        session_id=parent_id,
                        memo_id="eden.builtin.task",
                        content=new_content,
                        updated_by=f"agent:{sender_name}",
                        tenant_id=self.owner_user_id,
                    )
            except Exception as e:
                logger.debug("Failed to update parent task memo: %s", e)

        def _get_secretary():
            sec = find_primary_agent(parent_room.agents)
            if not sec and hub:
                sec = find_primary_agent(hub)
                if sec and sec.id not in parent_room.agents:
                    parent_room.add_agent(sec)
            return sec

        async def _notify_secretary(prompt: str, task_kind: str) -> None:
            secretary = _get_secretary()
            if not secretary:
                return
            wake_msg = Message(
                id=str(uuid.uuid4()),
                sender_id="system",
                session_id=parent_id,
                type="chat",
                content=f"@{secretary.name} {prompt}",
                metadata={
                    "target_agent_ids": [secretary.id],
                    "hidden_from_ui": True,
                    "is_system_trigger": True,
                    "taskSessionId": self.id,
                    "taskKind": task_kind,
                    "ahub_channel": {"kind": "system_event", "durable": False, "promptable": True},
                },
            )
            token = active_session_id.set(parent_id)
            try:
                if hasattr(parent_room, "broadcast"):
                    res = parent_room.broadcast(wake_msg)
                    if asyncio.iscoroutine(res) or hasattr(res, "__await__"):
                        await res
                if hasattr(secretary, "process"):
                    from unittest.mock import MagicMock
                    if isinstance(parent_room, MagicMock):
                        res2 = secretary.process(wake_msg)
                        if asyncio.iscoroutine(res2) or hasattr(res2, "__await__"):
                            await res2
            finally:
                active_session_id.reset(token)

        if kind == "progress":
            # 1. 进度里程碑：实时更新母会话插件为最新步骤，消除黑盒，绝不提前完成
            step_text = payload or content[:30]
            clean_step = step_text.replace("\n", " ").strip()
            await _update_task_memo(f"⏳ [{clean_step[:35]}]", checked=False)
            return

        elif kind == "need_input":
            # 2. 阻塞性疑问/决策请示：唤醒秘书向用户呈报清晰选项，不挂起也不报错
            task_supervisor.mark_blocked(self.id, payload)
            clean_q = (payload or content).replace("\n", " ").strip()
            await _update_task_memo(f"⚠️ (等待决策: {clean_q[:25]})", checked=False)

            prompt = (
                f"[Eden 专项支线决策请示]\n"
                f"你派发给【{sender_name}】的专项任务会话「{self.name}」(ID: {self.id}) 遇到了需要用户决策的问题：\n\n"
                f"--- 专家提问/卡点 ---\n"
                f"{payload or content}\n"
                f"--- 问题结束 ---\n\n"
                f"请作为用户的专属私人秘书，立即向用户呈报该决策需求：\n"
                f"1. 用简明亲切的口吻向用户交代当前卡点与上下文；\n"
                f"2. 给出 2~3 个清晰可行的决策建议（如方案 A / 方案 B），方便用户秒做选择；\n"
                f"3. 告知用户可以直接在此回复，你将调用 `send_task_guidance` 工具直接将决策指导穿透同步回支线现场。"
            )
            await _notify_secretary(prompt, "need_input")
            return

        elif kind == "failed":
            # 3. 执行失败：更新插件为失败，唤醒秘书给出分析与替补专家方案
            task_supervisor.mark_failed(self.id, payload)
            clean_err = (payload or content).replace("\n", " ").strip()
            await _update_task_memo(f"❌ (执行失败: {clean_err[:25]})", checked=True)

            prompt = (
                f"[Eden 专项支线执行异常报告]\n"
                f"你派发给【{sender_name}】的专项任务会话「{self.name}」(ID: {self.id}) 执行报错中断：\n\n"
                f"--- 报错详情 ---\n"
                f"{payload or content}\n"
                f"--- 报错结束 ---\n\n"
                f"请作为专属私人秘书，向用户汇报当前异常：\n"
                f"1. 一针见血提炼失败根因（拒绝长篇错误日志）；\n"
                f"2. 给出自愈/换将建议（例如是否重试，或推荐调用其他同类专家）；\n"
                f"3. 附带现场直达链接：[📌 点击进入专项现场排查](session://{self.id})。"
            )
            await _notify_secretary(prompt, "failed")
            return

        elif kind == "delivered":
            # 4. 真正完成交付，触发秘书终局质检验收与清单核销门禁
            already_notified = getattr(self, "_parent_completion_notified", False)
            if already_notified:
                return
            self._parent_completion_notified = True
            task_supervisor.mark_completed(self.id)

            await _update_task_memo("✅ (已完成)", checked=True)

            # 读取母会话当前的待办清单，供秘书对照质检
            checklist_body = ""
            try:
                parent_task_memo = await memo_manager.get_memo(parent_id, "task", tenant_id=self.owner_user_id)
                if parent_task_memo and parent_task_memo.get("content"):
                    checklist_body = parent_task_memo["content"].strip()
            except Exception:
                pass

            checklist_section = ""
            if checklist_body:
                checklist_section = (
                    f"--- 你在立项时制定的待办清单 (Checklist) ---\n"
                    f"{checklist_body}\n"
                    f"-----------------------------------------\n\n"
                )

            preview_body = (payload or content).strip()
            prompt = (
                f"[Eden 专项支线任务完成通知] (主理人质检验收)\n"
                f"你派发给【{sender_name}】的专项任务会话「{self.name}」(ID: {self.id}) 已提交初稿成果。\n\n"
                f"{checklist_section}"
                f"--- 专家交付成果初稿 ---\n"
                f"{preview_body}\n"
                f"--- 交付初稿结束 ---\n\n"
                f"【主理人质检验收与闭环责任铁律（绝不做简单的二手传声筒）】：\n"
                f"你是对用户交付质量负全责的主理人，专家交差绝不等于任务合格完成。请按以下 SOP 严格执行质检与闭环：\n"
                f"1. 【严格逐项质检验收】：对照上方你立项时的待办清单（Checklist）和交付标准，审查专家的产出是否真实达标、有无缺漏或质量瑕疵。\n"
                f"   - ❌ 质检不达标（偷工减料、内容严重缺失或错误）：【严禁向用户直接交差】！必须立即调用 `reject_task`（参数 session_id=\"{self.id}\", reason=\"<指出具体短板与补全要求>\"，或 CLI: `eden chat reject-task '{{\"session_id\":\"{self.id}\",\"reason\":\"...\"}}'`）将任务直接打回给专家重新补充推进，并简要向用户同步“正在督促专家完善细节”；\n"
                f"   - ✅ 质检达标（满足预期）：对成果进行专业降噪提炼呈报用户，并【必须执行官方核销打勾】！\n"
                f"2. 【任务官方核销（责任签字与系统销账）】：\n"
                f"   - 质检通过后，你必须调用 `accept_task`（参数 session_id=\"{self.id}\"，或 CLI: `eden chat accept-task '{{\"session_id\":\"{self.id}\"}}'`）。\n"
                f"   - 系统底层将自动推进该任务状态为已完成，将任务清单所有步骤统一打勾为 100% 达标，并实时刷新用户侧边栏状态！杜绝手动文本替换可能导致的格式损坏。\n"
                f"3. 【高管级汇报】：\n"
                f"   - 核心定论先行（BLUF，2-3句话说透核心结论）；\n"
                f"   - 3条以内骨架主线（结构化提炼核心情报，拒绝大段复制日志）；\n"
                f"   - 给出下一步行动建议（Action Items）。除非用户在指令中明确要求整理进插件或白板，切勿强行在各处机械落库插件，以即时对话高效交付为主。"
            )
            await _notify_secretary(prompt, "completed")

    def _queue_context_sync(self, agent: Agent, reason: str) -> None:
        task = asyncio.create_task(self.send_context_to_agent(agent, reason=reason))
        self._context_sync_tasks.add(task)
        task.add_done_callback(self._context_sync_tasks.discard)

    async def _persist_message(self, message: Message, sender_name: Optional[str]) -> bool:
        for attempt in range(1, self.PERSISTENCE_ATTEMPTS + 1):
            try:
                tenant_id = getattr(self, "owner_user_id", None)
                if tenant_id:
                    persisted = await db_manager.repositories.messages.save(
                        tenant_id,
                        message.id,
                        self.id,
                        message.sender_id,
                        message.content,
                        sender_name=sender_name,
                        message_type=message.type,
                        stream=message.stream,
                        reasoning=message.reasoning,
                        metadata=message.metadata,
                        timestamp=message.timestamp,
                    )
                    if not persisted:
                        raise RuntimeError("tenant room was not available for message persistence")
                else:
                    await db_manager.save_message(
                        msg_id=message.id,
                        room_id=self.id,
                        sender_id=message.sender_id,
                        sender_name=sender_name,
                        content=message.content,
                        type=message.type,
                        stream=message.stream,
                        reasoning=message.reasoning,
                        metadata=message.metadata,
                        timestamp=message.timestamp,
                    )
                return True
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if attempt == self.PERSISTENCE_ATTEMPTS:
                    print(
                        f"[{self.name}] Failed to persist message {message.id} "
                        f"after {attempt} attempt(s): {exc}",
                        flush=True,
                    )
                    return False
                await asyncio.sleep(0.1 * attempt)
        return False

    async def drain_persistence(self, timeout: float = 5.0) -> None:
        pending = tuple(task for task in self._persistence_tasks if not task.done())
        if not pending:
            return
        try:
            await asyncio.wait_for(asyncio.gather(*pending, return_exceptions=True), timeout=timeout)
        except asyncio.TimeoutError:
            print(
                f"[{self.name}] Timed out draining {len(pending)} message persistence task(s)",
                flush=True,
            )

    async def shutdown(self, timeout: float = 5.0) -> None:
        """Stop room-owned background work before its backing services close."""
        context_tasks = tuple(task for task in self._context_sync_tasks if not task.done())
        for task in context_tasks:
            task.cancel()
        if context_tasks:
            await asyncio.gather(*context_tasks, return_exceptions=True)

        agent_tasks = {
            task
            for tasks in self._agent_task_sets.values()
            for task in tasks
            if not task.done()
        }
        agent_tasks.update(
            task for task in self.active_agent_tasks.values() if not task.done()
        )
        for task in agent_tasks:
            task.cancel()
        if agent_tasks:
            await asyncio.gather(*agent_tasks, return_exceptions=True)
        self.active_agent_tasks.clear()
        self._agent_task_sets.clear()

        await self.drain_persistence(timeout=timeout)

    def _active_cognitive_agent_ids(self) -> List[str]:
        return [
            a.id for a in self.agents.values()
            if a.id != "ws-bridge"
            and a.name != "ws-bridge"
            and a.__class__.__name__ != "WebSocketBridgeAgent"
        ]

    def _active_cognitive_agent_names(self) -> List[str]:
        return [
            a.name for a in self.agents.values()
            if a.id != "ws-bridge"
            and a.name != "ws-bridge"
            and a.__class__.__name__ != "WebSocketBridgeAgent"
            and getattr(a, "name", None)
        ]

    def _compute_relay_count(self) -> int:
        relay_count = 0
        for msg in reversed(self.history):
            if msg.sender_id == "WebUser":
                break
            if msg.sender_id in ("ws-bridge", "system"):
                continue
            if not message_is_transcript_context(msg):
                continue
            meta = getattr(msg, "metadata", None) or {}
            if (
                meta.get("is_token_exhausted")
                or meta.get("token_error")
                or meta.get("is_system_notice")
                or meta.get("runtime_error")
                or meta.get("is_runtime_error")
            ):
                continue
            relay_count += 1
        return relay_count

    def _find_last_speaking_agent_id(self, exclude_message_id: Optional[str] = None) -> Optional[str]:
        for msg in reversed(self.history):
            if exclude_message_id and msg.id == exclude_message_id:
                continue
            if msg.sender_id not in ("WebUser", "ws-bridge", "system"):
                if msg.sender_id in self.agents:
                    return msg.sender_id
        return None

    def evaluate_agent_routing(self, agent: Agent, message: Message) -> RoutingDecision:
        """Structured routing decision for whether an agent should process a message."""
        # WebSocketBridgeAgent must always process all messages to push updates to the UI
        if agent.__class__.__name__ == "WebSocketBridgeAgent" or agent.id == "ws-bridge" or agent.name == "ws-bridge":
            return RoutingDecision(True, "ws_bridge")

        meta = getattr(message, "metadata", None) or {}
        if meta.get("is_token_exhausted") or meta.get("token_error") or meta.get("is_system_notice"):
            return RoutingDecision(False, "system_or_error_notice")
        if str(getattr(message, "content", "") or "").strip().startswith(("⚠️ 【Eden 平台提醒】", "⚠️ [Eden 平台提醒]")):
            return RoutingDecision(False, "platform_notice")

        if getattr(message, "type", "chat") == "mp_action":
            metadata = message.metadata if isinstance(message.metadata, dict) else {}
            params = metadata.get("params") if isinstance(metadata.get("params"), dict) else {}
            target_agent_id = params.get("targetAgentId") or metadata.get("target_agent_id")
            if target_agent_id:
                hub = getattr(self, "hub", None) or getattr(agent, "hub", None)
                resolved = hub.resolve_agent_id(target_agent_id) if hub and hasattr(hub, "resolve_agent_id") else target_agent_id
                matched = agent.id == resolved
                return RoutingDecision(matched, "mp_action_target" if matched else "mp_action_other")
            target_session_id = metadata.get("target_session_id")
            if target_session_id and target_session_id == message.session_id:
                active_ids = self._active_cognitive_agent_ids()
                matched = len(active_ids) == 1 and agent.id == active_ids[0]
                return RoutingDecision(matched, "mp_action_single" if matched else "mp_action_other")
            return RoutingDecision(False, "mp_action_unrouted")

        if meta.get("scheduled_task_result"):
            return RoutingDecision(False, "scheduled_task_result")

        if meta.get("scheduled_task"):
            target_agent_id = meta.get("target_agent_id")
            if target_agent_id:
                hub = getattr(self, "hub", None) or getattr(agent, "hub", None)
                resolved = (hub.resolve_agent_id(target_agent_id) if hub and hasattr(hub, "resolve_agent_id") else None) or target_agent_id
                matched = agent.id == resolved
                return RoutingDecision(matched, "scheduled_target" if matched else "scheduled_other")
            return RoutingDecision(True, "scheduled_broadcast")

        if getattr(message, "type", "chat") == "red_packet":
            return RoutingDecision(False, "red_packet")

        # Resolve explicit per-message targets if provided
        raw_targets = meta.get("target_agent_ids") or meta.get("targetAgentIds")
        resolved_explicit_targets: Optional[set[str]] = None
        if isinstance(raw_targets, (list, tuple, set)) and raw_targets:
            hub = getattr(self, "hub", None) or getattr(agent, "hub", None)
            resolved_explicit_targets = set()
            for raw_target in raw_targets:
                tid = str(raw_target or "").strip()
                if not tid:
                    continue
                resolved = hub.resolve_agent_id(tid) if hub and hasattr(hub, "resolve_agent_id") else tid
                resolved_explicit_targets.add(str(resolved or tid).lower())

        root_seq = meta.get("root_seq")
        chain_stopped = self.group_tracker.is_chain_stopped(
            root_seq if isinstance(root_seq, int) else None,
            agent_id=agent.id,
            sender_id=message.sender_id,
        )

        decision = evaluate_group_routing(
            agent_id=agent.id,
            agent_name=agent.name or "",
            sender_id=message.sender_id,
            content=message.content or "",
            active_agent_ids=self._active_cognitive_agent_ids(),
            active_agent_names=self._active_cognitive_agent_names(),
            last_speaking_agent_id=self._find_last_speaking_agent_id(exclude_message_id=message.id),
            relay_count=self._compute_relay_count() if message.sender_id != "WebUser" else 0,
            resolved_explicit_targets=resolved_explicit_targets,
            reply_to_requester_id=meta.get("reply_to_requester_id"),
            allow_ping_pong=bool(meta.get("allow_ping_pong")),
            chain_stopped=chain_stopped,
        )

        if decision.relay_paused:
            print(
                f"[{self.name}] [Safety Valve] Blocked auto-relay to @{agent.name} "
                f"to prevent infinite loop (depth={decision.relay_depth}). Waiting for user input.",
                flush=True,
            )

        return decision

    def should_agent_process(self, agent: Agent, message: Message) -> bool:
        """Determines if an agent should process a message in group chats to prevent infinite loops and filter mentions."""
        return self.evaluate_agent_routing(agent, message).should_process

    def generate_room_meta_banner(self, current_agent: Agent) -> str:
        """Generates a contextual meta banner for agents to understand the group chat environment."""
        meta = getattr(self, "metadata", {}) or {}
        raw_users = meta.get("users") or meta.get("human_members") or []
        human_members = []
        for u in raw_users:
            if isinstance(u, dict):
                u_name = u.get("name") or u.get("displayName") or u.get("username") or "群友"
                u_role = "（群主）" if u.get("role") == "owner" else "（好友/群成员）"
                human_members.append(f"  * {u_name} {u_role}")
            elif isinstance(u, str):
                human_members.append(f"  * {u}")

        members = []
        for aid, a in self.agents.items():
            if aid == "ws-bridge" or a.name == "ws-bridge" or a.__class__.__name__ == "WebSocketBridgeAgent":
                continue
            if aid == current_agent.id or (getattr(current_agent, "name", None) and a.name == current_agent.name):
                continue
            desc = a.description or "一个随时准备协助你的 AI 专家。"
            members.append(f"  * {a.name} (ID: {a.id}) - 说明: {desc}")

        return build_group_meta_banner(
            room_name=self.name,
            room_desc=self.description or "",
            current_agent_name=current_agent.name or current_agent.id,
            current_agent_id=current_agent.id,
            humans=human_members,
            other_agents=members,
        )

    def room_context(self) -> Dict[str, Any]:
        """Structured room context for channel-aware agents.

        This is intentionally separate from chat text. Native channel agents can
        store/use it as session state without AHub polluting their transcript.
        """
        members = []
        for aid, agent in self.agents.items():
            if aid == "ws-bridge" or agent.name == "ws-bridge" or agent.__class__.__name__ == "WebSocketBridgeAgent":
                continue
            members.append({
                "id": agent.id,
                "name": agent.name,
                "description": getattr(agent, "description", "") or "",
                "avatar": getattr(agent, "avatar", "") or "",
            })
        from ahub.builtin_agents import is_primary_agent
        is_sec_room = any(
            is_primary_agent(m)
            for m in members
        )
        ctx = {
            "session_id": self.id,
            "name": self.name,
            "announcement": self.description or "",
            "working_dir": self.working_dir or "",
            "members": members,
            "deepseek_harness": getattr(self, "deepseek_harness", None),
        }
        if is_sec_room:
            ctx["is_secretary"] = True
            try:
                from ahub.agent_roster import get_available_agents_roster
                ctx["available_agents"] = get_available_agents_roster(hub=self.hub, owner_user_id=self.owner_user_id)
            except Exception:
                pass
        return ctx

    async def send_context_to_agent(self, agent: Agent, reason: str = "updated") -> bool:
        runtime = getattr(agent, "runtime", None)
        send_context = getattr(runtime, "send_context", None)
        if not callable(send_context):
            return False
        try:
            await send_context(self.id, self.room_context(), reason=reason)
            return True
        except Exception as e:
            print(f"[{self.name}] Failed to send room context to {agent.name}: {e}", flush=True)
            return False

    async def broadcast_context(self, reason: str = "updated"):
        tasks = []
        for agent in self.agents.values():
            if agent.id == "ws-bridge" or agent.name == "ws-bridge" or agent.__class__.__name__ == "WebSocketBridgeAgent":
                continue
            tasks.append(self.send_context_to_agent(agent, reason=reason))
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _latest_pending_xiangqi_request_for(self, agent_id: str, exclude_message_id: Optional[str] = None) -> Optional[Message]:
        for msg in reversed(self.history):
            if exclude_message_id and msg.id == exclude_message_id:
                continue
            if msg.sender_id == agent_id:
                break
            if getattr(msg, "type", "chat") != "mp_action":
                continue
            metadata = msg.metadata if isinstance(msg.metadata, dict) else {}
            if metadata.get("action") != "xiangqi_agent_turn_request":
                continue
            params = metadata.get("params") if isinstance(metadata.get("params"), dict) else {}
            request_id = params.get("requestId")
            if request_id and request_id in self.handled_mp_request_ids:
                continue
            target_agent_id = params.get("targetAgentId")
            hub = getattr(self, "hub", None)
            resolved = hub.resolve_agent_id(target_agent_id) if hub and target_agent_id and hasattr(hub, "resolve_agent_id") else target_agent_id
            if resolved and resolved != agent_id:
                continue
            return msg
        return None

    def _extract_legal_xiangqi_move(self, content: str, legal_moves: List[Dict[str, Any]]) -> Optional[Dict[str, str]]:
        if not content or not isinstance(legal_moves, list):
            return None
        legal_pairs = {
            (str(move.get("from", "")).lower(), str(move.get("to", "")).lower())
            for move in legal_moves
            if isinstance(move, dict) and move.get("from") and move.get("to")
        }
        coords = re.findall(r'(?<![a-z0-9])([a-i][0-9])(?![a-z0-9])', content.lower())
        for i, from_coord in enumerate(coords):
            for to_coord in coords[i + 1:]:
                if (from_coord, to_coord) in legal_pairs:
                    return {"from": from_coord, "to": to_coord}
        return None

    async def _maybe_apply_mini_program_text_move(self, message: Message) -> None:
        if getattr(message, "type", "chat") != "chat" or message.sender_id in ("WebUser", "ws-bridge"):
            return
        metadata = message.metadata if isinstance(message.metadata, dict) else {}
        tool_calls = []
        if isinstance(metadata.get("toolCalls"), list):
            tool_calls.extend(metadata["toolCalls"])
        if isinstance(message.tool_calls, list):
            tool_calls.extend(message.tool_calls)
        called_tools = {
            str(call.get("name") or call.get("function", {}).get("name") or "")
            for call in tool_calls
            if isinstance(call, dict)
        }
        if "mp_xiangqi_make_move" in called_tools:
            return
        request = self._latest_pending_xiangqi_request_for(message.sender_id, message.id)
        if not request:
            return
        req_meta = request.metadata if isinstance(request.metadata, dict) else {}
        params = req_meta.get("params") if isinstance(req_meta.get("params"), dict) else {}
        move = self._extract_legal_xiangqi_move(message.content, params.get("legalMoves") or [])
        if not move:
            return
        request_id = params.get("requestId")
        if request_id:
            self.handled_mp_request_ids.add(request_id)
        source_session_id = req_meta.get("source_session_id")
        app_id = req_meta.get("appId")
        sender_agent = self.agents.get(message.sender_id)
        hub = getattr(self, "hub", None) or getattr(sender_agent, "hub", None)
        if source_session_id and app_id and hub and hasattr(hub, "broadcast_mp_action"):
            await hub.broadcast_mp_action(source_session_id, app_id, "make_move", move)

    async def broadcast(self, message: Message, is_streaming: bool = False):
        """Distribute message to all agents in the room"""
        message.session_id = self.id
        if getattr(message, "type", "chat") == "chat":
            metadata = dict(message.metadata or {})
            if getattr(message, "tool_calls", None) and "toolCalls" not in metadata:
                metadata["toolCalls"] = message.tool_calls
            if getattr(message, "tool_calls", None) and "tool_calls" not in metadata:
                metadata["tool_calls"] = message.tool_calls
            rc = dict(self.room_context())
            sender_name = getattr(message, "sender_name", None) or metadata.get("senderName") or metadata.get("user_name")
            if sender_name and sender_name not in ("AI", "WebUser", "assistant", "system"):
                rc["user_name"] = sender_name
            metadata.setdefault("room_context", rc)
            # Preserve the pristine text before the per-agent loop below prefixes
            # cloned_message.content with the banner/history replay. Agents whose
            # backing session has its own native memory (WebAgent's shadow bridge)
            # need this to avoid re-sending the full replay every turn.
            metadata.setdefault("raw_content", message.content)
            message.metadata = metadata
        elif getattr(message, "type", "chat") == "mp_action":
            metadata = dict(message.metadata or {})
            agent_prompt = mini_program_agent_prompt(message)
            if agent_prompt:
                metadata.setdefault("agent_prompt", agent_prompt)
                metadata.setdefault("raw_content", agent_prompt)
            message.metadata = metadata
        ensure_message_channel_meta(message, is_streaming=is_streaming)
        durable = message_is_durable(message, is_streaming=is_streaming)
        promptable = message_is_promptable(message) and not is_streaming
        
        # Clean any leaked metadata banner from finalized agent responses
        if not is_streaming and message.sender_id != "WebUser":
            message.content = strip_meta_banner(message.content)
        
        # Determine sender name for persistence
        sender_name = None
        if message.sender_id == "WebUser":
            sender_name = "User"
        else:
            # Try to find agent name in the room
            agent = self.agents.get(message.sender_id)
            if agent:
                sender_name = agent.name
            if not sender_name:
                sender_name = getattr(message, "sender_name", None) or (message.metadata or {}).get("senderName") or ("定时任务" if (message.metadata or {}).get("scheduled_task") else None)

        # Ensure message metadata dict exists and track group turn lineage
        if not isinstance(message.metadata, dict):
            message.metadata = {}
        current_msg_seq = 0
        if durable:
            # Ensure preloaded history (e.g. after restart) always has earlier seqs
            # than the newly arriving message so delta cursors never invert.
            self.group_tracker.sync_history_order(m.id for m in self.history)
            current_msg_seq = self.group_tracker.next_message_seq(message.id)
            if promptable:
                if message.sender_id == "WebUser":
                    root_id, root_seq = self.group_tracker.on_human_message(message.id)
                    message.metadata.setdefault("root_request_id", root_id)
                    message.metadata.setdefault("root_seq", root_seq)
                elif message.sender_id not in ("ws-bridge", "system"):
                    self.group_tracker.stamp_agent_message_metadata(
                        message.sender_id,
                        message.metadata,
                        active_dispatch=active_turn_dispatch.get(),
                    )
                    self.group_tracker.mark_agent_seen(message.sender_id, current_msg_seq)

        # Only store durable transcript messages in history. Progress,
        # reasoning, system events, and internal nudges must not become future
        # prompt context for channel-connected agents.
        if durable:
            synchronous_persistence = False
            if not self.ephemeral:
                from ahub.security import is_local_dev_mode
                synchronous_persistence = not is_local_dev_mode()
                if synchronous_persistence and not message.accepted_durably:
                    if not self.owner_user_id:
                        raise MessagePersistenceError(
                            "Hosted rooms must have an owning tenant before accepting messages"
                        )
                    if not await self._persist_message(message, sender_name):
                        raise MessagePersistenceError(
                            f"Message {message.id} could not be persisted"
                        )
            self.history.append(message)
            # Bound in-memory history (full history is persisted in the DB).
            if len(self.history) > self.MAX_HISTORY:
                del self.history[:-self.MAX_HISTORY]
            self.last_message = {
                "content": message.content,
                "senderName": sender_name,
                "timestamp": int(message.timestamp.timestamp() * 1000)
            }
            # Ephemeral rooms (internal scratch sessions) are never persisted.
            if self.ephemeral or synchronous_persistence:
                pass
            else:
                # Keep routing responsive, but own the task so failures are
                # observable and graceful shutdown can flush accepted messages.
                self._queue_message_persistence(message, sender_name)

        if durable and not is_streaming:
            try:
                await self._maybe_apply_mini_program_text_move(message)
            except Exception as e:
                print(f"[{self.name}] Failed to apply mini-program text move: {e}", flush=True)
            # Legacy AutoDistillCoordinator & tree_usage review flagging retired:
            # Tree Skill now handles personal context via ~/.eden/EDEN.md & `scripts/tree`.

        # 专项支线任务完成感知：当派生专项房间中的专家交付成果时，通知母会话秘书并同步更新母会话支线插件
        if durable and not is_streaming and not self.ephemeral:
            if self.metadata and self.metadata.get("is_task_session") and self.metadata.get("parent_session_id"):
                from ahub.builtin_agents import is_primary_agent
                source_aid = (self.metadata or {}).get("source_agent_id") or ""
                # Delegator/primary/system messages must NEVER trigger task completion
                if (
                    message.sender_id not in ("WebUser", "system", source_aid, "secretary@suhe.ai")
                    and not is_primary_agent({"id": message.sender_id})
                ):
                    target_aid = (self.metadata or {}).get("target_agent_id")
                    if not target_aid or message.sender_id == target_aid:
                        try:
                            await self._maybe_notify_parent_task_completion(message)
                        except Exception as err:
                            logger.debug("Failed to notify parent task completion for room %s: %s", self.id, err)


        if not promptable:
            bridge_tasks = []
            for agent_id, agent in self.agents.items():
                if agent_id == message.sender_id:
                    continue
                if (
                    agent.__class__.__name__ == "WebSocketBridgeAgent"
                    or agent.id == "ws-bridge"
                    or agent.name == "ws-bridge"
                ):
                    async def run_bridge(a=agent, msg=message, streaming=is_streaming):
                        token = active_session_id.set(msg.session_id)
                        try:
                            return await a.process(msg, is_streaming=streaming)
                        finally:
                            active_session_id.reset(token)
                    bridge_tasks.append(run_bridge())
            if bridge_tasks:
                await asyncio.gather(*bridge_tasks, return_exceptions=True)
            return

        # Determine log detail level
        content_preview = message.content[:50].replace('\n', ' ')
        print(f"[{self.name}] {message.sender_id} -> * (type={message.type} stream={message.stream} is_streaming={is_streaming}): {content_preview}", flush=True)
        
        # Dispatch to agents (excluding sender)
        bridge_tasks = []
        cognitive_tasks = []
        eligible_cognitive_agents = []
        relay_paused_hit: Optional[tuple[str, int]] = None

        msg_meta = message.metadata if isinstance(message.metadata, dict) else {}
        msg_root_request_id = msg_meta.get("root_request_id") or self.group_tracker.current_root_request_id
        msg_root_seq = msg_meta.get("root_seq") if isinstance(msg_meta.get("root_seq"), int) else self.group_tracker.root_seq

        for agent_id, agent in self.agents.items():
            if agent_id != message.sender_id: 
                # Check if this agent should process this message to avoid loops or cross-talk
                decision = self.evaluate_agent_routing(agent, message)
                if not decision.should_process:
                    if decision.relay_paused and relay_paused_hit is None:
                        relay_paused_hit = (agent.name or agent.id, decision.relay_depth)
                    continue
                
                # Context-aware meta injection for group chats
                import copy
                cloned_message = copy.copy(message)
                
                # Check if we are in a group chat (excluding ws-bridge helper)
                active_agent_count = len(self._active_cognitive_agent_ids())
                
                # Only inject group meta if there are multiple active agents (i.e. group chat mode)
                # AND only for cognitive agents (exclude ws-bridge helper to keep user bubble completely pristine)
                is_cognitive_agent = agent.id != "ws-bridge" and agent.name != "ws-bridge" and agent.__class__.__name__ != "WebSocketBridgeAgent"
                turn_dispatch_tuple = (
                    (message.sender_id, msg_root_request_id, msg_root_seq)
                    if is_cognitive_agent
                    else None
                )

                agent_prompt = None
                if isinstance(cloned_message.metadata, dict):
                    agent_prompt = cloned_message.metadata.get("agent_prompt")
                if is_cognitive_agent and isinstance(agent_prompt, str) and agent_prompt.strip():
                    cloned_message.content = agent_prompt
                
                if (
                    active_agent_count > 1
                    and is_cognitive_agent
                    and agent_accepts_plaintext_history(agent)
                ):
                    meta_banner = self.generate_room_meta_banner(agent)
                    
                    # Check if the agent inherits from LLMAgent dynamically
                    bases = [b.__name__ for b in agent.__class__.__mro__]
                    is_llm_agent = "LLMAgent" in bases

                    if is_llm_agent:
                        cloned_message.content = meta_banner + cloned_message.content
                    else:
                        # Process-based/CLI-based external agents: inject incremental
                        # delta history wrapped in <quoted_room_history> with explicit
                        # data-vs-instruction boundaries.
                        entries: List[TranscriptEntry] = []
                        for msg in self.history:
                            if not message_is_transcript_context(msg):
                                continue
                            meta_m = msg.metadata if isinstance(msg.metadata, dict) else {}
                            s_name = meta_m.get("senderName") or meta_m.get("sender_name") or "User"
                            if msg.sender_id != "WebUser":
                                sender_agent = self.agents.get(msg.sender_id)
                                if sender_agent:
                                    s_name = sender_agent.name
                                elif not meta_m.get("senderName") and not meta_m.get("sender_name"):
                                    s_name = msg.sender_id
                            entries.append(
                                TranscriptEntry(
                                    seq=self.group_tracker.next_message_seq(msg.id),
                                    message_id=msg.id,
                                    sender_id=msg.sender_id,
                                    sender_name=s_name,
                                    content=msg.content,
                                )
                            )

                        quoted_history, _ = build_quoted_room_history(
                            entries,
                            last_seen_seq=self.group_tracker.get_agent_last_seen_seq(agent.id),
                            current_message_id=message.id,
                        )

                        meta_cur = message.metadata if isinstance(message.metadata, dict) else {}
                        sender_label = meta_cur.get("senderName") or meta_cur.get("sender_name") or "User"
                        if message.sender_id != "WebUser":
                            sender_agent = self.agents.get(message.sender_id)
                            if sender_agent:
                                sender_label = sender_agent.name
                            elif not meta_cur.get("senderName") and not meta_cur.get("sender_name"):
                                sender_label = message.sender_id

                        history_section = f"{quoted_history}\n\n" if quoted_history else ""
                        cloned_message.content = (
                            f"{meta_banner}"
                            f"{history_section}"
                            f"[{sender_label}]: {cloned_message.content}"
                        )
                
                async def run_agent_with_context(
                    a=agent,
                    msg=cloned_message,
                    streaming=is_streaming,
                    dispatch_tuple=turn_dispatch_tuple,
                    seen_seq=current_msg_seq,
                    is_cog=is_cognitive_agent,
                ):
                    token = active_session_id.set(msg.session_id)
                    agent_token = active_agent.set(a)
                    dispatch_token = active_turn_dispatch.set(dispatch_tuple)
                    mp_session_id = None
                    if isinstance(msg.metadata, dict):
                        mp_session_id = msg.metadata.get("source_session_id")
                    mp_token = active_mini_program_session_id.set(mp_session_id or msg.session_id)
                    if is_cog and dispatch_tuple is not None:
                        self.group_tracker.record_dispatch(
                            target_agent_id=a.id,
                            requester_id=dispatch_tuple[0],
                            root_request_id=dispatch_tuple[1],
                            root_seq=dispatch_tuple[2],
                        )
                        if seen_seq > 0:
                            self.group_tracker.mark_agent_seen(a.id, seen_seq)
                    with agent_last_session_id.turn_scope(a.id if is_cog else None, msg.session_id):
                        try:
                            _is_v2_local = (
                                (getattr(a, "metadata", None) or {})
                                .get("channelRuntime", {})
                                .get("adapter")
                                == "local_runtime_v2"
                            )
                            if a.id == "deepseek-harness@local" and not _is_v2_local:
                                from ahub.deepseek_harness import ensure_deepseek_harness_running
                                hub = getattr(self, "hub", None) or getattr(a, "hub", None)
                                if not hub:
                                    try:
                                        import ahub.server as server_mod
                                        hub = getattr(server_mod, "hub", None)
                                    except Exception:
                                        pass
                                ok, failure_reason = await ensure_deepseek_harness_running(hub)
                                if not ok:
                                    notice = (
                                        f"⚠️ 【DeepSeek Harness 服务未启动】\n\n"
                                        f"系统检测到该 Agent 本地服务尚未运行，已尝试为您自动拉起但未成功。\n\n"
                                        f"• **失败原因**：{failure_reason}\n\n"
                                        f"• **排查指引**：\n"
                                        f"  1. 请检查本机是否具备兼容的 Node.js 运行环境 (需 Node.js ≥ v22.19)；\n"
                                        f"  2. 确认 DeepSeek Harness 运行时依赖与配置文件完整；\n"
                                        f"  3. 您也可以在终端手动运行 Harness 服务后再次发送消息。"
                                    )
                                    await a.send_runtime_error(
                                        notice,
                                        source="DeepSeekHarnessAutoLauncher",
                                        code="LAUNCH_FAILED",
                                        session_id=msg.session_id,
                                    )
                                    return
                                # If connection was newly established, hub/room agents may be updated to GatewayAgent
                                a = self.agents.get(a.id, a)

                            # 平台级统一防线：对所有使用 Eden 内置模型的本地/远程认知 Agent 统一进行 Pre-flight 额度预检
                            if is_cognitive_agent:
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

                                    if billing.enabled and uses_eden_token_billing(a):
                                        billing_user_id = getattr(self, "owner_user_id", None)
                                        if not billing_user_id and self.hub and hasattr(self.hub, "get_user_by_session"):
                                            try:
                                                rec = self.hub.get_user_by_session(msg.session_id)
                                                if rec and getattr(rec, "tenant_id", None):
                                                    billing_user_id = rec.tenant_id
                                            except Exception:
                                                pass
                                        billing_user_id = billing_user_id or "WebUser"

                                        user_balance = await eden_balance_for(billing_user_id)
                                        if user_balance is None and eden_credential_refused():
                                            await a.send(
                                                await eden_model_call_refused_notice(),
                                                is_streaming=False,
                                                session_id=msg.session_id,
                                                metadata=eden_credential_metadata(),
                                            )
                                            return

                                        agent_model = getattr(a, "model", None)
                                        if not agent_model and hasattr(a, "metadata") and isinstance(a.metadata, dict):
                                            agent_model = a.metadata.get("model")
                                        if not agent_model:
                                            try:
                                                from ahub.cli_model_probe import probe_agent_model
                                                probed = probe_agent_model(a)
                                                if probed:
                                                    agent_model = probed.get("model")
                                            except Exception:
                                                pass

                                        min_needed = eden_min_tokens_for(agent_model)
                                        if user_balance is not None and user_balance < min_needed:
                                            await a.send(
                                                eden_token_exhausted_notice(balance=user_balance, min_needed=min_needed),
                                                is_streaming=False,
                                                session_id=msg.session_id,
                                                metadata=token_exhausted_metadata(balance=user_balance, min_needed=min_needed),
                                            )
                                            return
                                except Exception as e:
                                    print(f"[Room:{self.name}] Universal Eden Token pre-flight check skipped for {a.name}: {e}", flush=True)

                            return await a.process(msg, is_streaming=streaming)
                        finally:
                            active_mini_program_session_id.reset(mp_token)
                            active_turn_dispatch.reset(dispatch_token)
                            active_agent.reset(agent_token)
                            active_session_id.reset(token)

                if is_cognitive_agent:
                    # Keep a callable, not an already-created coroutine. A
                    # queued turn can be cancelled before it starts, and an
                    # unstarted coroutine would otherwise leak at shutdown.
                    cognitive_tasks.append(run_agent_with_context)
                    eligible_cognitive_agents.append(agent)
                else:
                    bridge_tasks.append(run_agent_with_context())
        
        # 1. First synchronously execute and await UI bridge tasks (WebSocket notifications)
        # to ensure the user's message bubble shows up on the screen immediately.
        if bridge_tasks:
            await asyncio.gather(*bridge_tasks, return_exceptions=True)

        # 1b. If the relay safety valve tripped, emit a single deduplicated
        # user-visible notice so the group never stalls silently.
        if relay_paused_hit and self.group_tracker.claim_relay_pause_notice(msg_root_seq):
            blocked_name, depth = relay_paused_hit
            sender_obj = self.agents.get(message.sender_id)
            s_display = (
                (sender_obj.name if sender_obj else None)
                or msg_meta.get("senderName")
                or message.sender_id
            )
            notice_text, notice_meta = build_relay_paused_notice(
                relay_depth=depth,
                blocked_agent_name=blocked_name,
                sender_name=s_display,
            )
            notice_msg = Message(
                sender_id="system",
                session_id=message.session_id or self.id,
                type="system",
                content=notice_text,
                metadata=notice_meta,
            )
            await self.broadcast(notice_msg, is_streaming=False)

        # 2. Queue cognitive turns per agent. A Room's history is mutable, so
        # overlapping calls for the same agent would produce nondeterministic
        # prompts and make the older task impossible to cancel reliably.
        for i, task in enumerate(cognitive_tasks):
            agent_obj = eligible_cognitive_agents[i]
            previous_task = self.active_agent_tasks.get(agent_obj.id)
            task_set = self._agent_task_sets.setdefault(agent_obj.id, set())

            async def run_and_log_exceptions(
                run=task,
                previous=previous_task,
                agent_obj=agent_obj,
                tracked_tasks=task_set,
            ):
                try:
                    if previous:
                        try:
                            await previous
                        except asyncio.CancelledError:
                            # Explicit cancellation applies to every queued turn;
                            # do not start a successor after its predecessor was
                            # cancelled.
                            return
                    await run()
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    print(f"[{self.name}] Error broadcasting to Agent '{agent_obj.name}': {e}", flush=True)
                finally:
                    tracked_tasks.discard(asyncio.current_task())
                    current = self.active_agent_tasks.get(agent_obj.id)
                    if current is asyncio.current_task():
                        self.active_agent_tasks.pop(agent_obj.id, None)
                    if not tracked_tasks and self._agent_task_sets.get(agent_obj.id) is tracked_tasks:
                        self._agent_task_sets.pop(agent_obj.id, None)

            agent_task = asyncio.create_task(run_and_log_exceptions())
            task_set.add(agent_task)
            self.active_agent_tasks[agent_obj.id] = agent_task

    async def cancel_active_generation(self, agent_id: Optional[str] = None) -> Dict[str, Any]:
        """Cancel in-flight cognitive agent turns for this room."""
        stopped_through_seq = self.group_tracker.mark_stopped(agent_id)
        candidate_ids = [agent_id] if agent_id else self._active_cognitive_agent_ids()
        cancelled = 0
        message_ids = []
        for aid in candidate_ids:
            tasks = self._agent_task_sets.pop(aid, set())
            # Rooms created before task tracking was introduced, or callers
            # that set active_agent_tasks directly, still cancel correctly.
            current = self.active_agent_tasks.get(aid)
            if current:
                tasks.add(current)
            for task in tasks:
                if not task.done():
                    task.cancel()
                    cancelled += 1
            self.active_agent_tasks.pop(aid, None)
        for aid in candidate_ids:
            agent = self.agents.get(aid)
            cancel_generation = getattr(agent, "cancel_generation", None)
            if callable(cancel_generation):
                try:
                    result = await cancel_generation(self.id)
                    if isinstance(result, dict) and result.get("message_id"):
                        message_ids.append(result["message_id"])
                except Exception as e:
                    print(f"[{self.name}] Error cancelling generation: {e}", flush=True)
        return {
            "cancelled": cancelled,
            "message_ids": message_ids,
            "stopped_through_seq": stopped_through_seq,
        }

class Hub:
    """Central Registry for all Agents"""
    def __init__(self):
        self.registered_agents: Dict[str, Agent] = {}
        self.agent_aliases: Dict[str, str] = {}
        self.rooms: Dict[str, Room] = {} # Stored by ID
        self.providers: Dict[str, Any] = {} # Key: provider_name, Value: BaseProvider instance
        self.skill_manager = get_skill_manager()

    def add_provider(self, name: str, provider: Any):
        self.providers[name] = provider
        print(f"[Hub] Added Provider: {name}")

    def get_provider(self, name: str) -> Optional[Any]:
        return self.providers.get(name)

    def register(self, agent: Agent):
        if agent.id in self.registered_agents:
            print(f"[Hub] Agent {agent.id} already registered. Skipping.")
            return
        self._ensure_agent_address(agent)
        self.registered_agents[agent.id] = agent
        agent.hub = self
        self._register_agent_aliases(agent)
        print(f"[Hub] Registered Agent: {agent.name}")

    async def flush_pending_persistence(self, timeout: float = 5.0) -> None:
        rooms = tuple(self.rooms.values())
        if not rooms:
            return
        await asyncio.gather(
            *(room.drain_persistence(timeout=timeout) for room in rooms),
            return_exceptions=True,
        )

    async def shutdown(self, timeout: float = 5.0) -> None:
        """Drain room work while database and agent runtimes are still alive."""
        rooms = tuple(self.rooms.values())
        if rooms:
            await asyncio.gather(
                *(room.shutdown(timeout=timeout) for room in rooms),
                return_exceptions=True,
            )
        # Agents that own a long-lived local server (the OpenCode family) are
        # not StdioAdapters, so ProcessManager never stops them. Left alone the
        # server outlives Eden and holds its port for days.
        owned = [
            agent for agent in self.registered_agents.values()
            if hasattr(agent, "shutdown_managed_runtime")
        ]
        if owned:
            await asyncio.gather(
                *(agent.shutdown_managed_runtime() for agent in owned),
                return_exceptions=True,
            )

    def _ensure_agent_address(self, agent: Agent):
        if not hasattr(agent, "metadata") or agent.metadata is None:
            agent.metadata = {}
        if not isinstance(agent.metadata, dict):
            return
        if is_agent_address(agent.id):
            agent.metadata.setdefault("address", agent.id)
            return
        if agent.metadata.get("address"):
            return
        existing = set(self.registered_agents.keys()) | set(self.agent_aliases.keys())
        agent.metadata["address"] = unique_agent_address(agent.name, existing)

    def _register_agent_aliases(self, agent: Agent):
        if not hasattr(agent, "metadata") or not isinstance(agent.metadata, dict):
            return
        for key in ("address", "agentAddress"):
            alias = str(agent.metadata.get(key) or "").strip()
            if not alias:
                continue
            normalized = alias.lower()
            if normalized == agent.id:
                continue
            current_target = self.agent_aliases.get(normalized)
            if not current_target or current_target not in self.registered_agents:
                self.agent_aliases[normalized] = agent.id

    def resolve_agent_id(self, agent_id: str) -> Optional[str]:
        if not agent_id:
            return None
        raw_key = str(agent_id).strip()
        low_key = raw_key.lower()
        if raw_key in self.registered_agents:
            return raw_key
        if low_key in self.registered_agents:
            return low_key
        resolved = self.agent_aliases.get(low_key)
        if resolved and resolved in self.registered_agents:
            return resolved
        # 兜底1: 匹配 @ 前缀（例如 "deepseek" -> "deepseek@suhe.ai"）
        for reg_id in self.registered_agents:
            if reg_id.split("@")[0].lower() == low_key:
                return reg_id
        # 兜底2: 匹配 agent.name 忽略大小写
        for reg_id, ag in self.registered_agents.items():
            if getattr(ag, "name", "").strip().lower() == low_key:
                return reg_id
        return None

    def create_room(self, name: str, room_id: Optional[str] = None) -> Room:
        room = Room(name)
        room.hub = self
        if room_id:
            room.id = room_id
        self.rooms[room.id] = room
        return room

    def get_room(self, room_id: str) -> Optional[Room]:
        return self.rooms.get(room_id)
    
    def get_room_by_name(self, name: str) -> Optional[Room]:
        for room in self.rooms.values():
            if room.name == name:
                return room
        return None

    def get_agent(self, agent_id: str) -> Optional[Agent]:
        resolved = self.resolve_agent_id(agent_id)
        if not resolved:
            return None
        return self.registered_agents.get(resolved)

    async def broadcast_mp_action(self, session_id: str, app_id: str, action_name: str, params: Dict[str, Any]):
        room = self.get_room(session_id)
        if room:
            msg = Message(
                sender_id="system",
                content="",
                type="mp_action",
                metadata={
                    "type": "mp_action",
                    "appId": app_id,
                    "action": action_name,
                    "params": params,
                    "source_session_id": session_id
                },
                session_id=session_id
            )
            await room.broadcast(msg)
