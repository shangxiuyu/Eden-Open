"""Standard MCP server exposing AHub mini-programs to *external* AIs.

This is Phase 3: the cross-AI / open layer. Where Phase 2 lets AHub's own agents
call a mini-program's backend in-process (skill path), this module exposes the
same backend `apiActions` over the **standard** Model Context Protocol so that
*any* MCP client — Claude Desktop, another vendor's AI, an IDE — can connect and
use the user's app. Unlike WeChat's closed "小程序 MCP", this speaks standard MCP.

Run it (from the AHub workspace root) as an MCP stdio server:

    python3 -m ahub.mini_program_mcp

An external MCP client launches this command; by default it talks to the running
AHub server (AHUB_BASE_URL, default http://127.0.0.1:8000), exposes the server's
mini-program apiActions as MCP tools, and calls them through
/api/miniprograms/{app}/call. That keeps AI writes on the same MiniProgramRuntime
instance the UI reaches via /mp-api/{app}/... .

Set AHUB_MP_MCP_MODE=isolated to restore the old behavior where this process
discovers ./mini_programs and owns a separate MiniProgramRuntime. That mode is
useful for standalone experiments, but it is intentionally opt-in because writes
go to an instance the AHub UI is not looking at.
"""
import asyncio
import os
from typing import Dict, Tuple

import httpx

from mcp.server import Server
from mcp.server.stdio import stdio_server
import mcp.types as types

from ahub.mini_program_manager import MiniProgramManager, safe_tool_name
from ahub.mini_program_runtime import MiniProgramRuntime


def _base_url() -> str:
    return os.environ.get("AHUB_BASE_URL", os.environ.get("AHUB_BASE", "http://127.0.0.1:8000")).rstrip("/")


def _isolated_mode() -> bool:
    return os.environ.get("AHUB_MP_MCP_MODE", "").strip().lower() == "isolated"


def build_server(workspace_dir: str) -> Server:
    server = Server("ahub-miniprograms")

    if not _isolated_mode():
        return _build_proxy_server(server)
    return _build_isolated_server(server, workspace_dir)


def _build_proxy_server(server: Server) -> Server:
    async def _remote_apps() -> list:
        url = _base_url() + "/api/miniprograms"
        async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
            resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()
        return [
            app for app in data.get("miniprograms", [])
            if app.get("exposure") != "human-only"
        ]

    async def _tool_index() -> Dict[str, Tuple[dict, dict]]:
        index: Dict[str, Tuple[dict, dict]] = {}
        for app in await _remote_apps():
            for action in app.get("apiActions") or []:
                name = action.get("name")
                if not name:
                    continue
                index[safe_tool_name(f"mp_{app.get('id')}_{name}")] = (app, action)
        return index

    @server.list_tools()
    async def list_tools() -> list:
        tools = []
        try:
            index = await _tool_index()
        except Exception as e:
            return [types.Tool(
                name="ahub_miniprograms_connection_error",
                description=f"无法连接 AHub ({_base_url()}): {e}",
                inputSchema={"type": "object", "properties": {}},
            )]
        for tool_name, (app, action) in index.items():
            tools.append(types.Tool(
                name=tool_name,
                description=f"[{app.get('name') or app.get('id')}] {action.get('description', '')}",
                inputSchema=action.get("parameters", {"type": "object", "properties": {}}),
            ))
        return tools

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list:
        try:
            index = await _tool_index()
        except Exception as e:
            return [types.TextContent(type="text", text=f"Error: 无法连接 AHub ({_base_url()}): {e}")]
        if name not in index:
            return [types.TextContent(type="text", text=f"Error: 未知工具 '{name}'。")]
        app, action = index[name]
        app_id = app.get("id")
        action_name = action.get("name")
        url = _base_url() + f"/api/miniprograms/{app_id}/call"
        try:
            async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
                resp = await client.post(url, json={"action": action_name, "params": arguments or {}})
        except Exception as e:
            return [types.TextContent(type="text", text=f"Error: 调用 AHub 小程序失败: {e}")]
        return [types.TextContent(type="text", text=f"[AHub {app_id}.{action_name} -> {resp.status_code}]\n{resp.text}")]

    return server


def _build_isolated_server(server: Server, workspace_dir: str) -> Server:
    manager = MiniProgramManager(workspace_dir)
    runtime = MiniProgramRuntime()

    def _tool_index() -> Dict[str, Tuple[object, dict]]:
        """Map sanitized tool name -> (app, apiAction). Rebuilt live so newly
        deployed apps are picked up without a restart."""
        manager.discover_apps()
        index: Dict[str, Tuple[object, dict]] = {}
        for app in manager.get_all_apps():
            for action in app.api_actions:
                name = action.get("name")
                if not name:
                    continue
                index[safe_tool_name(f"mp_{app.id}_{name}")] = (app, action)
        return index

    async def _ensure_backend(app) -> int:
        if runtime.is_running(app.id):
            return runtime.port_for(app.id)
        status = await runtime.start(app)
        return status.get("port")

    @server.list_tools()
    async def list_tools() -> list:
        tools = []
        for tool_name, (app, action) in _tool_index().items():
            tools.append(types.Tool(
                name=tool_name,
                description=f"[{app.name}] {action.get('description', '')}",
                inputSchema=action.get("parameters", {"type": "object", "properties": {}}),
            ))
        return tools

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list:
        index = _tool_index()
        if name not in index:
            return [types.TextContent(type="text", text=f"Error: 未知工具 '{name}'。")]
        app, action = index[name]
        port = await _ensure_backend(app)
        if not port:
            return [types.TextContent(type="text", text=f"Error: 小程序 '{app.id}' 后端未能启动。")]
        method = (action.get("method") or "GET").upper()
        path = action.get("path") or "/"
        url = f"http://127.0.0.1:{port}{path}"
        try:
            # trust_env=False: never route loopback through the user's HTTP(S)_PROXY.
            async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
                if method == "GET":
                    resp = await client.get(url, params=arguments or {})
                else:
                    resp = await client.request(method, url, json=arguments or {})
        except Exception as e:
            return [types.TextContent(type="text", text=f"Error: 调用后端失败: {e}")]
        return [types.TextContent(type="text", text=f"[{method} {path} -> {resp.status_code}]\n{resp.text}")]

    return server


async def main():
    server = build_server(os.getcwd())
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
