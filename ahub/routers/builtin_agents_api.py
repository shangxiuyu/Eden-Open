"""Built-in agent catalog, auto-onboarding, connection, and one-click installation routes."""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict, Optional
from fastapi import APIRouter, Request

from ahub.config import ConfigLoader
from ahub.security import require_capability

_INSTALL_PROGRESS: Dict[str, Dict[str, Any]] = {}


async def onboard_builtin_entry(
    entry: Dict[str, Any],
    uid: str,
    *,
    hub: Any,
    db_manager: Any,
    scope_fn: Callable[[Optional[str]], Optional[str]],
):
    """Register a built-in agent into the hub and assign ownership to the acting user."""
    require_capability("local_process")
    cfg = dict(entry["config"])
    aid = cfg["agent_id"]
    agent = hub.get_agent(aid)
    if not agent:
        try:
            ConfigLoader.save_agent_config(dict(cfg), "ahub.yaml")
        except ValueError:
            if not hub.get_agent(aid):
                ConfigLoader.load_agents(hub, [dict(cfg)])
            return hub.get_agent(aid)
        ConfigLoader.load_agents(hub, [dict(cfg)])
        agent = hub.get_agent(aid)
    scope = scope_fn(uid)
    if agent is not None and scope and getattr(agent, "owner_user_id", None) is None:
        agent.owner_user_id = scope
        try:
            await db_manager.set_agent_owner(agent.id, scope)
        except Exception as e:
            print(f"[Builtin] set_agent_owner failed for {aid}: {e}", flush=True)
    if agent is not None:
        channel_meta = (getattr(agent, "metadata", {}) or {}).get("channelRuntime") or {}
        if channel_meta.get("adapter") == "acp_bridge" and getattr(agent, "status", None) in ("idle", "stopped"):
            import asyncio
            from ahub.process_manager import process_manager

            process_manager.register(agent)

            async def _prewarm_connector(target=agent):
                try:
                    await target.start()
                except Exception as exc:
                    print(f"[Builtin] ACP connector prewarm failed for {aid}: {exc}", flush=True)

            asyncio.create_task(_prewarm_connector())
    return agent


def create_builtin_agents_router(
    *,
    hub_getter: Callable[[], Any],
    db_manager_getter: Callable[[], Any],
    current_user_id_fn: Callable[[Request], str],
    scope_fn: Callable[[Optional[str]], Optional[str]],
    agent_delete_scope_fn: Callable[[Optional[str]], str],
    visible_agents_fn: Callable[[Optional[str]], Awaitable[list]],
    broadcast_agents_fn: Callable[[], Awaitable[None]],
    agent_installers_getter: Callable[[], Dict[str, Any]],
    run_installer_cmd_fn: Callable[..., Awaitable[tuple[bool, str]]],
) -> APIRouter:
    router = APIRouter()

    @router.post("/api/agents/builtin/sync")
    async def sync_builtin_agents(request: Request):
        require_capability("local_process")
        from ahub.builtin_agents import AUTO_ONBOARD_CATEGORIES, is_installed, iter_builtin_agents

        hub = hub_getter()
        db_manager = db_manager_getter()
        uid = current_user_id_fn(request)
        delete_scope = agent_delete_scope_fn(uid)
        existing_names = {getattr(a, "name", None) for a in hub.registered_agents.values()}
        onboarded = []
        for entry in iter_builtin_agents():
            if not entry.get("auto_onboard", True):
                continue
            if entry["category"] not in AUTO_ONBOARD_CATEGORIES or not is_installed(entry):
                continue
            if await db_manager.is_agent_deleted(entry["config"]["agent_id"], delete_scope):
                continue
            if entry["config"]["name"] in existing_names:
                continue
            agent = await onboard_builtin_entry(
                entry, uid, hub=hub, db_manager=db_manager, scope_fn=scope_fn
            )
            if agent:
                onboarded.append(entry["key"])
        if onboarded:
            await broadcast_agents_fn()
        return {"success": True, "onboarded": onboarded}

    @router.get("/api/agents/builtin")
    async def list_builtin_agents(request: Request):
        require_capability("local_process")
        from ahub.builtin_agents import get_dynamic_agent_installer, is_installed, iter_builtin_agents

        hub = hub_getter()
        installers = agent_installers_getter()
        connected_names = {getattr(a, "name", None) for a in hub.registered_agents.values()}
        items = []
        for entry in iter_builtin_agents():
            if entry["category"] not in ("cli", "bundled"):
                continue
            cfg = entry["config"]
            name = cfg["name"]
            installer = (
                get_dynamic_agent_installer(entry["key"])
                or get_dynamic_agent_installer(name)
                or installers.get(name)
                or installers.get(entry["key"])
            )
            runtime_status = None
            runtime_metadata = None
            detect_spec = entry.get("detect") or ()
            if len(detect_spec) >= 2 and detect_spec[0] == "runtime":
                try:
                    from ahub.cli_runtime_registry import cached_runtime_detection, get_cli_runtime

                    runtime = get_cli_runtime(str(detect_spec[1]))
                    runtime_metadata = runtime.public_metadata()
                    runtime_status = cached_runtime_detection(runtime.id).public_metadata()
                except Exception:
                    runtime_status = None
            items.append(
                {
                    "key": entry["key"],
                    "name": name,
                    "agentId": cfg.get("agent_id") or f"{entry['key']}@eden.local",
                    "type": cfg.get("type", "cli"),
                    "category": entry["category"],
                    "avatar": cfg.get("avatar", "🤖"),
                    "description": cfg.get("description", ""),
                    "installed": is_installed(entry),
                    "runtime": runtime_metadata,
                    "runtimeStatus": runtime_status,
                    "connected": name in connected_names,
                    "install": {
                        "cmd": installer.get("cmd"),
                        "downloadUrl": installer.get("downloadUrl"),
                        "label": installer["label"],
                        "requires": installer.get("requires"),
                        "hint": installer.get("hint"),
                    }
                    if installer
                    else None,
                }
            )
        return items

    @router.post("/api/agents/builtin/{key}/connect")
    async def connect_builtin_agent(key: str, request: Request):
        require_capability("local_process")
        from ahub.builtin_agents import is_installed, iter_builtin_agents

        hub = hub_getter()
        db_manager = db_manager_getter()
        uid = current_user_id_fn(request)
        entry = next((e for e in iter_builtin_agents() if e["key"] == key), None)
        if not entry:
            return {"success": False, "error": "未知的内置 Agent"}
        if not is_installed(entry):
            installers = agent_installers_getter()
            installer = installers.get(entry["config"]["name"]) or installers.get(entry["key"])
            if installer and installer.get("downloadUrl"):
                return {
                    "success": False,
                    "downloadUrl": installer["downloadUrl"],
                    "error": f"「{entry['config']['name']}」本地未检测到，请先前往官网下载安装：{installer['downloadUrl']}",
                }
            return {"success": False, "error": f"「{entry['config']['name']}」本地未检测到，请先安装其 CLI"}
        await db_manager.remove_agent_deletion(entry["config"]["agent_id"], agent_delete_scope_fn(uid))
        name = entry["config"]["name"]
        if name in {getattr(a, "name", None) for a in hub.registered_agents.values()}:
            await broadcast_agents_fn()
            return {"success": True, "already": True}
        visible_agents = await visible_agents_fn(uid)
        if len(visible_agents) >= 50:
            return {"success": False, "error": "Agent 数量已达到上限（最多 50 个）"}
        agent = await onboard_builtin_entry(
            entry, uid, hub=hub, db_manager=db_manager, scope_fn=scope_fn
        )
        if not agent:
            return {"success": False, "error": "连接失败"}

        model_summary = ""
        try:
            from ahub.model_switcher import auto_inherit_model_for_agent

            _, _, model_summary = await auto_inherit_model_for_agent(agent)
        except Exception as inherit_err:
            print(f"[Builtin] auto_inherit_model failed on connect for {name}: {inherit_err}", flush=True)

        await broadcast_agents_fn()
        inherit_tip = f"（已自动继承【{model_summary}】）" if model_summary else ""
        return {"success": True, "key": key, "message": f"「{name}」连接成功！{inherit_tip}".strip()}

    @router.get("/api/agents/builtin/{key}/progress")
    async def get_builtin_install_progress(key: str):
        return _INSTALL_PROGRESS.get(
            key,
            {
                "status": "idle",
                "percent": 0,
                "stageText": "",
            },
        )

    @router.post("/api/agents/builtin/{key}/install")
    async def install_builtin_agent(key: str, request: Request):
        require_capability("local_process")
        from ahub.builtin_agents import get_dynamic_agent_installer, is_installed, iter_builtin_agents
        from ahub.model_switcher import auto_inherit_model_for_agent

        hub = hub_getter()
        db_manager = db_manager_getter()
        installers = agent_installers_getter()
        uid = current_user_id_fn(request)
        entry = next((e for e in iter_builtin_agents() if e["key"] == key), None)
        if not entry:
            return {"success": False, "error": "未知的内置 Agent"}

        name = entry["config"]["name"]
        await db_manager.remove_agent_deletion(entry["config"]["agent_id"], agent_delete_scope_fn(uid))
        installer = (
            get_dynamic_agent_installer(entry["key"])
            or get_dynamic_agent_installer(name)
            or installers.get(name)
            or installers.get(entry["key"])
        )
        if not installer:
            return {
                "success": False,
                "error": f"「{name}」暂不支持一键安装，请参考其官方文档手动安装后再连接。",
            }

        async def update_progress(percent: int, stage_text: str, status: str = "installing"):
            _INSTALL_PROGRESS[key] = {
                "status": status,
                "percent": percent,
                "stageText": stage_text,
            }

        await update_progress(5, f"准备安装 {name}...")

        if is_installed(entry):
            agent = await onboard_builtin_entry(
                entry, uid, hub=hub, db_manager=db_manager, scope_fn=scope_fn
            )
            model_summary = ""
            if agent:
                try:
                    _, _, model_summary = await auto_inherit_model_for_agent(agent)
                except Exception as inherit_err:
                    print(f"[Builtin] auto_inherit_model failed on present agent {name}: {inherit_err}", flush=True)
                await broadcast_agents_fn()
            await update_progress(100, f"{name} 已就绪", "success")
            inherit_msg = f"已自动为您继承【{model_summary}】，开箱即用。" if model_summary else "已为你连接上线。"
            return {
                "success": True,
                "installed": True,
                "connected": bool(agent),
                "message": f"「{name}」已在本机就绪！{inherit_msg}",
            }

        if installer.get("downloadUrl") and not installer.get("cmd") and not installer.get("handler"):
            msg = installer.get("hint") or f"请前往官网下载安装 {name} 客户端：{installer['downloadUrl']}"
            await update_progress(0, msg, "failed")
            return {
                "success": False,
                "requiresManualDownload": True,
                "downloadUrl": installer["downloadUrl"],
                "error": msg,
            }

        ok, msg = await run_installer_cmd_fn(installer, progress_cb=update_progress)
        if not ok:
            await update_progress(0, f"安装失败：{msg}", "failed")
            return {"success": False, "error": msg}

        await update_progress(95, "正在验证并自动继承模型配置...")

        if not is_installed(entry):
            await update_progress(0, "未检测到可执行程序", "failed")
            return {
                "success": False,
                "error": f"{name} 安装命令已执行，但仍未在本机检测到，请重试或手动安装。",
            }

        agent = await onboard_builtin_entry(
            entry, uid, hub=hub, db_manager=db_manager, scope_fn=scope_fn
        )
        model_summary = ""
        if agent:
            try:
                _, _, model_summary = await auto_inherit_model_for_agent(agent)
            except Exception as inherit_err:
                print(f"[Builtin] auto_inherit_model failed for {name}: {inherit_err}", flush=True)

            from ahub.agents import OpenCodeAdapter as _ServeAgent

            if isinstance(agent, _ServeAgent):
                try:
                    await agent.start()
                except Exception as start_err:
                    print(f"[Builtin] auto-start failed for {name}: {start_err}", flush=True)
            await broadcast_agents_fn()

        await update_progress(100, f"{name} 安装成功并已上线！", "success")

        inherit_detail = f"已自动为您继承【{model_summary}】配置，直接开箱可用！" if model_summary else "已自动连接并就绪。"
        return {
            "success": True,
            "installed": True,
            "connected": bool(agent),
            "message": f"「{name}」安装并连接成功！{inherit_detail}",
        }

    return router

