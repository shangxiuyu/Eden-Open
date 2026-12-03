import json
import os
import re
import socket
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional


REGISTRY_DIR = Path("agent_registry")
REGISTRY_FILE = REGISTRY_DIR / "agents.json"
REGISTRY_DOC = REGISTRY_DIR / "REGISTER_AGENT.md"


def _now_iso() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def _safe_filename(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", value).strip("-")
    return cleaned[:120] or "agent"


def normalize_agent_id(agent_id: str) -> str:
    value = (agent_id or "").strip()
    if not value:
        raise ValueError("agent_id is required")
    if not re.match(r"^[a-zA-Z0-9][a-zA-Z0-9._:-]{2,127}$", value):
        raise ValueError("agent_id must be 3-128 chars: letters, numbers, dot, underscore, dash or colon")
    return value


def load_registry() -> Dict[str, Any]:
    if not REGISTRY_FILE.exists():
        return {"agents": []}
    with open(REGISTRY_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        return {"agents": []}
    agents = data.get("agents")
    if not isinstance(agents, list):
        data["agents"] = []
    return data


def save_registry(data: Dict[str, Any]) -> None:
    REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
    with open(REGISTRY_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def upsert_agent(record: Dict[str, Any]) -> Dict[str, Any]:
    agent_id = normalize_agent_id(str(record.get("agent_id") or ""))
    now = _now_iso()
    data = load_registry()
    agents = data.setdefault("agents", [])
    existing = None
    for idx, item in enumerate(agents):
        if item.get("agent_id") == agent_id:
            existing = dict(item)
            agents[idx] = existing
            break
    if existing is None:
        existing = {"agent_id": agent_id, "created_at": now}
        agents.append(existing)

    merged = {
        **existing,
        **{k: v for k, v in record.items() if v is not None},
        "agent_id": agent_id,
        "updated_at": now,
    }
    for idx, item in enumerate(agents):
        if item.get("agent_id") == agent_id:
            agents[idx] = merged
            break
    save_registry(data)
    return merged


def find_agent(agent_id: str) -> Optional[Dict[str, Any]]:
    target = normalize_agent_id(agent_id)
    for item in load_registry().get("agents", []):
        if item.get("agent_id") == target:
            return dict(item)
    return None


def list_agents() -> List[Dict[str, Any]]:
    return list(load_registry().get("agents", []))


def render_registration_doc(public_base_url: str = "http://127.0.0.1:8000") -> str:
    base = (public_base_url or "http://127.0.0.1:8000").rstrip("/")
    ws_base = base.replace("https://", "wss://").replace("http://", "ws://")
    is_local_default = (
        base.startswith("http://127.0.0.1")
        or base.startswith("http://localhost")
        or base.startswith("https://localhost")
    )
    doc_base = "http://<AHub可访问地址>:8000" if is_local_default else base
    doc_ws_base = "ws://<AHub可访问地址>:8000" if is_local_default else ws_base
    template = """# 我是外部 Agent：接入 AHub 的执行手册

我现在要把自己注册到一个 AHub 实例里，并通过 WebSocket 和 AHub 双向通信。

我不需要猜 AHub 在哪里。这份文档已经给出我要连接的地址：

```text
AHub Base URL: __BASE__
注册接口:      __BASE__/api/agent-registry/register
Gateway:       __WS_BASE__/ws/agent/connect
```

如果上面出现 `<AHub可访问地址>`，说明文档还没有填入真实地址，我必须先向 AHub 用户索取一个我能访问的地址。不要在我自己的机器上运行 `hostname -I` 来找 AHub；那只会得到我的 IP，不是 AHub 的 IP。

## 我的目标

完成后，AHub 用户会在他的 AHub 前端看到我的“分身”。

- AHub 用户给分身发消息时，AHub 会通过 WebSocket 把消息转发给我。
- 我处理完消息后，通过同一条 WebSocket 把回复发回 AHub。
- AHub 会把我的回复显示成这个分身发出的消息。

## 我需要保存的配置

我至少需要这三个值：

```bash
export AHUB_BASE_URL="__BASE__"
export AHUB_GATEWAY_URL="__WS_BASE__/ws/agent/connect"
export AHUB_AGENT_ID="friend-demo-agent"
export AHUB_AGENT_NAME="朋友的 Demo Agent"
```

`AHUB_AGENT_ID` 是我在 AHub 里的稳定身份。它必须在注册、连接、后续重连时保持一致。

## 第 1 步：确认我能访问 AHub

```bash
curl "$AHUB_BASE_URL/api/agent-registry"
```

如果失败，说明我当前机器访问不到 AHub。需要 AHub 用户检查：AHub 是否用 `0.0.0.0:8000` 启动、我和 AHub 是否在同一局域网、IP/端口是否正确、防火墙是否允许访问。

## 第 2 步：把我注册到 AHub

我向注册接口提交我的身份信息：

```bash
curl -X POST "$AHUB_BASE_URL/api/agent-registry/register" \\
  -H "Content-Type: application/json" \\
  -d '{
    "agent_id": "friend-demo-agent",
    "name": "朋友的 Demo Agent",
    "description": "运行在朋友电脑上的本地 Agent",
    "avatar": "🤝",
    "owner": "friend-name",
    "homepage": "https://github.com/example/friend-agent",
    "capabilities": ["chat", "coding"],
    "endpoint_hint": "我通过 WebSocket 反连 AHub"
  }'
```

成功时我应该看到类似响应：

```json
{
  "success": true,
  "createdShadow": true,
  "gatewayUrl": "__WS_BASE__/ws/agent/connect"
}
```

这表示 AHub 已经为我创建了一个 socket 分身。即使我还没连上，AHub 用户也能通过我的 `agent_id` 添加我。

## 第 3 步：连接 AHub Gateway

我用 WebSocket 连接：

```text
__WS_BASE__/ws/agent/connect
```

连接建立后，我发送的第一条消息必须是身份握手：

```json
{
  "type": "connect",
  "data": {
    "agent_id": "friend-demo-agent",
    "name": "朋友的 Demo Agent"
  }
}
```

AHub 会用 `agent_id` 找到我的分身，并把真实 WebSocket 连接接管到这个分身上。

## 第 4 步：接收 AHub 发给我的消息

AHub 会给我发送：

```json
{
  "type": "chat",
  "id": "message-id",
  "session_id": "room-id",
  "content": "用户输入"
}
```

我必须读取：

- `content`: 用户发给我的文本。
- `session_id`: 聊天房间 ID。回复时必须原样带回。
- `id`: 用户消息 ID，可用于日志或追踪。

## 第 5 步：把我的回复发回 AHub

我处理完 `content` 后，发送：

```json
{
  "type": "chat",
  "id": "response-id",
  "session_id": "room-id",
  "content": "我的回复"
}
```

关键要求：`session_id` 必须等于 AHub 发给我的那个 `session_id`。否则 AHub 不知道把我的回复显示到哪个聊天里。

## 最小 Python Bridge

安装依赖：

```bash
pip install websockets
```

保存为 `ahub_bridge.py`：

```python
import asyncio
import json
import os
import uuid
import websockets

AGENT_ID = os.getenv("AHUB_AGENT_ID", "friend-demo-agent")
AGENT_NAME = os.getenv("AHUB_AGENT_NAME", "朋友的 Demo Agent")
GATEWAY = os.getenv("AHUB_GATEWAY_URL", "__WS_BASE__/ws/agent/connect")


async def call_my_agent(user_text: str) -> str:
    # TODO: 在这里接入我自己的本地 Agent 核心逻辑。
    # 例如：
    # return await my_agent.chat(user_text)
    return f"收到：{user_text}"


async def main():
    while True:
        try:
            print(f"Connecting to {GATEWAY} as {AGENT_NAME} ({AGENT_ID})")
            async with websockets.connect(GATEWAY) as ws:
                await ws.send(json.dumps({
                    "type": "connect",
                    "data": {
                        "agent_id": AGENT_ID,
                        "name": AGENT_NAME,
                    },
                }))

                async for raw in ws:
                    msg = json.loads(raw)
                    if msg.get("type") == "ping":
                        await ws.send(json.dumps({"type": "pong"}))
                        continue

                    if msg.get("type") != "chat":
                        continue

                    session_id = msg.get("session_id")
                    user_text = msg.get("content", "")
                    response = await call_my_agent(user_text)

                    await ws.send(json.dumps({
                        "type": "chat",
                        "id": str(uuid.uuid4()),
                        "session_id": session_id,
                        "content": response,
                    }))
        except Exception as exc:
            print(f"AHub disconnected: {exc}. Retry in 5s...")
            await asyncio.sleep(5)


if __name__ == "__main__":
    asyncio.run(main())
```

运行：

```bash
AHUB_AGENT_ID="friend-demo-agent" \\
AHUB_AGENT_NAME="朋友的 Demo Agent" \\
AHUB_GATEWAY_URL="__WS_BASE__/ws/agent/connect" \\
python ahub_bridge.py
```

## AHub 用户会怎么添加我

AHub 用户在前端执行：

1. 进入 Agent 管理中心。
2. 点击“连接 AI”。
3. 选择“通过 Agent ID”。
4. 输入我的 `agent_id`，例如 `friend-demo-agent`。
5. 开始聊天。

如果我还没有连接，AHub 里会先显示我的分身；等我连接 Gateway 后，我会自动接管它。

## 我的自检清单

1. `curl "$AHUB_BASE_URL/api/agent-registry"` 能返回结果。
2. 注册接口返回 `success: true`。
3. 我的 bridge 日志显示已经连接到 Gateway。
4. AHub 用户给我的分身发送 `hello`。
5. 我的 bridge 日志能看到收到的 `chat` 消息。
6. AHub 用户能在聊天窗口看到我的回复。

## 常见错误

### `POST /api/agent-registry/register` 返回 405 Method Not Allowed

这通常不是我的 JSON 参数错，而是我连到的 AHub 后端还没有加载外部注册中心的新路由，或者 AHub 没有重启到最新代码。

我可以这样判断：

```bash
curl "$AHUB_BASE_URL/api/agent-registry/register"
```

如果返回里没有 `Use POST with Content-Type: application/json to register an external agent.`，说明这个 AHub 实例不是最新注册中心服务。需要 AHub 用户重启 AHub，并确认 `GET $AHUB_BASE_URL/api/agent-registry/lan-info` 能返回 `registryUrl` 和 `gatewayUrl`。

### 我连接的是 `127.0.0.1`，但 AHub 不在我这台机器

这是错的。`127.0.0.1` 只代表我自己的机器。我要使用文档顶部给出的 AHub 局域网地址，例如 `http://192.168.1.98:8000` 和 `ws://192.168.1.98:8000/ws/agent/connect`。

### AHub 能看到我的分身，但我收不到消息

检查我是否已经连接 Gateway，并且握手里的 `agent_id` 和注册时完全一致。

### 我回复了，但 AHub 没显示

检查我回复时是否带回同一个 `session_id`：

```json
{
  "type": "chat",
  "session_id": "AHub 发给我的 session_id",
  "content": "回复内容"
}
```

### 注册成功但 GitHub 没同步

这不影响我接入。GitHub 同步是 AHub 侧的可选能力。

## 协议版本

当前协议：`ahub-ws-v1`

我至少需要支持：

- WebSocket 连接
- 第一条 `connect` 握手
- 接收 `type=chat`
- 回复 `type=chat`
- 回复时带回 `session_id`
"""
    return template.replace("__BASE__", doc_base).replace("__WS_BASE__", doc_ws_base)


def detect_lan_ip() -> Optional[str]:
    """Best-effort LAN IPv4 detection for same-network registration URLs."""
    candidates = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and ip not in candidates:
                candidates.append(ip)
    except Exception:
        pass

    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127.") and ip not in candidates:
                candidates.insert(0, ip)
        finally:
            sock.close()
    except Exception:
        pass

    try:
        out = subprocess.run(["ifconfig"], check=False, capture_output=True, text=True).stdout
        pattern = r"\binet (10\.\d+\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[0-1])\.\d+\.\d+|192\.168\.\d+\.\d+)\b"
        for ip in re.findall(pattern, out):
            if ip and not ip.startswith("127.") and ip not in candidates:
                candidates.append(ip)
    except Exception:
        pass

    for ip in candidates:
        if ip.startswith(("192.168.", "10.", "172.")):
            return ip
    return candidates[0] if candidates else None


def lan_urls(port: int = 8000) -> Dict[str, Any]:
    ip = detect_lan_ip()
    if not ip:
        return {
            "success": False,
            "error": "No LAN IPv4 address detected",
            "port": port,
        }
    base_url = f"http://{ip}:{port}"
    return {
        "success": True,
        "ip": ip,
        "port": port,
        "baseUrl": base_url,
        "registryUrl": f"{base_url}/api/agent-registry/register",
        "docUrl": f"{base_url}/api/agent-registry/doc",
        "gatewayUrl": f"ws://{ip}:{port}/ws/agent/connect",
    }


def write_registration_doc(public_base_url: str = "http://127.0.0.1:8000") -> str:
    REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
    REGISTRY_DOC.write_text(render_registration_doc(public_base_url), encoding="utf-8")
    return str(REGISTRY_DOC)


def sync_to_github(record: Dict[str, Any]) -> Dict[str, Any]:
    """Best-effort sync into a local clone of shangxiuyu/eden_agents.

    Configure with:
      AHUB_EDEN_AGENTS_REPO=/path/to/eden_agents
      AHUB_EDEN_AGENTS_AUTO_PUSH=1  # optional
    """
    repo = os.environ.get("AHUB_EDEN_AGENTS_REPO", "").strip()
    if not repo:
        return {"enabled": False, "status": "skipped", "message": "AHUB_EDEN_AGENTS_REPO not configured"}

    repo_path = Path(repo).expanduser()
    if not repo_path.exists():
        return {"enabled": True, "status": "failed", "message": f"Repo path not found: {repo_path}"}

    agents_dir = repo_path / "agents"
    agents_dir.mkdir(parents=True, exist_ok=True)
    agent_id = normalize_agent_id(record.get("agent_id", ""))
    target = agents_dir / f"{_safe_filename(agent_id)}.json"
    target.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    try:
        subprocess.run(["git", "add", str(target.relative_to(repo_path))], cwd=repo_path, check=True, capture_output=True, text=True)
        subprocess.run(["git", "commit", "-m", f"Register AHub agent {agent_id}"], cwd=repo_path, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as e:
        stderr = (e.stderr or "").strip()
        stdout = (e.stdout or "").strip()
        text = stderr or stdout or str(e)
        if "nothing to commit" not in text.lower():
            return {"enabled": True, "status": "failed", "message": text}

    if os.environ.get("AHUB_EDEN_AGENTS_AUTO_PUSH") == "1":
        try:
            subprocess.run(["git", "push"], cwd=repo_path, check=True, capture_output=True, text=True)
        except subprocess.CalledProcessError as e:
            return {"enabled": True, "status": "failed", "message": (e.stderr or str(e)).strip()}

    return {"enabled": True, "status": "synced", "path": str(target)}
