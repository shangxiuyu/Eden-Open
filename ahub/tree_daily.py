"""Tree Daily Report — Thin Eden orchestrator built on Tree's Unified Signal Layer.

Design philosophy:
1. Single Source of Truth in Tree:
   - All cross-client chats, zero-config project Git commits, logical-day cutoff (04:00),
     secret redaction, and `actor: user | system` classification live in `tree signals`.
   - Eden only syncs its own host-specific calendar events into Tree's open inbox
     (`.tree/signals/YYYY-MM-DD.jsonl`) via `tree signals ingest`, so any AI client
     sees the exact same signals.
2. Zero-Token User Activity Gate:
   - If `tree signals` reports `has_user_activity == False` (e.g. only system cron jobs
     or background maintenance), skips immediately with 0 LLM calls.
3. Contract-First Write:
   - Writes `outputs/daily/YYYY-MM-DD.md` strictly through `tree rules` + `tree write`
     (never raw `os.replace`), inheriting Git audit history and avoiding reconcile noise.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ahub.agent_address import default_agent_domain
from ahub.providers.base import ProviderMessage
from ahub.scheduled_tasks import (
    register_task_handler,
    scheduled_task_store,
)
from ahub.tree_skill import (
    _active_tree_skill_dir,
    _run_tree_cli,
    resolve_tree_home,
)
from ahub.tree_tidy import _resolve_tree_provider

TREE_DAILY_TASK_ID = "sys_tree_daily_report"
TREE_DAILY_HANDLER_NAME = "tree_daily_report"

DAILY_POLL_INTERVAL = "5m"
DAILY_TIMEOUT_SECONDS = 300
DEFAULT_RUN_HOUR = 21
DEFAULT_RUN_MINUTE = 0
DEFAULT_CATCHUP_DAYS = 2


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _now_local() -> datetime:
    return datetime.now()


def _config_file(root: Path) -> Path:
    return root / ".tree" / "daily_report_config.json"


def _state_file(root: Path) -> Path:
    return root / ".tree" / "daily_report_state.json"


def _daily_file(root: Path, date_str: str) -> Path:
    return root / "outputs" / "daily" / f"{date_str}.md"


def get_daily_config(root: Optional[Path] = None) -> Dict[str, Any]:
    vault = (root or resolve_tree_home()).resolve()
    cfg_path = _config_file(vault)
    raw: Dict[str, Any] = {}
    if cfg_path.is_file():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            raw = {}
    return {
        "enabled": bool(raw.get("enabled", True)),
        "run_hour": int(raw.get("run_hour", DEFAULT_RUN_HOUR)),
        "run_minute": int(raw.get("run_minute", DEFAULT_RUN_MINUTE)),
        "catchup_days": max(1, min(7, int(raw.get("catchup_days", DEFAULT_CATCHUP_DAYS)))),
        "delivery_mode": str(raw.get("delivery_mode", "silent") or "silent"),
    }


def get_daily_state(root: Optional[Path] = None) -> Dict[str, Any]:
    vault = (root or resolve_tree_home()).resolve()
    state_path = _state_file(vault)
    if state_path.is_file():
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_daily_state(updates: Dict[str, Any], root: Optional[Path] = None) -> Dict[str, Any]:
    vault = (root or resolve_tree_home()).resolve()
    state_path = _state_file(vault)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state = get_daily_state(vault)
    state.update(updates)
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, state_path)
    return state


def _pick_target_date(
    vault: Path,
    now: Optional[datetime] = None,
    cfg: Optional[Dict[str, Any]] = None,
    state: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Determine which date (catch-up past day or today after 21:00) needs a daily report."""
    cur = now or _now_local()
    config = cfg or get_daily_config(vault)
    if not config.get("enabled", True):
        return None

    st = state if state is not None else get_daily_state(vault)
    today_str = cur.strftime("%Y-%m-%d")
    skipped_dates = set(st.get("skipped_dates") or [])

    # 1. Catch-up: check yesterday (and up to catchup_days back) if file doesn't exist
    catchup_days = int(config.get("catchup_days", DEFAULT_CATCHUP_DAYS))
    for offset in range(1, catchup_days + 1):
        d_str = (cur.date() - timedelta(days=offset)).strftime("%Y-%m-%d")
        if d_str in skipped_dates:
            continue
        if not _daily_file(vault, d_str).is_file():
            return d_str

    # 2. Today after configured evening hour (default 21:00)
    run_hour = int(config.get("run_hour", DEFAULT_RUN_HOUR))
    run_minute = int(config.get("run_minute", DEFAULT_RUN_MINUTE))
    past_evening_gate = (cur.hour > run_hour) or (cur.hour == run_hour and cur.minute >= run_minute)
    if past_evening_gate:
        if not _daily_file(vault, today_str).is_file() and today_str not in skipped_dates:
            return today_str
        if st.get("last_today_run_date") != today_str:
            return today_str

    return None


def _is_system_calendar_event(ev: Dict[str, Any]) -> bool:
    """Distinguish automated cron/AI tasks from real human-scheduled calendar events."""
    title = str(ev.get("title") or "").strip()
    schedule_type = str(ev.get("schedule_type") or "").strip().lower()
    assignee_type = str((ev.get("assignee") or {}).get("type") or "").strip().lower()
    creator_type = str((ev.get("creator") or {}).get("type") or "").strip().lower()
    ai_prompt = str(ev.get("ai_prompt") or "").strip()

    if schedule_type in {"task", "cron", "scheduled_task", "system"}:
        return True
    if assignee_type and assignee_type != "user":
        return True
    if creator_type and creator_type != "user":
        return True
    if ai_prompt:
        return True
    if title.startswith(("定时任务：", "定时任务:", "[定时]", "[自动]")):
        return True
    return False


def sync_eden_calendar_signals(vault: Path, date_str: str, skill_dir: Path) -> int:
    """Sync Eden calendar events for date_str into Tree's open `.tree/signals/` inbox."""
    events_path = Path(__file__).resolve().parent.parent / "mini_programs" / "calendar" / "data" / "events.json"
    if not events_path.is_file():
        return 0
    try:
        events = json.loads(events_path.read_text(encoding="utf-8"))
        if not isinstance(events, list):
            return 0
    except Exception:
        return 0

    # Include next day's 00:00–03:59 so logical-day cutoff handles late-night events cleanly
    try:
        next_date = (datetime.strptime(date_str, "%Y-%m-%d").date() + timedelta(days=1)).isoformat()
    except Exception:
        next_date = ""

    payload: List[Dict[str, Any]] = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        start_raw = str(ev.get("start_time") or "").strip()
        if not start_raw:
            continue
        if not (start_raw.startswith(date_str) or (next_date and start_raw.startswith(next_date))):
            continue
        title = str(ev.get("title") or "未命名日程").strip()
        res = str(ev.get("execution_result") or "").strip()
        desc = str(ev.get("description") or "").strip()
        summary = res.splitlines()[0][:160] if res else desc[:160]
        actor = "system" if _is_system_calendar_event(ev) else "user"
        ev_id = str(ev.get("id") or "").strip()
        payload.append(
            {
                "id": f"eden_cal_{ev_id}" if ev_id else "",
                "timestamp": start_raw,
                "source": "calendar",
                "actor": actor,
                "kind": "schedule",
                "title": title,
                "summary": summary or title,
                "ref": f"calendar:{ev_id}" if ev_id else "",
            }
        )

    if not payload:
        return 0

    stdin_text = "\n".join(json.dumps(item, ensure_ascii=False) for item in payload) + "\n"
    ok, _out, _err = _run_tree_cli(
        skill_dir,
        ["signals", "ingest", "--stdin", "--date", date_str, "--format", "json"],
        vault_path=vault,
        stdin_text=stdin_text,
        agent="tree_daily",
    )
    return len(payload) if ok else 0


def _collect_unified_signals(vault: Path, date_str: str, skill_dir: Path) -> Tuple[Optional[Dict[str, Any]], str]:
    """Query Tree's unified `tree signals` layer for both JSON gate data and MD prompt context."""
    ok_j, out_j, _err_j = _run_tree_cli(
        skill_dir,
        ["signals", "--date", date_str, "--format", "json"],
        vault_path=vault,
        agent="tree_daily",
    )
    if not ok_j or not out_j.strip():
        return None, ""
    try:
        packet = json.loads(out_j)
    except Exception:
        return None, ""

    ok_m, out_m, _err_m = _run_tree_cli(
        skill_dir,
        ["signals", "--date", date_str, "--format", "md"],
        vault_path=vault,
        agent="tree_daily",
    )
    return packet, (out_m if ok_m else "")


def _load_daily_spec(vault: Path) -> str:
    spec_path = vault / "04-我如何工作" / "人生日历.md"
    if spec_path.is_file():
        return spec_path.read_text(encoding="utf-8")
    skill_dir = _active_tree_skill_dir()
    if skill_dir:
        tpl = skill_dir / "assets" / "DAILY_TEMPLATE.md"
        if tpl.is_file():
            return tpl.read_text(encoding="utf-8")
    return "按天生成人机双读的《人生日历》Markdown，包含 Frontmatter、动态主题块与当日时间线。"


def _load_latest_previous_daily(vault: Path, target_date: str) -> str:
    daily_dir = vault / "outputs" / "daily"
    if not daily_dir.is_dir():
        return ""
    candidates = sorted(
        [p for p in daily_dir.glob("*.md") if re.match(r"^\d{4}-\d{2}-\d{2}\.md$", p.name) and p.stem < target_date],
        reverse=True,
    )
    if not candidates:
        return ""
    try:
        return candidates[0].read_text(encoding="utf-8")[:2000]
    except Exception:
        return ""


def _write_daily_via_tree_cli(vault: Path, skill_dir: Path, date_str: str, content: str) -> Tuple[bool, str]:
    """Write outputs/daily/YYYY-MM-DD.md through Tree CLI rules + write gate."""
    rel_path = f"outputs/daily/{date_str}.md"
    _run_tree_cli(skill_dir, ["rules", "--agent", "tree_daily"], vault_path=vault, agent="tree_daily")
    ok, out, err = _run_tree_cli(
        skill_dir,
        [
            "write",
            rel_path,
            "--reason",
            f"生成或更新 {date_str} 人生日历",
            "--agent",
            "tree_daily",
            "--force",
            "--stdin",
        ],
        vault_path=vault,
        stdin_text=content + "\n",
        agent="tree_daily",
    )
    return ok, (out if ok else (err or out or "tree write 失败"))


async def run_tree_daily_report(
    *,
    root: Optional[Path] = None,
    hub: Any = None,
    target_date: Optional[str] = None,
    run_id: Optional[str] = None,
    provider: Any = None,
    model: Optional[str] = None,
) -> Dict[str, Any]:
    """Collect unified logical-day signals via Tree CLI and write `outputs/daily/YYYY-MM-DD.md`."""
    vault = (root or resolve_tree_home()).resolve()
    now = _now_local()
    date_str = (target_date or _pick_target_date(vault, now=now) or now.strftime("%Y-%m-%d")).strip()[:10]

    skill_dir = _active_tree_skill_dir()
    if skill_dir is None:
        return {
            "status": "failed",
            "date": date_str,
            "summary": "未找到 Tree Skill CLI，无法运行统一信号层",
        }

    # Step 1: Sync Eden's host-specific calendar signals into Tree's open inbox, then collect via Tree CLI
    sync_eden_calendar_signals(vault, date_str, skill_dir)
    packet, signals_md = _collect_unified_signals(vault, date_str, skill_dir)
    if not packet:
        return {
            "status": "failed",
            "date": date_str,
            "summary": f"tree signals 采集 {date_str} 失败",
        }

    # Step 2: Zero-Token User Activity Gate (ignores system-only days)
    if not packet.get("has_user_activity"):
        state = get_daily_state(vault)
        skipped = list(dict.fromkeys(list(state.get("skipped_dates") or []) + [date_str]))[-30:]
        save_daily_state(
            {
                "skipped_dates": skipped,
                "last_checked_at": _utc_now(),
                "last_status": "skipped",
            },
            vault,
        )
        return {
            "status": "skipped",
            "date": date_str,
            "summary": f"{date_str} 无有效人类活动信号（系统自动 {packet.get('system_signal_count', 0)} 条），零消耗跳过",
        }

    # Step 3: Resolve LLM Provider
    if provider is None:
        provider, model, _tier = _resolve_tree_provider(hub=hub)
    if provider is None:
        return {
            "status": "failed",
            "date": date_str,
            "summary": "未获取到可用内置模型凭据，跳过日报生成",
        }

    spec_text = _load_daily_spec(vault)
    prev_daily = _load_latest_previous_daily(vault, date_str)
    existing_path = _daily_file(vault, date_str)
    existing_raw = existing_path.read_text(encoding="utf-8") if existing_path.is_file() else ""
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")

    user_prompt_parts = [
        f"请严格对照以下《人生日历》规范，为逻辑日 `{date_str}` 生成（或同日增量合并）每日事实日报 Markdown。",
        f"当前时间：{now_iso}",
        "重要纪律：",
        "1. 仅围绕「人类真实活动信号」组织动态主题块与主时间线，主题块已展开的事项在时间线只留一行简短锚点，禁止重复复述；",
        "2. 「当日已沉淀入树」列出的事项严禁再推荐进「候选入树」；",
        "3. 「系统后台自动完成」仅可在文末作为附属说明折叠简记，切勿占满主叙事；",
        "4. Frontmatter 的 `sources_ok` / `sources_skipped` 严格与信号包一致，不要编造未发生的事实。",
        "\n" + signals_md,
    ]
    if existing_raw:
        user_prompt_parts.append(
            "\n--- 已有当日日报（请保留已有有效事实与 [x] 勾选项，用新信号做增量补全与去噪） ---\n" + existing_raw
        )
    elif prev_daily:
        user_prompt_parts.append(
            "\n--- 最近一篇历史日报（仅用于承接未闭环项与防重） ---\n" + prev_daily
        )
    user_prompt_parts.append("\n请直接输出完整的 Markdown 文件内容（以 `---` Frontmatter 开头），不要加多余解释。")

    messages = [
        ProviderMessage(role="system", content=spec_text),
        ProviderMessage(role="user", content="\n".join(user_prompt_parts)),
    ]

    resp = await provider.chat(messages=messages, model=model, temperature=0.3)
    content = (getattr(resp, "content", None) or "").strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:markdown|md)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content).strip()

    if not content or not content.startswith("---"):
        return {
            "status": "failed",
            "date": date_str,
            "summary": "模型未返回有效的 Frontmatter 日报格式",
        }

    # Step 4: Contract-first write via Tree CLI
    ok_w, write_msg = _write_daily_via_tree_cli(vault, skill_dir, date_str, content)
    if not ok_w:
        return {
            "status": "failed",
            "date": date_str,
            "summary": f"通过 Tree CLI 写入日报失败: {write_msg}",
        }

    today_str = now.strftime("%Y-%m-%d")
    state_patch: Dict[str, Any] = {
        "last_generated_date": date_str,
        "last_generated_at": _utc_now(),
        "last_status": "completed",
    }
    if date_str == today_str:
        state_patch["last_today_run_date"] = today_str
    save_daily_state(state_patch, vault)

    sources_ok = packet.get("sources_ok") or []
    return {
        "status": "completed",
        "date": date_str,
        "file_path": str(existing_path),
        "sources_ok": sources_ok,
        "summary": f"已生成 {date_str} 人生日历（来源: {', '.join(sources_ok)}）",
    }


def _vault_from_task(task: Dict[str, Any]) -> Path:
    meta = task.get("metadata") or {}
    vault_str = str(meta.get("vault_path") or "").strip()
    return (Path(vault_str) if vault_str else resolve_tree_home()).resolve()


def _should_run_tree_daily(task: Dict[str, Any], now: Optional[datetime] = None) -> bool:
    """Dual gate: catch up missing past days on first wake-up, or generate today after 21:00."""
    vault = _vault_from_task(task)
    return _pick_target_date(vault, now=now) is not None


async def _tree_daily_system_handler(task: Dict[str, Any], run_id: str, hub: Any) -> Dict[str, Any]:
    vault = _vault_from_task(task)
    return await run_tree_daily_report(root=vault, hub=hub, run_id=run_id)


async def sync_tree_daily_schedule(root: Optional[Path] = None) -> Dict[str, Any]:
    vault = (root or resolve_tree_home()).resolve()
    cfg = get_daily_config(vault)
    return await scheduled_task_store.upsert_system_task(
        task_id=TREE_DAILY_TASK_ID,
        title="Tree 每日人生日历",
        handler_name=TREE_DAILY_HANDLER_NAME,
        schedule_type="interval",
        schedule_expr=DAILY_POLL_INTERVAL,
        enabled=bool(cfg["enabled"]),
        agent_id=f"tree@{default_agent_domain()}",
        session_id="",
        prompt="每晚 21:00 后自动生成今日人生日历；若昨晚关机错过，次日首次开机静默补齐昨日日报",
        delivery_mode=cfg["delivery_mode"],
        misfire_policy="always_run",
        grace_seconds=0,
        timeout_seconds=DAILY_TIMEOUT_SECONDS,
        metadata={
            "system": True,
            "mode": "daily_first_active_evening",
            "run_hour": cfg["run_hour"],
            "vault_path": str(vault),
        },
    )


async def register_tree_daily_task(root: Optional[Path] = None) -> Dict[str, Any]:
    register_task_handler(
        TREE_DAILY_HANDLER_NAME,
        _tree_daily_system_handler,
        should_run=_should_run_tree_daily,
    )
    return await sync_tree_daily_schedule(root)
