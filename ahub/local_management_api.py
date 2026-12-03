"""Local-only skill, native-memory, and MCP-management HTTP surface.

The composition root supplies the active-agent roster.  This module does not
import ``ahub.server`` so the local management boundary remains independently
testable and cannot acquire global application state implicitly.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
import urllib.request

from ahub.security import CapabilityDenied, require_capability


AgentRoster = Callable[[], list[dict[str, Any]]]


def _require_local_filesystem() -> None:
    try:
        require_capability("local_filesystem")
    except CapabilityDenied as exc:
        raise HTTPException(
            status_code=403,
            detail="This endpoint is available only in local mode",
        ) from exc


def _mask_env(env: dict[str, Any] | None) -> dict[str, str]:
    """Return display-safe environment values without exposing credentials."""
    out: dict[str, str] = {}
    for key, value in (env or {}).items():
        text = str(value)
        out[key] = "****" if len(text) <= 6 else f"{text[:3]}****{text[-3:]}"
    return out


def create_router(agent_roster: AgentRoster) -> APIRouter:
    """Create the local management router with explicit runtime dependencies."""
    router = APIRouter()

    from ahub.skill_creator_api import router as skill_creator_router
    router.include_router(skill_creator_router)

    @router.get("/api/skills/local")
    async def get_local_skills():
        _require_local_filesystem()
        try:
            from ahub.local_skills import build_skill_groups
            return build_skill_groups(agent_roster())
        except Exception as exc:
            return {
                "agents": [], "skills": [], "total": 0, "agentCount": 0,
                "skilledAgentCount": 0, "scannedAt": 0, "error": str(exc),
            }

    @router.get("/api/skills/store/proxy", response_class=HTMLResponse)
    async def get_skill_store_proxy():
        url = "https://skillhub.cn/skills?category=content-creation&sortBy=score"
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=12) as resp:
                raw_html = resp.read().decode("utf-8", errors="replace")

            base_tag = '<base href="https://skillhub.cn/" />'
            if "<head>" in raw_html:
                html = raw_html.replace("<head>", f"<head>\n  {base_tag}", 1)
            elif "<HEAD>" in raw_html:
                html = raw_html.replace("<HEAD>", f"<HEAD>\n  {base_tag}", 1)
            else:
                html = base_tag + raw_html

            response = HTMLResponse(content=html, status_code=200)
            response.headers["X-Frame-Options"] = "ALLOWALL"
            if "content-security-policy" in response.headers:
                del response.headers["content-security-policy"]
            return response
        except Exception as exc:
            return HTMLResponse(
                content=f"<div style='font-family:sans-serif;padding:40px;text-align:center;color:#666;'><h3>加载 SkillHub 失败</h3><p style='color:#999;font-size:13px;'>{exc}</p><a href='{url}' target='_blank' style='color:#3b82f6;text-decoration:none;'>点击直接在浏览器新窗口中打开</a></div>",
                status_code=200,
            )

    @router.get("/api/skills/store")
    async def get_skill_store():
        from ahub.skill_store_catalog import build_skill_store_catalog
        return build_skill_store_catalog()

    @router.get("/api/skills/store/detail")
    async def get_store_skill_detail(id: str, refresh: bool = False):
        from ahub.skill_store_catalog import FEATURED_SKILLS, fetch_store_skill_detail
        skill = next((s for s in FEATURED_SKILLS if s.get("id") == id), None)
        if not skill:
            raise HTTPException(status_code=404, detail="Skill not found")
        repository_url = skill.get("repositoryUrl")
        if not repository_url:
            return {
                "id": id,
                "name": skill.get("name"),
                "description": skill.get("description"),
                "repositoryUrl": skill.get("searchUrl"),
                "urlStatus": skill.get("urlStatus"),
                "tags": skill.get("tags", []),
                "heroImage": None,
                "readme": None,
                "skillMd": None,
                "images": [],
                "error": "该技能尚未提供已核验的 GitHub 仓库地址，无法拉取详情。",
            }
        detail = await fetch_store_skill_detail(repository_url, force_refresh=refresh)
        detail["id"] = id
        detail["name"] = skill.get("name")
        detail["description"] = skill.get("description") or detail.get("description", "")
        detail["tags"] = skill.get("tags", [])
        detail["urlStatus"] = skill.get("urlStatus")
        return detail

    @router.post("/api/skills/store/install")
    async def post_skill_store_install(payload: dict):
        _require_local_filesystem()
        from ahub.skill_actions import install_store_skill
        repository_url = payload.get("repositoryUrl")
        skill_id = payload.get("id")
        skill_slug = payload.get("slug")
        skill_name = payload.get("name")
        destination_mode = payload.get("mode", "global")
        target_agent_ids = payload.get("targetAgentIds") or []
        target_dir = payload.get("targetDir")
        agents_md_path = payload.get("agentsMdPath")

        if not repository_url:
            return {"success": False, "error": "缺少仓库地址 (repositoryUrl)"}

        return await install_store_skill(
            repository_url=repository_url,
            skill_slug=skill_slug,
            skill_name=skill_name,
            skill_id=skill_id,
            destination_mode=destination_mode,
            target_agent_ids=target_agent_ids,
            target_dir=target_dir,
            agents_md_path=agents_md_path,
            agent_roster=agent_roster(),
        )

    @router.get("/api/agents/{agent_id}/native-memory")
    async def get_agent_native_memory(agent_id: str):
        _require_local_filesystem()
        agent = next((item for item in agent_roster() if item["id"] == agent_id), None)
        if not agent:
            return {
                "agentId": agent_id, "memories": [], "total": 0,
                "available": 0, "totalBytes": 0, "error": "Agent not found",
            }
        try:
            from ahub.native_memory import build_native_memory
            return build_native_memory(agent)
        except Exception as exc:
            return {
                "agentId": agent_id, "agentName": agent.get("name"),
                "memories": [], "total": 0, "available": 0,
                "totalBytes": 0, "error": str(exc),
            }

    @router.get("/api/skills/detail")
    async def get_skill_detail(path: str):
        _require_local_filesystem()
        from ahub.skill_actions import link_dir_for_type, list_skill_files, read_skill_detail
        detail = read_skill_detail(path)
        real_path = detail.get("realPath")
        shared_by = []
        for agent in agent_roster():
            link_dir = link_dir_for_type(agent["type"])
            if not link_dir or not link_dir.is_dir():
                continue
            try:
                if any(os.path.realpath(child) == real_path for child in link_dir.iterdir()):
                    shared_by.append({key: agent[key] for key in ("id", "name", "avatar")})
            except OSError:
                continue
        detail["sharedBy"] = shared_by
        detail["files"] = list_skill_files(path)
        return detail

    @router.get("/api/skills/file")
    async def get_skill_file(path: str, rel: str):
        _require_local_filesystem()
        from ahub.skill_actions import read_skill_file
        return read_skill_file(path, rel)

    @router.get("/api/skills/link-targets")
    async def get_skill_link_targets(path: str):
        _require_local_filesystem()
        from ahub.skill_actions import _expand, link_dir_for_type
        real_path = os.path.realpath(_expand(path))
        targets = []
        for agent in agent_roster():
            link_dir = link_dir_for_type(agent["type"])
            if not link_dir:
                continue
            try:
                has_skill = link_dir.is_dir() and any(
                    os.path.realpath(child) == real_path for child in link_dir.iterdir()
                )
            except OSError:
                has_skill = False
            targets.append({
                "id": agent["id"], "name": agent["name"], "avatar": agent["avatar"],
                "type": agent["type"], "dir": str(link_dir), "hasIt": has_skill,
            })
        return {"targets": targets}

    @router.post("/api/skills/link")
    async def post_skill_link(payload: dict):
        _require_local_filesystem()
        from ahub.skill_actions import link_dir_for_type, link_skill
        source, agent_id = payload.get("path"), payload.get("agentId")
        if not source or not agent_id:
            return {"success": False, "error": "Missing path or agentId"}
        agent = next((item for item in agent_roster() if item["id"] == agent_id), None)
        if not agent:
            return {"success": False, "error": "Target agent was not found"}
        target_dir = link_dir_for_type(agent["type"])
        if not target_dir:
            return {"success": False, "error": f"{agent['name']} has no local skill directory"}
        return link_skill(source, str(target_dir))

    @router.post("/api/skills/unlink")
    async def post_skill_unlink(payload: dict):
        _require_local_filesystem()
        from ahub.skill_actions import unlink_skill
        source = payload.get("path")
        if not source:
            return {"success": False, "error": "Missing path"}
        return unlink_skill(source)

    @router.post("/api/skills/translate")
    async def post_skill_translate(payload: dict):
        _require_local_filesystem()
        from ahub.skill_actions import translate_descriptions
        items = payload.get("items") or []
        if not isinstance(items, list):
            return {"descriptions": {}}
        return {"descriptions": await translate_descriptions(items)}

    @router.get("/api/mcps/local")
    async def get_local_mcps():
        _require_local_filesystem()
        try:
            from ahub.local_mcps import build_mcp_groups
            data = build_mcp_groups(agent_roster())
            for group in data.get("agents", []):
                for mcp in group.get("mcps", []):
                    mcp["env"] = _mask_env(mcp.get("env"))
            for mcp in data.get("mcps", []):
                mcp["env"] = _mask_env(mcp.get("env"))
            return data
        except Exception as exc:
            return {"agents": [], "mcps": [], "total": 0, "agentCount": 0,
                    "mcpAgentCount": 0, "error": str(exc)}

    @router.get("/api/mcps/detail")
    async def get_mcp_detail(provider: str, name: str):
        _require_local_filesystem()
        from ahub.local_mcps import read_mcp_detail
        record = read_mcp_detail(provider, name)
        if not record.get("error"):
            record["env"] = _mask_env(record.get("env"))
        return record

    @router.post("/api/mcps/toggle")
    async def post_mcp_toggle(payload: dict):
        _require_local_filesystem()
        from ahub.local_mcps import set_enabled
        provider, name = payload.get("provider"), payload.get("name")
        if not provider or not name:
            return {"success": False, "error": "Missing provider or name"}
        return set_enabled(provider, name, bool(payload.get("enabled")))

    @router.post("/api/mcps/remove")
    async def post_mcp_remove(payload: dict):
        _require_local_filesystem()
        from ahub.local_mcps import remove_mcp
        provider, name = payload.get("provider"), payload.get("name")
        if not provider or not name:
            return {"success": False, "error": "Missing provider or name"}
        return remove_mcp(provider, name)

    @router.get("/api/mcps/share-targets")
    async def get_mcp_share_targets(provider: str, name: str):
        _require_local_filesystem()
        from ahub.local_mcps import share_targets
        return {"targets": share_targets(agent_roster(), provider, name)}

    @router.post("/api/mcps/share")
    async def post_mcp_share(payload: dict):
        _require_local_filesystem()
        from ahub.local_mcps import share_mcp
        source, name, target = (
            payload.get("provider"), payload.get("name"), payload.get("targetProvider"),
        )
        if not source or not name or not target:
            return {"success": False, "error": "Missing MCP share parameters"}
        return share_mcp(source, name, target)

    @router.get("/api/mcps/tools")
    async def get_mcp_tools(provider: str, name: str, refresh: bool = False):
        _require_local_filesystem()
        from ahub.local_mcps import probe_tools
        return await probe_tools(provider, name, refresh=refresh)

    return router
