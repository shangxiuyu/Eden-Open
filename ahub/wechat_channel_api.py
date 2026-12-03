"""Eden WeChat Channel API & Manager.

Integrates with Tencent's official WeChat iLink AI Bot protocol (ilinkai.weixin.qq.com),
allowing users to scan a QR code with WeChat to connect their Eden AI agents (defaulting to Adam),
and chat directly with their AI through WeChat private messages.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import secrets
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from ahub.core import Hub, Message, Room

logger = logging.getLogger("wechat_channel")

WECHAT_BASE_URL = "https://ilinkai.weixin.qq.com"
CHANNEL_CONFIG_PATH = Path.home() / ".eden" / "wechat_channel.json"
MAX_MSG_LEN = 3500


@dataclass
class WeChatState:
    connected: bool = False
    paired: bool = False
    pairing_code: str = ""
    bot_token: str = ""
    ilink_bot_id: str = ""
    base_url: str = WECHAT_BASE_URL
    peer_user_id: str = ""
    cursor: str = ""
    target_agent_id: str = "adam"
    created_at: float = 0.0


class WeChatBridgeAgent:
    """Bridge agent in WeChat room to capture agent replies and forward to WeChat."""
    id = "ws-bridge"
    name = "ws-bridge"

    def __init__(self, room: Room):
        self.current_room = room
        self.listeners: List[Callable[[Message], None]] = []

    async def process(self, message: Message, is_streaming: bool = False):
        if not is_streaming and message.sender_id != "WebUser":
            logger.info("[WeChatBridge] Captured reply from %s (len=%d): %s",
                        message.sender_id, len(message.content or ""), (message.content or "")[:60])
            for listener in list(self.listeners):
                try:
                    listener(message)
                except Exception as e:
                    logger.error("[WeChatBridge] Listener error: %s", e)


class WeChatChannelManager:
    def __init__(self, hub_getter: Callable[[], Hub]):
        self._get_hub = hub_getter
        self.state = WeChatState()
        self._logins: Dict[str, Dict[str, Any]] = {}  # session_id -> {qr, expires_at}
        self._worker_task: Optional[asyncio.Task] = None
        self._room: Optional[Room] = None
        self._load_state()

    @property
    def hub(self) -> Hub:
        return self._get_hub()

    def _load_state(self) -> None:
        try:
            if CHANNEL_CONFIG_PATH.is_file():
                with open(CHANNEL_CONFIG_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.state = WeChatState(**data)
                    logger.info("[WeChat] Loaded persisted state: connected=%s, paired=%s, agent=%s",
                                self.state.connected, self.state.paired, self.state.target_agent_id)
        except Exception as e:
            logger.warning("[WeChat] Failed to load state: %s", e)
            self.state = WeChatState()

    def _save_state(self) -> None:
        try:
            CHANNEL_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with open(CHANNEL_CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(asdict(self.state), f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error("[WeChat] Failed to save state: %s", e)

    def get_target_agent_info(self) -> Dict[str, Any]:
        """Resolve current target agent details for frontend display."""
        target_id = self.hub.resolve_agent_id(self.state.target_agent_id or "adam")
        agent = self.hub.registered_agents.get(target_id) if target_id else None
        if not agent:
            # Fallback search for any agent with "adam" in name
            for aid, a in self.hub.registered_agents.items():
                if "adam" in a.name.lower() or "adam" in aid.lower():
                    agent = a
                    target_id = aid
                    break

        if agent:
            avatar = getattr(agent, "avatar", None) or "/avatars/adam.png"
            name = getattr(agent, "name", "Adam")
            desc = getattr(agent, "description", "")
            return {"id": target_id, "name": name, "avatar": avatar, "description": desc}
        return {"id": self.state.target_agent_id or "adam", "name": "Adam", "avatar": "/avatars/adam.png", "description": "Eden 核心智能体"}

    def get_status(self) -> Dict[str, Any]:
        agent_info = self.get_target_agent_info()
        return {
            "connected": self.state.connected,
            "paired": self.state.paired,
            "pairing_code": self.state.pairing_code,
            "target_agent": agent_info,
            "ilink_bot_id": self.state.ilink_bot_id,
            "peer_user_id": self.state.peer_user_id if self.state.paired else None,
        }

    async def start_qr_login(self, target_agent_id: Optional[str] = None) -> Dict[str, Any]:
        """Request WeChat login QR code from Tencent iLink."""
        if target_agent_id:
            self.state.target_agent_id = target_agent_id

        async with httpx.AsyncClient(timeout=15.0, trust_env=False) as client:
            resp = await client.get(f"{WECHAT_BASE_URL}/ilink/bot/get_bot_qrcode?bot_type=3")
            if resp.status_code != 200:
                raise HTTPException(status_code=502, detail=f"微信服务器响应异常 (HTTP {resp.status_code})")
            data = resp.json()

        qrcode = data.get("qrcode")
        qrcode_img = data.get("qrcode_img_content")
        if not qrcode or not qrcode_img:
            raise HTTPException(status_code=502, detail="未能获取有效的微信登录二维码")

        session_id = secrets.token_hex(16)
        # Expire in 4 minutes
        self._logins[session_id] = {
            "qrcode": qrcode,
            "expires_at": time.time() + 240,
        }

        # Purge old logins
        now = time.time()
        self._logins = {k: v for k, v in self._logins.items() if v["expires_at"] > now}

        return {
            "success": True,
            "session_id": session_id,
            "qrcode": qrcode,
            "qrcode_img_content": qrcode_img,
            "expires_in": 240,
        }

    async def poll_qr_status(self, session_id: str) -> Dict[str, Any]:
        """Poll the scan and confirmation status of the QR code."""
        login = self._logins.get(session_id)
        if not login:
            return {"status": "expired"}
        if time.time() > login["expires_at"]:
            self._logins.pop(session_id, None)
            return {"status": "expired"}

        qrcode = login["qrcode"]
        async with httpx.AsyncClient(timeout=45.0, trust_env=False) as client:
            try:
                resp = await client.get(
                    f"{WECHAT_BASE_URL}/ilink/bot/get_qrcode_status?qrcode={qrcode}"
                )
                if resp.status_code != 200:
                    return {"status": "wait"}
                data = resp.json()
            except Exception as e:
                logger.warning("[WeChat] poll_qr_status error: %s", e)
                return {"status": "wait"}

        status = data.get("status", "wait")
        if status == "confirmed":
            bot_token = data.get("bot_token")
            ilink_bot_id = data.get("ilink_bot_id")
            baseurl = data.get("baseurl") or WECHAT_BASE_URL

            if not bot_token or not ilink_bot_id:
                raise HTTPException(status_code=502, detail="微信未返回有效凭证，请重新扫码")

            # Successfully confirmed!
            self.state.connected = True
            self.state.paired = False
            self.state.bot_token = bot_token
            self.state.ilink_bot_id = ilink_bot_id
            self.state.base_url = baseurl
            self.state.pairing_code = secrets.token_hex(4)  # e.g. "a1b2c3d4"
            self.state.peer_user_id = ""
            self.state.cursor = ""
            self.state.created_at = time.time()
            self._save_state()
            self._logins.pop(session_id, None)

            # Start message polling worker
            self.ensure_worker_running()

            return {
                "status": "confirmed",
                "pairing_code": self.state.pairing_code,
                "ilink_bot_id": ilink_bot_id,
            }

        return {"status": status}

    def switch_agent(self, agent_id: str) -> Dict[str, Any]:
        """Switch the Eden agent that answers WeChat messages."""
        self.state.target_agent_id = agent_id
        self._save_state()
        # Reset room setup to switch member
        self._ensure_wechat_room(force_rebind=True)
        return {
            "success": True,
            "target_agent": self.get_target_agent_info(),
        }

    async def disconnect(self) -> Dict[str, Any]:
        """Disconnect WeChat channel and clear credentials."""
        if self._worker_task:
            self._worker_task.cancel()
            self._worker_task = None

        self.state.connected = False
        self.state.paired = False
        self.state.pairing_code = ""
        self.state.bot_token = ""
        self.state.ilink_bot_id = ""
        self.state.peer_user_id = ""
        self.state.cursor = ""
        self._save_state()
        return {"success": True}

    def ensure_worker_running(self) -> None:
        """Start the background poll loop if connected and not already running."""
        if self.state.connected and (self._worker_task is None or self._worker_task.done()):
            self._worker_task = asyncio.create_task(self._poll_loop())
            logger.info("[WeChat] Background polling worker started.")

    def _ensure_wechat_room(self, force_rebind: bool = False) -> Room:
        """Ensure a dedicated room exists in Eden Hub for the WeChat conversation."""
        room_id = "wechat_channel_session"
        room = self.hub.rooms.get(room_id)
        if not room:
            room = self.hub.create_room("微信 AI 助手", room_id=room_id)
            room.ephemeral = False
            room.metadata = {"execution_mode": "local"}

        # Ensure our WeChatBridgeAgent is in room.agents as "ws-bridge"
        current_bridge = room.agents.get("ws-bridge")
        if not isinstance(current_bridge, WeChatBridgeAgent):
            bridge = WeChatBridgeAgent(room)
            room.agents["ws-bridge"] = bridge

        target_id = self.hub.resolve_agent_id(self.state.target_agent_id or "adam")
        target_agent = self.hub.registered_agents.get(target_id) if target_id else None

        if force_rebind or (target_agent and target_agent.id not in room.agents):
            for aid in list(room.agents.keys()):
                if aid != "ws-bridge":
                    room.remove_agent(aid)
            if target_agent:
                room.add_agent(target_agent, sync_context=False)
                logger.info("[WeChat] Bound agent %s (%s) to WeChat room.", target_agent.name, target_agent.id)

        self._room = room
        return room

    async def _send_wechat_text(self, to_user_id: str, context_token: Optional[str], text: str) -> None:
        """Send a text message back to WeChat via iLink sendmessage API."""
        if not self.state.connected or not self.state.bot_token:
            return

        chunks = [text[i : i + MAX_MSG_LEN] for i in range(0, len(text), MAX_MSG_LEN)] or [text]
        url = f"{self.state.base_url.rstrip('/')}/ilink/bot/sendmessage"
        headers = {
            "AuthorizationType": "ilink_bot_token",
            "Authorization": f"Bearer {self.state.bot_token}",
            "X-WECHAT-UIN": base64.b64encode(b"123456789").decode("utf-8"),
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
            for chunk in chunks:
                body = {
                    "msg": {
                        "from_user_id": self.state.ilink_bot_id,
                        "to_user_id": to_user_id,
                        "client_id": str(uuid.uuid4()),
                        "message_type": 2,
                        "message_state": 2,
                        "context_token": context_token,
                        "item_list": [{"type": 1, "text_item": {"text": chunk}}],
                    },
                    "base_info": {"channel_version": "1.0.0"},
                }
                try:
                    res = await client.post(url, json=body, headers=headers)
                    if res.status_code != 200:
                        logger.error("[WeChat] sendmessage HTTP %s: %s", res.status_code, res.text)
                except Exception as e:
                    logger.error("[WeChat] Failed to send message to WeChat: %s", e)

    async def _send_typing_indicator(self, peer: str, context_token: Optional[str], status: int) -> None:
        """Send typing status (1=start typing, 2=stop)."""
        try:
            url_cfg = f"{self.state.base_url.rstrip('/')}/ilink/bot/getconfig"
            headers = {
                "AuthorizationType": "ilink_bot_token",
                "Authorization": f"Bearer {self.state.bot_token}",
                "X-WECHAT-UIN": base64.b64encode(b"123456789").decode("utf-8"),
                "Content-Type": "application/json",
            }
            async with httpx.AsyncClient(timeout=10.0, trust_env=False) as client:
                res = await client.post(url_cfg, json={"ilink_user_id": peer, "context_token": context_token}, headers=headers)
                ticket = res.json().get("typing_ticket")
                if ticket:
                    url_typing = f"{self.state.base_url.rstrip('/')}/ilink/bot/sendtyping"
                    await client.post(url_typing, json={"ilink_user_id": peer, "typing_ticket": ticket, "status": status}, headers=headers)
        except Exception:
            pass

    async def _handle_wechat_message(self, m: Dict[str, Any]) -> None:
        """Process an inbound message from WeChat."""
        if m.get("message_type") != 1 or m.get("message_state") != 2:
            return

        from_user = m.get("from_user_id") or ""
        context_token = m.get("context_token")
        items = m.get("item_list", [])

        # Extract text or speech recognition transcript
        text_parts = []
        for item in items:
            itype = item.get("type")
            if itype == 1 and item.get("text_item"):
                text_parts.append(item["text_item"].get("text", ""))
            elif itype == 3 and item.get("voice_item"):
                text_parts.append(item["voice_item"].get("text", ""))

        text = "\n".join(filter(None, text_parts)).strip()
        if not text:
            return

        logger.info("[WeChat] Received from %s: %s", from_user, text[:60])

        # Security Pairing Check
        if not self.state.paired:
            expected_cmd = f"/pair {self.state.pairing_code}"
            if text == expected_cmd:
                self.state.paired = True
                self.state.peer_user_id = from_user
                self.state.pairing_code = ""
                self._save_state()
                agent_info = self.get_target_agent_info()
                reply = (
                    f"🎉 配对成功！\n"
                    f"我是你的 Eden 智能体「{agent_info['name']}」。\n"
                    f"你可以直接在微信里向我提问、下达任务或聊天，随时为你服务！"
                )
                await self._send_wechat_text(from_user, context_token, reply)
            else:
                hint = (
                    f"⚠️ 尚未完成配对。\n"
                    f"请在电脑端 Eden 设置页面的「微信连接」中，复制配对指令并发送到当前私信：\n"
                    f"/pair {self.state.pairing_code}\n"
                    f"完成绑定后即可开始对话。"
                )
                await self._send_wechat_text(from_user, context_token, hint)
            return

        # Verification of paired owner
        if from_user != self.state.peer_user_id:
            await self._send_wechat_text(from_user, context_token, "⚠️ 该 AI 助手已被绑定，暂不接收来自其他微信用户的私信。")
            return

        # Turn on typing indicator
        asyncio.create_task(self._send_typing_indicator(from_user, context_token, 1))

        # Deliver to target agent in Eden
        room = self._ensure_wechat_room()
        target_id = self.hub.resolve_agent_id(self.state.target_agent_id or "adam")
        target_agent = self.hub.registered_agents.get(target_id) if target_id else None

        if not target_agent:
            await self._send_wechat_text(from_user, context_token, "⚠️ 目标智能体未找到或未启动，请在 Eden 设置中重新选择。")
            return

        bridge: WeChatBridgeAgent = room.agents.get("ws-bridge")
        reply_future: asyncio.Future[str] = asyncio.get_event_loop().create_future()

        def on_agent_reply(msg: Message):
            if not reply_future.done() and msg.content:
                reply_future.set_result(msg.content)

        if bridge and hasattr(bridge, "listeners"):
            bridge.listeners.append(on_agent_reply)

        try:
            user_msg = Message(
                sender_id="WebUser",
                content=text,
                session_id=room.id,
                metadata={
                    "senderName": "User",
                    "ahub_channel": {
                        "kind": "user_message",
                        "source": "wechat",
                        "promptable": True,
                        "durable": True,
                    },
                },
            )
            await room.broadcast(user_msg)

            # Wait up to 120 seconds for the agent response
            agent_reply = await asyncio.wait_for(reply_future, timeout=120.0)
            if agent_reply:
                await self._send_wechat_text(from_user, context_token, agent_reply)
        except asyncio.TimeoutError:
            await self._send_wechat_text(from_user, context_token, "⏳ AI 正在深度思考或任务处理时间较长，请稍候...")
        except Exception as e:
            logger.error("[WeChat] Turn processing failed: %s", e)
            await self._send_wechat_text(from_user, context_token, f"⚠️ 处理异常: {e}")
        finally:
            if bridge and hasattr(bridge, "listeners") and on_agent_reply in bridge.listeners:
                bridge.listeners.remove(on_agent_reply)
            asyncio.create_task(self._send_typing_indicator(from_user, context_token, 2))

    async def _poll_loop(self) -> None:
        """Long poll loop to receive updates from Tencent iLink."""
        failures = 0
        logger.info("[WeChat] Polling loop running.")
        headers = {
            "AuthorizationType": "ilink_bot_token",
            "Authorization": f"Bearer {self.state.bot_token}",
            "X-WECHAT-UIN": base64.b64encode(b"123456789").decode("utf-8"),
            "Content-Type": "application/json",
        }

        while self.state.connected:
            try:
                url = f"{self.state.base_url.rstrip('/')}/ilink/bot/getupdates"
                body = {
                    "get_updates_buf": self.state.cursor or "",
                    "base_info": {"channel_version": "1.0.0"},
                }

                async with httpx.AsyncClient(timeout=45.0, trust_env=False) as client:
                    resp = await client.post(url, json=body, headers=headers)
                    if resp.status_code != 200:
                        raise RuntimeError(f"HTTP {resp.status_code}")
                    data = resp.json()

                if data.get("errcode") == -14:
                    # Cursor expired, reset cursor
                    self.state.cursor = ""
                    self._save_state()
                    await asyncio.sleep(1)
                    continue

                msgs = data.get("msgs") or []
                for m in msgs:
                    try:
                        await self._handle_wechat_message(m)
                    except Exception as e:
                        logger.error("[WeChat] Error in _handle_wechat_message: %s", e)

                if data.get("get_updates_buf"):
                    self.state.cursor = data["get_updates_buf"]
                    self._save_state()

                failures = 0
                if not msgs:
                    await asyncio.sleep(0.5)

            except asyncio.CancelledError:
                break
            except Exception as e:
                failures += 1
                wait_sec = min(30, 2 ** min(failures, 4))
                logger.warning("[WeChat] Polling exception: %s. Retrying in %ds...", e, wait_sec)
                await asyncio.sleep(wait_sec)

        logger.info("[WeChat] Polling loop stopped.")


class SwitchAgentRequest(BaseModel):
    agent_id: str


_manager_instance: Optional[WeChatChannelManager] = None


def get_wechat_manager(hub_getter: Optional[Callable[[], Hub]] = None) -> WeChatChannelManager:
    global _manager_instance
    if _manager_instance is None:
        if hub_getter is None:
            raise RuntimeError("WeChatChannelManager not initialized")
        _manager_instance = WeChatChannelManager(hub_getter)
    return _manager_instance


def create_router(hub_getter: Callable[[], Hub]) -> APIRouter:
    router = APIRouter(prefix="/api/channels/wechat", tags=["WeChatChannel"])
    manager = get_wechat_manager(hub_getter)

    @router.get("/status")
    async def get_status():
        return manager.get_status()

    @router.post("/qrcode")
    async def get_qrcode(agent_id: Optional[str] = Query(None)):
        return await manager.start_qr_login(target_agent_id=agent_id)

    @router.get("/qrcode-status")
    async def check_qrcode(session_id: str = Query(...)):
        return await manager.poll_qr_status(session_id)

    @router.post("/switch-agent")
    async def switch_agent(req: SwitchAgentRequest):
        return manager.switch_agent(req.agent_id)

    @router.post("/disconnect")
    async def disconnect():
        return await manager.disconnect()

    return router


def init_wechat_channel(hub: Hub) -> None:
    """Initialize manager on startup and start worker if already connected."""
    mgr = get_wechat_manager(lambda: hub)
    mgr.ensure_worker_running()
