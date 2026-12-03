"""REST API Router for Agent Scheduled Tasks."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from ahub.scheduled_tasks import (
    compute_next_run,
    detect_schedule_type,
    get_scheduled_task_runner,
    scheduled_task_store,
)


class CreateScheduledTaskPayload(BaseModel):
    title: str
    prompt: str
    agent_id: str
    session_id: str
    schedule_type: Optional[str] = None
    schedule_expr: str
    metadata: Optional[Dict[str, Any]] = None


def create_scheduled_tasks_router(tenant_for_request) -> APIRouter:
    router = APIRouter(prefix="/api/scheduled-tasks", tags=["scheduled-tasks"])

    @router.get("")
    async def list_tasks(
        request: Request,
        session_id: Optional[str] = Query(None),
        agent_id: Optional[str] = Query(None),
        status: Optional[str] = Query(None),
    ):
        tenant_id = tenant_for_request(request)
        return await scheduled_task_store.list_tasks(
            tenant_id=tenant_id,
            session_id=session_id,
            agent_id=agent_id,
            status=status,
        )

    @router.post("")
    async def create_task(payload: CreateScheduledTaskPayload, request: Request):
        tenant_id = tenant_for_request(request)
        sched_type = (
            payload.schedule_type.lower()
            if payload.schedule_type
            else detect_schedule_type(payload.schedule_expr)
        )
        try:
            compute_next_run(sched_type, payload.schedule_expr)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        task = await scheduled_task_store.create_task(
            tenant_id=tenant_id,
            owner_user_id=tenant_id,
            agent_id=payload.agent_id,
            session_id=payload.session_id,
            title=payload.title,
            prompt=payload.prompt,
            schedule_type=sched_type,
            schedule_expr=payload.schedule_expr,
            metadata=payload.metadata,
        )
        return task

    @router.get("/{task_id}")
    async def get_task(task_id: str):
        task = await scheduled_task_store.get_task(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Scheduled task not found")
        return task

    @router.delete("/{task_id}")
    async def delete_task(task_id: str, request: Request):
        tenant_id = tenant_for_request(request)
        success = await scheduled_task_store.delete_task(task_id, tenant_id=tenant_id)
        if not success:
            raise HTTPException(status_code=404, detail="Scheduled task not found")
        return {"success": True, "message": f"Task {task_id} deleted"}

    @router.post("/{task_id}/cancel")
    async def cancel_task(task_id: str, request: Request):
        tenant_id = tenant_for_request(request)
        success = await scheduled_task_store.cancel_task(task_id, tenant_id=tenant_id)
        if not success:
            raise HTTPException(status_code=404, detail="Scheduled task not found")
        return {"success": True, "message": f"Task {task_id} cancelled"}

    @router.post("/{task_id}/trigger")
    async def trigger_task(task_id: str):
        task = await scheduled_task_store.get_task(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Scheduled task not found")
        runner = get_scheduled_task_runner()
        if not runner:
            raise HTTPException(status_code=503, detail="Scheduled task runner not active")
        await runner.execute_task(task)
        return {"success": True, "message": f"Task {task_id} triggered"}

    return router
