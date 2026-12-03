"""Eden Agent Scheduled Tasks Engine.

Provides persistent scheduled tasks (Cron, Interval, Once) that agents can
create, query, and cancel. When a task triggers, it dispatches an execution
event with the task's prompt into the designated session room, driving the
target agent to perform tasks and reply into the user chat interface.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import json
import logging
import re
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy import text

logger = logging.getLogger(__name__)


def parse_interval_seconds(expr: str) -> int:
    """Parse interval string into seconds (e.g. '30s', '10m', '2h', '1d', '3600')."""
    expr = str(expr).strip().lower()
    if expr.endswith("s"):
        return int(float(expr[:-1]))
    elif expr.endswith("m"):
        return int(float(expr[:-1]) * 60)
    elif expr.endswith("h"):
        return int(float(expr[:-1]) * 3600)
    elif expr.endswith("d"):
        return int(float(expr[:-1]) * 86400)
    return int(float(expr))


def compute_next_run(
    schedule_type: str,
    schedule_expr: str,
    base_time: Optional[datetime] = None,
) -> Optional[datetime]:
    """Calculate the next run time for a given schedule."""
    base_time = base_time or datetime.now()
    schedule_type = str(schedule_type or "").strip().lower()
    schedule_expr = str(schedule_expr or "").strip()

    if schedule_type == "cron":
        try:
            import croniter
            iterator = croniter.croniter(schedule_expr, base_time)
            return iterator.get_next(datetime)
        except Exception as exc:
            raise ValueError(f"无效的 cron 表达式 '{schedule_expr}': {exc}") from exc

    elif schedule_type == "interval":
        seconds = parse_interval_seconds(schedule_expr)
        if seconds <= 0:
            raise ValueError(f"执行间隔必须大于 0 秒: '{schedule_expr}'")
        return base_time + timedelta(seconds=seconds)

    elif schedule_type == "once":
        try:
            return datetime.fromisoformat(schedule_expr)
        except Exception:
            try:
                ts = float(schedule_expr)
                if ts > 1e11:
                    ts /= 1000.0
                return datetime.fromtimestamp(ts)
            except Exception as exc:
                raise ValueError(f"无效的时间格式 '{schedule_expr}': {exc}") from exc
    else:
        raise ValueError(
            f"不支持的 schedule_type: '{schedule_type}'，仅支持 'cron', 'interval', 'once'"
        )


def detect_schedule_type(expr: str) -> str:
    """Auto-detect schedule_type from expression."""
    expr = str(expr).strip()
    if expr.startswith("@") or len(expr.split()) == 5:
        return "cron"
    if re.match(r"^\d+(\.\d+)?[smhd]?$", expr, re.IGNORECASE):
        return "interval"
    return "once"


class ScheduledTaskStore:
    """Persistent storage for agent scheduled tasks."""

    def __init__(self):
        self._table_ensured = False

    async def ensure_table(self) -> None:
        if self._table_ensured:
            return
        from ahub.persistence import db_manager

        create_sql = """
        CREATE TABLE IF NOT EXISTS agent_scheduled_tasks (
            id VARCHAR(64) PRIMARY KEY,
            tenant_id VARCHAR(64) NOT NULL,
            owner_user_id VARCHAR(64),
            agent_id VARCHAR(128) NOT NULL,
            session_id VARCHAR(128) NOT NULL,
            title VARCHAR(256) NOT NULL,
            prompt TEXT NOT NULL,
            schedule_type VARCHAR(32) NOT NULL,
            schedule_expr VARCHAR(128) NOT NULL,
            next_run_at DATETIME,
            last_run_at DATETIME,
            status VARCHAR(32) NOT NULL DEFAULT 'active',
            last_error TEXT,
            metadata_json TEXT DEFAULT '{}',
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL
        );
        """
        async with db_manager.engine.begin() as conn:
            await conn.execute(text(create_sql))
            try:
                await conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_agent_scheduled_tasks_tenant ON agent_scheduled_tasks(tenant_id);")
                )
                await conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_agent_scheduled_tasks_due ON agent_scheduled_tasks(status, next_run_at);")
                )
                await conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_agent_scheduled_tasks_session ON agent_scheduled_tasks(session_id);")
                )
            except Exception as e:
                logger.debug("Indexes on agent_scheduled_tasks already exist or unsupported: %s", e)

        self._table_ensured = True

    async def create_task(
        self,
        tenant_id: str,
        owner_user_id: Optional[str],
        agent_id: str,
        session_id: str,
        title: str,
        prompt: str,
        schedule_type: str,
        schedule_expr: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        await self.ensure_table()
        from ahub.persistence import db_manager

        schedule_type = schedule_type.lower()
        now = datetime.now()
        next_run = compute_next_run(schedule_type, schedule_expr, now)
        task_id = f"task_{uuid.uuid4().hex[:12]}"

        insert_sql = """
        INSERT INTO agent_scheduled_tasks (
            id, tenant_id, owner_user_id, agent_id, session_id,
            title, prompt, schedule_type, schedule_expr,
            next_run_at, last_run_at, status, last_error, metadata_json,
            created_at, updated_at
        ) VALUES (
            :id, :tenant_id, :owner_user_id, :agent_id, :session_id,
            :title, :prompt, :schedule_type, :schedule_expr,
            :next_run_at, NULL, 'active', NULL, :metadata_json,
            :created_at, :updated_at
        );
        """
        params = {
            "id": task_id,
            "tenant_id": tenant_id or "local",
            "owner_user_id": owner_user_id or "WebUser",
            "agent_id": agent_id,
            "session_id": session_id,
            "title": title,
            "prompt": prompt,
            "schedule_type": schedule_type,
            "schedule_expr": schedule_expr,
            "next_run_at": next_run,
            "metadata_json": json.dumps(metadata or {}, ensure_ascii=False),
            "created_at": now,
            "updated_at": now,
        }
        async with db_manager.engine.begin() as conn:
            await conn.execute(text(insert_sql), params)

        return await self.get_task(task_id)

    async def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        await self.ensure_table()
        from ahub.persistence import db_manager

        query = "SELECT * FROM agent_scheduled_tasks WHERE id = :id LIMIT 1"
        async with db_manager.engine.connect() as conn:
            result = await conn.execute(text(query), {"id": task_id})
            row = result.mappings().first()
            if not row:
                return None
            return self._row_to_dict(row)

    async def list_tasks(
        self,
        tenant_id: Optional[str] = None,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        await self.ensure_table()
        from ahub.persistence import db_manager

        clauses = []
        params: Dict[str, Any] = {"limit": limit}

        if tenant_id and tenant_id != "*":
            clauses.append("tenant_id = :tenant_id")
            params["tenant_id"] = tenant_id
        if session_id:
            clauses.append("session_id = :session_id")
            params["session_id"] = session_id
        if agent_id:
            clauses.append("agent_id = :agent_id")
            params["agent_id"] = agent_id
        if status:
            clauses.append("status = :status")
            params["status"] = status

        where_clause = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"SELECT * FROM agent_scheduled_tasks {where_clause} ORDER BY created_at DESC LIMIT :limit"

        async with db_manager.engine.connect() as conn:
            result = await conn.execute(text(query), params)
            return [self._row_to_dict(row) for row in result.mappings().all()]

    async def get_due_tasks(self, now: datetime) -> List[Dict[str, Any]]:
        await self.ensure_table()
        from ahub.persistence import db_manager

        query = """
        SELECT * FROM agent_scheduled_tasks
        WHERE status = 'active' AND next_run_at IS NOT NULL AND next_run_at <= :now
        ORDER BY next_run_at ASC
        LIMIT 20
        """
        async with db_manager.engine.connect() as conn:
            result = await conn.execute(text(query), {"now": now})
            return [self._row_to_dict(row) for row in result.mappings().all()]

    async def update_task_run(
        self,
        task_id: str,
        last_run_at: datetime,
        next_run_at: Optional[datetime],
        status: str = "active",
        last_error: Optional[str] = None,
    ) -> bool:
        await self.ensure_table()
        from ahub.persistence import db_manager

        now = datetime.now()
        sql = """
        UPDATE agent_scheduled_tasks
        SET last_run_at = :last_run_at,
            next_run_at = :next_run_at,
            status = :status,
            last_error = :last_error,
            updated_at = :updated_at
        WHERE id = :id
        """
        async with db_manager.engine.begin() as conn:
            result = await conn.execute(
                text(sql),
                {
                    "id": task_id,
                    "last_run_at": last_run_at,
                    "next_run_at": next_run_at,
                    "status": status,
                    "last_error": last_error,
                    "updated_at": now,
                },
            )
            return result.rowcount > 0

    async def cancel_task(self, task_id: str, tenant_id: Optional[str] = None) -> bool:
        await self.ensure_table()
        from ahub.persistence import db_manager

        clauses = ["id = :id"]
        params: Dict[str, Any] = {"id": task_id, "updated_at": datetime.now()}
        if tenant_id and tenant_id != "*":
            clauses.append("tenant_id = :tenant_id")
            params["tenant_id"] = tenant_id

        sql = f"""
        UPDATE agent_scheduled_tasks
        SET status = 'cancelled', updated_at = :updated_at
        WHERE {' AND '.join(clauses)}
        """
        async with db_manager.engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return result.rowcount > 0

    async def delete_task(self, task_id: str, tenant_id: Optional[str] = None) -> bool:
        await self.ensure_table()
        from ahub.persistence import db_manager

        clauses = ["id = :id"]
        params: Dict[str, Any] = {"id": task_id}
        if tenant_id and tenant_id != "*":
            clauses.append("tenant_id = :tenant_id")
            params["tenant_id"] = tenant_id

        sql = f"DELETE FROM agent_scheduled_tasks WHERE {' AND '.join(clauses)}"
        async with db_manager.engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return result.rowcount > 0

    async def record_task_error(self, task_id: str, error: str) -> None:
        await self.ensure_table()
        from ahub.persistence import db_manager

        sql = """
        UPDATE agent_scheduled_tasks
        SET last_error = :last_error, updated_at = :updated_at
        WHERE id = :id
        """
        async with db_manager.engine.begin() as conn:
            await conn.execute(
                text(sql),
                {"id": task_id, "last_error": error, "updated_at": datetime.now()},
            )

    @staticmethod
    def _row_to_dict(row) -> Dict[str, Any]:
        data = dict(row)
        for field in ("created_at", "updated_at", "next_run_at", "last_run_at"):
            val = data.get(field)
            if isinstance(val, datetime):
                data[field] = val.isoformat()
            elif val is not None:
                data[field] = str(val)
        metadata_str = data.get("metadata_json")
        if isinstance(metadata_str, str):
            try:
                data["metadata"] = json.loads(metadata_str)
            except Exception:
                data["metadata"] = {}
        else:
            data["metadata"] = data.get("metadata_json") or {}
        return data


scheduled_task_store = ScheduledTaskStore()


class ScheduledTaskRunner:
    """Background engine that polls for due scheduled tasks and triggers agents."""

    def __init__(self, hub, tick_interval_seconds: float = 10.0):
        self.hub = hub
        self.tick_interval_seconds = tick_interval_seconds
        self._running = False
        self._loop_task: Optional[asyncio.Task] = None
        self._active_runs: set[str] = set()

    async def start(self) -> None:
        if self._running:
            return
        await scheduled_task_store.ensure_table()
        self._running = True
        self._loop_task = asyncio.create_task(self._run_loop())
        print(f"[ScheduledTasks] Service started (tick interval: {self.tick_interval_seconds}s)", flush=True)

    async def stop(self) -> None:
        self._running = False
        if self._loop_task:
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
            self._loop_task = None
        print("[ScheduledTasks] Service stopped", flush=True)

    async def _run_loop(self) -> None:
        while self._running:
            try:
                await self._tick()
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[ScheduledTasks] Error in tick loop: {e}", flush=True)
            await asyncio.sleep(self.tick_interval_seconds)

    async def _tick(self) -> None:
        now = datetime.now()
        due_tasks = await scheduled_task_store.get_due_tasks(now)
        for task in due_tasks:
            task_id = task["id"]
            if task_id in self._active_runs:
                continue
            self._active_runs.add(task_id)
            asyncio.create_task(self._process_task_safely(task, now))

    async def _process_task_safely(self, task: dict, now: datetime) -> None:
        task_id = task["id"]
        try:
            schedule_type = task["schedule_type"]
            schedule_expr = task["schedule_expr"]
            if schedule_type == "once":
                await scheduled_task_store.update_task_run(
                    task_id,
                    last_run_at=now,
                    next_run_at=None,
                    status="completed",
                )
            else:
                next_run = compute_next_run(schedule_type, schedule_expr, now)
                await scheduled_task_store.update_task_run(
                    task_id,
                    last_run_at=now,
                    next_run_at=next_run,
                    status="active",
                )

            await self.execute_task(task)
        except Exception as exc:
            print(f"[ScheduledTasks] Failed executing task {task_id} ({task.get('title')}): {exc}", flush=True)
            await scheduled_task_store.record_task_error(task_id, str(exc))
        finally:
            self._active_runs.discard(task_id)

    async def execute_task(self, task: dict) -> None:
        session_id = task["session_id"]
        agent_id = task["agent_id"]
        title = task["title"]
        prompt = task["prompt"]

        room = self.hub.get_room(session_id)
        if not room:
            from ahub.persistence import db_manager
            room_record = await db_manager.get_room(session_id)
            if room_record:
                room = self.hub.create_room(room_record["name"], room_id=session_id)
                room.owner_user_id = room_record.get("owner_user_id") or task.get("owner_user_id")
                from ahub.server import bridge
                room.add_agent(bridge)
            else:
                raise RuntimeError(f"Session {session_id} not found for scheduled task {task['id']}")

        agent = room.agents.get(agent_id) or self.hub.get_agent(agent_id)
        if not agent:
            raise RuntimeError(f"Agent {agent_id} not found for scheduled task {task['id']}")
        if not getattr(agent, "hub", None):
            agent.hub = self.hub
        if agent.id not in room.agents:
            room.add_agent(agent)

        from ahub.core import Message
        msg_id = str(uuid.uuid4())
        trigger_msg = Message(
            id=msg_id,
            sender_id="timer",
            session_id=room.id,
            type="chat",
            content=f"⏰ 【定时任务触发：{title}】",
            metadata={
                "scheduled_task": True,
                "task_id": task["id"],
                "task_name": title,
                "target_agent_id": agent.id,
                "agent_prompt": prompt,
                "senderName": "定时任务",
                "durable": True,
                "promptable": True,
                "ahub_channel": {
                    "kind": "system_event",
                    "durable": True,
                    "promptable": True,
                },
            },
        )
        print(f"[ScheduledTasks] Triggering task '{title}' for agent '{agent.id}' in session '{room.id}'", flush=True)
        await room.broadcast(trigger_msg)


scheduled_task_runner: Optional[ScheduledTaskRunner] = None


def init_scheduled_task_runner(hub) -> ScheduledTaskRunner:
    global scheduled_task_runner
    scheduled_task_runner = ScheduledTaskRunner(hub)
    return scheduled_task_runner


def get_scheduled_task_runner() -> Optional[ScheduledTaskRunner]:
    return scheduled_task_runner
