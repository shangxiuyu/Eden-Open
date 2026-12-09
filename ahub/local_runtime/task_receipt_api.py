"""Structured task completion receipt API (Orca `worker_done` equivalent for Eden).

Eliminates reliance on fragile regex matching of `[DELIVERED]` text tags:
specialists in child task rooms call `eden chat task-done` (or POST this
endpoint) to settle a task with a typed outcome (`succeeded | failed | need_input`)
and immediately wake the parent room's coordinator (secretary).
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, Callable, List, Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ahub.core import Message, active_session_id
from ahub.task_supervisor import TaskSupervisor, task_supervisor as default_supervisor


class TaskReceiptBody(BaseModel):
    outcome: Literal["succeeded", "failed", "need_input"]
    summary: str = ""
    deliverable: str = ""
    files_modified: List[str] = Field(default_factory=list)
    agent_id: Optional[str] = None


def create_task_receipt_router(
    hub_getter: Callable[[], Any],
    *,
    supervisor: Optional[TaskSupervisor] = None,
) -> APIRouter:
    active_supervisor = supervisor or default_supervisor
    router = APIRouter(prefix="/api/local-runtime/tasks", tags=["local-runtime-tasks"])

    @router.post("/{session_id}/receipt")
    async def submit_task_receipt(session_id: str, body: TaskReceiptBody):
        hub = hub_getter()
        task = active_supervisor.get_task(session_id)
        room = hub.get_room(session_id) if (hub and hasattr(hub, "get_room")) else None

        parent_session_id = (
            task.parent_session_id
            if task is not None
            else (
                (getattr(room, "metadata", None) or {}).get("parent_session_id")
                if room is not None
                else None
            )
        )
        title = (
            task.title
            if task is not None
            else (getattr(room, "name", None) or session_id)
        )
        agent_name = (
            task.agent_name
            if task is not None
            else (body.agent_id or "专家")
        )

        if task is None and room is None:
            raise HTTPException(status_code=404, detail=f"Task session `{session_id}` not found")

        # Idempotent settlement: never wake parent twice for an already-completed task.
        if body.outcome == "succeeded" and active_supervisor.is_completed(session_id):
            return {
                "ok": True,
                "sessionId": session_id,
                "outcome": body.outcome,
                "alreadySettled": True,
                "parentNotified": False,
            }

        if body.outcome == "succeeded":
            active_supervisor.mark_completed(session_id)
        elif body.outcome == "failed":
            active_supervisor.mark_failed(session_id, body.summary or "任务执行失败")
        elif body.outcome == "need_input":
            active_supervisor.mark_blocked(session_id, body.summary or "等待人工确认")

        parent_notified = False
        if parent_session_id and hub and hasattr(hub, "get_room"):
            parent_room = hub.get_room(parent_session_id)
            if parent_room is not None:
                secretary = None
                for ag in getattr(parent_room, "agents", {}).values():
                    if getattr(ag, "id", "") in ("ws-bridge",) or getattr(ag, "name", "") == "ws-bridge":
                        continue
                    if "秘书" in str(getattr(ag, "name", "")) or "secretary" in str(getattr(ag, "id", "")).lower():
                        secretary = ag
                        break
                if secretary is None:
                    secretary = next(
                        (
                            ag
                            for ag in getattr(parent_room, "agents", {}).values()
                            if getattr(ag, "id", "") != "ws-bridge"
                            and getattr(ag, "name", "") != "ws-bridge"
                        ),
                        None,
                    )

                if secretary is not None:
                    files_note = (
                        f"\n修改文件：{', '.join(body.files_modified)}"
                        if body.files_modified
                        else ""
                    )
                    detail_text = (body.deliverable or body.summary or "").strip()
                    prompt = (
                        f"【结构化支线回执 · {body.outcome}】\n"
                        f"子任务「{title}」（session_id={session_id}，负责人={agent_name}）已提交确定性回执。\n"
                        f"结果摘要：{body.summary or '（无）'}{files_note}\n"
                        f"{('交付详情：' + detail_text[:1500]) if detail_text else ''}\n"
                        f"请立即核查并根据情况更新支线插件、向用户汇报，或使用 send-guidance 打回修正。"
                    )
                    wake_msg = Message(
                        id=str(uuid.uuid4()),
                        sender_id="system",
                        session_id=parent_session_id,
                        type="chat",
                        content=f"@{secretary.name} {prompt}",
                        metadata={
                            "target_agent_ids": [secretary.id],
                            "hidden_from_ui": True,
                            "is_system_trigger": True,
                            "taskSessionId": session_id,
                            "taskKind": f"receipt_{body.outcome}",
                            "structuredReceipt": True,
                            "ahub_channel": {
                                "kind": "system_event",
                                "durable": False,
                                "promptable": True,
                            },
                        },
                    )
                    token = active_session_id.set(parent_session_id)
                    try:
                        if hasattr(parent_room, "broadcast"):
                            res = parent_room.broadcast(wake_msg)
                            if asyncio.iscoroutine(res) or hasattr(res, "__await__"):
                                await res
                            parent_notified = True
                    finally:
                        active_session_id.reset(token)

        return {
            "ok": True,
            "sessionId": session_id,
            "outcome": body.outcome,
            "alreadySettled": False,
            "parentNotified": parent_notified,
        }

    return router
