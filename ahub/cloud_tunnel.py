"""Eden PC Local Runtime Reverse Tunnel Client.

方案 1: PC 本地运行时反连穿透通道 (真正的硬核打通)
原理：
  PC 桌面端启动后，通过高可靠反向长轮询与长连接挂载在云端 Gateway。
效果：
  手机在 4G/5G 下发一条指令给 claude-code，云端立即穿透下发到 Mac 电脑本地正在跑着的 Claude Code 进程，
  在电脑上读代码、跑命令，把终端执行的真实结果流式返回给手机！
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import platform
import socket
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional, Set
import httpx
import websockets

logger = logging.getLogger("eden.cloud_tunnel")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

from ahub.cloud_config import DEFAULT_CLOUD_GATEWAY_URL, get_cloud_gateway_url


def resolve_cloud_http_url() -> str:
    clean = get_cloud_gateway_url()
    if clean.startswith("wss://"):
        return clean.replace("wss://", "https://")
    elif clean.startswith("ws://"):
        return clean.replace("ws://", "http://")
    return clean


def get_machine_name() -> str:
    hostname = socket.gethostname()
    os_name = "Mac" if sys.platform == "darwin" else platform.system()
    user = os.environ.get("USER", "suhe")
    return f"{os_name}Book ({user}@{hostname})"


def resolve_local_http_url() -> str:
    base = (os.environ.get("AHUB_BASE") or "").strip().rstrip("/")
    if base:
        return base
    port = os.environ.get("AHUB_PORT", "8000").strip()
    return f"http://127.0.0.1:{port}"


def resolve_local_ws_url() -> str:
    ws_url = (os.environ.get("AHUB_SERVER_URL") or "").strip()
    if ws_url and "/ws/chat" in ws_url:
        return ws_url
    base = resolve_local_http_url()
    if base.startswith("https://"):
        return f"wss://{base[8:]}/ws/chat"
    if base.startswith("http://"):
        return f"ws://{base[7:]}/ws/chat"
    port = os.environ.get("AHUB_PORT", "8000").strip()
    return f"ws://127.0.0.1:{port}/ws/chat"


class EdenCloudTunnelClient:
    def __init__(
        self,
        cloud_url: Optional[str] = None,
        local_ws_url: Optional[str] = None,
        device_name: Optional[str] = None,
    ):
        self.cloud_http_url = cloud_url or resolve_cloud_http_url()
        self.local_ws_url = local_ws_url or resolve_local_ws_url()
        self.device_name = device_name or get_machine_name()
        self.running = False
        self._stop_event = asyncio.Event()
        self._local_ws: Optional[websockets.WebSocketClientProtocol] = None
        self._request_map: Dict[str, str] = {}
        self._agent_alias_map: Dict[str, str] = {}
        self._known_sessions: Set[str] = set()
        self._http_client: Optional[httpx.AsyncClient] = None
        self._push_queue: asyncio.Queue = asyncio.Queue()

    async def get_local_agents_and_sessions(self) -> tuple[list, list]:
        """Query local Ahub for registered agents and active sessions."""
        try:
            async with websockets.connect(self.local_ws_url, close_timeout=2) as ws:
                # 1. Agents
                await ws.send(json.dumps({"type": "get_agents", "data": {}}))
                agents_raw = await asyncio.wait_for(ws.recv(), timeout=3.0)
                agents = json.loads(agents_raw).get("data", {}).get("agents", [])

                # 2. Sessions
                await ws.send(json.dumps({"type": "session_list", "data": {}}))
                sessions_raw = await asyncio.wait_for(ws.recv(), timeout=3.0)
                sessions = json.loads(sessions_raw).get("data", {}).get("sessions", [])

                return agents, sessions
        except Exception as e:
            logger.warning(f"[Cloud Tunnel] Could not query local agents/sessions: {e}")
            return [], []

    async def start(self):
        self.running = True
        logger.info(f"🚀 [Eden PC Tunnel] Starting reverse tunnel client...")
        logger.info(f"   Cloud Gateway: {self.cloud_http_url}")
        logger.info(f"   Local Backend: {self.local_ws_url}")
        logger.info(f"   Device Name  : {self.device_name}")

        tunnel_secret = os.environ.get("EDEN_TUNNEL_SECRET", "").strip()
        default_headers = {"x-eden-tunnel-token": tunnel_secret} if tunnel_secret else {}
        self._http_client = httpx.AsyncClient(timeout=35.0, headers=default_headers)

        backoff = 1.0
        while self.running and not self._stop_event.is_set():
            try:
                await self._run_tunnel_loop()
                backoff = 1.0
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning(f"⚠️ [Eden PC Tunnel] Loop exception: {exc}. Retrying in {backoff:.1f}s...")
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 1.5, 15.0)

        if self._http_client:
            await self._http_client.aclose()

    async def stop(self):
        self.running = False
        self._stop_event.set()
        if self._local_ws:
            try:
                await self._local_ws.close()
            except Exception:
                pass

    async def _run_tunnel_loop(self):
        # 1. Connect to local Ahub WebSocket
        local_ws = await websockets.connect(
            self.local_ws_url,
            ping_interval=20,
            ping_timeout=20,
            max_size=15 * 1024 * 1024,
        )
        self._local_ws = local_ws

        agents, sessions = await self.get_local_agents_and_sessions()
        self._known_sessions = {s.get("id") for s in sessions if s.get("id")}
        for a in agents:
            aid = a.get("id")
            name = a.get("name")
            if aid:
                self._agent_alias_map[aid] = aid
                self._agent_alias_map[aid.lower()] = aid
                prefix = aid.split("@")[0]
                self._agent_alias_map[prefix] = aid
                self._agent_alias_map[prefix.lower()] = aid
            if name:
                self._agent_alias_map[name] = aid
                self._agent_alias_map[name.lower()] = aid
        logger.info(f"✅ [Eden PC Tunnel] Local Ahub connected (Agents: {len(agents)}, Sessions: {len(sessions)})")

        # 2. Register PC with Cloud Gateway
        workspace_dir = str(Path.home() / "Desktop" / "Eden-AI-main")
        reg_payload = {
            "type": "pc_register",
            "deviceName": self.device_name,
            "os": "macOS" if sys.platform == "darwin" else platform.system(),
            "workspace": workspace_dir,
            "agents": agents,
            "sessions": sessions,
            "capabilities": {
                "claudeCode": True,
                "localTerminal": True,
                "localFilesystem": True,
                "localProcess": True,
            },
        }

        reg_url = f"{self.cloud_http_url}/api/tunnel/register"
        resp = await self._http_client.post(reg_url, json=reg_payload)
        if resp.status_code != 200:
            raise RuntimeError(f"Cloud Gateway rejected register: HTTP {resp.status_code}")

        logger.info(f"🌟 [Eden PC Tunnel] Reverse tunnel registered! Response: {resp.text}")
        print(f"\n========================================================")
        print(f"✨ [Eden PC Tunnel] 移动端与 PC 反向穿透通道已打通！")
        print(f"   云端中枢: {self.cloud_http_url}")
        print(f"   在线状态: 🟢 挂载成功 (Mac 本地进程与 Claude Code 已就绪)")
        print(f"   手机端无论在 4G/5G 还是外网，下发的指令均直接穿透到此 Mac 执行！")
        print(f"========================================================\n", flush=True)

        # 3. Concurrently run Poll Loop, Local Listener Loop, and Ordered Push Worker
        task_poll = asyncio.create_task(self._poll_cloud_commands(local_ws))
        task_listen = asyncio.create_task(self._listen_local_stream(local_ws))
        task_push = asyncio.create_task(self._push_worker_loop())

        done, pending = await asyncio.wait(
            [task_poll, task_listen, task_push],
            return_when=asyncio.FIRST_COMPLETED,
        )
        for t in pending:
            t.cancel()
        for t in done:
            exc = t.exception()
            if exc:
                raise exc

    async def _poll_cloud_commands(self, local_ws: websockets.WebSocketClientProtocol):
        """Continuously long-poll Cloud Gateway for mobile instructions."""
        poll_url = f"{self.cloud_http_url}/api/tunnel/poll"
        while self.running:
            try:
                resp = await self._http_client.post(poll_url, json={"ping": True}, timeout=30.0)
                if resp.status_code != 200:
                    logger.warning(f"[Cloud Tunnel] Poll HTTP status: {resp.status_code}")
                    await asyncio.sleep(2.0)
                    continue

                res_data = resp.json()
                if res_data.get("has_task"):
                    task = res_data.get("task") or {}
                    action = task.get("action")
                    req_id = task.get("requestId")
                    data = task.get("data") or {}

                    if action == "chat_message":
                        user_msg_id = data.get("id") or req_id
                        sess_id = data.get("sessionId")
                        if user_msg_id and req_id:
                            self._request_map[user_msg_id] = req_id
                        if sess_id and req_id:
                            self._request_map[sess_id] = req_id

                        raw_aid = data.get("agentId") or "claude-code"
                        resolved_aid = (
                            self._agent_alias_map.get(raw_aid)
                            or self._agent_alias_map.get(raw_aid.lower())
                            or raw_aid
                        )
                        data["agentId"] = resolved_aid
                        data["agentIds"] = [resolved_aid]

                        if sess_id and sess_id not in self._known_sessions:
                            try:
                                _, latest_sessions = await self.get_local_agents_and_sessions()
                                for s in latest_sessions:
                                    if s.get("id"):
                                        self._known_sessions.add(s["id"])
                            except Exception:
                                pass

                        if sess_id and sess_id not in self._known_sessions:
                            self._known_sessions.add(sess_id)
                            session_name = data.get("name") or (resolved_aid.split('@')[0].capitalize() if resolved_aid else "新对话")
                            await local_ws.send(json.dumps({
                                "type": "create_session",
                                "data": {
                                    "id": sess_id,
                                    "name": session_name,
                                    "agentIds": [resolved_aid],
                                }
                            }, ensure_ascii=False))
                            await asyncio.sleep(0.08)

                        content_preview = data.get("content", "")[:50].replace("\n", " ")
                        logger.info(f"📱 -> 💻 [Mobile Penetration] Executing on Mac via {resolved_aid}: {content_preview}")

                        # Forward to local backend
                        await local_ws.send(json.dumps({
                            "type": "message",
                            "data": data,
                        }, ensure_ascii=False))

                    elif action == "create_session":
                        await local_ws.send(json.dumps({
                            "type": "create_session",
                            "data": data,
                        }, ensure_ascii=False))

                    elif action == "cancel_generation":
                        await local_ws.send(json.dumps({
                            "type": "cancel_generation",
                            "data": data,
                        }, ensure_ascii=False))

                    elif action == "load_messages":
                        sess_id = data.get("sessionId")
                        if sess_id:
                            try:
                                async with httpx.AsyncClient(timeout=6.0) as cl:
                                    t_resp = await cl.get(f"{resolve_local_http_url()}/api/rooms/{sess_id}/transcript")
                                    if t_resp.status_code == 200:
                                        t_data = t_resp.json()
                                        msgs = t_data.get("messages", [])
                                        push_payload = {
                                            "type": "tunnel_event",
                                            "requestId": req_id,
                                            "event": "message_history",
                                            "data": {"sessionId": sess_id, "messages": msgs},
                                        }
                                        self._push_queue.put_nowait(push_payload)
                            except Exception as le:
                                logger.warning(f"[Cloud Tunnel] Load messages transcript error: {le}")

            except httpx.TimeoutException:
                # Normal long-poll timeout, loop and poll again
                continue
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning(f"[Cloud Tunnel] Poll error: {e}")
                await asyncio.sleep(1.5)

    async def _safe_push(self, push_url: str, payload: dict):
        try:
            if self._http_client and not self._http_client.is_closed:
                await self._http_client.post(push_url, json=payload, timeout=8.0)
        except Exception as e:
            logger.debug(f"[Cloud Tunnel] Safe push error: {e}")

    async def _push_worker_loop(self):
        """Sequential push worker that preserves order and coalesces intermediate streaming chunks."""
        push_url = f"{self.cloud_http_url}/api/tunnel/push"
        while self.running:
            try:
                payload = await self._push_queue.get()
                # Coalesce backlog: if streaming chunks for same message are stacked in queue, keep newest
                while not self._push_queue.empty():
                    next_item = self._push_queue.get_nowait()
                    curr_data = payload.get("data") or {}
                    next_data = next_item.get("data") or {}
                    if (
                        payload.get("event") == "message"
                        and curr_data.get("isStreaming")
                        and next_item.get("event") == "message"
                        and curr_data.get("id") == next_data.get("id")
                    ):
                        payload = next_item
                    else:
                        await self._safe_push(push_url, payload)
                        payload = next_item

                await self._safe_push(push_url, payload)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"[Cloud Tunnel] Push worker error: {e}")
                await asyncio.sleep(0.05)

    async def _listen_local_stream(self, local_ws: websockets.WebSocketClientProtocol):
        """Read real-time streaming chunks, toolCalls, PC user messages and push to Cloud."""
        while self.running:
            raw = await local_ws.recv()
            if not raw:
                continue
            try:
                frame = json.loads(raw)
            except Exception:
                continue

            frame_type = frame.get("type")
            data = frame.get("data") or {}

            if frame_type == "message":
                msg_id = data.get("id")
                sess_id = data.get("sessionId")
                req_id = self._request_map.get(msg_id) or self._request_map.get(sess_id) or msg_id

                is_streaming = data.get("isStreaming", False)
                sender = data.get("sender")

                # Both AI messages and PC-originated user messages get synced to cloud!
                is_from_mobile = bool(msg_id and msg_id in self._request_map)
                if sender != "user" or not is_from_mobile:
                    push_payload = {
                        "type": "tunnel_event",
                        "requestId": req_id,
                        "event": "message",
                        "data": data,
                    }
                    self._push_queue.put_nowait(push_payload)

                    if not is_streaming and sender != "user":
                        content_sub = (data.get("content") or "")[:50].replace("\n", " ")
                        logger.info(f"💻 -> 📱 [Stream Finished] Terminal execution complete, sent to mobile: {content_sub}")
                        if msg_id in self._request_map:
                            self._request_map.pop(msg_id, None)

            elif frame_type in ("session_created", "session_list", "agents_list", "message_history"):
                push_payload = {
                    "type": "tunnel_event",
                    "event": frame_type,
                    "data": data,
                }
                self._push_queue.put_nowait(push_payload)


_global_tunnel_client: Optional[EdenCloudTunnelClient] = None


async def start_cloud_tunnel_background(
    cloud_url: Optional[str] = None,
    local_ws_url: Optional[str] = None,
):
    """Entrypoint to run inside Ahub backend lifespan."""
    global _global_tunnel_client
    await asyncio.sleep(2.0)
    _global_tunnel_client = EdenCloudTunnelClient(
        cloud_url=cloud_url,
        local_ws_url=local_ws_url,
    )
    await _global_tunnel_client.start()


if __name__ == "__main__":
    client = EdenCloudTunnelClient()
    try:
        asyncio.run(client.start())
    except KeyboardInterrupt:
        print("\n[Eden PC Tunnel] Stopped by user.")
