import asyncio
import json
from typing import Any, Optional
from .base import BaseRuntime

class SocketRuntime(BaseRuntime):
    """
    Runtime for agents connecting via WebSocket (Socket Mode).
    Used by GatewayAgent to provide a unified interface.
    """
    def __init__(self, websocket: Any):
        super().__init__()
        self.websocket = websocket
        self._listen_task: Optional[asyncio.Task] = None

    def clone(self, cwd: Optional[str] = None) -> 'SocketRuntime':
        return self

    async def start(self):
        """Start listening for messages from the WebSocket."""
        if self._listen_task or self.websocket is None:
            return
        
        await self._set_status("idle")
        self._listen_task = asyncio.create_task(self._listen())

    async def stop(self):
        """Close the WebSocket connection."""
        await self._set_status("stopped")
        if self._listen_task:
            self._listen_task.cancel()
        
        try:
            await self.websocket.close()
        except Exception:
            pass

    async def send_input(
        self,
        text: str,
        session_id: Optional[str] = None,
        message_id: Optional[str] = None,
        metadata: Optional[dict] = None,
        sender_id: Optional[str] = None,
        message_type: Optional[str] = None,
    ):
        """Send a JSON message to the external agent."""
        if self.status == "stopped" or self.websocket is None:
            return
            
        try:
            # Connectors (universal connector / Channel SDK) only run a turn for
            # type=="chat" frames; any other type is dropped on their side. So an
            # agent-directed system event that explicitly wants a reply (e.g. the
            # red-packet thanks nudge, group-chat orchestrator directives) would be
            # silently ignored if forwarded as type=="system". Promote such
            # promptable, agent-audience events to a "chat" turn so connected
            # agents actually respond — native in-process agents are unaffected
            # since they handle these directives inside their own process().
            wire_type = message_type or "chat"
            chan = (metadata or {}).get("ahub_channel") or {}
            if (wire_type not in (None, "chat")
                    and chan.get("promptable")
                    and chan.get("audience") == "agent"):
                wire_type = "chat"
            payload = {
                "type": wire_type,
                "content": text,
                "session_id": session_id,
                "id": message_id,
                "metadata": metadata or {},
            }
            if sender_id:
                payload["sender_id"] = sender_id
            print(
                f"[SocketRuntime] Sending {wire_type} to session {session_id or '-'} "
                f"(message={message_id or '-'})",
                flush=True,
            )
            await self.websocket.send_json(payload)
        except Exception as e:
            print(f"[SocketRuntime] Failed to send: {e}", flush=True)
            await self._set_status("stopped")

    async def send_context(
        self,
        session_id: str,
        context: dict,
        reason: str = "updated",
    ):
        """Send room/session context without turning it into a chat prompt."""
        if self.status == "stopped" or self.websocket is None:
            return

        try:
            payload = {
                "type": "context",
                "session_id": session_id,
                "reason": reason,
                "context": context,
            }
            print(
                f"[SocketRuntime] Sending {reason} context to session {session_id} "
                f"({len(context.get('members', []))} member(s))",
                flush=True,
            )
            await self.websocket.send_json(payload)
        except Exception as e:
            print(f"[SocketRuntime] Failed to send context: {e}", flush=True)
            await self._set_status("stopped")

    async def send_llm_config(self, config_name: str, config, model: Optional[str] = None) -> bool:
        """Notify an external socket agent that AHub changed its model binding.

        Newer agents can hot-apply this frame or persist it themselves. Older
        agents will simply ignore the unknown message; AHub still falls back to
        env injection/restart when it owns the process.
        """
        if self.status == "stopped" or self.websocket is None:
            return False

        try:
            payload = {
                "type": "llm_config_changed",
                "data": {
                    "name": config_name,
                    "provider": getattr(config, "provider", None),
                    "model": model or getattr(config, "model", None),
                    "base_url": getattr(config, "base_url", None),
                    "enabled": getattr(config, "enabled", True),
                },
            }
            print(f"[SocketRuntime] Sending llm_config to WebSocket: {payload}", flush=True)
            await self.websocket.send_json(payload)
            return True
        except Exception as e:
            print(f"[SocketRuntime] Failed to send llm_config: {e}", flush=True)
            await self._set_status("stopped")
            return False

    async def send_cancel(self, session_id: Optional[str] = None):
        if self.status == "stopped" or self.websocket is None:
            return
        try:
            payload = {
                "type": "cancel",
                "session_id": session_id,
            }
            print(f"[SocketRuntime] Sending cancel to WebSocket: {payload}", flush=True)
            await self.websocket.send_json(payload)
        except Exception as e:
            print(f"[SocketRuntime] Failed to send cancel: {e}", flush=True)
            await self._set_status("stopped")

    async def _listen(self):
        """Continuously receive messages from the WebSocket."""
        try:
            while True:
                data = await self.websocket.receive_json()
                # If it's a chat message from the agent, emit it as output
                if data.get("type") == "chat":
                    # If the message contains metadata like is_streaming, 
                    # send the whole JSON so UniversalAgent can parse it.
                    if "is_streaming" in data or "reasoning" in data or "session_id" in data:
                        await self._emit_output(json.dumps(data))
                    else:
                        content = data.get("content", "")
                        await self._emit_output(content)
                elif data.get("type") == "ping":

                    await self.websocket.send_json({"type": "pong"})
        except Exception as e:
            print(f"[SocketRuntime] Connection lost: {e}")
        finally:
            await self._set_status("stopped")
