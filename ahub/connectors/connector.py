"""Connector core: the fixed WebSocket transport to AHub.

Speaks AHub's /ws/agent/connect protocol (handshake + chat frames) on one side
and an :class:`AgentCodec` on the other. This is the part that is identical for
every agent; all agent-specific behavior lives in the codec.

Protocol (matches ahub/gateway.py + the legacy bridge_client.py):
  - Handshake (we send):  {"type":"connect","data":{"name","agent_id","room_id"}}
  - Inbound  (we recv):   {"type":"chat","content":..., "session_id":...}
                          {"type":"ping"}
  - Outbound (we send):   {"type":"chat","id":...,"is_streaming":bool,
                           "content":...,"reasoning":...,"session_id":...}
                          {"type":"pong"}
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from typing import Any, Dict, Optional

# Dynamically add user and framework site-packages across Python versions
import site
_extra_sites = []
if hasattr(site, "getusersitepackages"):
    try:
        _us = site.getusersitepackages()
        if _us and os.path.isdir(_us):
            _extra_sites.append(_us)
    except Exception:
        pass
if hasattr(site, "getsitepackages"):
    try:
        for _sp in site.getsitepackages():
            if _sp and os.path.isdir(_sp):
                _extra_sites.append(_sp)
    except Exception:
        pass
for _p in _extra_sites:
    if _p not in sys.path:
        sys.path.insert(0, _p)

import re
import websockets

from ahub.connectors.codecs.base import AgentChunk, AgentCodec


# Comprehensive XML tag patterns for chain-of-thought
_TAG_NAMES = r"think|thinking|thought|reasoning|scratchpad|analysis|inner_monologue|antml:thinking"
_TAG_PAIR_RE = re.compile(
    rf"<({_TAG_NAMES})\b[^>]*>(.*?)</\1\s*>",
    re.DOTALL | re.IGNORECASE
)
_BRACKET_NAMES = r"思考|推理|分析|thinking|thought|reasoning"
_BRACKET_PAIR_RE = re.compile(
    rf"(?:\[|【)({_BRACKET_NAMES})(?:\]|】)(.*?)(?:\[|【)/\1(?:\]|】)",
    re.DOTALL | re.IGNORECASE
)
_UNCLOSED_TAG_RE = re.compile(
    rf"^\s*<({_TAG_NAMES})\b[^>]*>(.*)$",
    re.DOTALL | re.IGNORECASE
)
_UNCLOSED_BRACKET_RE = re.compile(
    rf"^\s*(?:\[|【)({_BRACKET_NAMES})(?:\]|】)(.*)$",
    re.DOTALL | re.IGNORECASE
)

# High-confidence meta-cognition starting patterns
_ZH_COT_START_RE = re.compile(
    r"^(?:"
    r"思考(?:[:：\s—\-·_~^/|*]|过程|内容|「|“|\"|（|\()|"
    r"推理(?:[:：\s—\-·_~^/|*]|过程|内容|「|“|\"|（|\()|"
    r"分析(?:[:：\s—\-·_~^/|*]|过程|内容|「|“|\"|（|\()|"
    r"心想(?:[:：\s—\-·_~^/|*]|「|“|\"|（|\()|"
    r"内心独白(?:[:：\s—\-·_~^/|*]|「|“|\"|（|\()|"
    r"解题思路(?:[:：\s—\-·_~^/|*])|"
    r"回答思路(?:[:：\s—\-·_~^/|*])|"
    r"回复(?:策略|思路|逻辑|步骤|方案|模板)(?:[:：\s—\-·_~^/|*])|"
    r"思考策略(?:[:：\s—\-·_~^/|*])|"
    r"(?:用户|对方)(?:发了|发送了|说了|提问|意图|输入|想|问)|"
    r"结合上下文|"
    r"让我(?:先|看看|分析|思考)|"
    r"我需要(?:先|确认|搞清楚)|"
    r"我先(?:分析|看|确认|梳理)"
    r")",
    re.IGNORECASE
)

_EN_COT_START_RE = re.compile(
    r"^(?:"
    r"(?:Thinking|Thought|Thoughts|Reasoning|Analysis)(?:\s+Process)?[:：\s—\-]"
    r"|Inner\s+monologue[:：\s—\-]"
    r"|(?:The\s+)?User\s+(?:sent|said|asked|wants|is\s+asking)\b"
    r"|Let(?:'s|\s+me)\s+(?:check|see|think|analyze)\b"
    r"|I\s+(?:need|should|will|got|must)\s+to\b"
    r"|I\s+need\b"
    r"|I'll\b"
    r"|We\s+need\b"
    r")",
    re.IGNORECASE
)

_EXPLICIT_BODY_MARKER_RE = re.compile(
    r"^(?:#{1,4}\s*|\*\*|【)?(?:回复(?!(?:策略|思路|逻辑|步骤|方案|模板))(?:内容)?|正式回复|回答(?:内容)?|最终回复|输出|直接回复|直接回答|对用户的回复|面向用户|Response|Answer|Final\s+Answer|Output)(?:[:：]|\*\*|】)?\s*",
    re.IGNORECASE
)


def is_cot_first_line(line: str) -> bool:
    """Check if the first non-empty line exhibits explicit chain-of-thought signatures."""
    s = line.strip()
    if not s:
        return False
    return bool(_ZH_COT_START_RE.search(s) or _EN_COT_START_RE.search(s))


def split_cot_monologue(text: str, is_streaming: bool = False) -> tuple[Optional[str], str]:
    """Extract planning/thinking monologue from agent output with high robustness.

    Supports:
    1. Paired explicit tags: <think>...</think>, [思考]...[/思考], etc.
    2. Streaming unclosed tags: <think>in progress...
    3. Multi-paragraph heuristic monologue:
       Paragraphs starting with meta-planning (e.g. 思考「1」指什么——...) separated
       by paragraph breaks from the actual user-facing reply.
    4. Invariant protection: Non-thought sentences (e.g. '思考是人类进步的阶梯')
       and single non-tagged paragraphs are preserved as body without truncation.
    """
    if not text:
        return None, ""

    # Tier 1: Explicit paired tags (<think>...</think>, [思考]...[/思考])
    all_thoughts = []
    has_paired_tag = False

    def replace_xml_tag(m: re.Match) -> str:
        nonlocal has_paired_tag
        has_paired_tag = True
        inner = m.group(2).strip()
        if inner:
            all_thoughts.append(inner)
        return ""

    cleaned_text = _TAG_PAIR_RE.sub(replace_xml_tag, text)

    def replace_bracket_tag(m: re.Match) -> str:
        nonlocal has_paired_tag
        has_paired_tag = True
        inner = m.group(2).strip()
        if inner:
            all_thoughts.append(inner)
        return ""

    cleaned_text = _BRACKET_PAIR_RE.sub(replace_bracket_tag, cleaned_text)

    if has_paired_tag:
        thought_combined = "\n\n".join(all_thoughts).strip()
        body = cleaned_text.strip()
        return (thought_combined or None), body

    # Tier 2: Unclosed open tags (streaming in progress)
    unclosed_xml = _UNCLOSED_TAG_RE.match(text)
    if unclosed_xml:
        return unclosed_xml.group(2).strip() or None, ""

    unclosed_bracket = _UNCLOSED_BRACKET_RE.match(text)
    if unclosed_bracket:
        return unclosed_bracket.group(2).strip() or None, ""

    # Tier 3: Heuristic monologue split
    lines = text.split("\n")
    first_non_empty_idx = next((i for i, line in enumerate(lines) if line.strip()), None)
    if first_non_empty_idx is None:
        return None, text

    if not is_cot_first_line(lines[first_non_empty_idx]):
        return None, text

    # Pre-split into paragraphs to respect paragraph boundaries
    raw_paras = re.split(r"(?:\n\s*){2,}|(?:\n\s*[-*_]{3,}\s*\n)", text)
    paras = [p for p in raw_paras if p.strip()]

    if len(paras) >= 2:
        thought_paras = []
        body_paras = []
        in_p_thought = True
        for p in paras:
            stripped = p.strip()
            if in_p_thought:
                body_marker = _EXPLICIT_BODY_MARKER_RE.match(stripped)
                if body_marker:
                    in_p_thought = False
                    cleaned_body = stripped[body_marker.end():].strip()
                    if cleaned_body:
                        body_paras.append(cleaned_body)
                    continue

                if is_cot_first_line(stripped) or bool(
                    re.search(r"^(?:回复策略|思考策略|规划|步骤|Planning|Strategy)[:：\s]", stripped, re.IGNORECASE)
                ):
                    thought_paras.append(stripped)
                else:
                    in_p_thought = False
                    body_paras.append(stripped)
            else:
                body_paras.append(stripped)

        if thought_paras and body_paras:
            return "\n\n".join(thought_paras).strip(), "\n\n".join(body_paras).strip()

    # Single paragraph checks (e.g. single newlines with explicit body marker)
    thought_lines = []
    body_lines = []
    in_thought = True
    for i, line in enumerate(lines):
        s = line.strip()
        if in_thought:
            body_marker = _EXPLICIT_BODY_MARKER_RE.match(s)
            if body_marker:
                in_thought = False
                cleaned_line = s[body_marker.end():].strip()
                if cleaned_line:
                    body_lines.append(cleaned_line)
                continue
            thought_lines.append(line)
        else:
            body_lines.append(line)

    if thought_lines and body_lines:
        t_str = "\n".join(thought_lines).strip()
        b_str = "\n".join(body_lines).strip()
        if t_str and b_str:
            return t_str, b_str

    # Streaming intermediate: if we are streaming and the leading text is clearly a CoT monologue,
    # buffer it as thought while body is still empty.
    if is_streaming and is_cot_first_line(lines[first_non_empty_idx]):
        return text.strip() or None, ""

    return None, text


def log(msg: str) -> None:
    """Log to stderr so AHub captures it (stdout is reserved for the agent)."""
    print(msg, file=sys.stderr, flush=True)


class AhubConnector:
    """Bridge one agent (via a codec) onto AHub's reverse-connect endpoint."""

    def __init__(self, name: str, codec: AgentCodec, server_url: str,
                 agent_id: Optional[str] = None, room_id: str = "default",
                 runtime: Optional[Dict[str, Any]] = None):
        self.name = name
        self.codec = codec
        self.server_url = server_url
        self.agent_id = agent_id or f"connector-{name}-{os.getpid()}"
        self.room_id = room_id
        self.runtime = runtime or {"kind": "custom", "adapter": "connector"}
        self._ws = None
        # Serialize sends per session so a turn's chunks stay ordered.
        self._send_lock = asyncio.Lock()
        self._active_turns: Dict[str, asyncio.Task] = {}
        self._cancelled_sessions: set[str] = set()
        self._proactive_response_ids: Dict[str, str] = {}

    @staticmethod
    def _response_control_metadata(metadata: Any) -> Dict[str, Any]:
        if not isinstance(metadata, dict):
            return {}
        keys = (
            "silent",
            "heartbeat",
            "heartbeatMode",
            "heartbeat_mode",
            "heartbeatProbe",
            "proactive",
            "activate",
        )
        control = {key: metadata[key] for key in keys if key in metadata}
        if control.get("heartbeat") or control.get("heartbeatProbe"):
            control.setdefault("silent", True)
        return control

    async def start(self) -> None:
        log(f"[*] Connector starting: name={self.name} codec={self.codec.name}")
        log(f"[*] Linking to AHub at {self.server_url}")
        try:
            await self.codec.start()
        except Exception as e:
            log(f"[-] Codec start failed: {e}")
            raise

        try:
            async with websockets.connect(self.server_url) as ws:
                self._ws = ws
                self.codec.set_proactive_emit(self._make_proactive_emitter(ws))
                await ws.send(json.dumps({
                    "type": "connect",
                    "data": {
                        "name": self.name,
                        "agent_id": self.agent_id,
                        "room_id": self.room_id,
                        "runtime": self.runtime,
                    },
                }))
                log(f"[+] Connected to AHub. Agent ID: {self.agent_id}")
                await self._recv_loop(ws)
        except Exception as e:
            log(f"[-] Connector error: {e}")
        finally:
            self.codec.set_proactive_emit(None)
            self._proactive_response_ids.clear()
            try:
                await self.codec.stop()
            except Exception as e:
                log(f"[-] Codec stop error: {e}")

    def _make_proactive_emitter(self, ws):
        async def emit_proactive(chunk: AgentChunk) -> None:
            if not (chunk.text or chunk.reasoning or chunk.final):
                return
            sid = chunk.session_id or self.room_id
            response_id = self._proactive_response_ids.get(sid)
            if not response_id:
                response_id = f"conn-push-{uuid.uuid4().hex[:8]}"
                self._proactive_response_ids[sid] = response_id
            payload: Dict[str, Any] = {
                "type": "chat",
                "id": response_id,
                "is_streaming": not chunk.final,
                "session_id": sid,
                "metadata": {"proactive": True},
            }
            if chunk.text:
                cot_thought, clean_text = split_cot_monologue(chunk.text, is_streaming=not chunk.final)
                if cot_thought and not chunk.reasoning:
                    payload["reasoning"] = cot_thought
                payload["content"] = clean_text
            if chunk.reasoning:
                payload["reasoning"] = chunk.reasoning
            if chunk.final:
                self._proactive_response_ids.pop(sid, None)
            async with self._send_lock:
                await ws.send(json.dumps(payload))

        return emit_proactive

    async def _recv_loop(self, ws) -> None:
        async for raw in ws:
            try:
                data = json.loads(raw)
            except Exception:
                continue
            mtype = data.get("type")
            if mtype == "chat":
                content = data.get("content", "")
                session_id = (data.get("session_id")
                              or data.get("sessionId") or "default")
                metadata = data.get("metadata")
                if not isinstance(metadata, dict):
                    metadata = {}
                log(f"[recv] chat → session={session_id} "
                    f"preview={content[:40]!r}")
                # Cancel any ongoing turn on the same session
                old_task = self._active_turns.pop(session_id, None)
                if old_task and not old_task.done():
                    old_task.cancel()
                self._cancelled_sessions.discard(session_id)
                # Each turn runs in its own task so a slow agent reply doesn't
                # block ping/pong or other sessions.
                task = asyncio.create_task(self._handle_turn(ws, session_id, content, metadata))
                self._active_turns[session_id] = task
            elif mtype == "cancel":
                session_id = (data.get("session_id")
                              or data.get("sessionId") or "default")
                log(f"[recv] cancel → session={session_id}")
                self._cancelled_sessions.add(session_id)
                task = self._active_turns.pop(session_id, None)
                if task and not task.done():
                    task.cancel()
                try:
                    await self.codec.cancel(session_id)
                except Exception as e:
                    log(f"[-] Codec cancel error for {session_id}: {e}")
            elif mtype == "ping":
                await ws.send(json.dumps({"type": "pong"}))

    async def _handle_turn(
        self,
        ws,
        session_id: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        state: Dict[str, Any] = {
            "response_id": f"conn-res-{uuid.uuid4().hex[:8]}",
            "sent": False,
            "finalized": False,
            "last_text": "",
            "last_reasoning": None,
            "cancelled": False,
            "completed_messages": 0,
        }
        response_metadata = self._response_control_metadata(metadata)

        async def emit(chunk: AgentChunk) -> None:
            if state["cancelled"] or session_id in self._cancelled_sessions:
                return
            if not (chunk.text or chunk.reasoning or chunk.final):
                return
            # A previous segment in this turn was already finalized (e.g. a
            # timer/schedule confirmation finished before the timer fired).
            # Open a fresh independent message bubble for the follow-up output.
            if state["finalized"]:
                state["response_id"] = f"conn-res-{uuid.uuid4().hex[:8]}"
                state["sent"] = False
                state["finalized"] = False
                state["last_text"] = ""
                state["last_reasoning"] = None
            payload = {
                "type": "chat",
                "id": state["response_id"],
                "is_streaming": not chunk.final,
                "session_id": chunk.session_id or session_id,
            }
            if chunk.text:
                cot_thought, clean_text = split_cot_monologue(chunk.text, is_streaming=not chunk.final)
                if cot_thought and not chunk.reasoning:
                    payload["reasoning"] = cot_thought
                    state["last_reasoning"] = cot_thought
                payload["content"] = clean_text
                state["last_text"] = clean_text
            if chunk.reasoning:
                payload["reasoning"] = chunk.reasoning
                state["last_reasoning"] = chunk.reasoning
            if response_metadata:
                payload["metadata"] = response_metadata
            state["sent"] = True
            if chunk.final:
                state["finalized"] = True
                state["completed_messages"] += 1
            async with self._send_lock:
                await ws.send(json.dumps(payload))

        try:
            await self.codec.send(session_id, content, emit, metadata=metadata)
        except asyncio.CancelledError:
            state["cancelled"] = True
            self._cancelled_sessions.add(session_id)
            log(f"[connector] turn cancelled for session {session_id}")
            if state["sent"] and not state["finalized"]:
                try:
                    async with self._send_lock:
                        payload = {
                            "type": "chat",
                            "id": state["response_id"],
                            "is_streaming": False,
                            "session_id": session_id,
                            "content": state["last_text"],
                            "metadata": {**(response_metadata or {}), "cancelled": True},
                        }
                        if state.get("last_reasoning"):
                            payload["reasoning"] = state["last_reasoning"]
                        await ws.send(json.dumps(payload))
                except Exception:
                    pass
            raise
        except Exception as e:
            if state["cancelled"] or session_id in self._cancelled_sessions:
                return
            log(f"[-] Turn failed for session {session_id}: {e}")
            # Surface a terminal error so the UI cursor doesn't hang forever.
            try:
                async with self._send_lock:
                    err_id = (
                        f"conn-res-{uuid.uuid4().hex[:8]}"
                        if state["finalized"]
                        else state["response_id"]
                    )
                    payload = {
                        "type": "chat", "id": err_id, "is_streaming": False,
                        "session_id": session_id,
                        "content": f"[connector error] {e}",
                    }
                    if response_metadata:
                        payload["metadata"] = response_metadata
                    await ws.send(json.dumps(payload))
            except Exception:
                pass
            return
        finally:
            if self._active_turns.get(session_id) is asyncio.current_task():
                self._active_turns.pop(session_id, None)
            if state["cancelled"] or session_id in self._cancelled_sessions:
                return
            # Safety net: ensure every turn ends cleanly with a non-empty status
            if not state["sent"] and state["completed_messages"] == 0:
                async with self._send_lock:
                    payload = {
                        "type": "chat", "id": state["response_id"], "is_streaming": False,
                        "session_id": session_id,
                        "content": "[智能体未返回任何文本内容，请检查模型服务或日志]",
                    }
                    if response_metadata:
                        payload["metadata"] = response_metadata
                    await ws.send(json.dumps(payload))
            elif state["sent"] and not state["finalized"]:
                payload = {
                    "type": "chat", "id": state["response_id"], "is_streaming": False,
                    "session_id": session_id,
                    "content": state["last_text"],
                }
                if state.get("last_reasoning"):
                    payload["reasoning"] = state["last_reasoning"]
                if response_metadata:
                    payload["metadata"] = response_metadata
                async with self._send_lock:
                    await ws.send(json.dumps(payload))

