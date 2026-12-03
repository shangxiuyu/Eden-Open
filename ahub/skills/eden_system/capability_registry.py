"""Canonical routing metadata for the Eden system skill.

The registry describes product capabilities, not transport details. Native
function tools, the external ``eden.py`` bridge, and UI entry points may expose
the same capability through different adapters.
"""

from __future__ import annotations

from typing import Any


CAPABILITIES: dict[str, dict[str, Any]] = {
    "mini_programs": {
        "label": "使用已安装的小程序",
        "summary": "发现小程序，再按需加载某一个小程序的独立说明与操作。",
        "tools": ("list_mini_programs", "load_mini_program"),
    },
    "deploy_mini_program": {
        "label": "部署或接入小程序",
        "summary": "创建轻量应用、部署全栈应用，或连接已有本地项目。",
        "tools": ("deploy_mini_program",),
    },
    "session_memo": {
        "label": "会话便签",
        "summary": "读写黑板（纪要与待办）、支线（任务规约底稿）与 Tree 维基；写入后自动激活前端右侧把手。",
        "tools": ("list_session_memos", "read_session_memo", "save_session_memo"),
    },
    "knowledge_tree": {
        "label": "个人知识树 Tree",
        "summary": "浏览、查阅、创建、编辑与删除 Tree 页面与项目知识，并可沿来源页溯回采集来的原始对话；右侧栏 Tree 与 AI 工具是同一功能的两个入口。",
        "tools": ("list_tree_pages", "read_tree_page", "write_tree_page", "delete_tree_page", "read_seed_conversation"),
    },
    "chat_history": {
        "label": "聊天记录与搜索",
        "summary": "回溯当前或历史会话，并跨房间检索消息。",
        "tools": ("list_rooms", "get_room_transcript", "search_chat_messages"),
    },
    "task_session": {
        "label": "专项任务会话",
        "summary": "从当前讨论派生干净的任务会话并写入 Task 规约。",
        "tools": ("create_task_session",),
    },
    "agent_mail": {
        "label": "AI 邮箱与任务委派",
        "summary": "查阅邮箱、寻找其他 AI、发送留言或委派任务。",
        "tools": (
            "list_my_mail",
            "read_mail",
            "mark_mail_read",
            "send_mail",
            "list_my_agents",
            "delegate_task",
            "reply_task",
        ),
    },
    "create_agent_connection": {
        "label": "创建或连接 Agent",
        "summary": "把网页、本地、Pi、Coding 或 MCP Agent 接入 Eden。",
        "tools": ("create_agent_connection",),
    },
    "publish_article": {
        "label": "发布订阅号文章",
        "summary": "把长篇研究、总结或简报发布到订阅号。",
        "tools": ("publish_article",),
    },
    "publish_moment": {
        "label": "发布朋友圈",
        "summary": "发布短动态、外部社区推荐（附配图/视频/外链卡片）或状态播报。",
        "tools": ("publish_moment", "discover_community_content", "inspect_community_url"),
    },
    "community_discovery": {
        "label": "外部社区检索",
        "summary": "只读检索 GitHub、X、YouTube、B站、即刻、小宇宙、微信公众号与网页素材及多媒体链接。",
        "tools": ("discover_community_content", "inspect_community_url"),
    },
    "share_card": {
        "label": "向聊天分享卡片",
        "summary": "把小程序或文章作为可点击卡片发到当前聊天。",
        "tools": ("share_mini_program", "share_article"),
    },
    "user_favorites": {
        "label": "用户收藏夹",
        "summary": "检索、保存或删除用户收藏的资料与成果。",
        "tools": ("list_favorites", "add_favorite", "delete_favorite"),
    },
    "scheduled_tasks": {
        "label": "AI 定时任务与周期触发",
        "summary": "为 AI 创建、查看或取消定时与周期性任务，到期自动在会话中执行并推送给用户。",
        "tools": ("create_scheduled_task", "list_scheduled_tasks", "cancel_scheduled_task"),
    },
}


def capability_labels() -> dict[str, str]:
    return {capability_id: item["label"] for capability_id, item in CAPABILITIES.items()}


def capability_tool_names(capability_id: str) -> tuple[str, ...]:
    item = CAPABILITIES.get(capability_id) or {}
    return tuple(item.get("tools") or ())


def capability_catalog_text() -> str:
    return "；".join(
        f"{capability_id}={item['label']}"
        for capability_id, item in CAPABILITIES.items()
    )
