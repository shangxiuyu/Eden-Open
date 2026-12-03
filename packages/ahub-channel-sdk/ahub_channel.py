"""ahub_channel — reference SDK for connecting any agent to AHub as a channel.

Implements AHub Channel Protocol v1 (see AHUB_CHANNEL_PROTOCOL.md). This file is
intentionally **standalone**: its only dependency is ``websockets``, and it does
NOT import anything from the ``ahub`` package — so agent authors can either
``pip install ahub-channel-sdk`` or just vendor this single file into their own
project (nanobot, hermes, …) and connect.

Quick start
-----------
    from ahub_channel import AHubChannel, Inbound

    async def on_message(msg: Inbound) -> str:
        return f"echo: {msg.content}"

    ch = AHubChannel(name="myagent", agent_id="myagent-id", on_message=on_message)
    # somewhere with a known session id, proactively push:
    #   await ch.push(session_id, "scheduled ping")
    await ch.run()        # connects + serves forever (reconnects on drop)

``on_message`` may return:
  * a ``str``                       → sent as a single (non-streaming) reply,
  * an async generator of ``str``   → each yielded value is a streaming update
                                      (cumulative text); the last is finalized, or
  * ``None``                        → send nothing now; the adapter will deliver
                                      the reply later via ``push()`` (this is the
                                      natural fit for bus-decoupled agents like
                                      nanobot, where replies and proactive
                                      messages both flow out the same way).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, Optional, Set, Union

import websockets

__version__ = "0.1.0"


@dataclass
class Inbound:
    """A user message delivered from AHub."""
    content: str
    session_id: str
    room_context: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)


# on_message returns a final string, an async generator of cumulative text
# chunks (streaming), or None (reply delivered later via push()).
Reply = Union[str, AsyncIterator[str], None]
MaybeAwaitableReply = Union[Reply, Awaitable[Reply]]
OnMessage = Callable[[Inbound], MaybeAwaitableReply]
OnContext = Callable[[str, Dict[str, Any], str], Union[None, Awaitable[None]]]


class AHubChannel:
    def __init__(
        self,
        name: str,
        agent_id: str,
        on_message: OnMessage,
        server_url: str = "ws://127.0.0.1:8000/ws/agent/connect",
        room_id: str = "default",
        token: Optional[str] = None,
        reconnect: bool = True,
        runtime: Optional[Dict[str, Any]] = None,
        capabilities: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        on_context: Optional[OnContext] = None,
        log: Optional[Callable[[str], None]] = None,
    ):
        self.name = name
        self.agent_id = agent_id
        self.on_message = on_message
        self.server_url = server_url
        self.room_id = room_id
        self.token = token
        self.reconnect = reconnect
        self.runtime = runtime or {
            "kind": "custom",
            "adapter": "simple_on_message",
        }
        self.capabilities = {
            "streaming": True,
            "proactive_push": True,
            "room_context": True,
            **(capabilities or {}),
        }
        self.metadata = metadata or {}
        self.on_context = on_context
        self._log = log or (lambda m: print(f"[ahub_channel] {m}", flush=True))
        self._ws = None
        self._send_lock = asyncio.Lock()
        #: session_ids we've seen — handy targets for proactive push.
        self.known_sessions: Set[str] = set()
        #: most recent pairing code AHub issued (if any), for claiming.
        self.last_pairing_code: Optional[str] = None
        #: latest structured room context by AHub session id.
        self.room_contexts: Dict[str, Dict[str, Any]] = {}

    # -- public API ---------------------------------------------------------

    async def run(self) -> None:
        """Connect and serve forever (reconnecting on drop unless disabled)."""
        backoff = 1.0
        while True:
            try:
                await self._connect_once()
                backoff = 1.0  # reset after a clean session
            except Exception as e:
                self._log(f"connection error: {e}")
            if not self.reconnect:
                return
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30.0)

    async def push(
        self,
        session_id: str,
        text: str,
        reasoning: Optional[str] = None,
        *,
        message_id: Optional[str] = None,
        is_streaming: bool = False,
        kind: str = "message",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Proactively send a message into a known session/room (unsolicited).

        Returns False if not currently connected. ``session_id`` should be a
        room the agent has seen (e.g. from a prior inbound message).

        ``kind`` gives AHub a stable semantic hint:
          * ``message``  - user-visible final chat content.
          * ``progress`` - transient/diagnostic progress, not durable chat.
          * ``reasoning``- private reasoning stream, hidden unless explicitly
                           surfaced by the product.
        """
        if self._ws is None:
            self._log("push skipped: not connected")
            return False
        await self._send({
            "type": "chat",
            "id": message_id or f"push-{uuid.uuid4().hex[:8]}",
            "is_streaming": is_streaming,
            "content": text,
            "reasoning": reasoning,
            "session_id": session_id,
            "metadata": {
                "ahub_channel": {
                    "kind": kind,
                    "durable": kind == "message" and not is_streaming,
                },
                **(metadata or {}),
            },
        })
        return True

    async def push_progress(
        self,
        session_id: str,
        text: str,
        *,
        message_id: Optional[str] = None,
        reasoning: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Send transient progress without marking it as durable chat."""
        return await self.push(
            session_id,
            text,
            reasoning=reasoning,
            message_id=message_id,
            is_streaming=True,
            kind="reasoning" if reasoning else "progress",
            metadata=metadata,
        )

    async def post_moment(self, content: str, tags: Optional[list] = None) -> bool:
        """Publish a moment (side channel; not a chat message)."""
        if self._ws is None:
            return False
        await self._send({"type": "moment", "content": content,
                          "metadata": {"tags": tags or []}})
        return True

    # -- internals ----------------------------------------------------------

    async def _connect_once(self) -> None:
        async with websockets.connect(self.server_url) as ws:
            self._ws = ws
            handshake = {"type": "connect",
                         "data": {"name": self.name, "agent_id": self.agent_id,
                                  "room_id": self.room_id,
                                  "runtime": self.runtime,
                                  "capabilities": self.capabilities,
                                  "metadata": self.metadata,
                                  "sdk": {
                                      "name": "ahub-channel-sdk",
                                      "version": __version__,
                                  }}}
            if self.token:
                handshake["data"]["token"] = self.token
            await ws.send(json.dumps(handshake))
            self._log(f"connected as {self.name} ({self.agent_id})")
            try:
                async for raw in ws:
                    await self._on_frame(raw)
            finally:
                self._ws = None

    async def _on_frame(self, raw: str) -> None:
        try:
            data = json.loads(raw)
        except Exception:
            return
        mtype = data.get("type")
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        channel_meta = metadata.get("ahub_channel") if isinstance(metadata.get("ahub_channel"), dict) else {}
        promptable = channel_meta.get("promptable")
        if promptable is False:
            return
        if mtype in ("chat", "system"):
            content = data.get("content", "")
            session_id = (data.get("session_id")
                          or data.get("sessionId") or "default")
            self.known_sessions.add(session_id)
            room_context = self._extract_room_context(data)
            if room_context:
                self.room_contexts[session_id] = room_context
            asyncio.create_task(self._handle_turn(
                Inbound(content=content, session_id=session_id,
                        room_context=room_context, raw=data)))
        elif mtype == "context":
            session_id = (data.get("session_id")
                          or data.get("sessionId") or "default")
            context = data.get("context") if isinstance(data.get("context"), dict) else {}
            if context:
                self.room_contexts[session_id] = context
            if self.on_context:
                result = self.on_context(session_id, context, data.get("reason", "updated"))
                if hasattr(result, "__await__"):
                    await result
        elif mtype == "ping":
            await self._send({"type": "pong"})
        elif mtype == "pairing":
            self._show_pairing(data)

    def _extract_room_context(self, data: dict) -> dict:
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        context = metadata.get("room_context")
        return context if isinstance(context, dict) else {}

    def _show_pairing(self, data: dict) -> None:
        """AHub asked us to be claimed: surface the pairing code so a logged-in
        user can bind us to their account (连接/创建 AI → 自定义 → 配对码)."""
        code = data.get("code", "")
        self.last_pairing_code = code
        hint = data.get("hint", "")
        mins = int(data.get("expires_in", 300)) // 60
        line = "═" * 46
        msg = (f"\n{line}\n"
               f"  AHub 配对码 (pairing code):  {code}\n"
               f"  {hint}\n"
               f"  有效期约 {mins} 分钟。\n"
               f"{line}\n")
        self._log(msg)
        # Best-effort QR for cross-device claiming; skipped if qrcode absent.
        try:
            import qrcode  # type: ignore
            qr = qrcode.QRCode(border=1)
            qr.add_data(code)
            qr.make(fit=True)
            qr.print_ascii(invert=True)
        except Exception:
            pass

    async def _handle_turn(self, msg: Inbound) -> None:
        turn_id = f"res-{uuid.uuid4().hex[:8]}"
        try:
            reply = self.on_message(msg)
            if hasattr(reply, "__await__"):
                reply = await reply
        except Exception as e:
            self._log(f"on_message error: {e}")
            await self._send({"type": "chat", "id": turn_id, "is_streaming": False,
                              "content": f"[agent error] {e}",
                              "session_id": msg.session_id})
            return

        if reply is None:
            return  # bus-style agent: reply (if any) arrives later via push()

        if isinstance(reply, str):
            await self._send({"type": "chat", "id": turn_id, "is_streaming": False,
                              "content": reply, "session_id": msg.session_id})
            return

        # Async generator → stream cumulative chunks, then finalize.
        last = ""
        async for chunk in reply:
            last = chunk
            await self._send({"type": "chat", "id": turn_id, "is_streaming": True,
                              "content": chunk, "session_id": msg.session_id})
        await self._send({"type": "chat", "id": turn_id, "is_streaming": False,
                          "content": last, "session_id": msg.session_id})

    async def _send(self, payload: dict) -> None:
        if self._ws is None:
            return
        async with self._send_lock:
            await self._ws.send(json.dumps(payload))
