"""Dynamic AI Expert Roster Context Injection for Eden Super Agent / Secretary."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Set

logger = logging.getLogger("ahub.agent_roster")

WEB_SHORTCUT_IDS: Set[str] = {
    "deepseek@suhe.ai",
    "chatgpt@suhe.ai",
    "claude@suhe.ai",
    "qwen@suhe.ai",
    "yuanbao@suhe.ai",
    "doubao@suhe.ai",
    "agent@suhe.ai",
    "notebook-google-com@suhe.ai",
    "openmaic@suhe.ai",
}


def get_available_agents_roster(
    hub: Any = None,
    owner_user_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Collects and returns the structured list of all registered and visible agents."""
    agents_map: Dict[str, Any] = {}

    # 1. Try to read from live hub.registered_agents
    active_hub = hub
    if not active_hub:
        try:
            import ahub.server as server_mod
            active_hub = getattr(server_mod, "hub", None)
        except Exception:
            pass

    if active_hub and hasattr(active_hub, "registered_agents") and active_hub.registered_agents:
        for aid, ag in active_hub.registered_agents.items():
            if aid in ("ws-bridge", "ws_bridge") or getattr(ag, "__class__", None).__name__ == "WebSocketBridgeAgent":
                continue
            if ag.id == "secretary@suhe.ai" or getattr(ag, "name", "") == "秘书":
                continue
            agents_map[ag.id] = {
                "id": ag.id,
                "name": getattr(ag, "name", ag.id),
                "description": getattr(ag, "description", "") or "",
                "category": getattr(ag, "category", "") or "",
                "type": getattr(ag, "type", getattr(ag, "__class__", None).__name__ if ag else "") or "",
            }

    # 2. Fallback / supplementary load from BUILTIN_AGENTS
    if not agents_map:
        try:
            from ahub.builtin_agents import BUILTIN_AGENTS
            for b in BUILTIN_AGENTS:
                cfg = b.get("config", {})
                aid = cfg.get("agent_id") or b.get("key")
                if not aid or aid in ("secretary@suhe.ai", "secretary"):
                    continue
                agents_map[aid] = {
                    "id": aid,
                    "name": cfg.get("name", aid),
                    "description": cfg.get("description", "") or "",
                    "category": b.get("category", "") or "",
                    "type": cfg.get("type", "") or "",
                }
        except Exception as e:
            logger.debug("Failed to fallback-load BUILTIN_AGENTS: %s", e)

    roster = []
    for aid, item in agents_map.items():
        name = item.get("name") or aid
        desc = item.get("description") or ""
        # Clean description (remove emoji prefixes or extra pipe segments if overly verbose)
        parts = [p.strip() for p in desc.split("|")]
        clean_desc = parts[0] if parts else desc
        if len(parts) > 1 and len(clean_desc) < 30:
            clean_desc = f"{clean_desc} · {parts[1]}"

        is_web = (
            aid in WEB_SHORTCUT_IDS
            or item.get("type") == "web"
            or (item.get("category") == "cloud" and "网页版" in desc)
        )

        roster.append({
            "id": aid,
            "name": name,
            "description": clean_desc,
            "is_web": is_web,
        })

    # Sort dispatchable agents first, web shortcuts last
    roster.sort(key=lambda x: (1 if x["is_web"] else 0, x["name"]))
    return roster


def format_agent_roster_context(
    hub: Any = None,
    owner_user_id: Optional[str] = None,
) -> str:
    """Renders the available AI roster into a high-density, prompt-ready markdown block."""
    roster = get_available_agents_roster(hub=hub, owner_user_id=owner_user_id)
    if not roster:
        return ""

    dispatchable = []
    web_shortcuts = []

    for item in roster:
        aid = item["id"]
        name = item["name"]
        desc = item["description"]
        if item["is_web"]:
            web_shortcuts.append(f"{name} ({aid})")
        else:
            dispatchable.append(f"- 【{name}】(`{aid}`): {desc}")

    lines = [
        "[Eden 本地就绪 AI 专家大盘 (系统实时动态注入 · 零命令直接派工)]",
        "当前用户本地已就绪的所有专职 AI 名录如下。你已实时完全掌握专家阵容，**严禁执行 `eden agent list` 或输出'我先查看有哪些AI'等多余指令/废话**。",
        "【智能分流与派工原则】：",
        "1. 日常交谈、思想探讨、常识及逻辑推理、日程日历与待办事项规划、案头轻量事务等，由你亲自在当前会话中直接回答与自闭环，切勿多此一举外派给其他 AI；",
        "2. 只有当用户需求涉及专业重度领域、耗时长或需要特定沙盒执行环境（如复杂代码工程、外部特定平台重度检索与抓取、跨端比价、深度研报）等专项任务时，才在后台静默调用 `eden chat create-task`（或 `create_task_session`）派发给最匹配的专职专家。母会话中用一句自然利落的话交代安排谁负责即可，绝对严禁拉群、严禁向用户发送进现场/进群链接：",
        "",
        "【可直接派发专项任务的专职专家】：",
    ]
    lines.extend(dispatchable)

    if web_shortcuts:
        lines.append("")
        lines.append(f"【仅为网页快捷通道 (纯前台入口，不可在后台接收派工)】：\n{', '.join(web_shortcuts)}")

    return "\n".join(lines)
