"""REST API Router for Agent Scheduled Tasks & Run History."""

from __future__ import annotations

from typing import Any, Dict, Optional
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from ahub.scheduled_tasks import (
    DEFAULT_GRACE_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    compute_next_run,
    detect_schedule_type,
    get_scheduled_task_runner,
    parse_interval_seconds,
    scheduled_task_store,
    tenant_matches,
)

MIN_PUBLIC_INTERVAL_SECONDS = 300  # 5 minutes guardrail for public/agent-created interval tasks


class CreateScheduledTaskPayload(BaseModel):
    title: str
    prompt: str
    agent_id: str
    session_id: str
    schedule_type: Optional[str] = None
    schedule_expr: str
    delivery_mode: Optional[str] = "chat"
    misfire_policy: Optional[str] = "catch_up_within_grace"
    grace_seconds: Optional[int] = DEFAULT_GRACE_SECONDS
    timeout_seconds: Optional[int] = DEFAULT_TIMEOUT_SECONDS
    metadata: Optional[Dict[str, Any]] = None


def _ensure_tenant_owns(task: Optional[Dict[str, Any]], tenant_id: str) -> Dict[str, Any]:
    if not task:
        raise HTTPException(status_code=404, detail="Scheduled task not found")
    if not tenant_matches(task.get("tenant_id"), tenant_id):
        raise HTTPException(status_code=404, detail="Scheduled task not found")
    return task


def create_scheduled_tasks_router(tenant_for_request) -> APIRouter:
    router = APIRouter(prefix="/api/scheduled-tasks", tags=["scheduled-tasks"])

    @router.get("")
    async def list_tasks(
        request: Request,
        session_id: Optional[str] = Query(None),
        agent_id: Optional[str] = Query(None),
        status: Optional[str] = Query(None),
        task_kind: Optional[str] = Query(None),
    ):
        tenant_id = tenant_for_request(request)
        return await scheduled_task_store.list_tasks(
            tenant_id=tenant_id,
            session_id=session_id,
            agent_id=agent_id,
            status=status,
            task_kind=task_kind,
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
            first_run = compute_next_run(sched_type, payload.schedule_expr)
            if sched_type == "interval":
                secs = parse_interval_seconds(payload.schedule_expr)
                if secs < MIN_PUBLIC_INTERVAL_SECONDS:
                    raise ValueError(
                        f"周期任务间隔不能小于 {MIN_PUBLIC_INTERVAL_SECONDS // 60} 分钟（{MIN_PUBLIC_INTERVAL_SECONDS}s），避免高频轮询消耗资源"
                    )
            elif sched_type == "cron" and first_run is not None:
                second_run = compute_next_run("cron", payload.schedule_expr, first_run)
                if second_run is not None and (second_run - first_run).total_seconds() < MIN_PUBLIC_INTERVAL_SECONDS:
                    raise ValueError(
                        f"Cron 触发频率不能高于每 {MIN_PUBLIC_INTERVAL_SECONDS // 60} 分钟一次，避免高频轮询消耗资源"
                    )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        # Note: `precheck_cmd` is intentionally not exposed on the public REST API
        # to prevent arbitrary shell command execution; only internal system handlers
        # may attach shell prechecks.
        try:
            task = await scheduled_task_store.create_task(
                tenant_id=tenant_id,
                owner_user_id=tenant_id,
                agent_id=payload.agent_id,
                session_id=payload.session_id,
                title=payload.title,
                prompt=payload.prompt,
                schedule_type=sched_type,
                schedule_expr=payload.schedule_expr,
                delivery_mode=payload.delivery_mode or "chat",
                misfire_policy=payload.misfire_policy or "catch_up_within_grace",
                grace_seconds=(
                    payload.grace_seconds if payload.grace_seconds is not None else DEFAULT_GRACE_SECONDS
                ),
                timeout_seconds=(
                    payload.timeout_seconds if payload.timeout_seconds is not None else DEFAULT_TIMEOUT_SECONDS
                ),
                metadata=payload.metadata,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return task

    @router.get("/{task_id}")
    async def get_task(task_id: str, request: Request):
        tenant_id = tenant_for_request(request)
        task = _ensure_tenant_owns(await scheduled_task_store.get_task(task_id), tenant_id)
        return task

    @router.get("/{task_id}/runs")
    async def list_task_runs(
        task_id: str,
        request: Request,
        status: Optional[str] = Query(None),
        limit: int = Query(30, ge=1, le=200),
    ):
        tenant_id = tenant_for_request(request)
        _ensure_tenant_owns(await scheduled_task_store.get_task(task_id), tenant_id)
        runs = await scheduled_task_store.list_runs(task_id=task_id, status=status, limit=limit)
        return {"success": True, "task_id": task_id, "runs": runs}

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
    async def trigger_task(task_id: str, request: Request):
        tenant_id = tenant_for_request(request)
        task = _ensure_tenant_owns(await scheduled_task_store.get_task(task_id), tenant_id)
        runner = get_scheduled_task_runner()
        if not runner:
            raise HTTPException(status_code=503, detail="Scheduled task runner not active")
        run = await runner.trigger_now(task)
        return {"success": True, "message": f"Task {task_id} triggered", "run": run}

    return router


class AddHeartbeatWatchPayload(BaseModel):
    agent_id: str
    topic: str
    note: Optional[str] = ""
    session_id: Optional[str] = ""
    expires_in_hours: Optional[float] = None


class SnoozeHeartbeatPayload(BaseModel):
    agent_id: str
    session_id: str
    hours: float
    reason: Optional[str] = ""


def create_heartbeat_tools_router(tenant_for_request, room_lookup=None) -> APIRouter:
    from ahub.heartbeat_tools import heartbeat_watchlist_store, snooze_agent_heartbeat
    from ahub.scheduled_tasks import LOCAL_TENANT_ALIASES

    router = APIRouter(prefix="/api/heartbeat", tags=["heartbeat-tools"])

    @router.get("/watchlist")
    async def list_watchlist(
        request: Request,
        agent_id: Optional[str] = Query(None),
        status: Optional[str] = Query("active"),
    ):
        tenant_id = tenant_for_request(request)
        items = await heartbeat_watchlist_store.list_items(
            tenant_id=tenant_id,
            agent_id=agent_id,
            status=status,
        )
        return {"success": True, "items": items}

    @router.post("/watchlist")
    async def add_watchlist_item(payload: AddHeartbeatWatchPayload, request: Request):
        tenant_id = tenant_for_request(request)
        try:
            item = await heartbeat_watchlist_store.add_watch(
                tenant_id=tenant_id,
                agent_id=payload.agent_id,
                topic=payload.topic,
                note=payload.note or "",
                session_id=payload.session_id or "",
                expires_in_hours=payload.expires_in_hours,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return {"success": True, "item": item}

    @router.post("/watchlist/{item_id}/done")
    async def mark_watchlist_done(item_id: str, request: Request):
        tenant_id = tenant_for_request(request)
        ok = await heartbeat_watchlist_store.mark_done(item_id, tenant_id=tenant_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Watchlist item not found")
        return {"success": True, "item_id": item_id}

    @router.post("/snooze")
    async def snooze_heartbeat(payload: SnoozeHeartbeatPayload, request: Request):
        tenant_id = tenant_for_request(request)
        clean_session = str(payload.session_id or "").strip()
        if clean_session.startswith("__fresh__:"):
            raise HTTPException(status_code=400, detail="不允许直接操作内部 __fresh__ 作用域")
        # Enforce room ownership in multi-tenant mode
        if room_lookup is not None and tenant_id not in ("*", *LOCAL_TENANT_ALIASES):
            room_record = await room_lookup(tenant_id, clean_session)
            if not room_record:
                raise HTTPException(status_code=404, detail="Session not found")
        try:
            result = await snooze_agent_heartbeat(
                agent_id=payload.agent_id,
                session_id=clean_session,
                hours=payload.hours,
                reason=payload.reason or "",
                tenant_id=tenant_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return result

    return router
