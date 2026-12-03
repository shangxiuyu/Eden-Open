"""Lightweight MCP client helpers for inbound tool use (S3a).

Used by LLMAgent (the function-calling family) to discover and call tools from
external MCP servers declared in the central registry or embedded in an MCP
Agent config.

Lifecycle: stdio MCP servers are stateful in practice (RoleX is the motivating
case: activate() stores the current role in the MCP server process). We keep one
background session per MCP spec and serialize operations through an asyncio
queue. The session itself is created, used, and closed inside that background
runner task, avoiding the MCP SDK/anyio "cancel scope in a different task" issue
while preserving server state across calls.

Transport: stdio (local command) and Streamable HTTP (url specs with optional
auth headers). url specs are routed through streamablehttp_client; everything
else with a command goes through stdio_client.
"""

import asyncio
import hashlib
import json
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    HAS_MCP = True
except ImportError:  # pragma: no cover
    HAS_MCP = False

try:
    from mcp.client.streamable_http import streamablehttp_client
    HAS_HTTP = True
except ImportError:  # pragma: no cover
    HAS_HTTP = False


def is_http(spec: Dict[str, Any]) -> bool:
    """Remote MCP server reached over Streamable HTTP (has a url)."""
    return bool(spec.get("url"))


def is_stdio(spec: Dict[str, Any]) -> bool:
    """Local MCP server spawned as a subprocess (has a command, no url)."""
    return bool(spec.get("command")) and not spec.get("url")


def is_supported(spec: Dict[str, Any]) -> bool:
    """True when we have a transport for this spec."""
    return (is_http(spec) and HAS_HTTP) or is_stdio(spec)


def _params(spec: Dict[str, Any]):
    from ahub.env_utils import sanitize_path_string
    env = {**os.environ, **(spec.get("env") or {})}
    env["PATH"] = sanitize_path_string(env.get("PATH"))
    env.setdefault("SHELL", "/bin/sh")
    return StdioServerParameters(
        command=spec.get("command"),
        args=list(spec.get("args", []) or []),
        env=env,
    )


def _spec_key(spec: Dict[str, Any]) -> str:
    """Stable-ish process key. Include env because it can change server state dirs."""
    payload = {
        "name": spec.get("name"),
        "command": spec.get("command"),
        "args": list(spec.get("args", []) or []),
        "env": spec.get("env") or {},
        "url": spec.get("url"),
        "headers": spec.get("headers") or {},
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _tool_to_dict(t) -> Dict[str, Any]:
    return {
        "name": t.name,
        "description": t.description or "",
        "inputSchema": t.inputSchema or {"type": "object", "properties": {}},
    }


def _server_instructions(session, init_result=None) -> str:
    value = getattr(init_result, "instructions", None) if init_result else None
    if value:
        return str(value)
    for attr in ("instructions", "server_instructions"):
        value = getattr(session, attr, None)
        if value:
            return str(value)
    init_result = getattr(session, "_init_result", None) or getattr(session, "initialize_result", None)
    value = getattr(init_result, "instructions", None) if init_result else None
    return str(value) if value else ""


def _result_to_text(result) -> str:
    parts: List[str] = []
    for c in (result.content or []):
        text = getattr(c, "text", None)
        parts.append(text if text is not None else str(c))
    out = "\n".join(p for p in parts if p)
    if getattr(result, "isError", False):
        return f"[tool error] {out}".strip()
    return out or "(no output)"


@dataclass
class _Request:
    op: str
    tool_name: Optional[str]
    arguments: Dict[str, Any]
    future: asyncio.Future


class _PersistentMcpSession:
    def __init__(self, spec: Dict[str, Any]):
        self.spec = dict(spec)
        self.queue: asyncio.Queue[_Request] = asyncio.Queue()
        self.task: Optional[asyncio.Task] = None
        self.closed = False

    def ensure_started(self):
        if self.closed:
            raise RuntimeError("MCP session is closed")
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._run(), name=f"mcp:{self.spec.get('name') or self.spec.get('command')}")

    async def request(self, op: str, tool_name: Optional[str] = None,
                      arguments: Optional[Dict[str, Any]] = None):
        self.ensure_started()
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        await self.queue.put(_Request(op, tool_name, arguments or {}, fut))
        timeout = float(self.spec.get("timeout") or os.environ.get("AHUB_MCP_TIMEOUT") or 60)
        return await asyncio.wait_for(fut, timeout=timeout)

    def _transport(self):
        """Pick the MCP client transport for this spec.

        Both stdio_client and streamablehttp_client are async context managers
        that yield a tuple whose first two items are (read_stream, write_stream)
        — streamable http adds a third (get_session_id) we don't need here."""
        if is_http(self.spec):
            return streamablehttp_client(
                self.spec["url"],
                headers=self.spec.get("headers") or None,
            )
        return stdio_client(_params(self.spec))

    async def _run(self):
        try:
            async with self._transport() as streams:
                read, write = streams[0], streams[1]
                async with ClientSession(read, write) as session:
                    init_result = await session.initialize()
                    while True:
                        req = await self.queue.get()
                        if req.op == "close":
                            if not req.future.done():
                                req.future.set_result(True)
                            return
                        try:
                            if req.op == "list_tools":
                                resp = await session.list_tools()
                                result = {
                                    "tools": [_tool_to_dict(t) for t in resp.tools],
                                    "instructions": _server_instructions(session, init_result),
                                }
                            elif req.op == "call_tool":
                                result = _result_to_text(
                                    await session.call_tool(req.tool_name, req.arguments or {})
                                )
                            else:
                                raise ValueError(f"Unknown MCP operation: {req.op}")
                            if not req.future.done():
                                req.future.set_result(result)
                        except Exception as e:
                            if not req.future.done():
                                req.future.set_exception(e)
        except Exception as e:
            while not self.queue.empty():
                req = self.queue.get_nowait()
                if not req.future.done():
                    req.future.set_exception(e)
            raise


_SESSIONS: Dict[Tuple[int, str], _PersistentMcpSession] = {}
_SESSIONS_LOCK: Optional[asyncio.Lock] = None


def _lock() -> asyncio.Lock:
    global _SESSIONS_LOCK
    if _SESSIONS_LOCK is None:
        _SESSIONS_LOCK = asyncio.Lock()
    return _SESSIONS_LOCK


async def _session_for(spec: Dict[str, Any]) -> _PersistentMcpSession:
    key = (id(asyncio.get_running_loop()), _spec_key(spec))
    async with _lock():
        sess = _SESSIONS.get(key)
        if sess is None or sess.closed or (sess.task and sess.task.done()):
            sess = _PersistentMcpSession(spec)
            _SESSIONS[key] = sess
        return sess


async def discover_tools(spec: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Return MCP tools as {name, description, inputSchema}, reusing session state."""
    result = await discover_server(spec)
    return result.get("tools", [])


async def discover_server(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Return MCP tools plus server-level instructions, reusing session state."""
    if not HAS_MCP:
        print(
            f"[MCP] Python SDK not installed; cannot discover server '{spec.get('name')}'. "
            "Install the 'mcp' package.",
            flush=True,
        )
        return {"tools": [], "instructions": ""}
    if not is_supported(spec):
        return {"tools": [], "instructions": ""}
    sess = await _session_for(spec)
    return await sess.request("list_tools")


async def call_tool(spec: Dict[str, Any], tool_name: str, arguments: Dict[str, Any]) -> str:
    """Invoke a tool and return text content, preserving stateful MCP sessions."""
    if not HAS_MCP:
        return "Error: mcp SDK not installed."
    if is_http(spec) and not HAS_HTTP:
        return f"Error: Streamable HTTP transport unavailable (server '{spec.get('name')}'); upgrade the mcp SDK."
    if not is_supported(spec):
        return f"Error: unsupported MCP spec for server '{spec.get('name')}' (needs a command or a url)."
    sess = await _session_for(spec)
    return await sess.request("call_tool", tool_name, arguments or {})


async def close_sessions():
    """Best-effort shutdown hook for tests/server teardown."""
    async with _lock():
        sessions = list(_SESSIONS.values())
        _SESSIONS.clear()
    for sess in sessions:
        if sess.task and not sess.task.done():
            try:
                await sess.request("close")
            except Exception:
                sess.task.cancel()
        sess.closed = True
