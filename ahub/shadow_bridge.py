"""Shadow web agent bridge (M1/M2): backend <-> Electron main process relay.

The hidden claude.ai session lives in the Electron main process (see
ahub-desktop/main.js shadowAsk). The backend has no direct line to it, so a
request is pushed over the existing WS connection, the frontend renderer
calls window.ahubShadow.ask() (only present in the desktop app), and the
result is sent back over the same socket. This module just correlates the
two halves via a request_id + asyncio.Future.
"""

import asyncio
import uuid
from typing import Any, Dict

_pending: Dict[str, "asyncio.Future[Dict[str, Any]]"] = {}


class ShadowBridgeError(Exception):
    pass


async def ask_shadow(room_id: str, site: str, text: str, delta_text: str = "", timeout: float = 95.0) -> Dict[str, Any]:
    """room_id keys which hidden browser session answers this: the desktop
    main process keeps one session per AHub room (see ahub-desktop/main.js
    shadowSessions), so two unrelated groups never bleed context into the
    same web AI thread just because both contain the same web agent.
    site selects which site's session to open/reuse for that room the first
    time (see ahub-desktop/main.js SHADOW_SITES; e.g. "claude", "deepseek").
    text is the full group-context banner + replayed history (what a fresh
    session needs); delta_text is the incremental transcript since the target
    web agent's last known visible/forwarded turn (what a reused native web
    session cannot otherwise see from AHub group chat). main.js's shadowAsk
    knows whether this round's browser window is actually fresh or reused, so
    it — not this module or the caller — picks which one gets typed in."""
    from ahub.server import _publish_room_event  # deferred import avoids server<->agents cycle

    request_id = uuid.uuid4().hex
    future: "asyncio.Future[Dict[str, Any]]" = asyncio.get_event_loop().create_future()
    _pending[request_id] = future
    try:
        await _publish_room_event(room_id, {
            "type": "shadow_ask_request",
            "data": {"requestId": request_id, "roomId": room_id, "site": site, "text": text, "deltaText": delta_text or text},
        })
        return await asyncio.wait_for(future, timeout=timeout)
    except asyncio.TimeoutError:
        raise ShadowBridgeError(f"影子桥超时（前端未响应，或桌面端未登录 {site}）")
    finally:
        _pending.pop(request_id, None)


def resolve_shadow_ask(request_id: str, ok: bool, answer: str = "", error: str = "", images: list = None):
    future = _pending.get(request_id)
    if not future or future.done():
        return
    if ok:
        future.set_result({"answer": answer or "", "images": images if isinstance(images, list) else []})
    else:
        future.set_exception(ShadowBridgeError(error or "影子桥未知错误"))


async def close_shadow(room_id: str):
    """Tear down the hidden claude.ai window for a deleted room (see
    WebAgent.close_session). Fire-and-forget: no reply expected, so this
    doesn't wait on anything — if no desktop client is connected the message
    is simply dropped, same as any other orphaned WS push."""
    from ahub.server import _publish_room_event  # deferred import avoids server<->agents import cycle

    await _publish_room_event(room_id, {
        "type": "shadow_close_session",
        "data": {"roomId": room_id},
    })
