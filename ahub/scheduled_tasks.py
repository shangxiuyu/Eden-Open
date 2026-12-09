"""Eden Automation & Scheduled Tasks Engine.

Provides persistent scheduled tasks (Cron, Interval, Once) for both:
1. User / Agent prompt tasks (`task_kind="agent_prompt"`)
2. First-class background system handlers (`task_kind="system_handler"`, e.g. Tree Nightly Tidy-up)

Key desktop-grade reliability features (inspired by Orca's automation engine):
- Independent run history (`agent_scheduled_task_runs`) with full lifecycle tracking
- Zero-LLM precheck gate (`precheck_cmd`) to skip no-op runs at 0 token cost
- Per-task serialized execution lanes (no overlapping runs) + hard timeout cutoff
- Desktop sleep/wake settle gate (`WakeSettleGate`) to avoid firing inside macOS Dark Wake
- Misfire grace window (`catch_up_within_grace` / `skip` / `always_run`) & startup stranded-run reconciliation
- Delivery modes (`chat` / `silent` / `notify_on_change`) so background maintenance never pollutes chat rooms
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import logging
import os
import re
import signal
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional
import uuid

from sqlalchemy import text

logger = logging.getLogger(__name__)

VALID_DELIVERY_MODES = {"chat", "silent", "notify_on_change"}
VALID_MISFIRE_POLICIES = {"catch_up_within_grace", "skip", "always_run"}
VALID_TASK_KINDS = {"agent_prompt", "system_handler"}

DEFAULT_GRACE_SECONDS = 1800  # 30 minutes
DEFAULT_TIMEOUT_SECONDS = 600  # 10 minutes
DEFAULT_PRECHECK_TIMEOUT_SECONDS = 30
DEFAULT_WAKE_SETTLE_SECONDS = 20.0
DEFAULT_SLEEP_GAP_SECONDS = 60.0
MAX_ACTIVE_TASKS_PER_AGENT = max(1, int(os.environ.get("AHUB_MAX_ACTIVE_TASKS_PER_AGENT", "20")))
SILENT_OK_TOKENS = {"SILENT_OK", "HEARTBEAT_OK", "NOOP"}
LOCAL_TENANT_ALIASES = ("local", "local-default")


def tenant_matches(task_tenant_id: Optional[str], request_tenant_id: Optional[str]) -> bool:
    """Match tenant ownership, treating 'local' and 'local-default' as equivalent local aliases."""
    req = str(request_tenant_id or "").strip()
    if not req or req == "*":
        return True
    task_t = str(task_tenant_id or "").strip()
    if req in LOCAL_TENANT_ALIASES:
        return task_t in LOCAL_TENANT_ALIASES
    return task_t == req


def _append_tenant_clause(clauses: List[str], params: Dict[str, Any], tenant_id: Optional[str]) -> None:
    if not tenant_id or tenant_id == "*":
        return
    if tenant_id in LOCAL_TENANT_ALIASES:
        clauses.append("tenant_id IN (:tenant_local_0, :tenant_local_1)")
        params["tenant_local_0"] = LOCAL_TENANT_ALIASES[0]
        params["tenant_local_1"] = LOCAL_TENANT_ALIASES[1]
    else:
        clauses.append("tenant_id = :tenant_id")
        params["tenant_id"] = tenant_id


def is_silent_ok_reply(text: Optional[str]) -> bool:
    """Return True only when an agent explicitly returns a no-op silence marker (never for None)."""
    if text is None:
        return False
    raw = str(text).strip()
    if not raw:
        return False
    # Strip fenced markdown code blocks like ```text\nSILENT_OK\n```
    raw = re.sub(r"^```[a-zA-Z0-9_-]*\s*|\s*```$", "", raw).strip()
    cleaned = raw.strip("`*_\"'“”‘’()[]（）【】.。!！:：,，").strip()
    return cleaned.upper() in SILENT_OK_TOKENS


def _normalize_task_title(title: str) -> str:
    return re.sub(r"\s+", " ", str(title or "").strip()).lower()


def _build_recent_room_context(room, *, limit: int = 5, max_chars_per_msg: int = 240) -> str:
    """Extract a lightweight read-only snippet of recent room messages so isolated runs do not lose context."""
    from ahub.core import message_is_runtime_error

    history = getattr(room, "history", None) or []
    lines: List[str] = []
    for msg in reversed(history):
        if len(lines) >= limit:
            break
        if getattr(msg, "type", "chat") not in ("chat", "system"):
            continue
        if getattr(msg, "stream", None):
            continue
        if message_is_runtime_error(msg):
            continue
        meta = getattr(msg, "metadata", None) or {}
        if meta.get("scheduled_task") or meta.get("is_system_notice"):
            continue
        content = (getattr(msg, "content", "") or "").strip()
        if not content:
            continue
        sender = (
            getattr(msg, "sender_name", None)
            or meta.get("senderName")
            or getattr(msg, "sender_id", "unknown")
        )
        snippet = content.replace("\n", " ")[:max_chars_per_msg]
        lines.append(f"- {sender}: {snippet}")
    if not lines:
        return ""
    lines.reverse()
    return "<recent_room_context readonly=\"true\">\n" + "\n".join(lines) + "\n</recent_room_context>"

TaskHandler = Callable[[Dict[str, Any], str, Any], Awaitable[Dict[str, Any]]]
TaskShouldRun = Callable[[Dict[str, Any]], bool]
_TASK_HANDLERS: Dict[str, TaskHandler] = {}
_TASK_SHOULD_RUN: Dict[str, TaskShouldRun] = {}


def register_task_handler(
    name: str,
    handler: TaskHandler,
    *,
    should_run: Optional[TaskShouldRun] = None,
) -> None:
    """Register a first-class async handler for `task_kind='system_handler'`."""
    clean = str(name or "").strip()
    if not clean:
        raise ValueError("Handler name cannot be empty")
    _TASK_HANDLERS[clean] = handler
    if should_run is not None:
        _TASK_SHOULD_RUN[clean] = should_run
    else:
        _TASK_SHOULD_RUN.pop(clean, None)


def get_task_handler(name: str) -> Optional[TaskHandler]:
    return _TASK_HANDLERS.get(str(name or "").strip())


def get_task_should_run(name: str) -> Optional[TaskShouldRun]:
    return _TASK_SHOULD_RUN.get(str(name or "").strip())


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


_CRON_ALIASES = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}


def _parse_cron_field(field: str, min_val: int, max_val: int, *, is_dow: bool = False) -> set[int]:
    values: set[int] = set()
    for part in field.split(","):
        part = part.strip()
        if not part:
            raise ValueError(f"Empty cron field segment in '{field}'")
        has_step = "/" in part
        step = 1
        if has_step:
            base, step_str = part.split("/", 1)
            step = int(step_str)
            if step <= 0:
                raise ValueError(f"Invalid step '{step_str}'")
        else:
            base = part

        if base == "*":
            start, end = min_val, max_val
        elif "-" in base:
            s_str, e_str = base.split("-", 1)
            start, end = int(s_str), int(e_str)
            if is_dow and start == 7 and end == 7:
                start = end = 0
            elif start > end:
                raise ValueError(f"Range start {start} > end {end} in '{field}'")
        else:
            val = int(base)
            if is_dow and val == 7:
                val = 0
            start = val
            end = max_val if has_step else val

        if start > end:
            raise ValueError(f"Invalid range {start}-{end} in '{field}'")
        for v in range(start, end + 1, step):
            norm = 0 if (is_dow and v == 7) else v
            if norm < min_val or norm > max_val:
                raise ValueError(f"Value {v} out of bounds [{min_val}, {max_val}]")
            values.add(norm)
    if not values:
        raise ValueError(f"No values parsed from cron field '{field}'")
    return values


def _compute_next_cron_fallback(expr: str, base_time: datetime) -> datetime:
    """Zero-dependency 5-field cron evaluator fallback when croniter is unavailable."""
    resolved = _CRON_ALIASES.get(expr.lower(), expr)
    parts = resolved.split()
    if len(parts) != 5:
        raise ValueError(f"Cron expression must have 5 fields: '{expr}'")
    minutes = _parse_cron_field(parts[0], 0, 59)
    hours = _parse_cron_field(parts[1], 0, 23)
    doms = _parse_cron_field(parts[2], 1, 31)
    months = _parse_cron_field(parts[3], 1, 12)
    dows = _parse_cron_field(parts[4], 0, 6, is_dow=True)
    dom_wild = parts[2] == "*"
    dow_wild = parts[4] == "*"

    candidate = base_time.replace(second=0, microsecond=0) + timedelta(minutes=1)
    limit = candidate + timedelta(days=366 * 4)
    while candidate < limit:
        if candidate.month not in months:
            if candidate.month == 12:
                candidate = candidate.replace(year=candidate.year + 1, month=1, day=1, hour=0, minute=0)
            else:
                candidate = candidate.replace(month=candidate.month + 1, day=1, hour=0, minute=0)
            continue
        # Python weekday(): Mon=0..Sun=6 -> cron dow: Sun=0, Mon=1..Sat=6
        cron_dow = (candidate.weekday() + 1) % 7
        dom_ok = candidate.day in doms
        dow_ok = cron_dow in dows
        day_ok = (dom_ok and dow_ok) if (dom_wild or dow_wild) else (dom_ok or dow_ok)
        if not day_ok:
            candidate = (candidate + timedelta(days=1)).replace(hour=0, minute=0)
            continue
        if candidate.hour not in hours:
            candidate = (candidate + timedelta(hours=1)).replace(minute=0)
            continue
        if candidate.minute in minutes:
            return candidate
        candidate += timedelta(minutes=1)
    raise ValueError(f"No upcoming occurrence found for cron '{expr}'")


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
        except ImportError:
            try:
                return _compute_next_cron_fallback(schedule_expr, base_time)
            except Exception as exc:
                raise ValueError(f"无效的 cron 表达式 '{schedule_expr}': {exc}") from exc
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


def _parse_datetime(value: Any) -> Optional[datetime]:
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
        try:
            return datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None


@dataclass
class PrecheckResult:
    passed: bool
    exit_code: Optional[int]
    summary: str
    duration_ms: int


async def run_precheck_command(
    command: str,
    *,
    timeout_seconds: int = DEFAULT_PRECHECK_TIMEOUT_SECONDS,
    cwd: Optional[str] = None,
) -> PrecheckResult:
    """Run a lightweight shell command before waking an LLM/Agent.

    Exit code 0 means proceed; non-zero or timeout means skip (0 token cost).
    """
    started = time.monotonic()
    proc: Optional[asyncio.subprocess.Process] = None
    try:
        proc = await asyncio.create_subprocess_shell(
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            start_new_session=(os.name != "nt"),
        )
        stdout_b, stderr_b = await asyncio.wait_for(
            proc.communicate(),
            timeout=max(1, int(timeout_seconds)),
        )
        duration_ms = int((time.monotonic() - started) * 1000)
        stdout = (stdout_b or b"").decode("utf-8", errors="replace").strip()
        stderr = (stderr_b or b"").decode("utf-8", errors="replace").strip()
        output = (stdout or stderr)[:400]
        passed = proc.returncode == 0
        summary = output or ("precheck passed" if passed else f"precheck exited with {proc.returncode}")
        return PrecheckResult(
            passed=passed,
            exit_code=proc.returncode,
            summary=summary,
            duration_ms=duration_ms,
        )
    except asyncio.TimeoutError:
        duration_ms = int((time.monotonic() - started) * 1000)
        if proc is not None and proc.pid:
            try:
                if os.name != "nt":
                    os.killpg(proc.pid, signal.SIGTERM)
                else:
                    proc.kill()
            except OSError:
                try:
                    proc.kill()
                except OSError:
                    pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                try:
                    if os.name != "nt":
                        os.killpg(proc.pid, signal.SIGKILL)
                    else:
                        proc.kill()
                except OSError:
                    pass
                try:
                    await asyncio.wait_for(proc.wait(), timeout=1.0)
                except Exception:
                    pass
        return PrecheckResult(
            passed=False,
            exit_code=None,
            summary=f"precheck timed out after {timeout_seconds}s",
            duration_ms=duration_ms,
        )
    except Exception as exc:
        duration_ms = int((time.monotonic() - started) * 1000)
        return PrecheckResult(
            passed=False,
            exit_code=None,
            summary=f"precheck error: {exc}",
            duration_ms=duration_ms,
        )


class WakeSettleGate:
    """Detects desktop sleep/wake transitions via wall-vs-monotonic clock drift.

    When a laptop wakes briefly for macOS Dark Wake / Power Nap, the wall clock
    jumps ahead of the monotonic clock. Holding scheduled dispatches for a short
    settle window prevents launching agents right before the machine sleeps again
    or while Wi-Fi is still reconnecting.
    """

    def __init__(
        self,
        *,
        settle_seconds: float = DEFAULT_WAKE_SETTLE_SECONDS,
        sleep_gap_seconds: float = DEFAULT_SLEEP_GAP_SECONDS,
        wall_clock: Callable[[], float] = time.time,
        mono_clock: Callable[[], float] = time.monotonic,
    ):
        self.settle_seconds = max(0.0, float(settle_seconds))
        self.sleep_gap_seconds = max(1.0, float(sleep_gap_seconds))
        self._wall_clock = wall_clock
        self._mono_clock = mono_clock
        self._last_wall: Optional[float] = None
        self._last_mono: Optional[float] = None
        self._wake_detected_mono: Optional[float] = None

    def admits(self) -> bool:
        now_wall = self._wall_clock()
        now_mono = self._mono_clock()

        if self._last_wall is not None and self._last_mono is not None:
            wall_delta = now_wall - self._last_wall
            mono_delta = now_mono - self._last_mono
            if (wall_delta - mono_delta) >= self.sleep_gap_seconds:
                self._wake_detected_mono = now_mono
                logger.info(
                    "[ScheduledTasks] Detected host wake (sleep gap %.1fs); settling for %.0fs",
                    wall_delta - mono_delta,
                    self.settle_seconds,
                )

        self._last_wall = now_wall
        self._last_mono = now_mono

        if self._wake_detected_mono is None:
            return True
        if (now_mono - self._wake_detected_mono) >= self.settle_seconds:
            self._wake_detected_mono = None
            return True
        return False


class ScheduledTaskStore:
    """Persistent storage for scheduled tasks and their execution runs."""

    def __init__(self):
        self._table_ensured = False
        self._ensure_lock: Optional[asyncio.Lock] = None
        self._create_lock: Optional[asyncio.Lock] = None

    def _get_ensure_lock(self) -> asyncio.Lock:
        if self._ensure_lock is None:
            self._ensure_lock = asyncio.Lock()
        return self._ensure_lock

    def _get_create_lock(self) -> asyncio.Lock:
        if self._create_lock is None:
            self._create_lock = asyncio.Lock()
        return self._create_lock

    async def ensure_table(self) -> None:
        if self._table_ensured:
            return
        async with self._get_ensure_lock():
            if self._table_ensured:
                return
            await self._ensure_table_unlocked()

    async def _ensure_table_unlocked(self) -> None:
        from ahub.persistence import db_manager

        create_tasks_sql = """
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
            task_kind VARCHAR(32) NOT NULL DEFAULT 'agent_prompt',
            handler_name VARCHAR(128),
            delivery_mode VARCHAR(32) NOT NULL DEFAULT 'chat',
            precheck_cmd TEXT,
            misfire_policy VARCHAR(32) NOT NULL DEFAULT 'catch_up_within_grace',
            grace_seconds INTEGER NOT NULL DEFAULT 1800,
            timeout_seconds INTEGER NOT NULL DEFAULT 600,
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL
        );
        """

        create_runs_sql = """
        CREATE TABLE IF NOT EXISTS agent_scheduled_task_runs (
            id VARCHAR(64) PRIMARY KEY,
            task_id VARCHAR(64) NOT NULL,
            trigger VARCHAR(32) NOT NULL DEFAULT 'scheduled',
            status VARCHAR(32) NOT NULL DEFAULT 'pending',
            scheduled_for DATETIME,
            started_at DATETIME,
            ended_at DATETIME,
            duration_ms INTEGER,
            summary TEXT,
            precheck_summary TEXT,
            changed_paths_json TEXT DEFAULT '[]',
            commit_sha VARCHAR(64),
            billed_tokens INTEGER DEFAULT 0,
            error TEXT,
            metadata_json TEXT DEFAULT '{}',
            created_at DATETIME NOT NULL
        );
        """

        migration_columns = [
            ("task_kind", "VARCHAR(32) NOT NULL DEFAULT 'agent_prompt'"),
            ("handler_name", "VARCHAR(128)"),
            ("delivery_mode", "VARCHAR(32) NOT NULL DEFAULT 'chat'"),
            ("precheck_cmd", "TEXT"),
            ("misfire_policy", "VARCHAR(32) NOT NULL DEFAULT 'catch_up_within_grace'"),
            ("grace_seconds", f"INTEGER NOT NULL DEFAULT {DEFAULT_GRACE_SECONDS}"),
            ("timeout_seconds", f"INTEGER NOT NULL DEFAULT {DEFAULT_TIMEOUT_SECONDS}"),
        ]

        async with db_manager.engine.begin() as conn:
            await conn.execute(text(create_tasks_sql))
            await conn.execute(text(create_runs_sql))

            # Idempotent schema upgrade for existing databases
            existing_cols: set[str] = set()
            try:
                res = await conn.execute(text("PRAGMA table_info(agent_scheduled_tasks);"))
                existing_cols = {str(row[1]) for row in res.fetchall()}
            except Exception:
                existing_cols = set()

            for col_name, col_def in migration_columns:
                if existing_cols and col_name in existing_cols:
                    continue
                try:
                    await conn.execute(
                        text(f"ALTER TABLE agent_scheduled_tasks ADD COLUMN {col_name} {col_def};")
                    )
                except Exception as exc:
                    msg = str(exc).lower()
                    if "duplicate column" not in msg and "already exists" not in msg:
                        raise

            for idx_sql in (
                "CREATE INDEX IF NOT EXISTS ix_agent_scheduled_tasks_tenant ON agent_scheduled_tasks(tenant_id);",
                "CREATE INDEX IF NOT EXISTS ix_agent_scheduled_tasks_due ON agent_scheduled_tasks(status, next_run_at);",
                "CREATE INDEX IF NOT EXISTS ix_agent_scheduled_tasks_session ON agent_scheduled_tasks(session_id);",
                "CREATE INDEX IF NOT EXISTS ix_agent_scheduled_task_runs_task ON agent_scheduled_task_runs(task_id, created_at);",
                "CREATE INDEX IF NOT EXISTS ix_agent_scheduled_task_runs_status ON agent_scheduled_task_runs(status);",
            ):
                try:
                    await conn.execute(text(idx_sql))
                except Exception as exc:
                    logger.debug("Index creation skipped: %s", exc)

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
        *,
        task_id: Optional[str] = None,
        task_kind: str = "agent_prompt",
        handler_name: Optional[str] = None,
        delivery_mode: str = "chat",
        precheck_cmd: Optional[str] = None,
        misfire_policy: str = "catch_up_within_grace",
        grace_seconds: int = DEFAULT_GRACE_SECONDS,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        status: str = "active",
    ) -> Dict[str, Any]:
        await self.ensure_table()
        from ahub.persistence import db_manager

        schedule_type = schedule_type.lower()
        task_kind = task_kind if task_kind in VALID_TASK_KINDS else "agent_prompt"
        delivery_mode = delivery_mode if delivery_mode in VALID_DELIVERY_MODES else "chat"
        misfire_policy = misfire_policy if misfire_policy in VALID_MISFIRE_POLICIES else "catch_up_within_grace"
        grace_seconds = max(0, int(grace_seconds))
        timeout_seconds = max(1, int(timeout_seconds))

        now = datetime.now()
        next_run = compute_next_run(schedule_type, schedule_expr, now) if status == "active" else None
        resolved_tenant = tenant_id or "local"

        async with self._get_create_lock():
            async with db_manager.engine.begin() as conn:
                # Guardrails for active agent_prompt tasks: deduplicate identical tasks in the same room
                # and enforce a per-agent cap atomically inside one transaction.
                if task_kind == "agent_prompt" and status == "active":
                    norm_title = _normalize_task_title(title)
                    clauses = [
                        "agent_id = :agent_id",
                        "status = 'active'",
                        "(task_kind = 'agent_prompt' OR task_kind IS NULL)",
                    ]
                    q_params: Dict[str, Any] = {"agent_id": agent_id}
                    _append_tenant_clause(clauses, q_params, resolved_tenant)
                    res = await conn.execute(
                        text(
                            f"""
                            SELECT id, title, session_id, schedule_type, schedule_expr
                            FROM agent_scheduled_tasks
                            WHERE {' AND '.join(clauses)}
                            """
                        ),
                        q_params,
                    )
                    active_rows = res.mappings().all()

                    for row in active_rows:
                        if (
                            str(row.get("session_id") or "") == str(session_id or "")
                            and _normalize_task_title(str(row.get("title") or "")) == norm_title
                            and str(row.get("schedule_type") or "").lower() == schedule_type
                            and str(row.get("schedule_expr") or "").strip() == str(schedule_expr or "").strip()
                        ):
                            dup_id = str(row["id"])
                            await conn.execute(
                                text(
                                    """
                                    UPDATE agent_scheduled_tasks
                                    SET prompt = :prompt,
                                        delivery_mode = :delivery_mode,
                                        misfire_policy = :misfire_policy,
                                        grace_seconds = :grace_seconds,
                                        timeout_seconds = :timeout_seconds,
                                        metadata_json = :metadata_json,
                                        next_run_at = :next_run_at,
                                        updated_at = :updated_at
                                    WHERE id = :id
                                    """
                                ),
                                {
                                    "id": dup_id,
                                    "prompt": prompt,
                                    "delivery_mode": delivery_mode,
                                    "misfire_policy": misfire_policy,
                                    "grace_seconds": grace_seconds,
                                    "timeout_seconds": timeout_seconds,
                                    "metadata_json": json.dumps(metadata or {}, ensure_ascii=False),
                                    "next_run_at": next_run,
                                    "updated_at": now,
                                },
                            )
                            resolved_id = dup_id
                            deduplicated = True
                            break
                    else:
                        if len(active_rows) >= MAX_ACTIVE_TASKS_PER_AGENT:
                            raise ValueError(
                                f"该 Agent 当前生效的定时任务已达上限（{MAX_ACTIVE_TASKS_PER_AGENT} 条），请先取消不需要的任务"
                            )
                        resolved_id = task_id or f"task_{uuid.uuid4().hex[:12]}"
                        deduplicated = False
                else:
                    resolved_id = task_id or f"task_{uuid.uuid4().hex[:12]}"
                    deduplicated = False

                if not deduplicated:
                    insert_sql = """
                    INSERT INTO agent_scheduled_tasks (
                        id, tenant_id, owner_user_id, agent_id, session_id,
                        title, prompt, schedule_type, schedule_expr,
                        next_run_at, last_run_at, status, last_error, metadata_json,
                        task_kind, handler_name, delivery_mode, precheck_cmd,
                        misfire_policy, grace_seconds, timeout_seconds,
                        created_at, updated_at
                    ) VALUES (
                        :id, :tenant_id, :owner_user_id, :agent_id, :session_id,
                        :title, :prompt, :schedule_type, :schedule_expr,
                        :next_run_at, NULL, :status, NULL, :metadata_json,
                        :task_kind, :handler_name, :delivery_mode, :precheck_cmd,
                        :misfire_policy, :grace_seconds, :timeout_seconds,
                        :created_at, :updated_at
                    );
                    """
                    params = {
                        "id": resolved_id,
                        "tenant_id": resolved_tenant,
                        "owner_user_id": owner_user_id or "WebUser",
                        "agent_id": agent_id,
                        "session_id": session_id,
                        "title": title,
                        "prompt": prompt,
                        "schedule_type": schedule_type,
                        "schedule_expr": schedule_expr,
                        "next_run_at": next_run,
                        "status": status,
                        "metadata_json": json.dumps(metadata or {}, ensure_ascii=False),
                        "task_kind": task_kind,
                        "handler_name": handler_name,
                        "delivery_mode": delivery_mode,
                        "precheck_cmd": precheck_cmd,
                        "misfire_policy": misfire_policy,
                        "grace_seconds": grace_seconds,
                        "timeout_seconds": timeout_seconds,
                        "created_at": now,
                        "updated_at": now,
                    }
                    await conn.execute(text(insert_sql), params)

        result_task = await self.get_task(resolved_id)
        if deduplicated and result_task is not None:
            result_task["deduplicated"] = True
        return result_task

    async def upsert_system_task(
        self,
        *,
        task_id: str,
        title: str,
        handler_name: str,
        schedule_expr: str,
        schedule_type: str = "cron",
        enabled: bool = True,
        agent_id: str = "eden",
        session_id: str = "",
        prompt: str = "",
        delivery_mode: str = "silent",
        precheck_cmd: Optional[str] = None,
        misfire_policy: str = "catch_up_within_grace",
        grace_seconds: int = 43200,
        timeout_seconds: int = 600,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Idempotently register or update a built-in system scheduled task."""
        await self.ensure_table()
        existing = await self.get_task(task_id)
        desired_status = "active" if enabled else "paused"
        resolved_type = str(schedule_type or "cron").strip().lower()

        if not existing:
            return await self.create_task(
                tenant_id="local-default",
                owner_user_id="system",
                agent_id=agent_id,
                session_id=session_id,
                title=title,
                prompt=prompt,
                schedule_type=resolved_type,
                schedule_expr=schedule_expr,
                metadata=metadata,
                task_id=task_id,
                task_kind="system_handler",
                handler_name=handler_name,
                delivery_mode=delivery_mode,
                precheck_cmd=precheck_cmd,
                misfire_policy=misfire_policy,
                grace_seconds=grace_seconds,
                timeout_seconds=timeout_seconds,
                status=desired_status,
            )

        from ahub.persistence import db_manager

        now = datetime.now()
        schedule_changed = (
            existing.get("schedule_expr") != schedule_expr
            or existing.get("schedule_type") != resolved_type
        )
        re_enabled = existing.get("status") != "active" and desired_status == "active"
        next_run_at = _parse_datetime(existing.get("next_run_at"))
        if desired_status != "active":
            next_run_at = None
        elif schedule_changed or re_enabled or next_run_at is None:
            next_run_at = compute_next_run(resolved_type, schedule_expr, now)

        sql = """
        UPDATE agent_scheduled_tasks
        SET title = :title,
            agent_id = :agent_id,
            session_id = :session_id,
            prompt = :prompt,
            handler_name = :handler_name,
            schedule_type = :schedule_type,
            schedule_expr = :schedule_expr,
            status = :status,
            next_run_at = :next_run_at,
            delivery_mode = :delivery_mode,
            precheck_cmd = :precheck_cmd,
            misfire_policy = :misfire_policy,
            grace_seconds = :grace_seconds,
            timeout_seconds = :timeout_seconds,
            metadata_json = :metadata_json,
            updated_at = :updated_at
        WHERE id = :id
        """
        async with db_manager.engine.begin() as conn:
            await conn.execute(
                text(sql),
                {
                    "id": task_id,
                    "title": title,
                    "agent_id": agent_id,
                    "session_id": session_id,
                    "prompt": prompt,
                    "handler_name": handler_name,
                    "schedule_type": resolved_type,
                    "schedule_expr": schedule_expr,
                    "status": desired_status,
                    "next_run_at": next_run_at,
                    "delivery_mode": delivery_mode,
                    "precheck_cmd": precheck_cmd,
                    "misfire_policy": misfire_policy,
                    "grace_seconds": max(0, int(grace_seconds)),
                    "timeout_seconds": max(1, int(timeout_seconds)),
                    "metadata_json": json.dumps(metadata or existing.get("metadata") or {}, ensure_ascii=False),
                    "updated_at": now,
                },
            )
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
        task_kind: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        await self.ensure_table()
        from ahub.persistence import db_manager

        clauses = []
        params: Dict[str, Any] = {"limit": limit}

        _append_tenant_clause(clauses, params, tenant_id)
        if session_id:
            clauses.append("session_id = :session_id")
            params["session_id"] = session_id
        if agent_id:
            clauses.append("agent_id = :agent_id")
            params["agent_id"] = agent_id
        if status:
            clauses.append("status = :status")
            params["status"] = status
        if task_kind:
            clauses.append("task_kind = :task_kind")
            params["task_kind"] = task_kind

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
        last_run_at: Optional[datetime],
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
        _append_tenant_clause(clauses, params, tenant_id)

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
        _append_tenant_clause(clauses, params, tenant_id)

        sql = f"DELETE FROM agent_scheduled_tasks WHERE {' AND '.join(clauses)}"
        async with db_manager.engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            if result.rowcount > 0:
                await conn.execute(
                    text("DELETE FROM agent_scheduled_task_runs WHERE task_id = :id"),
                    {"id": task_id},
                )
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

    # --- Run history CRUD -----------------------------------------------------

    async def create_run(
        self,
        *,
        task_id: str,
        trigger: str = "scheduled",
        status: str = "running",
        scheduled_for: Optional[datetime] = None,
        started_at: Optional[datetime] = None,
        summary: Optional[str] = None,
        error: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        await self.ensure_table()
        from ahub.persistence import db_manager

        now = datetime.now()
        rid = run_id or f"run_{uuid.uuid4().hex[:12]}"
        ended_at = now if status in {"completed", "skipped", "failed", "timed_out", "stranded"} else None
        sql = """
        INSERT INTO agent_scheduled_task_runs (
            id, task_id, trigger, status, scheduled_for, started_at, ended_at,
            duration_ms, summary, precheck_summary, changed_paths_json,
            commit_sha, billed_tokens, error, metadata_json, created_at
        ) VALUES (
            :id, :task_id, :trigger, :status, :scheduled_for, :started_at, :ended_at,
            :duration_ms, :summary, NULL, '[]', NULL, 0, :error, '{}', :created_at
        );
        """
        async with db_manager.engine.begin() as conn:
            await conn.execute(
                text(sql),
                {
                    "id": rid,
                    "task_id": task_id,
                    "trigger": trigger,
                    "status": status,
                    "scheduled_for": scheduled_for,
                    "started_at": started_at or now,
                    "ended_at": ended_at,
                    "duration_ms": 0 if ended_at else None,
                    "summary": summary,
                    "error": error,
                    "created_at": now,
                },
            )
        return await self.get_run(rid)

    async def finish_run(
        self,
        run_id: str,
        *,
        status: str,
        summary: Optional[str] = None,
        precheck_summary: Optional[str] = None,
        changed_paths: Optional[List[str]] = None,
        commit_sha: Optional[str] = None,
        billed_tokens: int = 0,
        error: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        duration_ms: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        await self.ensure_table()
        from ahub.persistence import db_manager

        ended_at = datetime.now()
        existing = await self.get_run(run_id)
        if duration_ms is None and existing:
            started_dt = _parse_datetime(existing.get("started_at"))
            if started_dt:
                duration_ms = max(0, int((ended_at - started_dt).total_seconds() * 1000))

        sql = """
        UPDATE agent_scheduled_task_runs
        SET status = :status,
            ended_at = :ended_at,
            duration_ms = :duration_ms,
            summary = :summary,
            precheck_summary = COALESCE(:precheck_summary, precheck_summary),
            changed_paths_json = :changed_paths_json,
            commit_sha = :commit_sha,
            billed_tokens = :billed_tokens,
            error = :error,
            metadata_json = :metadata_json
        WHERE id = :id
        """
        async with db_manager.engine.begin() as conn:
            await conn.execute(
                text(sql),
                {
                    "id": run_id,
                    "status": status,
                    "ended_at": ended_at,
                    "duration_ms": duration_ms,
                    "summary": summary,
                    "precheck_summary": precheck_summary,
                    "changed_paths_json": json.dumps(list(changed_paths or []), ensure_ascii=False),
                    "commit_sha": commit_sha,
                    "billed_tokens": int(billed_tokens or 0),
                    "error": error,
                    "metadata_json": json.dumps(metadata or {}, ensure_ascii=False),
                },
            )
        return await self.get_run(run_id)

    async def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        await self.ensure_table()
        from ahub.persistence import db_manager

        async with db_manager.engine.connect() as conn:
            res = await conn.execute(
                text("SELECT * FROM agent_scheduled_task_runs WHERE id = :id LIMIT 1"),
                {"id": run_id},
            )
            row = res.mappings().first()
            return self._run_row_to_dict(row) if row else None

    async def list_runs(
        self,
        task_id: Optional[str] = None,
        *,
        status: Optional[str] = None,
        limit: int = 30,
    ) -> List[Dict[str, Any]]:
        await self.ensure_table()
        from ahub.persistence import db_manager

        clauses: List[str] = []
        params: Dict[str, Any] = {"limit": max(1, min(int(limit), 200))}
        if task_id:
            clauses.append("task_id = :task_id")
            params["task_id"] = task_id
        if status:
            clauses.append("status = :status")
            params["status"] = status
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM agent_scheduled_task_runs {where} ORDER BY created_at DESC LIMIT :limit"
        async with db_manager.engine.connect() as conn:
            res = await conn.execute(text(sql), params)
            return [self._run_row_to_dict(row) for row in res.mappings().all()]

    async def reconcile_stranded_runs(self) -> int:
        """Mark any leftover pending/running rows from a previous crash as stranded."""
        await self.ensure_table()
        from ahub.persistence import db_manager

        now = datetime.now()
        sql = """
        UPDATE agent_scheduled_task_runs
        SET status = 'stranded',
            ended_at = :ended_at,
            error = COALESCE(error, '进程重启导致上次运行中断')
        WHERE status IN ('pending', 'running')
        """
        async with db_manager.engine.begin() as conn:
            res = await conn.execute(text(sql), {"ended_at": now})
            return int(res.rowcount or 0)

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
        data.setdefault("task_kind", "agent_prompt")
        data.setdefault("delivery_mode", "chat")
        data.setdefault("misfire_policy", "catch_up_within_grace")
        data.setdefault("grace_seconds", DEFAULT_GRACE_SECONDS)
        data.setdefault("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
        return data

    @staticmethod
    def _run_row_to_dict(row) -> Dict[str, Any]:
        data = dict(row)
        for field in ("scheduled_for", "started_at", "ended_at", "created_at"):
            val = data.get(field)
            if isinstance(val, datetime):
                data[field] = val.isoformat()
            elif val is not None:
                data[field] = str(val)
        for json_field, out_key, default in (
            ("changed_paths_json", "changed_paths", []),
            ("metadata_json", "metadata", {}),
        ):
            raw = data.get(json_field)
            if isinstance(raw, str):
                try:
                    data[out_key] = json.loads(raw)
                except Exception:
                    data[out_key] = default
            else:
                data[out_key] = raw if raw is not None else default
        return data


scheduled_task_store = ScheduledTaskStore()


class ScheduledTaskRunner:
    """Background engine that polls due tasks with wake-settle, grace, precheck, and per-task lanes."""

    def __init__(
        self,
        hub,
        tick_interval_seconds: float = 10.0,
        *,
        wake_gate: Optional[WakeSettleGate] = None,
    ):
        self.hub = hub
        self.tick_interval_seconds = tick_interval_seconds
        self.wake_gate = wake_gate or WakeSettleGate()
        self._running = False
        self._loop_task: Optional[asyncio.Task] = None
        self._active_run_counts: Dict[str, int] = {}
        self._task_locks: Dict[str, asyncio.Lock] = {}

    def _lane_lock(self, task_id: str) -> asyncio.Lock:
        lock = self._task_locks.get(task_id)
        if lock is None:
            lock = asyncio.Lock()
            self._task_locks[task_id] = lock
        return lock

    def _mark_active(self, task_id: str) -> None:
        self._active_run_counts[task_id] = self._active_run_counts.get(task_id, 0) + 1

    def _unmark_active(self, task_id: str) -> None:
        remaining = self._active_run_counts.get(task_id, 0) - 1
        if remaining <= 0:
            self._active_run_counts.pop(task_id, None)
        else:
            self._active_run_counts[task_id] = remaining

    def is_task_running(self, task_id: str) -> bool:
        lock = self._task_locks.get(task_id)
        return self._active_run_counts.get(task_id, 0) > 0 or bool(lock and lock.locked())

    async def start(self) -> None:
        if self._running:
            return
        await scheduled_task_store.ensure_table()
        stranded = await scheduled_task_store.reconcile_stranded_runs()
        if stranded:
            print(f"[ScheduledTasks] Reconciled {stranded} stranded run(s) from previous session", flush=True)

        # Register built-in first-class system tasks (e.g. Tree Nightly Tidy-up)
        await self._bootstrap_system_tasks()

        self._running = True
        self._loop_task = asyncio.create_task(self._run_loop())
        print(f"[ScheduledTasks] Service started (tick interval: {self.tick_interval_seconds}s)", flush=True)

    async def _bootstrap_system_tasks(self) -> None:
        try:
            from ahub.tree_tidy import register_tree_tidy_task

            await register_tree_tidy_task()
        except Exception as exc:
            logger.warning("[ScheduledTasks] Failed to bootstrap Tree Nightly Tidy task: %s", exc)
        try:
            from ahub.tree_daily import register_tree_daily_task

            await register_tree_daily_task()
        except Exception as exc:
            logger.warning("[ScheduledTasks] Failed to bootstrap Tree Daily Report task: %s", exc)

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
            except Exception as exc:
                print(f"[ScheduledTasks] Error in tick loop: {exc}", flush=True)
            await asyncio.sleep(self.tick_interval_seconds)

    async def _tick(self, *, now: Optional[datetime] = None) -> None:
        if not self.wake_gate.admits():
            return
        current = now or datetime.now()
        due_tasks = await scheduled_task_store.get_due_tasks(current)
        for task in due_tasks:
            task_id = task["id"]
            if self.is_task_running(task_id):
                continue

            # Zero-cost guard for adaptive/first-active system handlers (e.g. already ran today)
            if str(task.get("task_kind") or "") == "system_handler":
                guard = get_task_should_run(str(task.get("handler_name") or ""))
                if guard is not None:
                    try:
                        if not guard(task):
                            await self._advance_schedule(task, current)
                            continue
                    except Exception as exc:
                        logger.warning("[ScheduledTasks] should_run guard error for %s: %s", task_id, exc)

            scheduled_for = _parse_datetime(task.get("next_run_at"))
            misfire_policy = str(task.get("misfire_policy") or "catch_up_within_grace")
            grace_seconds = max(0, int(task.get("grace_seconds") or DEFAULT_GRACE_SECONDS))
            lateness = (current - scheduled_for).total_seconds() if scheduled_for else 0.0

            # Misfire beyond grace window: strand instead of piling up stale runs
            if (
                scheduled_for is not None
                and misfire_policy != "always_run"
                and (
                    (misfire_policy == "skip" and lateness > max(60.0, self.tick_interval_seconds * 2))
                    or (misfire_policy == "catch_up_within_grace" and lateness > grace_seconds)
                )
            ):
                await self._advance_schedule(task, current)
                await scheduled_task_store.create_run(
                    task_id=task_id,
                    trigger="scheduled",
                    status="stranded",
                    scheduled_for=scheduled_for,
                    summary=f"错过宽限期（延迟 {int(lateness)}s > {grace_seconds}s），已跳过并顺延至下次窗口",
                )
                continue

            trigger = "catch_up" if lateness > max(60.0, self.tick_interval_seconds * 2) else "scheduled"
            self._mark_active(task_id)
            asyncio.create_task(
                self._process_task_safely(task, current, trigger=trigger, scheduled_for=scheduled_for)
            )

    async def _advance_schedule(self, task: dict, now: datetime) -> None:
        task_id = task["id"]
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

    async def trigger_now(self, task: dict) -> Dict[str, Any]:
        """Manually trigger a task immediately inside its serialized lane."""
        task_id = task["id"]
        now = datetime.now()
        self._mark_active(task_id)
        try:
            run = await self._execute_in_lane(task, now, trigger="manual", scheduled_for=now)
            # Keep last_run_at fresh for manual runs without shifting next_run_at
            latest = await scheduled_task_store.get_task(task_id)
            if latest:
                await scheduled_task_store.update_task_run(
                    task_id,
                    last_run_at=now,
                    next_run_at=_parse_datetime(latest.get("next_run_at")),
                    status=str(latest.get("status") or "active"),
                    last_error=run.get("error") if run else latest.get("last_error"),
                )
            return run
        finally:
            self._unmark_active(task_id)

    async def _process_task_safely(
        self,
        task: dict,
        now: datetime,
        *,
        trigger: str = "scheduled",
        scheduled_for: Optional[datetime] = None,
    ) -> None:
        task_id = task["id"]
        try:
            await self._advance_schedule(task, now)
            await self._execute_in_lane(task, now, trigger=trigger, scheduled_for=scheduled_for)
        except Exception as exc:
            print(f"[ScheduledTasks] Failed executing task {task_id} ({task.get('title')}): {exc}", flush=True)
            await scheduled_task_store.record_task_error(task_id, str(exc))
        finally:
            self._unmark_active(task_id)

    async def _execute_in_lane(
        self,
        task: dict,
        now: datetime,
        *,
        trigger: str,
        scheduled_for: Optional[datetime],
    ) -> Dict[str, Any]:
        task_id = task["id"]
        timeout_seconds = max(1, int(task.get("timeout_seconds") or DEFAULT_TIMEOUT_SECONDS))

        async with self._lane_lock(task_id):
            run = await scheduled_task_store.create_run(
                task_id=task_id,
                trigger=trigger,
                status="running",
                scheduled_for=scheduled_for,
                started_at=now,
            )
            run_id = run["id"]

            # 1. Zero-LLM Precheck gate
            precheck_cmd = str(task.get("precheck_cmd") or "").strip()
            if precheck_cmd:
                precheck = await run_precheck_command(precheck_cmd)
                if not precheck.passed:
                    return await scheduled_task_store.finish_run(
                        run_id,
                        status="skipped",
                        summary=f"前置检查未通过，已跳过：{precheck.summary}",
                        precheck_summary=precheck.summary,
                    )

            # 2. Execute with hard timeout cutoff
            try:
                result = await asyncio.wait_for(
                    self.execute_task(task, run_id=run_id),
                    timeout=timeout_seconds,
                )
                result_dict = result if isinstance(result, dict) else {}
                final_status = str(result_dict.get("status") or "completed")
                if final_status not in {"completed", "skipped", "failed"}:
                    final_status = "completed"
                finished = await scheduled_task_store.finish_run(
                    run_id,
                    status=final_status,
                    summary=result_dict.get("summary") or f"任务「{task.get('title')}」已完成",
                    precheck_summary=result_dict.get("precheck_summary"),
                    changed_paths=result_dict.get("changed_paths") or [],
                    commit_sha=result_dict.get("commit_sha"),
                    billed_tokens=int(result_dict.get("billed_tokens") or 0),
                    error=result_dict.get("error"),
                    metadata=result_dict.get("metadata") or {},
                )
                if final_status == "failed" and result_dict.get("error"):
                    await scheduled_task_store.record_task_error(task_id, str(result_dict["error"]))
                return finished
            except asyncio.TimeoutError:
                err_msg = f"任务执行超过 {timeout_seconds}s 硬超时限制，已熔断"
                await scheduled_task_store.record_task_error(task_id, err_msg)
                return await scheduled_task_store.finish_run(
                    run_id,
                    status="timed_out",
                    summary=err_msg,
                    error=err_msg,
                )
            except Exception as exc:
                err_msg = str(exc)
                await scheduled_task_store.record_task_error(task_id, err_msg)
                return await scheduled_task_store.finish_run(
                    run_id,
                    status="failed",
                    summary=f"任务执行失败：{err_msg}",
                    error=err_msg,
                )

    async def execute_task(self, task: dict, *, run_id: str = "") -> Dict[str, Any]:
        task_kind = str(task.get("task_kind") or "agent_prompt")
        if task_kind == "system_handler":
            handler_name = str(task.get("handler_name") or "").strip()
            handler = get_task_handler(handler_name)
            if not handler:
                raise RuntimeError(f"System task handler '{handler_name}' is not registered")
            result = await handler(task, run_id, self.hub)
            delivery_mode = str(task.get("delivery_mode") or "silent")
            if (
                delivery_mode == "notify_on_change"
                and isinstance(result, dict)
                and (result.get("changed_paths") or result.get("status") == "failed")
                and task.get("session_id")
            ):
                await self._post_system_notice(
                    session_id=str(task["session_id"]),
                    title=str(task.get("title") or handler_name),
                    summary=str(result.get("summary") or ""),
                )
            return result if isinstance(result, dict) else {"status": "completed"}

        return await self._execute_agent_prompt_task(task)

    async def _post_system_notice(self, *, session_id: str, title: str, summary: str) -> None:
        if not self.hub or not session_id or not summary:
            return
        room = self.hub.get_room(session_id)
        if not room:
            return
        from ahub.core import Message

        msg = Message(
            id=str(uuid.uuid4()),
            sender_id="system",
            session_id=room.id,
            type="system",
            content=f"🌿 【{title}】{summary}",
            metadata={"durable": True, "promptable": False},
        )
        await room.broadcast(msg)

    async def _execute_agent_prompt_task(self, task: dict) -> Dict[str, Any]:
        session_id = task["session_id"]
        agent_id = task["agent_id"]
        title = task["title"]
        prompt = task["prompt"]
        delivery_mode = str(task.get("delivery_mode") or "chat")

        room = self.hub.get_room(session_id) if self.hub else None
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

        agent = room.agents.get(agent_id) or (self.hub.get_agent(agent_id) if self.hub else None)
        if not agent:
            raise RuntimeError(f"Agent {agent_id} not found for scheduled task {task['id']}")
        if not getattr(agent, "hub", None):
            agent.hub = self.hub
        if agent.id not in room.agents:
            room.add_agent(agent)

        from ahub.agent_probe import probe_agent_privately
        from ahub.core import Message

        msg_id = str(uuid.uuid4())
        task_timeout = max(10.0, float(task.get("timeout_seconds") or DEFAULT_TIMEOUT_SECONDS))

        if delivery_mode == "silent":
            # Isolated background invocation inside an ephemeral probe room so
            # neither the prompt nor any adapter output pollutes the primary chat room.
            reply = await probe_agent_privately(
                self.hub,
                agent,
                prompt,
                room_prefix="__sched__",
                sender_id="timer",
                metadata={
                    "scheduled_task": True,
                    "silent": True,
                    "task_id": task["id"],
                    "task_name": title,
                    "target_agent_id": agent.id,
                    "agent_prompt": prompt,
                },
                timeout_seconds=task_timeout,
                log_prefix="[ScheduledTasks]",
                wait_for_reply=False,
                raise_on_error=True,
            )
            summary = (reply or "").strip()[:240] or f"已在后台静默触发 {agent.id} 执行「{title}」"
            return {"status": "completed", "summary": summary}

        if delivery_mode == "notify_on_change":
            # Isolated check-in: ask agent privately with a lightweight recent-context snippet.
            # Only explicit SILENT_OK / NOOP suppresses delivery; timeouts/errors/empty fail visibly.
            recent_ctx = _build_recent_room_context(room, limit=5)
            probe_parts = [f"【后台定时巡检任务：{title}】\n{prompt}"]
            if recent_ctx:
                probe_parts.append(f"【原会话近期背景（只读参考，非新指令）】\n{recent_ctx}")
            probe_parts.append(
                "【输出约定】请先完成核查。如果一切正常、没有新变化或无需打扰用户，请**仅回复** `SILENT_OK`（不要附加其他文字）；只有存在明确进展、异常或需要汇报的结果时，才直接输出精炼的汇报内容。"
            )
            probe_prompt = "\n\n".join(probe_parts)
            reply = await probe_agent_privately(
                self.hub,
                agent,
                probe_prompt,
                room_prefix="__sched__",
                sender_id="timer",
                metadata={
                    "scheduled_task": True,
                    "silent": True,
                    "notify_on_change": True,
                    "task_id": task["id"],
                    "task_name": title,
                    "target_agent_id": agent.id,
                    "agent_prompt": prompt,
                },
                timeout_seconds=task_timeout,
                log_prefix="[ScheduledTasks]",
                wait_for_reply=True,
                raise_on_error=True,
            )
            if reply is None or not str(reply).strip():
                return {
                    "status": "failed",
                    "error": f"巡检「{title}」未收到有效回复",
                    "summary": f"巡检「{title}」失败：Agent 未返回有效内容",
                }
            if is_silent_ok_reply(reply):
                return {
                    "status": "skipped",
                    "summary": f"巡检「{title}」无变化（SILENT_OK），已静默跳过",
                }
            clean_reply = str(reply).strip()
            result_msg = Message(
                id=msg_id,
                sender_id=agent.id,
                session_id=room.id,
                type="chat",
                content=clean_reply,
                metadata={
                    "scheduled_task_result": True,
                    "task_id": task["id"],
                    "task_name": title,
                    "senderName": getattr(agent, "name", agent.id),
                    "durable": True,
                    "promptable": False,
                    "ahub_channel": {
                        "kind": "agent_reply",
                        "durable": True,
                        "promptable": False,
                    },
                },
            )
            await room.broadcast(result_msg)
            return {
                "status": "completed",
                "summary": f"巡检「{title}」有结果，已推送至会话：{clean_reply[:160]}",
            }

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
        return {"status": "completed", "summary": f"已向会话触发定时任务「{title}」"}


scheduled_task_runner: Optional[ScheduledTaskRunner] = None


def init_scheduled_task_runner(hub) -> ScheduledTaskRunner:
    global scheduled_task_runner
    scheduled_task_runner = ScheduledTaskRunner(hub)
    return scheduled_task_runner


def get_scheduled_task_runner() -> Optional[ScheduledTaskRunner]:
    return scheduled_task_runner
