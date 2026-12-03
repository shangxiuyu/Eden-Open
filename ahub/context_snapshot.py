"""User context pre-fetching and snapshot generation for Eden Chief of Staff / Secretary."""

from __future__ import annotations

import datetime
import json
import logging
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

logger = logging.getLogger("ahub.context_snapshot")


def _get_local_time_context() -> Dict[str, str]:
    """Returns structured local time, weekday, and period of day."""
    now = datetime.datetime.now()
    weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
    weekday_str = weekdays[now.weekday()]
    hour = now.hour
    if hour < 6:
        period = "凌晨"
    elif hour < 9:
        period = "清晨"
    elif hour < 12:
        period = "上午"
    elif hour < 14:
        period = "中午"
    elif hour < 18:
        period = "下午"
    else:
        period = "晚上"

    return {
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M"),
        "weekday": weekday_str,
        "period": period,
        "full_str": f"{now.strftime('%Y-%m-%d')} {weekday_str} {period} {now.strftime('%H:%M')}",
    }


def _fetch_today_calendar_events(date_str: str) -> List[Dict[str, Any]]:
    """Fetches today's calendar events from local calendar mini-program API (timeout: 1.5s)."""
    try:
        from ahub.local_backend import local_backend_base_url
        base_url = local_backend_base_url().rstrip("/")
        url = f"{base_url}/api/miniprograms/calendar/call"
        payload = json.dumps({
            "action": "list_events",
            "params": {"start_date": date_str, "end_date": date_str},
        }).encode("utf-8")

        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("result", {}).get("events", []) or []
    except Exception as e:
        logger.debug("Failed to prefetch today calendar events: %s", e)
        return []


def _fetch_pending_tasks() -> List[Dict[str, Any]]:
    """Fetches pending tasks from calendar task box (timeout: 1.5s)."""
    try:
        from ahub.local_backend import local_backend_base_url
        base_url = local_backend_base_url().rstrip("/")
        url = f"{base_url}/api/miniprograms/calendar/call"
        payload = json.dumps({
            "action": "list_tasks",
            "params": {},
        }).encode("utf-8")

        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("result", {}).get("tasks", []) or []
    except Exception as e:
        logger.debug("Failed to prefetch pending tasks: %s", e)
        return []


def format_user_context_snapshot() -> str:
    """Renders real-time temporal and agenda context snapshot for Secretary."""
    time_ctx = _get_local_time_context()
    date_str = time_ctx["date"]

    events = _fetch_today_calendar_events(date_str)
    tasks = _fetch_pending_tasks()

    lines = [
        f"[Eden 实时情境与日程快照 (系统实时注入)]",
        f"- 当前时间：{time_ctx['full_str']}",
    ]

    # Calendar Events
    if events:
        lines.append("- 今日日历日程：")
        for ev in events:
            title = ev.get("title", "未命名日程")
            start = ev.get("start_time", "").split(" ")[-1] if ev.get("start_time") else ""
            end = ev.get("end_time", "").split(" ")[-1] if ev.get("end_time") else ""
            time_range = f"{start}~{end}" if (start and end) else (start or "全天")
            is_auto = " [定时自动化]" if ev.get("is_automation") else ""
            lines.append(f"  * {time_range} {title}{is_auto}")
    else:
        lines.append("- 今日日历日程：全天无外部会议安排，专注时间充足。")

    # Pending Tasks
    pending = [t for t in tasks if t.get("status") != "completed"]
    if pending:
        lines.append(f"- 挂起待办事项（{len(pending)} 项）：")
        for t in pending[:5]:  # limit to top 5
            lines.append(f"  * [ ] {t.get('title', '')}")
    else:
        lines.append("- 挂起待办事项：当前待办箱清空，无积压任务。")

    return "\n".join(lines)

