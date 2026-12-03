"""Eden Device Pairing Service.

Manages dynamic QR-code pairing ceremonies between Eden Desktop and Eden Mobile.
Allows mobile devices across the public Internet to discover, authenticate,
and pair with the desktop workspace without manual IP configuration.
"""

from __future__ import annotations

import os
import re
import secrets
import socket
import subprocess
import time
from dataclasses import dataclass, asdict
from typing import Dict, Optional, List
from fastapi import APIRouter, HTTPException, Query, Request

router = APIRouter(prefix="/api/device/pair", tags=["DevicePairing"])

PAIR_TICKET_TTL = 180  # 3 minutes lifetime for pairing QR code


def get_accessible_lan_ip() -> str:
    """Detect LAN IP that other devices on the local network can reach."""
    try:
        output = subprocess.check_output(["ifconfig"], text=True, stderr=subprocess.DEVNULL)
        ips = re.findall(r"inet\s+([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+)", output)
        for ip in ips:
            if ip.startswith("127.") or ip.startswith("198.18.") or ip.startswith("169.254."):
                continue
            return ip
    except Exception:
        pass

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if not (ip.startswith("127.") or ip.startswith("198.18.")):
            return ip
    except Exception:
        pass

    return "127.0.0.1"



@dataclass
class DevicePairSession:
    channel_id: str
    ticket: str
    desktop_pub_key: str
    created_at: float
    expires_at: float
    status: str  # "pending" | "claimed" | "expired"
    claimed_by_device: Optional[str] = None
    device_token: Optional[str] = None


class DevicePairManager:
    def __init__(self):
        self._sessions: Dict[str, DevicePairSession] = {}  # ticket -> session
        self._channels: Dict[str, str] = {}  # channel_id -> ticket
        self._trusted_devices: Dict[str, dict] = {}  # device_token -> device_info

    def create_session(self, desktop_pub_key: str = "") -> DevicePairSession:
        self._purge_expired()
        ticket = f"tk_{secrets.token_hex(16)}"
        channel_id = f"eden_ch_{secrets.token_hex(12)}"
        now = time.time()

        session = DevicePairSession(
            channel_id=channel_id,
            ticket=ticket,
            desktop_pub_key=desktop_pub_key or secrets.token_hex(32),
            created_at=now,
            expires_at=now + PAIR_TICKET_TTL,
            status="pending",
        )
        self._sessions[ticket] = session
        self._channels[channel_id] = ticket
        return session

    def get_by_ticket(self, ticket: str) -> Optional[DevicePairSession]:
        self._purge_expired()
        return self._sessions.get(ticket)

    def get_by_channel(self, channel_id: str) -> Optional[DevicePairSession]:
        self._purge_expired()
        ticket = self._channels.get(channel_id)
        return self._sessions.get(ticket) if ticket else None

    def claim_session(self, ticket: str, device_name: str = "Mobile Client", mobile_pub_key: str = "") -> DevicePairSession:
        self._purge_expired()
        session = self._sessions.get(ticket)
        if not session:
            raise HTTPException(status_code=404, detail="配对请求已失效或不存在")
        if session.status == "claimed":
            raise HTTPException(status_code=409, detail="该配对码已被使用")
        if time.time() > session.expires_at:
            session.status = "expired"
            raise HTTPException(status_code=410, detail="配对码已过期，请刷新二维码")

        # Mint long-term device token
        device_token = f"dt_{secrets.token_urlsafe(32)}"
        session.status = "claimed"
        session.claimed_by_device = device_name
        session.device_token = device_token

        self._trusted_devices[device_token] = {
            "device_name": device_name,
            "mobile_pub_key": mobile_pub_key,
            "paired_at": time.time(),
            "channel_id": session.channel_id,
        }
        return session

    def _purge_expired(self):
        now = time.time()
        expired = [t for t, s in self._sessions.items() if s.expires_at < now and s.status != "claimed"]
        for t in expired:
            sess = self._sessions.pop(t, None)
            if sess and sess.channel_id in self._channels:
                self._channels.pop(sess.channel_id, None)


device_pair_manager = DevicePairManager()


@router.post("/create")
async def create_pair_qr(request: Request):
    """Mint a new pair session for Desktop to display as QR code."""
    body = {}
    try:
        body = await request.json()
    except Exception:
        pass

    desktop_pub_key = body.get("desktop_pub_key", "")
    session = device_pair_manager.create_session(desktop_pub_key=desktop_pub_key)

    # 始终使用公网 Cloud Gateway，实现真正的跨公网秒级扫码配对（彻底摆脱局域网内网限制）
    from ahub.cloud_config import get_cloud_gateway_url
    clean_public = get_cloud_gateway_url()
    if clean_public.startswith("https://"):
        default_relay = clean_public.replace("https://", "wss://") + "/relay"
    elif clean_public.startswith("http://"):
        default_relay = clean_public.replace("http://", "ws://") + "/relay"
    else:
        default_relay = f"ws://{clean_public}/relay"

    # 获取当前操作用户的真实身份与该用户拥有的真实 AI 列表
    user_info = None
    uid = None
    try:
        from ahub.server import current_user_id
        uid = current_user_id(request)
    except Exception:
        pass

    try:
        from ahub.persistence import db_manager
        from ahub.utils.eden_id import to_eden_handle, to_eden_id
        if uid:
            u = await db_manager.get_user_by_id(uid)
            if u:
                eden_id = to_eden_id(u.get("displayName") or u.get("email"))
                user_info = {
                    "id": u.get("id"),
                    "username": to_eden_handle(u.get("displayName") or u.get("email")),
                    "displayName": u.get("displayName") or u.get("display_name") or "苏河",
                    "avatar": u.get("avatar") or "/icons/default-avatar-red.png",
                    "email": u.get("email") or eden_id,
                    "edenId": eden_id,
                }
        if not user_info:
            owner = await db_manager.get_user_record_by_email("suhe@eden.ai") or await db_manager.get_user_record_by_email("suhe@eden.local")
            if owner:
                eden_id = to_eden_id(owner.display_name or owner.email)
                user_info = {
                    "id": owner.id,
                    "username": to_eden_handle(owner.display_name or owner.email),
                    "displayName": owner.display_name or "苏河",
                    "avatar": owner.avatar or "/icons/default-avatar-red.png",
                    "email": owner.email if (owner.email and "@eden.ai" in owner.email) else eden_id,
                    "edenId": eden_id,
                }
                uid = owner.id
    except Exception:
        pass

    user_agents = []
    try:
        from ahub.server import _serialized_visible_agents_for_user
        user_agents = await _serialized_visible_agents_for_user(uid)
    except Exception:
        try:
            import urllib.request, json
            with urllib.request.urlopen("http://127.0.0.1:8000/api/agents", timeout=2) as resp:
                user_agents = json.loads(resp.read().decode())
        except Exception:
            pass

    # 将用户与其名下全部 AI 注册至云端 Ticket 配对上下文
    import asyncio, httpx
    async def _register_ticket_to_cloud():
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                await client.post(
                    f"{clean_public}/api/device/pair/register",
                    json={
                        "ticket": session.ticket,
                        "channel_id": session.channel_id,
                        "user": user_info,
                        "agents": user_agents,
                    },
                )
        except Exception as e:
            print(f"[DevicePair] Cloud ticket registration notice: {e}")

    asyncio.create_task(_register_ticket_to_cloud())

    return {
        "success": True,
        "action": "eden-pair",
        "version": 1,
        "channelId": session.channel_id,
        "ticket": session.ticket,
        "desktopPubKey": session.desktop_pub_key,
        "relayUrl": f"{default_relay}/channel/{session.channel_id}",
        "serverUrl": clean_public,
        "expiresAt": session.expires_at,
        "ttl": PAIR_TICKET_TTL,
    }


@router.get("/status")
async def check_pair_status(ticket: str = Query(...)):
    """Desktop polls this to know when mobile scans and claims."""
    session = device_pair_manager.get_by_ticket(ticket)
    if not session:
        return {"success": False, "status": "expired"}

    # 如果本地还是 pending，同步检查公网云端网关的真实状态（手机可能通过公网蜂窝网络在云端完成了 claim）
    if session.status != "claimed":
        from ahub.cloud_config import get_cloud_gateway_url
        clean_public = get_cloud_gateway_url()
        import httpx
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                res = await client.get(f"{clean_public}/api/device/pair/status?ticket={ticket}")
                if res.status_code == 200:
                    cloud_data = res.json()
                    if cloud_data.get("status") == "claimed":
                        session.status = "claimed"
                        session.claimed_by_device = cloud_data.get("claimed_by") or "Eden Mobile"
                        session.device_token = session.device_token or f"dt_cloud_{secrets.token_hex(16)}"
        except Exception:
            pass

    return {
        "success": True,
        "status": session.status,
        "claimed_by": session.claimed_by_device,
        "device_token": session.device_token if session.status == "claimed" else None,
    }


@router.post("/claim")
async def claim_pair_session(request: Request):
    """Mobile calls this (or sends through relay) to complete pairing."""
    data = await request.json()
    ticket = data.get("ticket")
    device_name = data.get("device_name", "iPhone / Android")
    mobile_pub_key = data.get("mobile_pub_key", "")

    if not ticket:
        raise HTTPException(status_code=400, detail="Missing pairing ticket")

    session = device_pair_manager.claim_session(ticket, device_name=device_name, mobile_pub_key=mobile_pub_key)
    return {
        "success": True,
        "status": "claimed",
        "device_token": session.device_token,
        "channel_id": session.channel_id,
    }
