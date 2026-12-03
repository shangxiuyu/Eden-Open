import asyncio
import os
import uuid
import time
import json
import base64
import re
from typing import Optional, Dict, Any, List, Union
from .core import (
    Agent,
    Message,
    attachment_text_note,
    favorite_text_note,
    quote_text_note,
    room_announcement,
    room_announcement_prompt,
    share_text_note,
)

# Model-name patterns for LLMs that accept image inputs. Used to auto-enable
# vision when an agent config doesn't say so explicitly. Conservative on purpose:
# a false negative just degrades images to a text note, a false positive could
# 400 the request.
_VISION_MODEL_RE = re.compile(
    r"(gpt-4o|gpt-4\.1|gpt-4-turbo|gpt-4-vision|chatgpt-4o|o1|o3|o4|"
    r"claude-3|claude-4|claude-opus|claude-sonnet|claude-haiku|"
    r"gemini|qwen.*vl|qwen-vl|glm-4v|step-1v|yi-vision|internvl|llava|"
    r"pixtral|grok.*vision|doubao.*vision|moonshot.*vision|kimi.*vl|deepseek.*vision|.*vision.*|.*-vl.*)",
    re.I,
)

# Skip embedding images larger than this to keep request payloads sane.
_MAX_INLINE_IMAGE_BYTES = 12 * 1024 * 1024


def model_supports_vision(model: Optional[str]) -> bool:
    return bool(_VISION_MODEL_RE.search(model or ""))


def _image_to_data_url(att: Dict[str, Any]) -> Optional[str]:
    """Read an image attachment from disk and encode it as a data URL, or None."""
    path = att.get("path")
    if not path or not os.path.exists(path):
        return None
    try:
        if os.path.getsize(path) > _MAX_INLINE_IMAGE_BYTES:
            return None
        with open(path, "rb") as f:
            raw = f.read()
        mime = att.get("mime") or "image/png"
        return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
    except Exception:
        return None


class LLMAgent(Agent):
    """
    Agent powered by an LLM (OpenAI compatible) with Tool/Skill support.
    """
    def __init__(self, name: str,
                 model: str = "gpt-4o",
                 api_key: Optional[str] = None,
                 base_url: Optional[str] = None,
                 system_prompt: str = "You are a helpful AI assistant. Use Chinese to communicate with user.",
                 agent_id: Optional[str] = None,
                 max_iterations: int = 50,
                 max_context_messages: int = 60,
                 max_context_chars: int = 60000,
                 avatar: str = "",
                 description: str = "",
                 supports_vision: Optional[bool] = None,
                 mcp_specs: Optional[List[Dict[str, Any]]] = None,
                 agent_type: Optional[str] = None):
        super().__init__(name, agent_id, avatar, description)
        self.type = agent_type or "llm"
        self.model = model
        self.api_key = api_key
        self.base_url = base_url
        # Whether this agent can consume images. Explicit config wins; otherwise
        # infer from the model name. Non-vision agents receive a text note (incl.
        # the on-disk image path) instead of the embedded image.
        self.supports_vision = supports_vision if supports_vision is not None else model_supports_vision(model)
        self.system_prompt = system_prompt
        self.context = [] # History will be managed here
        self.max_iterations = max_iterations
        # Context window limits applied to the per-request message list (NOT the
        # stored history). Keeps token usage/cost bounded on long-running rooms.
        # The latest (triggering) message is always kept even if it alone exceeds
        # the char budget. The system prompt is added separately and never counted.
        self.max_context_messages = max_context_messages
        self.max_context_chars = max_context_chars
        # Cached provider instance owned by this agent. Avoids constructing a new
        # AsyncOpenAI/httpx client (and leaking its connection pool) on every message.
        self._owned_provider = None
        # Inbound MCP (S3a): external MCP server tools merged into this agent's
        # function-calling tool set. Discovered lazily once (first message).
        # Empty when no MCP servers in the central registry apply -> full no-op.
        self._private_mcp_specs = list(mcp_specs or [])
        self._mcp_loaded = False
        self._mcp_tools: List[Dict[str, Any]] = []
        self._mcp_routes: Dict[str, Any] = {}  # fq tool name -> (spec, original tool name)
        self._mcp_instructions: List[str] = []
        self._active_message_ids: Dict[str, str] = {}

    async def cancel_generation(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Return the active message ID for a cancelled LLM turn so callers can track it."""
        msg_id = self._active_message_ids.pop(session_id or "__default__", None)
        if not msg_id:
            return None
        return {"message_id": msg_id}

    async def _ensure_mcp_discovered(self):
        """Discover external MCP server tools (from the central registry) and
        merge them into this agent's tool set. Runs once per instance; failures
        are non-fatal (the server is skipped). No-op when the registry is empty.
        """
        if self._mcp_loaded:
            return
        self._mcp_loaded = True
        specs = list(self._private_mcp_specs)
        try:
            from .mcp_registry import get_mcp_registry
            specs.extend(get_mcp_registry().specs_for(self.name))
        except Exception:
            pass
        if not specs:
            return

        from .mcp_client import discover_server
        tools: List[Dict[str, Any]] = []
        routes: Dict[str, Any] = {}
        instructions: List[str] = []
        for spec in specs:
            try:
                server_info = await asyncio.wait_for(discover_server(spec), timeout=20)
            except asyncio.TimeoutError:
                print(f"[{self.name}] MCP discover timed out for '{spec.get('name')}'")
                continue
            except Exception as e:
                print(f"[{self.name}] MCP discover failed for '{spec.get('name')}': {e}")
                continue
            server_tools = server_info.get("tools") or []
            server_instructions = (server_info.get("instructions") or "").strip()
            if server_instructions:
                instructions.append(
                    f"### MCP Server: {spec.get('name', 'mcp')}\n{server_instructions}"
                )
            for call in spec.get("startup_calls") or []:
                if not isinstance(call, dict) or not call.get("tool"):
                    continue
                try:
                    from .mcp_client import call_tool
                    result = await asyncio.wait_for(
                        call_tool(spec, str(call["tool"]), call.get("arguments") or {}),
                        timeout=float(call.get("timeout") or 30),
                    )
                    instructions.append(
                        f"### MCP Startup: {spec.get('name', 'mcp')}/{call['tool']}\n{result}"
                    )
                except Exception as e:
                    print(f"[{self.name}] MCP startup call failed for '{spec.get('name')}/{call.get('tool')}': {e}")
            srv = re.sub(r"[^a-zA-Z0-9_-]", "-", spec.get("name", "mcp"))
            for t in server_tools:
                fq = f"mcp__{srv}__{t['name']}"  # namespaced to avoid collisions
                tools.append({
                    "type": "function",
                    "function": {
                        "name": fq,
                        "description": t.get("description", ""),
                        "parameters": t.get("inputSchema") or {"type": "object", "properties": {}},
                    },
                })
                routes[fq] = (spec, t["name"])
        self._mcp_tools = tools
        self._mcp_routes = routes
        self._mcp_instructions = instructions
        if tools:
            print(f"[{self.name}] MCP: merged {len(tools)} tool(s) from {len(specs)} server(s).")

    def get_mcp_instructions(self) -> str:
        return "\n\n".join(self._mcp_instructions or [])

    def _is_mcp_primary_agent(self) -> bool:
        return self.type == "mcp" or bool(self._private_mcp_specs)

    def _build_system_prompt(
        self,
        skill_instructions: str,
        mcp_instructions: str,
        runtime_context: Optional[Dict[str, Any]] = None,
    ) -> str:
        sections = [self.system_prompt]
        room = self.current_room
        runtime_announcement = room_announcement(runtime_context)

        if room and getattr(room, "working_dir", None):
            sections.append(
                "[Working Directory]\n"
                "You must operate inside the following local directory path: "
                f"{room.working_dir}\n"
                "All your file paths and shell operations should relate to or run inside this directory."
            )

        # Room.broadcast creates a prompt-decorated message for legacy agents,
        # but LLMAgent reconstructs its user turns from room.history. Keep the
        # group protocol in the system prompt so it survives that reconstruction.
        if room:
            cognitive_agents = [
                agent for agent in room.agents.values()
                if agent.id != "ws-bridge"
                and agent.name != "ws-bridge"
                and agent.__class__.__name__ != "WebSocketBridgeAgent"
            ]
            if len(cognitive_agents) > 1:
                sections.append(room.generate_room_meta_banner(self))
            else:
                announcement = runtime_announcement or str(getattr(room, "description", "") or "").strip()
                announcement_prompt = room_announcement_prompt({"announcement": announcement})
                if announcement_prompt:
                    sections.append(announcement_prompt)
        elif runtime_announcement:
            sections.append(room_announcement_prompt(runtime_context))

        if self._is_mcp_primary_agent():
            sections.append(
                "[MCP Agent Runtime]\n"
                "你是一个由 MCP 服务驱动的 Agent。MCP 服务的说明、工具和启动结果定义你的主要身份、"
                "领域知识与工作方式；Eden 是宿主运行时。与 MCP 服务领域相关的问题，优先使用 MCP "
                "工具和 MCP 服务说明来回答，不要把自己主要描述为 Eden 系统助手。Eden 技能仅作为"
                "平台管理、文件、发布、Agent 创建等辅助能力。"
            )
            if mcp_instructions:
                sections.append("[MCP Server Instructions]\n" + mcp_instructions)
            if skill_instructions:
                sections.append("[Eden Platform Skills]\n" + skill_instructions)
        else:
            if skill_instructions:
                sections.append(skill_instructions)
            if mcp_instructions:
                sections.append("[MCP Server Instructions]\n" + mcp_instructions)

        # 注入 ~/.eden/EDEN.md 全局指令（含用户偏好、Eden 协同底线与 Tree Skill 自动同步的受控块）
        try:
            from ahub.eden_instructions import load_eden_instructions
            eden_md = load_eden_instructions()
            if eden_md:
                sections.append(f"[Eden 全局指令 (~/.eden/EDEN.md)]\n{eden_md}")
        except Exception as e:
            print(f"[{self.name}] EDEN.md load error: {e}", flush=True)

        try:
            from ahub.skills.eden_system.capability_prompt import eden_chat_style_section
            sections.append(eden_chat_style_section())
        except Exception:
            pass

        return "\n\n".join(section for section in sections if section)

    def _make_mcp_caller(self, spec: Dict[str, Any], tool_name: str):
        async def _call(**kwargs):
            from .mcp_client import call_tool
            return await call_tool(spec, tool_name, kwargs)
        return _call

    def get_tools(self) -> List[Dict[str, Any]]:
        # 会话便签属于 Eden 核心原生功能，由 eden-system 技能的 DEFINED_TOOLS 静态提供
        # 给所有 Agent 类型（见 ahub/skills/eden_system/tools.py），此处无需重复挂载。
        raw_tools = super().get_tools() + (self._mcp_tools or [])
        seen = set()
        tools = []
        for t in raw_tools:
            name = (t.get("function", {}).get("name") if isinstance(t, dict) else None) or (t.get("name") if isinstance(t, dict) else None)
            if name and name not in seen:
                seen.add(name)
                tools.append(t)
        return tools

    def get_functions(self) -> Dict[str, Any]:
        funcs = super().get_functions()
        for fq, (spec, tool_name) in (self._mcp_routes or {}).items():
            funcs[fq] = self._make_mcp_caller(spec, tool_name)
        return funcs

    async def _get_provider(self):
        if self.api_key:
            if self._owned_provider is None:
                from .providers.openai_provider import OpenAIProvider
                self._owned_provider = OpenAIProvider(
                    api_key=self.api_key,
                    base_url=self.base_url
                )
            return self._owned_provider

        if self.hub:
            provider = self.hub.get_provider("primary")
            if provider:
                return provider

        if self._owned_provider is None:
            from .providers.openai_provider import OpenAIProvider
            self._owned_provider = OpenAIProvider(
                api_key=os.environ.get("OPENAI_API_KEY"),
                base_url=os.environ.get("OPENAI_BASE_URL")
            )
        return self._owned_provider

    def _trim_context(self, msgs: List[dict]) -> List[dict]:
        """Keep only the most recent messages within both the count and char
        budgets, preserving order. Always keeps at least the latest message."""
        def _content_len(m) -> int:
            c = m.get("content") if isinstance(m, dict) else getattr(m, "content", "")
            if isinstance(c, list):
                # Multimodal content: count text parts; images carry their own
                # (opaque) cost, so approximate each as a flat budget hit.
                total = 0
                for part in c:
                    if isinstance(part, dict):
                        total += len(part.get("text") or "") or (1024 if part.get("type") == "image_url" else 0)
                return total
            return len(c) if c else 0

        # 1. Cap by message count first (cheap).
        windowed = msgs[-self.max_context_messages:] if len(msgs) > self.max_context_messages else list(msgs)

        # 2. Then cap by cumulative chars, accumulating from the newest backwards.
        out: List[dict] = []
        total = 0
        for m in reversed(windowed):
            clen = _content_len(m)
            if out and total + clen > self.max_context_chars:
                break
            total += clen
            out.append(m)
        out.reverse()
        return out

    def _render_user_content(
        self, text: str, metadata: Optional[Dict[str, Any]], embed_images: bool
    ) -> Union[str, list]:
        """Build the `content` for a user-role message, folding in attachments.

        - Text/other-file attachments are always appended as a text note (text
          files inlined, binaries referenced by path) so every agent can use them.
        - Images: for vision agents on the triggering turn (embed_images=True) we
          embed real `image_url` parts and return a multimodal list. Otherwise the
          image is referenced by its on-disk path in the text note (degrade path).
        """
        atts = (metadata or {}).get("attachments") or []
        image_atts = [a for a in atts if a.get("kind") == "image"]
        want_images = embed_images and self.supports_vision and image_atts

        # Text note always excludes images when we're about to embed them.
        note = attachment_text_note(metadata, include_images=not want_images)
        note += favorite_text_note(metadata)
        note += quote_text_note(metadata)
        note += share_text_note(metadata)
        agent_prompt = (metadata or {}).get("agent_prompt") if isinstance(metadata, dict) else None
        if isinstance(agent_prompt, str) and agent_prompt.strip():
            full_text = f"{text}\n\n{agent_prompt}{note}"
        else:
            full_text = f"{text}{note}"

        if not want_images:
            return full_text

        parts: list = [{"type": "text", "text": full_text}]
        for a in image_atts:
            data_url = _image_to_data_url(a)
            if data_url:
                parts.append({"type": "image_url", "image_url": {"url": data_url}})
            else:
                # Couldn't read/encode the image — fall back to a path reference.
                parts[0]["text"] += f"\n[图片 {a.get('name')} 读取失败，本地路径: {a.get('path')}]"
        return parts

    async def process(self, message: Message, is_streaming: bool = False):
        if message.sender_id == self.id or is_streaming:
            return
        # Skip error messages from other agents to prevent infinite broadcast loops
        if message.content.startswith("(Error:") or message.content.startswith("⚠️"):
            return

        # Pre-flight check: Token balance guard (prevent negative overdraft)
        try:
            from .billing import billing
            from .eden_gateway import (
                uses_eden_token_billing,
                eden_balance_for,
                eden_credential_refused,
                eden_min_tokens_for,
            )
            if billing.enabled and uses_eden_token_billing(self):
                room = self.current_room or (self.hub.get_room(message.session_id) if getattr(self, "hub", None) and message.session_id else None)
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
                # Official models bill the hub, so the hub's balance is what
                # gates a call. Reading the local ledger here is how a device
                # got refused for "insufficient Token" while the wallet page
                # showed a healthy balance — the two are different accounts.
                user_balance = await eden_balance_for(billing_user_id)
                if user_balance is None and eden_credential_refused():
                    # A hub that refused this device is not a hub that stayed
                    # quiet. Carrying on here starts the turn on the fallback
                    # provider, which bills the user's own key while the app
                    # still says Eden Token -- and reports whatever that
                    # fallback then fails with, which is what pointed at an API
                    # key nobody had.
                    from .core import eden_credential_metadata
                    from .eden_gateway import eden_model_call_refused_notice

                    await self.send(
                        await eden_model_call_refused_notice(),
                        is_streaming=False,
                        session_id=message.session_id,
                        metadata=eden_credential_metadata(),
                    )
                    return
                min_needed = eden_min_tokens_for(self.model)

                if user_balance is not None and user_balance < min_needed:
                    from .core import token_exhausted_metadata
                    from .eden_gateway import eden_token_exhausted_notice

                    await self.send(
                        eden_token_exhausted_notice(balance=user_balance, min_needed=min_needed),
                        is_streaming=False,
                        session_id=message.session_id,
                        metadata=token_exhausted_metadata(balance=user_balance, min_needed=min_needed),
                    )
                    return
        except Exception as e:
            print(f"[{self.name}] Pre-flight balance check skipped: {e}")

        # Inbound MCP (S3a): one-time merge of external MCP tools into this
        # agent's tool set. No-op when the central registry has none for us.
        await self._ensure_mcp_discovered()

        # Reconstruct context from room history or fallback to private memory
        context_to_use = []
        if self.current_room and self.current_room.history:
            history_msgs = self.current_room.history
            
            # Check if the triggering message is already in room history
            has_trigger_msg = any(msg.id == message.id for msg in history_msgs)
            
            for msg in history_msgs:
                # Skip streaming messages to ensure context stability
                if msg.stream:
                    continue
                
                meta = msg.metadata or {}
                if meta.get("is_token_exhausted") or meta.get("token_error") or meta.get("is_system_notice"):
                    continue
                if meta.get("ahub_channel", {}).get("promptable") is False:
                    continue
                if str(msg.content or "").strip().startswith(("⚠️ 【Eden 平台提醒】", "⚠️ [Eden 平台提醒]")):
                    continue
                
                if msg.sender_id == self.id:
                    role = "assistant"
                    content = msg.content
                    name = self.name
                else:
                    role = "user"
                    sender_name = "User"
                    if msg.sender_id != "WebUser":
                        sender_agent = self.current_room.agents.get(msg.sender_id)
                        if sender_agent:
                            sender_name = sender_agent.name
                        else:
                            sender_name = msg.metadata.get("sender_name") or msg.sender_id
                    
                    # Only embed real images for the triggering turn; older image
                    # messages degrade to a path note to keep request size bounded.
                    content = self._render_user_content(
                        f"[{sender_name}]: {msg.content}",
                        msg.metadata,
                        embed_images=(msg.id == message.id),
                    )
                    name = sender_name

                context_to_use.append({
                    "role": role,
                    "content": content,
                    "name": name
                })

            # If the triggering message is not in history yet, append it dynamically
            if not has_trigger_msg:
                sender_name = "User"
                if message.sender_id != "WebUser":
                    sender_agent = self.current_room.agents.get(message.sender_id)
                    if sender_agent:
                        sender_name = sender_agent.name
                    else:
                        sender_name = message.metadata.get("sender_name") or message.sender_id

                context_to_use.append({
                    "role": "user",
                    "content": self._render_user_content(
                        f"[{sender_name}]: {message.content}",
                        message.metadata,
                        embed_images=True,
                    ),
                    "name": sender_name
                })

            # Bound the per-request context window (room history can grow without
            # limit). This is a fresh list rebuilt from history each turn, so
            # trimming it here does not lose any persisted data.
            context_to_use = self._trim_context(context_to_use)
        else:
            # Fallback when there's no room history to rebuild from (rare edge
            # path: missing/deleted room or lost session context). Use a
            # request-local context with only the current message. The old code
            # used the shared instance-level self.context, which leaked across
            # rooms (cross-session bleed) and grew without bound.
            context_to_use = [{"role": "user", "content": message.content}]
        
        provider = await self._get_provider()
        from .providers.base import ProviderMessage
        
        message_id = str(uuid.uuid4())
        max_iterations = self.max_iterations
        iterations = 0
        # Accumulate token usage across tool-call iterations (each iteration is a
        accumulated_usage = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "reasoning_tokens": 0,
            "prompt_cache_hit_tokens": 0,
            "prompt_cache_miss_tokens": 0,
        }
        # Characters actually streamed across every iteration, and the prompt
        # characters sent across every iteration. Only read when a provider
        # reports no usage at all — see the fallback below the loop — because a
        # missing usage chunk must not turn the turn into a free one. Both are
        # summed over the whole turn: an agent turn is up to `max_iterations`
        # separate upstream calls, and pricing it from the last one alone would
        # bill one call out of fifty.
        streamed_chars = 0
        prompt_chars = 0
        from .billing import text_chars

        # Bind the active agent and session ID for the WHOLE turn (not just per tool-exec) so
        # that get_tools()/get_skill_instructions(), called at the top of every
        # iteration, can resolve the current agent and session for progressive skill gating.
        from .core import active_agent as _active_agent_cv, active_session_id as _active_session_cv
        _agent_token = _active_agent_cv.set(self)
        _session_token = _active_session_cv.set(message.session_id) if getattr(message, "session_id", None) else None
        _turn_session_key = message.session_id or "__default__"
        self._active_message_ids[_turn_session_key] = message_id
        latest_content = ""
        latest_reasoning = ""

        try:
            while iterations < max_iterations:
                iterations += 1
                force_final_response = iterations >= max_iterations
                
                # Build pure static system prompt (preserves KV Cache prefix)
                mcp_instructions = self.get_mcp_instructions()
                base_system = self._build_system_prompt(
                    self.get_skill_instructions(),
                    mcp_instructions,
                    runtime_context=(
                        message.metadata.get("room_context")
                        if isinstance(message.metadata, dict)
                        and isinstance(message.metadata.get("room_context"), dict)
                        else None
                    ),
                )

                # Collect ephemeral contexts (mail, active memos, tool budget)
                # Appended at the end of the context window rather than dirtying base_system,
                # ensuring the entire system prompt + past history prefix hits KV cache.
                ephemeral_blocks = []
                try:
                    from ahub.skills.eden_system.tools import agent_mail_reminder
                    mail_hint = await agent_mail_reminder(self)
                    if mail_hint:
                        ephemeral_blocks.append(mail_hint)
                except Exception as e:
                    print(f"[{self.name}] Mail reminder failed: {e}", flush=True)

                if self.current_room:
                    try:
                        from ahub.memo_manager import memo_manager
                        memos = await memo_manager.list_memos(self.current_room.id)
                        memo_lines = [
                            "[Session Memos / 会话便签系统（渐进能力）]",
                            "聊天室右侧提供人机协同案头便签，你拥有原生读写权限（不受用户前端开关限制；一旦你写入有效数据，用户侧边把手自动开启呈现）：",
                            "- 📌【黑板】(`blackboard`): 会话纪要、结论拍板与 Action Items 看板。",
                            "  👉 何时使用：讨论产生阶段性方案共识、分工排期、待办清单或决策要点时，主动调用 `save_session_memo(memo_id='blackboard', content=...)` 写入黑板，免去用户回翻滚屏。",
                            "- 📋【支线】(`task`): 专项任务规约与进度追踪底稿。",
                            "  👉 何时使用：议题派生出独立长任务，或需维护一份专用的技术需求规格说明(Spec)与追踪底稿时使用。",
                            "- 🌳【Tree 维基】(`tree`): 本地长效知识树与个人/项目 Wiki。",
                            "  👉 何时使用：沉淀跨会话可长期复用的通用 SOP、开发规范、设计模式时使用。",
                            "- 🛡️【审批】(`approval`): 权限审批与 Ask User 决策案头便签。",
                            "  👉 何时使用：遇到敏感操作（如执行高危命令/修改关键文件）、关键技术方案二选一/多选一、或需要向用户发起 Ask User 询问/权限审批时使用。",
                        ]
                        if memos:
                            for m in memos:
                                m_id = m.get("memoId", "")
                                content = (m.get("content") or "").strip()
                                if "blackboard" in m_id and content and not content.startswith("（已挂载"):
                                    memo_lines.append(f"当前黑板最新快照:\n```markdown\n{content}\n```")
                                elif "task" in m_id and content and not content.startswith("（已挂载"):
                                    memo_lines.append(f"当前支线任务快照:\n```markdown\n{content}\n```")
                        memo_lines.append(
                            "读写工具：查阅便签调用 `read_session_memo(memo_id=...)`；写入修改调用 `save_session_memo(memo_id=..., content=..., mode='overwrite'|'append'|'patch')`。"
                            "（如需便签体系的完整能力规格与进阶合并指引，可调用 `eden_load_capability(\"session_memo\")` 查看）"
                        )
                        ephemeral_blocks.append("\n".join(memo_lines))
                    except Exception as e:
                        print(f"[{self.name}] Memo context failed: {e}", flush=True)

                if force_final_response:
                    ephemeral_blocks.append(
                        "[Tool Budget]\n"
                        "你已经到达本轮可用的最大工具调用步数。不要再调用任何工具，"
                        "请基于当前已经获得的工具结果，直接给用户一个清晰、完整的最终回答。"
                    )
                
                provider_messages = [ProviderMessage(role="system", content=base_system)]
                for idx, m in enumerate(context_to_use):
                    is_last = (idx == len(context_to_use) - 1)
                    if isinstance(m, dict):
                        role = m.get("role")
                        content = m.get("content")
                        tool_calls = m.get("tool_calls")
                        tool_call_id = m.get("tool_call_id")
                        name = m.get("name")
                        
                        # Attach ephemeral dynamic hints to the active turn without mutating historical turns
                        if is_last and ephemeral_blocks and role in ("user", "tool"):
                            extra_str = "\n\n" + "\n\n".join(ephemeral_blocks)
                            if isinstance(content, str):
                                content = content + extra_str
                            elif isinstance(content, list):
                                content = list(content) + [{"type": "text", "text": extra_str}]
                        
                        provider_messages.append(ProviderMessage(
                            role=role, 
                            content=content, 
                            tool_calls=tool_calls,
                            tool_call_id=tool_call_id,
                            name=name
                        ))
                    elif hasattr(m, "role"):
                        tool_calls = getattr(m, "tool_calls", None)
                        # Handle OpenAI ChatCompletionMessage if needed
                        if tool_calls:
                            # Convert to list of dicts for ProviderMessage
                            tool_calls = [tc.model_dump() if hasattr(tc, "model_dump") else tc for tc in tool_calls]
                        
                        content = m.content
                        if is_last and ephemeral_blocks and getattr(m, "role", "") in ("user", "tool"):
                            extra_str = "\n\n" + "\n\n".join(ephemeral_blocks)
                            content = (content or "") + extra_str

                        provider_messages.append(ProviderMessage(
                            role=m.role, 
                            content=content, 
                            tool_calls=tool_calls,
                            name=getattr(m, "name", None)
                        ))

                # If no message accepted ephemeral blocks (e.g. empty or only assistant), append as user note
                if ephemeral_blocks and not any(isinstance(m, dict) and m.get("role") in ("user", "tool") for m in context_to_use[-1:]):
                    provider_messages.append(ProviderMessage(
                        role="user",
                        content="[System Runtime Context]\n" + "\n\n".join(ephemeral_blocks),
                        name="SystemContext"
                    ))

                # What this iteration will actually send. Counted here rather
                # than after the reply because the prompt is the half a missing
                # usage chunk leaves no other trace of.
                prompt_chars += sum(
                    text_chars(getattr(m, "content", None))
                    for m in provider_messages
                )

                # Get available tools. The final iteration is reserved for a
                # plain-language answer, so the model cannot spend it on another
                # tool call and leave the user with only a warning.
                available_tools = [] if force_final_response else self.get_tools()
                
                full_content = ""
                full_reasoning = ""
                turn_tool_calls = []
                last_send_time = 0
                
                stream_kwargs = {}
                if available_tools:
                    seen_tool_names = set()
                    clean_tools = []
                    for t in available_tools:
                        t_name = (t.get("function", {}).get("name") if isinstance(t, dict) else None) or (t.get("name") if isinstance(t, dict) else None)
                        if t_name and t_name not in seen_tool_names:
                            seen_tool_names.add(t_name)
                            clean_tools.append(t)
                    if clean_tools:
                        stream_kwargs["tools"] = clean_tools
                        stream_kwargs["tool_choice"] = "auto"

                # Resolve Eden official built-in model to domestic backend provider
                backend_model = self.model
                try:
                    from .eden_gateway import (
                        is_eden_model,
                        resolve_eden_model,
                        eden_thinking_extra_body,
                        uses_eden_token_billing,
                    )
                    if is_eden_model(self.model):
                        backend_model = resolve_eden_model(self.model)
                    # Eden's own path only: a bring-your-own-key provider shares
                    # this code path and may reject the field outright.
                    if uses_eden_token_billing(self):
                        stream_kwargs["extra_body"] = eden_thinking_extra_body(self.model)
                except Exception:
                    backend_model = self.model

                async for event in provider.stream(
                    model=backend_model,
                    messages=provider_messages,
                    **stream_kwargs,
                ):
                    current_time = time.time()
                    should_send = False
                    
                    if event.type == "text_delta":
                        full_content += event.content
                        latest_content = full_content
                        streamed_chars += len(event.content)
                        should_send = True
                    elif event.type == "thinking_delta":
                        # Counted before sanitising: thinking is billed as output,
                        # so a reply the user never sees is still a reply we pay
                        # for, and leaving it out undercounts the dearest class.
                        streamed_chars += len(event.content)
                        # Sanitize reasoning to avoid leaking dialogue markers
                        clean_delta = event.content
                        if not full_reasoning and (clean_delta.startswith("用户") or clean_delta.startswith("User")):
                            # Skip if the model starts by labeling the speaker
                            pass
                        else:
                            full_reasoning += clean_delta
                            latest_reasoning = full_reasoning
                            should_send = True
                    elif event.type == "tool_call":
                        turn_tool_calls.append(event.tool_call)
                    elif event.type == "done" and event.usage:
                        # Accumulate real token usage for Token billing.
                        u = event.usage
                        p_toks = int(u.get("prompt_tokens") or u.get("input_tokens") or 0)
                        c_toks = int(u.get("completion_tokens") or u.get("output_tokens") or 0)
                        accumulated_usage["prompt_tokens"] += p_toks
                        accumulated_usage["completion_tokens"] += c_toks

                        # Extract reasoning / thinking tokens (DeepSeek-R1, Qwen Reasoning, etc.)
                        c_details = u.get("completion_tokens_details") or {}
                        r_toks = int(
                            u.get("reasoning_tokens")
                            or c_details.get("reasoning_tokens")
                            or u.get("thinking_tokens")
                            or 0
                        )
                        accumulated_usage["reasoning_tokens"] += r_toks

                        # Extract prompt cache hit & miss tokens
                        p_details = u.get("prompt_tokens_details") or {}
                        hit_toks = int(
                            u.get("prompt_cache_hit_tokens")
                            or p_details.get("cached_tokens")
                            or 0
                        )
                        miss_toks = int(
                            u.get("prompt_cache_miss_tokens")
                            or max(0, p_toks - hit_toks)
                        )
                        accumulated_usage["prompt_cache_hit_tokens"] += hit_toks
                        accumulated_usage["prompt_cache_miss_tokens"] += miss_toks

                    if should_send and (current_time - last_send_time > 0.05):
                        await self.send(full_content, reasoning=full_reasoning, is_streaming=True, message_id=message_id, session_id=message.session_id)
                        last_send_time = current_time

                # Check for tool calls
                if turn_tool_calls:
                    # 1. Update UI: Tell frontend we are about to use tools
                    await self.send(
                        full_content, 
                        reasoning=full_reasoning, 
                        is_streaming=True, 
                        message_id=message_id,
                        metadata={
                            "isUsingTool": True,
                            "toolCalls": turn_tool_calls
                        },
                        session_id=message.session_id
                    )
                    
                    # Construct assistant message with tool calls for context
                    # Use a raw dict to prevent Pydantic serialization mismatches and preserve format
                    assistant_msg = {
                        "role": "assistant",
                        "content": full_content or "",
                        "tool_calls": turn_tool_calls
                    }
                    context_to_use.append(assistant_msg)
                    
                    # Execute tool calls
                    functions = self.get_functions()
                    turn_tool_results = []
                    
                    for tc in turn_tool_calls:
                        name = tc["function"]["name"]
                        args_str = tc["function"]["arguments"] or "{}"
                        try:
                            args = json.loads(args_str)
                        except Exception as e:
                            print(f"[Warning] Failed to parse tool arguments: {args_str}, error: {e}")
                            args = {}
                        
                        print(f"[{self.name}] Calling tool: {name}({args})")
                        if name in functions:
                            try:
                                from .core import active_agent
                                token = active_agent.set(self)
                                try:
                                    result = await functions[name](**args)
                                finally:
                                    active_agent.reset(token)
                            except Exception as e:
                                result = f"Error: {str(e)}"
                        else:
                            result = f"Error: Tool {name} not found."
                            
                        result_msg = {
                            "tool_call_id": tc["id"],
                            "role": "tool",
                            "name": name,
                            "content": str(result),
                        }
                        context_to_use.append(result_msg)
                        
                        # Add to results for frontend
                        turn_tool_results.append({
                            "toolCallId": tc["id"],
                            "content": str(result)
                        })

                    # 2. Update UI: Tools finished, send results
                    await self.send(
                        full_content, 
                        reasoning=full_reasoning, 
                        is_streaming=True, 
                        message_id=message_id,
                        metadata={
                            "isUsingTool": False,
                            "toolCalls": turn_tool_calls,
                            "toolResults": turn_tool_results
                        },
                        session_id=message.session_id
                    )
                else:
                    # Final response
                    await self.send(full_content, reasoning=full_reasoning, is_streaming=False, message_id=message_id, session_id=message.session_id)
                    context_to_use.append({"role": "assistant", "content": full_content})
                    break
            
            # Ensure we always send a non-streaming packet to close the frontend
            # stream state if the loop breaks unpredictably without content.
            if iterations >= max_iterations and not context_to_use[-1].get("content"):
                await self.send(f"\n[Warning: Reached maximum thinking steps ({max_iterations})]", is_streaming=False, message_id=message_id, session_id=message.session_id)

            # Soft-meter Token spend for this turn (never blocks/raises; no-op
            # when billing is disabled or the backend returned no usage).
            try:
                from .billing import billing, estimate_tokens_from_text
                from .eden_gateway import uses_eden_token_billing
                if billing.enabled and uses_eden_token_billing(self):
                    if accumulated_usage["prompt_tokens"] <= 0 and accumulated_usage["completion_tokens"] <= 0:
                        # The provider reported nothing. Billing the turn at zero
                        # would hand it away, so price it from what we can see —
                        # the reply we streamed and the prompts we sent, summed
                        # over every iteration — and say plainly that these are
                        # estimates.
                        accumulated_usage["prompt_tokens"] = estimate_tokens_from_text(prompt_chars)
                        accumulated_usage["completion_tokens"] = estimate_tokens_from_text(streamed_chars)
                        print(
                            f"[{self.name}] provider reported no usage; estimating "
                            f"prompt={accumulated_usage['prompt_tokens']} "
                            f"completion={accumulated_usage['completion_tokens']} "
                            f"from {prompt_chars}/{streamed_chars} chars "
                            f"over {iterations} iteration(s)",
                            flush=True,
                        )
                    room = self.current_room
                    billing_user_id = (
                        getattr(room, "owner_user_id", None)
                        or getattr(self, "owner_user_id", None)
                        or "WebUser"
                    )
                    await billing.meter_llm(
                        user_id=billing_user_id,
                        model=self.model,
                        usage=accumulated_usage,
                        idempotency_key=f"llm:{self.id}:{message.id}",
                    )
            except Exception as e:
                print(f"[{self.name}] Token metering skipped: {e}")

        except asyncio.CancelledError:
            await self.send(
                latest_content,
                reasoning=latest_reasoning,
                is_streaming=False,
                message_id=message_id,
                metadata={"cancelled": True},
                session_id=message.session_id,
            )
            raise
        except Exception as e:
            err_lower = str(e).lower()
            from .eden_gateway import uses_eden_token_billing
            is_eden_token_error = uses_eden_token_billing(self) and (
                "insufficient" in err_lower or "token" in err_lower or "402" in err_lower
            )
            if is_eden_token_error:
                from .core import token_exhausted_metadata
                from .eden_gateway import eden_token_exhausted_notice

                await self.send(
                    eden_token_exhausted_notice(),
                    is_streaming=False,
                    session_id=message.session_id,
                    metadata=token_exhausted_metadata(),
                )
            else:
                await self.send(f"(Error: {e})", is_streaming=False, session_id=message.session_id)
        finally:
            if self._active_message_ids.get(_turn_session_key) == message_id:
                self._active_message_ids.pop(_turn_session_key, None)
            _active_agent_cv.reset(_agent_token)
            if _session_token is not None:
                _active_session_cv.reset(_session_token)
