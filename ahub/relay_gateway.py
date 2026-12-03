"""Eden Zero-Knowledge Relay Gateway.

A lightweight, stateless WebSocket relay pipe that bridges desktop and mobile clients
across the public Internet without decrypting any traffic.

Protocol:
  Client connects to:
    ws(s)://<relay_host>/relay/channel/<channel_id>?role=<desktop|mobile>&ticket=<ticket>

Relay responsibilities:
  1. Route encrypted frames between peers sharing the same channel_id.
  2. Emit peer_status lifecycle events (peer_joined, peer_left, ping/pong).
  3. Never inspect or store payload (pure zero-knowledge pass-through).
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Dict, Set
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query

logger = logging.getLogger("eden.relay")

router = APIRouter(prefix="/relay", tags=["ZeroKnowledgeRelay"])


class ChannelHub:
    """Manages active peer connections grouped by channel_id."""

    def __init__(self):
        # channel_id -> set of active WebSockets
        self._channels: Dict[str, Set[WebSocket]] = {}
        # websocket -> (channel_id, role)
        self._sockets: Dict[WebSocket, tuple[str, str]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket, channel_id: str, role: str) -> int:
        await ws.accept()
        async with self._lock:
            if channel_id not in self._channels:
                self._channels[channel_id] = set()
            self._channels[channel_id].add(ws)
            self._sockets[ws] = (channel_id, role)
            peer_count = len(self._channels[channel_id])

        # Notify existing peers that a partner joined
        await self._broadcast_status(channel_id, ws, "peer_joined", role)
        return peer_count

    async def disconnect(self, ws: WebSocket):
        channel_id, role = None, None
        async with self._lock:
            meta = self._sockets.pop(ws, None)
            if meta:
                channel_id, role = meta
                peers = self._channels.get(channel_id)
                if peers:
                    peers.discard(ws)
                    if not peers:
                        self._channels.pop(channel_id, None)

        if channel_id and role:
            await self._broadcast_status(channel_id, ws, "peer_left", role)

    async def forward(self, sender_ws: WebSocket, message: str | bytes):
        """Blindly forward packet to other peer(s) in the same channel."""
        meta = self._sockets.get(sender_ws)
        if not meta:
            return
        channel_id, _ = meta
        peers = self._channels.get(channel_id, set())

        for peer in list(peers):
            if peer is not sender_ws:
                try:
                    if isinstance(message, bytes):
                        await peer.send_bytes(message)
                    else:
                        await peer.send_text(message)
                except Exception as exc:
                    logger.warning(f"Error forwarding packet in channel {channel_id}: {exc}")

    async def _broadcast_status(self, channel_id: str, sender_ws: WebSocket, event: str, role: str):
        payload = json.dumps({
            "type": "relay_event",
            "event": event,
            "role": role,
            "timestamp": asyncio.get_event_loop().time(),
        })
        peers = self._channels.get(channel_id, set())
        for peer in list(peers):
            if peer is not sender_ws:
                try:
                    await peer.send_text(payload)
                except Exception:
                    pass


relay_hub = ChannelHub()


@router.websocket("/channel/{channel_id}")
async def relay_channel_endpoint(
    ws: WebSocket,
    channel_id: str,
    role: str = Query("client"),
    ticket: str = Query(""),
):
    """Stateless blind relay endpoint."""
    peer_count = await relay_hub.connect(ws, channel_id, role)
    logger.info(f"[Relay] Peer connected to channel {channel_id} (role={role}, total={peer_count})")

    # Send self welcome
    await ws.send_text(json.dumps({
        "type": "relay_welcome",
        "channel_id": channel_id,
        "role": role,
        "peer_count": peer_count,
    }))

    try:
        while True:
            # Handle either binary or text frame
            raw = await ws.receive()
            msg_type = raw.get("type")
            if msg_type == "websocket.disconnect":
                break

            text_data = raw.get("text")
            bytes_data = raw.get("bytes")

            if text_data:
                # Handle ping locally if it's a heartbeat
                if text_data == "ping" or text_data == '{"type":"ping"}':
                    await ws.send_text('{"type":"pong"}')
                    continue
                await relay_hub.forward(ws, text_data)
            elif bytes_data:
                await relay_hub.forward(ws, bytes_data)

    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning(f"[Relay] Channel {channel_id} socket error: {exc}")
    finally:
        await relay_hub.disconnect(ws)
        logger.info(f"[Relay] Peer disconnected from channel {channel_id} (role={role})")
