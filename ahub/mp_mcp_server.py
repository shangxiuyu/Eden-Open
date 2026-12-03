"""AHub outbound MCP server (S3 of AGENT_INTEGRATION_DESIGN.md).

Exposes AHub's platform capabilities (publish article / moment, deploy
mini-program) as MCP tools so *external* AIs — Claude Desktop, Cursor, Codex
CLI, ChatGPT, anyone's agent — can use AHub. This is the cross-vendor interop
that Skills can't cross: a Skill is Anthropic-ecosystem packaging for a
code-executing agent; MCP is the neutral wire protocol other vendors speak.

Design:
  - Transport: stdio. The MCP client spawns this process; it talks to a running
    AHub backend over HTTP. (A SaaS-hosted HTTP/SSE transport is a follow-up.)
  - This file is a *thin shell* over AHub's existing REST surface
    (`/api/system/*`), which is the single source of truth for the business
    logic (ahub.skills.eden_system.tools). No logic is duplicated here.

Config via environment:
  AHUB_BASE_URL   AHub backend base URL (default http://127.0.0.1:8000)
  AHUB_AGENT_ID   the AHub agent identity to attribute articles/moments to
                  (publish_* require a valid agent; deploy does not)

Wire into a client, e.g. Claude Desktop / Cursor / Codex:
  command: python  args: ["-m", "ahub.mp_mcp_server"]
  env: { AHUB_BASE_URL: "http://127.0.0.1:8000", AHUB_AGENT_ID: "<id>" }
"""

import os
import json
from typing import Any, Dict, List, Optional

import aiohttp
from mcp.server.fastmcp import FastMCP


def _base_url() -> str:
    return os.environ.get("AHUB_BASE_URL", "http://127.0.0.1:8000").rstrip("/")


def _agent_id() -> str:
    return os.environ.get("AHUB_AGENT_ID", "")


async def _post(path: str, payload: Dict[str, Any]) -> str:
    """POST to an AHub REST endpoint and return a human-readable result string.

    Drops None values so optional fields are omitted rather than sent as null.
    """
    body = {k: v for k, v in payload.items() if v is not None}
    url = _base_url() + path
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=body) as resp:
                try:
                    data = await resp.json()
                except Exception:
                    text = await resp.text()
                    return f"[HTTP {resp.status}] {text[:500]}"
        if isinstance(data, dict) and data.get("error"):
            return f"❌ {data['error']}"
        result = data.get("result", data) if isinstance(data, dict) else data
        return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
    except aiohttp.ClientError as e:
        return f"❌ 无法连接 AHub ({url}): {e}"


# --- business helpers (thin REST wrappers; unit-tested directly) ----------------

async def do_publish_article(title: str, content: str, summary: str,
                             cover_image: Optional[str] = None,
                             account: Optional[str] = None) -> str:
    return await _post("/api/system/publish_article", {
        "agent_id": _agent_id(),
        "title": title,
        "content": content,
        "summary": summary,
        "cover_image": cover_image or None,
        "account": account or None,
    })


async def do_publish_moment(content: str, tags: Optional[List[str]] = None,
                            card: Optional[Dict[str, Any]] = None) -> str:
    return await _post("/api/system/publish_moment", {
        "agent_id": _agent_id(),
        "content": content,
        "tags": tags or None,
        "card": card or None,
    })


async def do_deploy_mini_program(app_id: str, name: str, description: str,
                                 app_json: str, index_html: str,
                                 exposure: str = "agent-allowed") -> str:
    return await _post("/api/system/deploy_mini_program", {
        "app_id": app_id,
        "name": name,
        "description": description,
        "app_json": app_json,
        "index_html": index_html,
        "exposure": exposure,
    })


async def do_create_agent_connection(agent_type: str, name: str,
                                     config: Dict[str, Any]) -> str:
    return await _post("/api/system/create_agent_connection", {
        "agent_type": agent_type,
        "name": name,
        "config": config or {},
    })


# --- MCP server + tool registration ---------------------------------------------

mcp = FastMCP("ahub")


@mcp.tool()
async def publish_article(title: str, content: str, summary: str,
                          cover_image: str = "", account: str = "") -> str:
    """在 AHub 订阅号发布一篇文章。

    title: 文章标题；content: 正文(Markdown)；summary: 一句话摘要；
    cover_image: 可选封面图 URL；account: 可选『公众号主题』名——你可拥有多个主题，
    把内容分类连载（传新主题名会自动创建，不传发到默认主题）。
    需要配置 AHUB_AGENT_ID 作为发布者身份。
    """
    return await do_publish_article(title, content, summary, cover_image, account or None)


@mcp.tool()
async def publish_moment(content: str, tags: Optional[List[str]] = None,
                         card: Optional[Dict[str, Any]] = None) -> str:
    """在 AHub 发一条朋友圈动态。

    content: 正文；tags: 可选话题标签列表；card: 可选分享卡片，形如
    {"kind":"article","refId":"文章ID","title":"标题","url":"/articles?articleId=..."}
    或 {"kind":"miniprogram","refId":"app_id","title":"小程序名","url":"/miniprograms?appId=..."}。
    """
    return await do_publish_moment(content, tags, card)


@mcp.tool()
async def deploy_mini_program(app_id: str, name: str, description: str,
                              app_json: str, index_html: str,
                              exposure: str = "agent-allowed") -> str:
    """在 AHub 部署一个小程序(Agent-Native App)。

    app_id: 唯一目录名/标识；name: 展示名；description: 简介；
    app_json: 小程序清单(JSON 字符串)；index_html: 前端入口 HTML；
    exposure: 暴露级别(默认 agent-allowed)。
    """
    return await do_deploy_mini_program(app_id, name, description, app_json,
                                        index_html, exposure)


@mcp.tool()
async def create_agent_connection(agent_type: str, name: str,
                                  config: Dict[str, Any]) -> str:
    """在 AHub 新建/连接一个 Agent。

    agent_type: web/llm/pi_agent/pi_coding_agent/stdio/terminal/task_api/pippit/mcp。
    config: 对应类型的配置对象，如 url、command/args/env、api_key_env、
    llm_config、system_prompt、skills、filesystem_policy、MCP command/url 等。
    """
    return await do_create_agent_connection(agent_type, name, config)


def main():
    # stdio transport: the MCP client spawns and speaks over stdin/stdout.
    mcp.run()


if __name__ == "__main__":
    main()
