"""Agent-owned Heartbeat Tools: Watchlist & Self-Snooze with platform guardrails.

Turns Eden's heartbeat from a purely platform-controlled black box into a
first-class time/attention primitive that agents can use autonomously:
- `watch` / `list` / `done`: per-agent persistent watchlist injected into
  proactive heartbeat prompts so agents remember what to keep an eye on.
- `snooze`: lets an agent explicitly defer its next proactive check-in
  (e.g. "user is in deep focus for 48h"), clamped inside platform guardrails
  and persisted across restarts and next-day `__fresh__` switches.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import math
import os
import re
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy import text

from .scheduled_tasks import LOCAL_TENANT_ALIASES, tenant_matches

MAX_WATCHLIST_PER_AGENT = max(1, int(os.environ.get("AHUB_MAX_HEARTBEAT_WATCHLIST", "15")))
MIN_SNOOZE_HOURS = 1.0
MAX_SNOOZE_HOURS = 168.0  # 7 days


def _validate_finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} 必须是数字，不能是布尔值")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} 必须是有效数字") from exc
    if not math.isfinite(num):
        raise ValueError(f"{name} 必须是有限数字（不能是 NaN 或无穷大）")
    return num


def _normalize_topic(topic: str) -> str:
    return re.sub(r"\s+", " ", str(topic or "").strip()).lower()


def _parse_dt(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone().replace(tzinfo=None) if value.tzinfo is not None else value
    raw = str(value).strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo is not None else parsed
    except ValueError:
        return None


def _append_tenant_clause(clauses: List[str], params: Dict[str, Any], tenant_id: Optional[str]) -> None:
    if not tenant_id or tenant_id == "*":
        return
    if tenant_id in LOCAL_TENANT_ALIASES:
        clauses.append("tenant_id IN (:hb_tenant_0, :hb_tenant_1)")
        params["hb_tenant_0"] = LOCAL_TENANT_ALIASES[0]
        params["hb_tenant_1"] = LOCAL_TENANT_ALIASES[1]
    else:
        clauses.append("tenant_id = :hb_tenant")
        params["hb_tenant"] = tenant_id


class HeartbeatWatchlistStore:
    """Persistent per-agent watchlist and durable snooze records for proactive heartbeat."""

    def __init__(self) -> None:
        self._table_ensured = False
        self._ensure_lock: Optional[asyncio.Lock] = None
        self._write_lock: Optional[asyncio.Lock] = None

    def _get_ensure_lock(self) -> asyncio.Lock:
        if self._ensure_lock is None:
            self._ensure_lock = asyncio.Lock()
        return self._ensure_lock

    def _get_write_lock(self) -> asyncio.Lock:
        if self._write_lock is None:
            self._write_lock = asyncio.Lock()
        return self._write_lock

    async def ensure_table(self) -> None:
        if self._table_ensured:
            return
        async with self._get_ensure_lock():
            if self._table_ensured:
                return
            from ahub.persistence import db_manager

            ddl_watch = """
            CREATE TABLE IF NOT EXISTS agent_heartbeat_watchlist (
                id VARCHAR(64) PRIMARY KEY,
                tenant_id VARCHAR(64) NOT NULL DEFAULT 'local-default',
                agent_id VARCHAR(128) NOT NULL,
                session_id VARCHAR(128) NOT NULL DEFAULT '',
                topic VARCHAR(255) NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                status VARCHAR(32) NOT NULL DEFAULT 'active',
                expires_at DATETIME,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            );
            """
            ddl_snooze = """
            CREATE TABLE IF NOT EXISTS agent_heartbeat_snoozes (
                scope_key VARCHAR(255) PRIMARY KEY,
                tenant_id VARCHAR(64) NOT NULL DEFAULT 'local-default',
                agent_id VARCHAR(128) NOT NULL,
                session_id VARCHAR(128) NOT NULL DEFAULT '',
                snoozed_until DATETIME NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                updated_at DATETIME NOT NULL
            );
            """
            async with db_manager.engine.begin() as conn:
                await conn.execute(text(ddl_watch))
                await conn.execute(text(ddl_snooze))
                await conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_hb_watchlist_agent_status "
                        "ON agent_heartbeat_watchlist(agent_id, status);"
                    )
                )
                await conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_hb_snoozes_agent "
                        "ON agent_heartbeat_snoozes(agent_id, snoozed_until);"
                    )
                )
            self._table_ensured = True

    @staticmethod
    def _row_to_dict(row) -> Dict[str, Any]:
        data = dict(row)
        for field in ("expires_at", "created_at", "updated_at"):
            val = data.get(field)
            if isinstance(val, datetime):
                data[field] = val.isoformat()
            elif val is not None:
                data[field] = str(val)
        return data

    async def add_watch(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        topic: str,
        note: str = "",
        session_id: str = "",
        expires_in_hours: Optional[float] = None,
    ) -> Dict[str, Any]:
        await self.ensure_table()
        from ahub.persistence import db_manager

        clean_topic = str(topic or "").strip()
        if not clean_topic:
            raise ValueError("topic 不能为空")
        clean_agent = str(agent_id or "").strip()
        if not clean_agent:
            raise ValueError("agent_id 不能为空")

        now = datetime.now()
        expires_at: Optional[datetime] = None
        if expires_in_hours is not None:
            hrs = _validate_finite_number(expires_in_hours, "expires_in_hours")
            if hrs <= 0 or hrs > 24 * 90:
                raise ValueError("expires_in_hours 必须在 0 到 2160（90天）之间")
            expires_at = now + timedelta(hours=hrs)

        resolved_tenant = tenant_id or "local-default"
        norm_topic = _normalize_topic(clean_topic)

        async with self._get_write_lock():
            async with db_manager.engine.begin() as conn:
                await conn.execute(
                    text(
                        "UPDATE agent_heartbeat_watchlist SET status = 'expired', updated_at = :now "
                        "WHERE status = 'active' AND expires_at IS NOT NULL AND expires_at <= :now"
                    ),
                    {"now": now},
                )

                clauses = ["agent_id = :agent_id", "status = 'active'"]
                q_params: Dict[str, Any] = {"agent_id": clean_agent}
                _append_tenant_clause(clauses, q_params, resolved_tenant)
                res = await conn.execute(
                    text(
                        f"SELECT id, topic FROM agent_heartbeat_watchlist WHERE {' AND '.join(clauses)}"
                    ),
                    q_params,
                )
                active_rows = res.mappings().all()

                for row in active_rows:
                    if _normalize_topic(str(row.get("topic") or "")) == norm_topic:
                        item_id = str(row["id"])
                        await conn.execute(
                            text(
                                """
                                UPDATE agent_heartbeat_watchlist
                                SET topic = :topic,
                                    note = :note,
                                    session_id = COALESCE(NULLIF(:session_id, ''), session_id),
                                    expires_at = :expires_at,
                                    updated_at = :updated_at
                                WHERE id = :id
                                """
                            ),
                            {
                                "id": item_id,
                                "topic": clean_topic[:255],
                                "note": str(note or "").strip(),
                                "session_id": str(session_id or "").strip(),
                                "expires_at": expires_at,
                                "updated_at": now,
                            },
                        )
                        dedup = True
                        break
                else:
                    if len(active_rows) >= MAX_WATCHLIST_PER_AGENT:
                        raise ValueError(
                            f"该 Agent 当前关注清单已达上限（{MAX_WATCHLIST_PER_AGENT} 条），请先清理已完结的关注项"
                        )
                    item_id = f"hw_{uuid.uuid4().hex[:10]}"
                    await conn.execute(
                        text(
                            """
                            INSERT INTO agent_heartbeat_watchlist (
                                id, tenant_id, agent_id, session_id, topic, note,
                                status, expires_at, created_at, updated_at
                            ) VALUES (
                                :id, :tenant_id, :agent_id, :session_id, :topic, :note,
                                'active', :expires_at, :created_at, :updated_at
                            )
                            """
                        ),
                        {
                            "id": item_id,
                            "tenant_id": resolved_tenant,
                            "agent_id": clean_agent,
                            "session_id": str(session_id or "").strip(),
                            "topic": clean_topic[:255],
                            "note": str(note or "").strip(),
                            "expires_at": expires_at,
                            "created_at": now,
                            "updated_at": now,
                        },
                    )
                    dedup = False

        item = await self.get_item(item_id)
        if dedup and item is not None:
            item["deduplicated"] = True
        return item

    async def get_item(self, item_id: str) -> Optional[Dict[str, Any]]:
        await self.ensure_table()
        from ahub.persistence import db_manager

        async with db_manager.engine.connect() as conn:
            res = await conn.execute(
                text("SELECT * FROM agent_heartbeat_watchlist WHERE id = :id LIMIT 1"),
                {"id": item_id},
            )
            row = res.mappings().first()
            return self._row_to_dict(row) if row else None

    async def list_items(
        self,
        *,
        tenant_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        status: Optional[str] = "active",
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Read-only listing; filters expired rows in SQL without taking a write lock."""
        await self.ensure_table()
        from ahub.persistence import db_manager

        now = datetime.now()
        clauses: List[str] = []
        params: Dict[str, Any] = {"limit": max(1, min(int(limit), 200))}
        _append_tenant_clause(clauses, params, tenant_id)
        if agent_id:
            clauses.append("agent_id = :agent_id")
            params["agent_id"] = agent_id
        clean_status = str(status or "").strip().lower()
        if clean_status and clean_status != "all":
            clauses.append("status = :status")
            params["status"] = clean_status
            if clean_status == "active":
                clauses.append("(expires_at IS NULL OR expires_at > :now)")
                params["now"] = now
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM agent_heartbeat_watchlist {where} ORDER BY updated_at DESC LIMIT :limit"
        async with db_manager.engine.connect() as conn:
            res = await conn.execute(text(sql), params)
            return [self._row_to_dict(row) for row in res.mappings().all()]

    async def mark_done(self, item_id: str, *, tenant_id: Optional[str] = None) -> bool:
        await self.ensure_table()
        from ahub.persistence import db_manager

        existing = await self.get_item(item_id)
        if not existing or not tenant_matches(existing.get("tenant_id"), tenant_id):
            return False
        async with self._get_write_lock():
            async with db_manager.engine.begin() as conn:
                res = await conn.execute(
                    text(
                        "UPDATE agent_heartbeat_watchlist SET status = 'done', updated_at = :now WHERE id = :id"
                    ),
                    {"id": item_id, "now": datetime.now()},
                )
                return res.rowcount > 0

    async def record_snooze(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        session_id: str,
        snoozed_until: datetime,
        reason: str = "",
    ) -> None:
        await self.ensure_table()
        from ahub.persistence import db_manager

        now = datetime.now()
        resolved_tenant = tenant_id or "local-default"
        scope_key = f"{resolved_tenant}:{agent_id}"
        async with self._get_write_lock():
            async with db_manager.engine.begin() as conn:
                await conn.execute(
                    text(
                        """
                        INSERT INTO agent_heartbeat_snoozes (
                            scope_key, tenant_id, agent_id, session_id, snoozed_until, reason, updated_at
                        ) VALUES (
                            :scope_key, :tenant_id, :agent_id, :session_id, :snoozed_until, :reason, :updated_at
                        )
                        ON CONFLICT(scope_key) DO UPDATE SET
                            session_id = excluded.session_id,
                            snoozed_until = excluded.snoozed_until,
                            reason = excluded.reason,
                            updated_at = excluded.updated_at
                        """
                    ),
                    {
                        "scope_key": scope_key,
                        "tenant_id": resolved_tenant,
                        "agent_id": agent_id,
                        "session_id": session_id,
                        "snoozed_until": snoozed_until,
                        "reason": str(reason or "").strip(),
                        "updated_at": now,
                    },
                )

    async def get_active_snooze_until(
        self,
        *,
        agent_id: str,
        tenant_id: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> Optional[datetime]:
        await self.ensure_table()
        from ahub.persistence import db_manager

        current = now or datetime.now()
        clauses = ["agent_id = :agent_id", "snoozed_until > :now"]
        params: Dict[str, Any] = {"agent_id": agent_id, "now": current}
        _append_tenant_clause(clauses, params, tenant_id)
        sql = (
            f"SELECT snoozed_until FROM agent_heartbeat_snoozes "
            f"WHERE {' AND '.join(clauses)} ORDER BY snoozed_until DESC LIMIT 1"
        )
        async with db_manager.engine.connect() as conn:
            res = await conn.execute(text(sql), params)
            row = res.mappings().first()
            return _parse_dt(row["snoozed_until"]) if row else None

    async def format_for_prompt(
        self,
        *,
        agent_id: str,
        tenant_id: Optional[str] = None,
        limit: int = 10,
    ) -> str:
        items = await self.list_items(
            tenant_id=tenant_id,
            agent_id=agent_id,
            status="active",
            limit=limit,
        )
        if not items:
            return ""
        lines = []
        for it in items:
            note_part = f"（{it['note'][:120]}）" if it.get("note") else ""
            lines.append(f"- [{it['id']}] {it['topic']}{note_part}")
        return (
            "· 你自己登记的持续关注清单（Watchlist，本次心跳可核查；若某项已完结，可在返回 JSON 中附带 `\"done_watchlist_ids\": [\"<id>\"]` 自动核销）：\n"
            + "\n".join(lines)
        )


heartbeat_watchlist_store = HeartbeatWatchlistStore()


async def snooze_agent_heartbeat(
    *,
    agent_id: str,
    session_id: str,
    hours: float,
    reason: str = "",
    tenant_id: str = "local-default",
) -> Dict[str, Any]:
    """Defer an agent's next proactive heartbeat check-in within [1h, 168h].

    Updates durable snooze storage, both the room scope and next-day `__fresh__`
    scope in `agent_heartbeat_states`, and the live scheduler's in-memory cache.
    """
    clean_agent = str(agent_id or "").strip()
    clean_session = str(session_id or "").strip()
    if not clean_agent:
        raise ValueError("agent_id 不能为空")
    if not clean_session:
        raise ValueError("session_id 不能为空")

    hrs = _validate_finite_number(hours, "hours")
    if hrs < MIN_SNOOZE_HOURS or hrs > MAX_SNOOZE_HOURS:
        raise ValueError(f"休眠时长 hours 必须在 {int(MIN_SNOOZE_HOURS)} 到 {int(MAX_SNOOZE_HOURS)} 小时之间")

    now = datetime.now()
    next_due = now + timedelta(hours=hrs)
    resolved_tenant = str(tenant_id or "local-default").strip() or "local-default"

    # 1. Durable snooze record (survives restarts & prevents recalibration overwrite)
    await heartbeat_watchlist_store.record_snooze(
        tenant_id=resolved_tenant,
        agent_id=clean_agent,
        session_id=clean_session,
        snoozed_until=next_due,
        reason=reason,
    )

    # 2. Update both the current room scope and next-day __fresh__ scope
    fresh_room_id = f"__fresh__:{resolved_tenant}:{clean_agent}"
    from ahub.persistence import db_manager
    for target_room_id in (clean_session, fresh_room_id):
        await db_manager.upsert_agent_heartbeat_state(
            target_room_id,
            clean_agent,
            next_due_at=next_due,
            last_attempt_at=now,
        )

    # 3. Sync live ProactiveHeartbeatScheduler singleton cache
    try:
        from ahub import proactive_heartbeat as hb_mod

        sched = getattr(hb_mod, "proactive_heartbeat_scheduler", None)
        if sched is not None and hasattr(sched, "apply_snooze"):
            sched.apply_snooze(clean_session, clean_agent, next_due, now=now)
            sched.apply_snooze(fresh_room_id, clean_agent, next_due, now=now)
    except Exception:
        pass

    return {
        "success": True,
        "agent_id": clean_agent,
        "session_id": clean_session,
        "hours": hrs,
        "next_due_at": next_due.isoformat(),
        "reason": str(reason or "").strip(),
    }
