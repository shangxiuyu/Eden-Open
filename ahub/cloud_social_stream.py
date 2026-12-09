"""Local backend SSE relay for Eden Cloud social/group events.

Maintains at most ONE persistent SSE connection per desktop host to
`GET {cloud_gateway}/api/social/events` whenever a valid cloud token exists,
and forwards real-time group/friend change notifications to connected frontend
clients over the existing local WebSocket.

Key guarantees:
- Pure local mode (no cloud token): 0 connections, 0 HTTP requests, 0 log spam.
- 401 Unauthorized: pauses immediately until credentials change, notifies UI once.
- Old VPS without /api/social/events (404): marks push_active=False and backs off.
- Transient network disconnect: exponential backoff reconnect + resync event.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from typing import Any, Awaitable, Callable, Dict, Optional

import httpx

from ahub.cloud_config import get_cloud_gateway_url

logger = logging.getLogger("eden.cloud_social_stream")

BroadcastFn = Callable[[Dict[str, Any]], Awaitable[Any]]


def _token_fp(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _load_cloud_token() -> str:
    try:
        from ahub.eden_gateway import load_cloud_account

        return str((load_cloud_account() or {}).get("token") or "").strip()
    except Exception:
        return ""


class CloudSocialStreamRelay:
    def __init__(self, broadcast_fn: Optional[BroadcastFn] = None) -> None:
        self._broadcast_fn: Optional[BroadcastFn] = broadcast_fn
        self._status: str = "idle"  # idle | connecting | connected | auth_expired | unsupported
        self._rejected_token_fp: Optional[str] = None
        self._wake_event: Optional[asyncio.Event] = None
        self._has_connected_once: bool = False

    def set_broadcast_fn(self, broadcast_fn: BroadcastFn) -> None:
        self._broadcast_fn = broadcast_fn

    @property
    def status(self) -> str:
        return self._status

    @property
    def is_connected(self) -> bool:
        return self._status == "connected"

    def notify_credentials_updated(self) -> None:
        self._rejected_token_fp = None
        if self._status == "auth_expired":
            self._status = "idle"
        if self._wake_event is not None:
            self._wake_event.set()

    async def _sleep_or_wake(self, seconds: float) -> None:
        if self._wake_event is None:
            self._wake_event = asyncio.Event()
        self._wake_event.clear()
        try:
            await asyncio.wait_for(self._wake_event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass

    async def _broadcast(self, message: Dict[str, Any]) -> None:
        if not self._broadcast_fn:
            return
        try:
            await self._broadcast_fn(message)
        except Exception as exc:
            logger.debug("[cloud_social_stream] local WS broadcast failed: %s", exc)

    async def _handle_sse_frame(self, event_name: str, data_lines: list[str]) -> None:
        raw = "\n".join(data_lines).strip()
        if not raw:
            return
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"raw": raw}

        evt = event_name or str(payload.get("type") or "")
        if evt == "groups_changed":
            await self._broadcast({"type": "cloud_groups_updated", "data": payload})
        elif evt == "friends_changed":
            await self._broadcast({"type": "cloud_friends_updated", "data": payload})

    async def _consume_once(self, token: str) -> str:
        """Open one SSE connection and stream until closed.

        Returns one of: "ok_closed", "unauthorized", "unsupported", "error".
        """
        base = get_cloud_gateway_url()
        url = f"{base}/api/social/events"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "text/event-stream",
        }
        timeout = httpx.Timeout(connect=10.0, read=65.0, write=10.0, pool=10.0)
        self._status = "connecting"

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream("GET", url, headers=headers) as resp:
                    if resp.status_code == 401:
                        self._status = "auth_expired"
                        self._rejected_token_fp = _token_fp(token)
                        try:
                            from ahub.friends_api import _CLOUD_REJECTED_AUTH_HASHES, _auth_fingerprint

                            _CLOUD_REJECTED_AUTH_HASHES.add(_auth_fingerprint(f"Bearer {token}"))
                        except Exception:
                            pass
                        logger.warning(
                            "[cloud_social_stream] Cloud SSE returned 401; "
                            "pausing stream until user re-authenticates."
                        )
                        await self._broadcast(
                            {"type": "cloud_auth_expired", "data": {"reason": "token_expired"}}
                        )
                        return "unauthorized"

                    if resp.status_code == 404:
                        self._status = "unsupported"
                        logger.info(
                            "[cloud_social_stream] Cloud gateway does not expose /api/social/events (404); "
                            "push disabled until gateway is upgraded."
                        )
                        return "unsupported"

                    if resp.status_code >= 400:
                        self._status = "idle"
                        logger.warning(
                            "[cloud_social_stream] Cloud SSE failed with HTTP %s", resp.status_code
                        )
                        return "error"

                    was_reconnect = self._has_connected_once
                    self._status = "connected"
                    self._has_connected_once = True
                    logger.info("[cloud_social_stream] Connected to cloud social SSE stream.")
                    if was_reconnect:
                        await self._broadcast(
                            {"type": "cloud_groups_updated", "data": {"action": "reconnected"}}
                        )

                    event_name = ""
                    data_lines: list[str] = []
                    async for line in resp.aiter_lines():
                        if line == "":
                            if data_lines:
                                await self._handle_sse_frame(event_name, data_lines)
                            event_name = ""
                            data_lines = []
                            continue
                        if line.startswith(":"):
                            # SSE keepalive comment
                            continue
                        if line.startswith("event:"):
                            event_name = line[len("event:") :].strip()
                        elif line.startswith("data:"):
                            data_lines.append(line[len("data:") :].lstrip())

                    self._status = "idle"
                    return "ok_closed"
        except asyncio.CancelledError:
            self._status = "idle"
            raise
        except Exception as exc:
            self._status = "idle"
            logger.debug("[cloud_social_stream] SSE connection error: %s", exc)
            return "error"

    async def run_forever(self) -> None:
        self._wake_event = asyncio.Event()
        backoff_sec = 2.0
        while True:
            token = _load_cloud_token()
            if not token:
                self._status = "idle"
                backoff_sec = 2.0
                await self._sleep_or_wake(5.0)
                continue

            if self._rejected_token_fp and _token_fp(token) == self._rejected_token_fp:
                self._status = "auth_expired"
                await self._sleep_or_wake(10.0)
                continue

            outcome = await self._consume_once(token)
            if outcome == "unauthorized":
                backoff_sec = 2.0
                await self._sleep_or_wake(10.0)
            elif outcome == "unsupported":
                backoff_sec = 2.0
                await self._sleep_or_wake(300.0)
            elif outcome == "ok_closed":
                backoff_sec = 2.0
                await self._sleep_or_wake(1.0)
            else:
                await self._sleep_or_wake(backoff_sec)
                backoff_sec = min(backoff_sec * 2.0, 30.0)


_relay = CloudSocialStreamRelay()


def get_cloud_social_stream_relay() -> CloudSocialStreamRelay:
    return _relay


def is_social_stream_connected() -> bool:
    return _relay.is_connected


def notify_cloud_credentials_updated() -> None:
    _relay.notify_credentials_updated()


async def start_cloud_social_stream_background(broadcast_fn: BroadcastFn) -> None:
    _relay.set_broadcast_fn(broadcast_fn)
    await _relay.run_forever()
