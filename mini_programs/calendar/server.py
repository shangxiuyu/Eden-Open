"""Backend for the AHub "日历 / Calendar" mini-program.

Zero-dependency standard library Python server.
Features:
1. Event CRUD with Human-AI collaboration metadata (creator, assignee, AI prompt, execution status).
2. Recurring Automation Pipeline: visualize and execute daily/weekly recurring tasks (e.g., 08:30 WeChat group summary).
3. Agent Self-Scheduling: allows AI to autonomously schedule future tasks, follow-ups, and reflection blocks for itself.
4. Background Autonomous Worker Loop: polls due agent tasks and automations every 30s and executes them automatically.
5. Time-blocking, Free Slot calculation, and .ics export.
6. Data is persisted in data/events.json, data/tasks.json, and data/automations.json.
Listens on $PORT, bound to 127.0.0.1.
"""
import os
import sys
import json
import re
import uuid
import time
import datetime
import threading
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

_DEFAULT_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
DATA_DIR = os.path.abspath(os.environ.get("AHUB_MP_DATA_DIR") or _DEFAULT_DATA_DIR)
EVENTS_FILE = os.path.join(DATA_DIR, "events.json")
TASKS_FILE = os.path.join(DATA_DIR, "tasks.json")
TAGS_FILE = os.path.join(DATA_DIR, "tags.json")
AUTOMATIONS_FILE = os.path.join(DATA_DIR, "automations.json")

DEFAULT_TAGS = [
    {"id": "work", "name": "工作与任务", "color": "#3b82f6", "is_default": True},
    {"id": "automation", "name": "定期定时任务", "color": "#10b981", "is_default": True},
    {"id": "meeting", "name": "会议与对齐", "color": "#8b5cf6", "is_default": True},
    {"id": "important", "name": "核心深度专注", "color": "#f97316", "is_default": True},
    {"id": "study", "name": "学习与读书", "color": "#0ea5e9", "is_default": True},
    {"id": "personal", "name": "个人与生活", "color": "#ec4899", "is_default": True}
]

DEFAULT_AUTOMATIONS = []


def _ensure_data_files():
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(TAGS_FILE):
        with open(TAGS_FILE, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_TAGS, f, ensure_ascii=False, indent=2)

    if not os.path.exists(EVENTS_FILE):
        with open(EVENTS_FILE, "w", encoding="utf-8") as f:
            json.dump([], f, ensure_ascii=False, indent=2)

    if not os.path.exists(TASKS_FILE):
        with open(TASKS_FILE, "w", encoding="utf-8") as f:
            json.dump([], f, ensure_ascii=False, indent=2)

    if not os.path.exists(AUTOMATIONS_FILE):
        with open(AUTOMATIONS_FILE, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_AUTOMATIONS, f, ensure_ascii=False, indent=2)


def _load_events():
    _ensure_data_files()
    try:
        with open(EVENTS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[Calendar] load events error: {e}", flush=True)
        return []


def _save_events(events):
    _ensure_data_files()
    tmp = EVENTS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(events, f, ensure_ascii=False, indent=2)
    os.replace(tmp, EVENTS_FILE)


def _load_tasks():
    _ensure_data_files()
    try:
        with open(TASKS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[Calendar] load tasks error: {e}", flush=True)
        return []


def _save_tasks(tasks):
    _ensure_data_files()
    tmp = TASKS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(tasks, f, ensure_ascii=False, indent=2)
    os.replace(tmp, TASKS_FILE)


def _load_tags():
    _ensure_data_files()
    try:
        with open(TAGS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[Calendar] load tags error: {e}", flush=True)
        return DEFAULT_TAGS


def _save_tags(tags):
    _ensure_data_files()
    tmp = TAGS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(tags, f, ensure_ascii=False, indent=2)
    os.replace(tmp, TAGS_FILE)


def _resolve_tree_root():
    """Locate Tree vault root following TREE_HOME -> ~/.config/tree/home -> ~/Desktop/Tree -> ~/Tree."""
    env_home = os.environ.get("TREE_HOME", "").strip()
    if env_home and os.path.isdir(os.path.expanduser(env_home)):
        return os.path.abspath(os.path.expanduser(env_home))

    cfg_home = os.path.expanduser("~/.config/tree/home")
    if os.path.isfile(cfg_home):
        try:
            with open(cfg_home, "r", encoding="utf-8") as f:
                path_val = f.read().strip()
            if path_val and os.path.isdir(os.path.expanduser(path_val)):
                return os.path.abspath(os.path.expanduser(path_val))
        except Exception:
            pass

    for candidate in ("~/Desktop/Tree", "~/Tree"):
        expanded = os.path.abspath(os.path.expanduser(candidate))
        if os.path.isdir(expanded):
            return expanded
    return os.path.abspath(os.path.expanduser("~/Desktop/Tree"))


def _parse_yaml_list_inline(val):
    val = val.strip()
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        items = []
        for part in inner.split(","):
            item = part.strip().strip('"').strip("'").strip()
            if item:
                items.append(item)
        return items
    return []


def _parse_daily_markdown(file_path, fallback_date=""):
    """Parse a Tree outputs/daily/YYYY-MM-DD.md file into structured card metadata + raw markdown."""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            raw = f.read()
    except Exception as e:
        print(f"[Calendar] read daily report error ({file_path}): {e}", flush=True)
        return None

    meta = {
        "date": fallback_date,
        "title": "",
        "summary": "",
        "tags": [],
        "generated_at": "",
        "updated_at": "",
        "sources_ok": [],
        "sources_skipped": [],
    }
    body = raw

    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) >= 3:
            fm_text = parts[1]
            body = parts[2].lstrip("\r\n")
            current_list_key = None
            for line in fm_text.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                if stripped.startswith("- ") and current_list_key in ("tags", "sources_ok", "sources_skipped"):
                    item = stripped[2:].strip().strip('"').strip("'")
                    if item:
                        meta[current_list_key].append(item)
                    continue
                current_list_key = None
                if ":" in line:
                    k, v = line.split(":", 1)
                    k = k.strip()
                    v = v.strip()
                    if k in ("tags", "sources_ok", "sources_skipped"):
                        if v.startswith("["):
                            meta[k] = _parse_yaml_list_inline(v)
                        elif not v:
                            current_list_key = k
                    elif k in meta:
                        meta[k] = v.strip('"').strip("'")

    # Extract quick note (`> ...` right under `# YYYY-MM-DD · ...`) and section headings
    quick_note = ""
    sections = []
    for line in body.splitlines():
        s = line.strip()
        if not quick_note and s.startswith("> "):
            quick_note = s[2:].strip()
        elif not meta["title"] and s.startswith("# "):
            heading = s[2:].strip()
            if "·" in heading:
                meta["title"] = heading.split("·", 1)[1].strip()
            else:
                meta["title"] = heading
        elif s.startswith("## "):
            sections.append(s[3:].strip())

    return {
        "date": meta["date"] or fallback_date,
        "title": meta["title"] or f"{fallback_date} 日报",
        "summary": meta["summary"],
        "quick_note": quick_note,
        "tags": meta["tags"],
        "generated_at": meta["generated_at"],
        "updated_at": meta["updated_at"],
        "sources_ok": meta["sources_ok"],
        "sources_skipped": meta["sources_skipped"],
        "sections": sections,
        "content": body.strip(),
        "raw": raw,
        "file_path": file_path,
    }


def _load_daily_reports(start_date=None, end_date=None):
    tree_root = _resolve_tree_root()
    daily_dir = os.path.join(tree_root, "outputs", "daily")
    reports = []
    if not os.path.isdir(daily_dir):
        return reports, tree_root

    date_pattern = re.compile(r"^(\d{4}-\d{2}-\d{2})\.md$")
    for fname in sorted(os.listdir(daily_dir)):
        m = date_pattern.match(fname)
        if not m:
            continue
        d_str = m.group(1)
        if start_date and d_str < start_date:
            continue
        if end_date and d_str > end_date:
            continue
        parsed = _parse_daily_markdown(os.path.join(daily_dir, fname), fallback_date=d_str)
        if parsed:
            reports.append(parsed)

    reports.sort(key=lambda x: x.get("date", ""), reverse=True)
    return reports, tree_root


def _parse_cron_to_time(schedule_expr):
    """Simple parser for common cron expressions like '0 20 * * *' -> ('20:00', 'daily')."""
    parts = str(schedule_expr or "").strip().split()
    if len(parts) == 5:
        m, h, dom, mon, dow = parts
        try:
            h_int = int(h)
            m_int = int(m)
            cron_time = f"{h_int:02d}:{m_int:02d}"
        except Exception:
            cron_time = "09:00"

        rec = "daily"
        if dow in ("1-5", "mon-fri"):
            rec = "workdays"
        elif dow in ("6,0", "sat,sun"):
            rec = "weekends"
        return cron_time, rec
    return "09:00", "daily"


def _parse_system_schedule(schedule_type, schedule_expr):
    """Map Eden scheduled task (cron/interval/once) to calendar projection metadata."""
    s_type = str(schedule_type or "").strip().lower()
    s_expr = str(schedule_expr or "").strip()
    if s_type == "interval":
        return "", "interval"
    if s_type == "once":
        dt = _parse_time_str(s_expr)
        if dt is not None:
            return dt.strftime("%H:%M"), f"once:{dt.strftime('%Y-%m-%d')}"
        return "09:00", "once"
    return _parse_cron_to_time(s_expr)


def _eden_api_base():
    return (os.environ.get("AHUB_BASE") or "http://127.0.0.1:8000").rstrip("/")


def _call_eden_scheduled_task_api(method, raw_task_id, suffix="", auth_header=None):
    """Forward sys-* task control operations to Eden's canonical /api/scheduled-tasks API."""
    encoded_id = urllib.parse.quote(str(raw_task_id or "").strip(), safe="")
    url = f"{_eden_api_base()}/api/scheduled-tasks/{encoded_id}{suffix}"
    headers = {"Content-Type": "application/json"}
    if auth_header:
        headers["Authorization"] = auth_header
    req = urllib.request.Request(url, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return True, resp.status, json.loads(raw) if raw.strip() else {"success": True}
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        detail = body or str(exc)
        try:
            parsed = json.loads(body) if body.strip() else {}
            detail = parsed.get("detail") or parsed.get("error") or detail
        except Exception:
            pass
        print(f"[Calendar] Eden scheduled task API HTTP {exc.code} ({method} {url}): {detail}", flush=True)
        return False, exc.code, {"error": detail}
    except Exception as exc:
        print(f"[Calendar] Eden scheduled task API error ({method} {url}): {exc}", flush=True)
        return False, 502, {"error": str(exc)}


def _load_system_scheduled_tasks():
    """Read agent_scheduled_tasks from Eden system SQLite database if available."""
    system_db_candidates = []
    env_db = os.environ.get("AHUB_DESKTOP_DB_PATH", "").strip()
    if env_db:
        system_db_candidates.append(os.path.abspath(env_db))
    system_db_candidates.extend([
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "ahub.db")),
        os.path.abspath("ahub.db"),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "shared", "data", "ahub.db")),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".eden-dev", "ahub-dev.db")),
    ])
    tasks = []
    import sqlite3
    for db_path in system_db_candidates:
        if os.path.exists(db_path):
            conn = None
            found_table = False
            try:
                conn = sqlite3.connect(db_path, timeout=2.0)
                cur = conn.cursor()
                cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='agent_scheduled_tasks'")
                if cur.fetchone():
                    found_table = True
                    cur.execute("""
                        SELECT id, title, prompt, schedule_type, schedule_expr, agent_id, status, last_run_at, created_at
                        FROM agent_scheduled_tasks
                        WHERE status = 'active'
                    """)
                    for row in cur.fetchall():
                        t_id, title, prompt, s_type, s_expr, agent_id, status, last_run, created = row
                        cron_time, rec = _parse_system_schedule(s_type, s_expr)
                        agent_name = "微信情报管家" if "wechat" in agent_id.lower() else ("生活管家" if "steward" in agent_id.lower() else "AI 助手")
                        tasks.append({
                            "id": f"sys-{t_id}",
                            "system_task_id": t_id,
                            "title": title,
                            "cron_time": cron_time,
                            "schedule_type": s_type,
                            "schedule_expr": s_expr,
                            "duration_minutes": 30,
                            "recurrence": rec,
                            "category": "automation",
                            "creator": {"type": "user", "id": "user", "name": "我自己", "avatar": "👤"},
                            "assignee": {"type": "agent", "id": agent_id, "name": agent_name, "avatar": "🤖"},
                            "ai_prompt": prompt,
                            "enabled": True,
                            "is_system_task": True,
                            "last_run_at": last_run or "",
                            "last_run_result": "",
                            "created_at": created or datetime.datetime.now().isoformat()
                        })
            except Exception as e:
                print(f"[Calendar] load system db error: {e}", flush=True)
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
            if found_table:
                break
    return tasks


def _load_automations():
    _ensure_data_files()
    local_autos = []
    try:
        with open(AUTOMATIONS_FILE, "r", encoding="utf-8") as f:
            local_autos = json.load(f)
    except Exception as e:
        print(f"[Calendar] load automations error: {e}", flush=True)
        local_autos = list(DEFAULT_AUTOMATIONS)

    # Filter out any accidentally persisted sys-* ghost entries from legacy versions
    local_autos = [
        a for a in local_autos
        if not a.get("is_system_task") and not str(a.get("id") or "").startswith("sys-")
    ]

    # Merge with live system scheduled tasks from Eden DB
    sys_tasks = _load_system_scheduled_tasks()
    existing_titles = {a.get("title") for a in local_autos}
    for st in sys_tasks:
        if st.get("title") not in existing_titles:
            local_autos.append(st)

    return local_autos


def _save_automations(automations):
    _ensure_data_files()
    # Never persist Eden sys-* tasks into local automations.json (prevents ghost tasks)
    local_only = [
        a for a in (automations or [])
        if not a.get("is_system_task") and not str(a.get("id") or "").startswith("sys-")
    ]
    tmp = AUTOMATIONS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(local_only, f, ensure_ascii=False, indent=2)
    os.replace(tmp, AUTOMATIONS_FILE)


def _parse_time_str(time_str):
    if not time_str:
        return None
    raw = str(time_str).strip()
    try:
        parsed = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone().replace(tzinfo=None)
        return parsed
    except ValueError:
        pass
    s = raw.replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None


def _expand_automations_to_events(automations, start_date_str=None, end_date_str=None):
    """Project recurring automation tasks as virtual calendar events for a date window."""
    today = datetime.date.today()
    if not start_date_str:
        s_date = today - datetime.timedelta(days=7)
    else:
        try:
            s_date = datetime.datetime.strptime(start_date_str[:10], "%Y-%m-%d").date()
        except Exception:
            s_date = today - datetime.timedelta(days=7)

    if not end_date_str:
        e_date = today + datetime.timedelta(days=30)
    else:
        try:
            e_date = datetime.datetime.strptime(end_date_str[:10], "%Y-%m-%d").date()
        except Exception:
            e_date = today + datetime.timedelta(days=30)

    # Max window guard (60 days) to prevent extreme iterations
    if (e_date - s_date).days > 62:
        e_date = s_date + datetime.timedelta(days=62)

    projected_events = []
    curr = s_date
    while curr <= e_date:
        day_str = curr.strftime("%Y-%m-%d")
        weekday = curr.weekday()  # 0=Monday, 6=Sunday

        for auto in automations:
            if not auto.get("enabled", True):
                continue

            rec = str(auto.get("recurrence") or "daily").lower()
            # Interval-based background watchers (e.g. 5m, 30m) should not be plotted as fake 09:00 daily blocks.
            if rec == "interval" or str(auto.get("schedule_type") or "").lower() == "interval":
                continue

            matched = False
            if rec == "daily":
                matched = True
            elif rec in ("workdays", "weekdays") and weekday < 5:
                matched = True
            elif rec == "weekends" and weekday >= 5:
                matched = True
            elif rec.startswith("once:"):
                matched = (day_str == rec.split(":", 1)[1].strip())
            elif rec.startswith("weekly"):
                # e.g. weekly:mon,wed,fri
                days_part = rec.split(":", 1)[1] if ":" in rec else ""
                day_names = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
                if days_part:
                    allowed = [d.strip() for d in days_part.split(",")]
                    matched = day_names[weekday] in allowed
                else:
                    matched = (weekday == 0)

            if matched:
                cron_time = auto.get("cron_time", "09:00")
                dur = int(auto.get("duration_minutes", 30))
                try:
                    c_h, c_m = map(int, cron_time.split(":"))
                    s_dt = datetime.datetime.combine(curr, datetime.time(c_h, c_m))
                    e_dt = s_dt + datetime.timedelta(minutes=dur)
                    end_time_str = e_dt.strftime("%Y-%m-%d %H:%M")
                except Exception:
                    end_time_str = f"{day_str} 09:30"

                last_run = str(auto.get("last_run_at") or "")
                is_ran_today = last_run.startswith(day_str)

                projected_events.append({
                    "id": f"proj-{auto['id']}-{day_str}",
                    "automation_id": auto["id"],
                    "is_automation": True,
                    "schedule_type": "automation",
                    "title": auto.get("title", "定时自动化任务"),
                    "start_time": f"{day_str} {cron_time}",
                    "end_time": end_time_str,
                    "is_all_day": False,
                    "category": "automation",
                    "location": "⏰ 定期定时任务",
                    "description": auto.get("ai_prompt") or "定时自动化任务",
                    "creator": auto.get("creator") or {"type": "user", "id": "user", "name": "我自己", "avatar": "👤"},
                    "assignee": auto.get("assignee") or {"type": "agent", "id": "agent_auto", "name": "智能中枢", "avatar": "🤖"},
                    "ai_prompt": auto.get("ai_prompt", ""),
                    "execution_status": "completed" if is_ran_today else "pending",
                    "execution_result": auto.get("last_run_result", "") if is_ran_today else "",
                    "recurrence": auto.get("recurrence", "daily"),
                    "reminder_minutes": 10,
                    "created_at": auto.get("created_at") or datetime.datetime.now().isoformat()
                })

        curr += datetime.timedelta(days=1)

    return projected_events


def _calculate_free_slots(events, date_str, min_minutes=30, work_start="09:00", work_end="18:00"):
    try:
        w_start_h, w_start_m = map(int, work_start.split(":"))
        w_end_h, w_end_m = map(int, work_end.split(":"))
        base_date = datetime.datetime.strptime(date_str, "%Y-%m-%d").date()
    except Exception:
        return []

    day_start = datetime.datetime.combine(base_date, datetime.time(w_start_h, w_start_m))
    day_end = datetime.datetime.combine(base_date, datetime.time(w_end_h, w_end_m))

    occupied = []
    for evt in events:
        if evt.get("is_all_day"):
            continue
        e_s = _parse_time_str(evt.get("start_time"))
        e_e = _parse_time_str(evt.get("end_time"))
        if not e_s or not e_e:
            continue
        s = max(day_start, e_s)
        e = min(day_end, e_e)
        if s < e:
            occupied.append((s, e))

    occupied.sort(key=lambda x: x[0])
    merged = []
    for interval in occupied:
        if not merged:
            merged.append(interval)
        else:
            prev_s, prev_e = merged[-1]
            if interval[0] <= prev_e:
                merged[-1] = (prev_s, max(prev_e, interval[1]))
            else:
                merged.append(interval)

    free_slots = []
    current = day_start
    for occ_s, occ_e in merged:
        if occ_s > current:
            duration = int((occ_s - current).total_seconds() / 60)
            if duration >= min_minutes:
                free_slots.append({
                    "start_time": current.strftime("%Y-%m-%d %H:%M"),
                    "end_time": occ_s.strftime("%Y-%m-%d %H:%M"),
                    "duration_minutes": duration
                })
        current = max(current, occ_e)

    if current < day_end:
        duration = int((day_end - current).total_seconds() / 60)
        if duration >= min_minutes:
            free_slots.append({
                "start_time": current.strftime("%Y-%m-%d %H:%M"),
                "end_time": day_end.strftime("%Y-%m-%d %H:%M"),
                "duration_minutes": duration
            })

    return free_slots


def _execute_ai_task_with_llm(title, prompt, description=""):
    """Call AHub's configured default LLM or generate a structured execution output."""
    api_key = os.environ.get("AHUB_LLM_API_KEY", "").strip()
    base_url = (os.environ.get("AHUB_LLM_BASE_URL", "") or "https://api.openai.com/v1").strip().rstrip("/")
    model = os.environ.get("AHUB_LLM_MODEL", "").strip() or "gpt-4o-mini"

    instruction = prompt or title or description or "执行任务"
    if api_key:
        try:
            payload = json.dumps({
                "model": model,
                "messages": [
                    {
                        "role": "system",
                        "content": "你是 AHub 智能助理。你正在处理一个日历自动化或自主定时任务。请给出专业、清晰、结构化的高质量执行结果/交付摘要。使用中文，简洁有条理。"
                    },
                    {
                        "role": "user",
                        "content": f"任务标题: {title}\n详细说明: {description}\n具体指令: {instruction}"
                    }
                ],
                "temperature": 0.7,
                "stream": False
            }).encode("utf-8")
            req = urllib.request.Request(
                base_url + "/chat/completions",
                data=payload,
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return data["choices"][0]["message"]["content"].strip()
        except Exception as e:
            print(f"[Calendar] LLM call error: {e}", flush=True)

    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    return f"【执行未完成 · {now_str}】任务「{title}」未能调用到可用模型，请改由 Eden 主定时任务引擎执行。"


def _check_and_run_due_events():
    """Background autonomous poller: checks due events and automations, executes agent tasks."""
    now = datetime.datetime.now()
    now_str = now.strftime("%Y-%m-%d %H:%M")
    today_str = now.strftime("%Y-%m-%d")

    # 1. Check one-off events and Agent Self-Tasks in events.json
    events = _load_events()
    changed = False
    for evt in events:
        assignee = evt.get("assignee") or {}
        is_agent = isinstance(assignee, dict) and assignee.get("type") == "agent"
        status = evt.get("execution_status", "pending")

        if is_agent and status == "pending":
            s_dt = _parse_time_str(evt.get("start_time"))
            if s_dt and s_dt <= now:
                print(f"[Calendar Scheduler] Starting due AI event: {evt.get('title')} ({evt.get('id')})", flush=True)
                evt["execution_status"] = "running"
                _save_events(events)

                title = evt.get("title", "")
                prompt = evt.get("ai_prompt") or evt.get("description") or ""
                desc = evt.get("description", "")
                output = _execute_ai_task_with_llm(title, prompt, desc)

                evt["execution_status"] = "completed"
                evt["execution_result"] = output
                evt["executed_at"] = datetime.datetime.now().isoformat()
                changed = True
                print(f"[Calendar Scheduler] Completed AI event: {title}", flush=True)

    if changed:
        _save_events(events)

    # 2. Check recurring automations in automations.json
    automations = _load_automations()
    auto_changed = False
    weekday = now.weekday()

    for auto in automations:
        if auto.get("is_system_task"):
            continue
        if not auto.get("enabled", True):
            continue

        rec = auto.get("recurrence", "daily").lower()
        matched = False
        if rec == "daily":
            matched = True
        elif rec in ("workdays", "weekdays") and weekday < 5:
            matched = True
        elif rec == "weekends" and weekday >= 5:
            matched = True

        if matched:
            cron_time = auto.get("cron_time", "09:00")
            try:
                c_h, c_m = map(int, cron_time.split(":"))
                scheduled_time = datetime.datetime.combine(now.date(), datetime.time(c_h, c_m))
            except Exception:
                continue

            last_run = str(auto.get("last_run_at") or "")
            is_ran_today = last_run.startswith(today_str)

            # If current time is past scheduled time today and hasn't run yet
            if now >= scheduled_time and not is_ran_today:
                print(f"[Calendar Scheduler] Triggering daily automation: {auto.get('title')}", flush=True)
                auto["last_run_at"] = now.isoformat()
                _save_automations(automations)

                title = auto.get("title", "定时自动化任务")
                prompt = auto.get("ai_prompt", "")
                output = _execute_ai_task_with_llm(title, prompt, "每日定时自动化流水线")

                auto["last_run_result"] = output
                auto_changed = True
                print(f"[Calendar Scheduler] Completed daily automation: {title}", flush=True)

    if auto_changed:
        _save_automations(automations)


def _background_scheduler_loop():
    """Background worker daemon thread."""
    while True:
        try:
            _check_and_run_due_events()
        except Exception as e:
            print(f"[Calendar Scheduler] Loop error: {e}", flush=True)
        time.sleep(30)


def _export_ics(events):
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//AHub//AHub Calendar 1.0//CN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH"
    ]
    for evt in events:
        uid = evt.get("id") or uuid.uuid4().hex
        summary = evt.get("title", "").replace("\n", " ")
        desc = evt.get("description", "").replace("\n", "\\n")
        loc = evt.get("location", "").replace("\n", " ")
        s_dt = _parse_time_str(evt.get("start_time"))
        e_dt = _parse_time_str(evt.get("end_time"))
        if not s_dt or not e_dt:
            continue

        lines.append("BEGIN:VEVENT")
        lines.append(f"UID:{uid}@ahub.local")
        if evt.get("is_all_day"):
            lines.append(f"DTSTART;VALUE=DATE:{s_dt.strftime('%Y%m%d')}")
            lines.append(f"DTEND;VALUE=DATE:{e_dt.strftime('%Y%m%d')}")
        else:
            lines.append(f"DTSTART:{s_dt.strftime('%Y%m%dT%H%M%S')}")
            lines.append(f"DTEND:{e_dt.strftime('%Y%m%dT%H%M%S')}")
        lines.append(f"SUMMARY:{summary}")
        if desc:
            lines.append(f"DESCRIPTION:{desc}")
        if loc:
            lines.append(f"LOCATION:{loc}")
        lines.append("STATUS:CONFIRMED")
        lines.append("END:VEVENT")

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines)


class CalendarHTTPHandler(BaseHTTPRequestHandler):
    def _send_cors_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Requested-With")

    def _send_json(self, data, status_code=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, message, status_code=400):
        self._send_json({"error": message, "success": False}, status_code=status_code)

    def do_OPTIONS(self):
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        params = parse_qs(parsed.query)

        if path == "/health" or path == "":
            self._send_json({"status": "ok", "app": "calendar", "time": datetime.datetime.now().isoformat()})
            return

        if path == "/api/events":
            events = _load_events()
            automations = _load_automations()

            start_date = params.get("start_date", [None])[0]
            end_date = params.get("end_date", [None])[0]
            category = params.get("category", [None])[0]
            assignee_type = params.get("assignee_type", [None])[0]
            task_type = params.get("task_type", [None])[0]  # user | ai_self_task | automation
            query = params.get("query", [None])[0]

            # Project recurring automations into current window
            projected = _expand_automations_to_events(automations, start_date, end_date)
            all_events = list(events) + projected

            filtered = []
            for e in all_events:
                e_date = (e.get("start_time") or "")[:10]
                if start_date and e_date < start_date:
                    continue
                if end_date and e_date > end_date:
                    continue
                if category and category != "all" and e.get("category") != category:
                    continue
                if assignee_type and assignee_type != "all":
                    e_assignee = e.get("assignee", {})
                    if isinstance(e_assignee, dict) and e_assignee.get("type") != assignee_type:
                        continue
                if task_type and task_type != "all":
                    st = e.get("schedule_type", "event")
                    if task_type == "automation" and not e.get("is_automation"):
                        continue
                    if task_type == "ai_self_task" and st != "ai_self_task":
                        continue
                    if task_type == "user" and (e.get("is_automation") or st == "ai_self_task"):
                        continue

                if query:
                    q_lower = query.lower()
                    if q_lower not in e.get("title", "").lower() and q_lower not in e.get("description", "").lower():
                        continue
                filtered.append(e)

            filtered.sort(key=lambda x: str(x.get("start_time", "")))
            self._send_json({"events": filtered, "total": len(filtered)})
            return

        if path == "/api/automations":
            automations = _load_automations()
            self._send_json({"automations": automations, "total": len(automations)})
            return

        if path == "/api/agent/pending-tasks":
            # Returns all pending AI self-tasks and due automations
            events = _load_events()
            ai_tasks = [
                e for e in events
                if e.get("schedule_type") == "ai_self_task" or (isinstance(e.get("assignee"), dict) and e.get("assignee", {}).get("type") == "agent")
            ]
            automations = _load_automations()
            self._send_json({
                "ai_events": ai_tasks,
                "automations": automations,
                "total_ai_tasks": len(ai_tasks),
                "total_automations": len(automations)
            })
            return

        if path == "/api/free-slots":
            date_str = params.get("date", [datetime.date.today().strftime("%Y-%m-%d")])[0]
            min_duration = int(params.get("min_duration_minutes", [30])[0])
            events = _load_events()
            slots = _calculate_free_slots(events, date_str, min_duration)
            self._send_json({"date": date_str, "free_slots": slots, "total_slots": len(slots)})
            return

        if path == "/api/tasks":
            tasks = _load_tasks()
            self._send_json({"tasks": tasks, "total": len(tasks)})
            return

        if path == "/api/tags":
            tags = _load_tags()
            self._send_json({"tags": tags, "total": len(tags)})
            return

        if path == "/api/daily-reports":
            target_date = params.get("date", [None])[0]
            start_date = params.get("start_date", [None])[0]
            end_date = params.get("end_date", [None])[0]
            if target_date:
                start_date = target_date
                end_date = target_date
            reports, tree_root = _load_daily_reports(start_date, end_date)
            self._send_json({
                "reports": reports,
                "total": len(reports),
                "tree_root": tree_root
            })
            return

        if path in ("/api/export.ics", "/api/feed.ics"):
            events = _load_events()
            automations = _load_automations()
            projected = _expand_automations_to_events(automations)
            ics_content = _export_ics(list(events) + projected).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/calendar; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="eden_calendar.ics"')
            self.send_header("Content-Length", str(len(ics_content)))
            self._send_cors_headers()
            self.end_headers()
            self.wfile.write(ics_content)
            return

        self._send_error(f"Endpoint not found: {path}", status_code=404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        content_length = int(self.headers.get("Content-Length", 0))
        post_body = self.rfile.read(content_length).decode("utf-8") if content_length > 0 else "{}"
        try:
            data = json.loads(post_body) if post_body else {}
        except Exception:
            data = {}

        if path == "/api/daily-reports/generate":
            date_str = (data.get("date") or datetime.date.today().strftime("%Y-%m-%d")).strip()[:10]
            overwrite = bool(data.get("overwrite", False))
            tree_root = _resolve_tree_root()
            daily_dir = os.path.join(tree_root, "outputs", "daily")
            os.makedirs(daily_dir, exist_ok=True)
            file_path = os.path.join(daily_dir, f"{date_str}.md")

            if os.path.isfile(file_path) and not overwrite:
                parsed_existing = _parse_daily_markdown(file_path, fallback_date=date_str)
                self._send_json({
                    "success": True,
                    "created": False,
                    "message": f"{date_str} 日报已存在",
                    "report": parsed_existing
                })
                return

            # Gather calendar events & completed automations for that day
            events = _load_events()
            automations = _load_automations()
            projected = _expand_automations_to_events(automations, date_str, date_str)
            day_events = [
                e for e in (list(events) + projected)
                if (e.get("start_time") or "").startswith(date_str)
            ]
            day_events.sort(key=lambda x: str(x.get("start_time", "")))

            now_iso = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
            timeline_lines = []
            highlights = []
            for e in day_events:
                t_start = (e.get("start_time") or "")[11:16] or "全天"
                title_e = e.get("title", "未命名事项")
                res_e = (e.get("execution_result") or "").strip()
                if e.get("is_automation") or e.get("schedule_type") == "automation":
                    if e.get("execution_status") == "completed" and res_e:
                        first_line = res_e.splitlines()[0][:80]
                        timeline_lines.append(f"- **{t_start}** 定时任务「{title_e}」完成：{first_line}")
                        highlights.append(f"- **[{title_e}]**：{first_line}")
                    else:
                        timeline_lines.append(f"- **{t_start}** 定时任务：{title_e}")
                else:
                    timeline_lines.append(f"- **{t_start}** {title_e}")

            if not timeline_lines:
                timeline_lines.append(f"- **{datetime.datetime.now().strftime('%H:%M')}** 从日历初始化当日手账骨架，等待补充事实记录")

            title_text = (data.get("title") or f"{date_str} 事实切片").strip()[:18]
            summary_text = (data.get("summary") or f"汇总当日 {len(day_events)} 条日历与定时任务记录。").strip()[:50]
            highlights_block = "\n".join(highlights) if highlights else "暂未采集到外部深度会话或 Git 提交，可在对话中让 AI 按《人生日历》规范增量补全。"
            timeline_block = "\n".join(timeline_lines)

            md_content = (
                f"---\n"
                f"date: {date_str}\n"
                f'title: "{title_text}"\n'
                f'summary: "{summary_text}"\n'
                f'tags: ["人生日历", "日历同步"]\n'
                f'generated_at: "{now_iso}"\n'
                f'updated_at: "{now_iso}"\n'
                f'sources_ok: ["calendar"]\n'
                f'sources_skipped: []\n'
                f"---\n\n"
                f"# {date_str} · {title_text}\n\n"
                f"> 今日共记录 {len(day_events)} 项日程与任务节点\n\n"
                f"## 日程与自动化执行\n"
                f"{highlights_block}\n\n"
                f"## 当日时间线\n"
                f"{timeline_block}\n"
            )

            tmp = file_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(md_content)
            os.replace(tmp, file_path)

            parsed_new = _parse_daily_markdown(file_path, fallback_date=date_str)
            self._send_json({
                "success": True,
                "created": True,
                "message": f"已生成 {date_str} 日报骨架",
                "report": parsed_new
            })
            return

        if path == "/api/daily-reports/save":
            date_str = (data.get("date") or "").strip()[:10]
            raw_md = data.get("raw")
            if not date_str or not re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
                self._send_error("Valid date (YYYY-MM-DD) is required.")
                return
            if raw_md is None:
                self._send_error("raw markdown content is required.")
                return
            tree_root = _resolve_tree_root()
            daily_dir = os.path.join(tree_root, "outputs", "daily")
            os.makedirs(daily_dir, exist_ok=True)
            file_path = os.path.join(daily_dir, f"{date_str}.md")
            tmp = file_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(str(raw_md))
            os.replace(tmp, file_path)
            parsed_saved = _parse_daily_markdown(file_path, fallback_date=date_str)
            self._send_json({"success": True, "report": parsed_saved})
            return

        if path == "/api/events":
            title = (data.get("title") or "").strip()
            start_time = (data.get("start_time") or "").strip()
            end_time = (data.get("end_time") or "").strip()
            if not title or not start_time or not end_time:
                self._send_error("title, start_time, and end_time are required.")
                return

            events = _load_events()
            event_id = data.get("id") or f"evt-{uuid.uuid4().hex[:8]}"

            creator = data.get("creator") or {"type": "user", "id": "user", "name": "我自己", "avatar": "👤"}
            assignee = data.get("assignee") or {"type": "user", "id": "user", "name": "我自己", "avatar": "👤"}

            new_event = {
                "id": event_id,
                "title": title,
                "schedule_type": data.get("schedule_type", "event"),
                "intent": data.get("intent", ""),
                "start_time": start_time,
                "end_time": end_time,
                "is_all_day": bool(data.get("is_all_day", False)),
                "category": data.get("category", "work"),
                "location": data.get("location", ""),
                "description": data.get("description", ""),
                "reminder_minutes": int(data.get("reminder_minutes", 15)),
                "recurrence": data.get("recurrence", "none"),
                "creator": creator,
                "assignee": assignee,
                "ai_prompt": data.get("ai_prompt", ""),
                "execution_status": data.get("execution_status", "pending"),
                "execution_result": data.get("execution_result", ""),
                "created_at": datetime.datetime.now().isoformat()
            }
            events.append(new_event)
            _save_events(events)

            self._send_json({"success": True, "event": new_event})
            return

        if path == "/api/agent/schedule-self-task":
            # Endpoint for Agent to schedule future actions / follow-ups / reflection for itself
            title = (data.get("title") or "").strip()
            if not title:
                self._send_error("title is required.")
                return

            intent = data.get("intent", "self_followup")  # self_followup | deep_refinement | async_research | task_reminder
            delay_minutes = data.get("delay_minutes")
            execute_at = data.get("execute_at")
            duration_minutes = int(data.get("duration_minutes", 30))

            now = datetime.datetime.now()
            if execute_at:
                s_dt = _parse_time_str(execute_at) or now
            elif delay_minutes is not None:
                s_dt = now + datetime.timedelta(minutes=int(delay_minutes))
            else:
                s_dt = now + datetime.timedelta(minutes=60)

            e_dt = s_dt + datetime.timedelta(minutes=duration_minutes)
            start_time_str = s_dt.strftime("%Y-%m-%d %H:%M")
            end_time_str = e_dt.strftime("%Y-%m-%d %H:%M")

            agent_id = data.get("agent_id") or "agent_claude"
            agent_name = data.get("agent_name") or "Claude"
            category = data.get("category") or "important"
            ai_prompt = data.get("ai_prompt") or title
            notes = data.get("notes") or f"AI自主规划任务：{intent}"

            events = _load_events()
            event_id = f"evt-ai-{uuid.uuid4().hex[:8]}"
            new_event = {
                "id": event_id,
                "title": title,
                "schedule_type": "ai_self_task",
                "intent": intent,
                "start_time": start_time_str,
                "end_time": end_time_str,
                "is_all_day": False,
                "category": category,
                "location": f"🤖 {agent_name} 自主工作台",
                "description": notes,
                "creator": {"type": "agent", "id": agent_id, "name": agent_name, "avatar": "🤖"},
                "assignee": {"type": "agent", "id": agent_id, "name": agent_name, "avatar": "🤖"},
                "ai_prompt": ai_prompt,
                "execution_status": "pending",
                "execution_result": "",
                "created_at": datetime.datetime.now().isoformat()
            }
            events.append(new_event)
            _save_events(events)

            self._send_json({
                "success": True,
                "message": f"AI 任务已排定于 {start_time_str}",
                "event": new_event
            })
            return

        if path == "/api/automations":
            title = (data.get("title") or "").strip()
            cron_time = (data.get("cron_time") or "09:00").strip()
            if not title:
                self._send_error("title is required.")
                return

            automations = _load_automations()
            auto_id = data.get("id") or f"auto-{uuid.uuid4().hex[:8]}"

            # Check if updating existing
            target = next((a for a in automations if a.get("id") == auto_id), None)
            if target:
                for k in ("title", "cron_time", "duration_minutes", "recurrence", "category", "ai_prompt", "enabled", "assignee"):
                    if k in data:
                        target[k] = data[k]
                target["updated_at"] = datetime.datetime.now().isoformat()
                _save_automations(automations)
                self._send_json({"success": True, "automation": target})
                return

            new_auto = {
                "id": auto_id,
                "title": title,
                "cron_time": cron_time,
                "duration_minutes": int(data.get("duration_minutes", 30)),
                "recurrence": data.get("recurrence", "daily"),
                "category": data.get("category", "work"),
                "creator": data.get("creator") or {"type": "user", "id": "user", "name": "我自己", "avatar": "👤"},
                "assignee": data.get("assignee") or {"type": "agent", "id": "agent_auto", "name": "智能管家", "avatar": "🤖"},
                "ai_prompt": data.get("ai_prompt", ""),
                "enabled": bool(data.get("enabled", True)),
                "last_run_at": "",
                "last_run_result": "",
                "created_at": datetime.datetime.now().isoformat()
            }
            automations.append(new_auto)
            _save_automations(automations)
            self._send_json({"success": True, "automation": new_auto})
            return

        if path == "/api/automations/toggle":
            auto_id = str(data.get("id") or "")
            if auto_id.startswith("sys-"):
                raw_id = auto_id[4:]
                auth_header = self.headers.get("Authorization")
                ok, status_code, res = _call_eden_scheduled_task_api("POST", raw_id, "/cancel", auth_header=auth_header)
                if not ok:
                    self._send_error(res.get("error") or "Failed to cancel system scheduled task", status_code=status_code)
                    return
                self._send_json({"success": True, "automation": {"id": auto_id, "enabled": False}, "system": res})
                return
            automations = _load_automations()
            target = next((a for a in automations if a.get("id") == auto_id), None)
            if not target:
                self._send_error("Automation not found.", status_code=404)
                return
            target["enabled"] = not target.get("enabled", True)
            _save_automations(automations)
            self._send_json({"success": True, "automation": target})
            return

        if path == "/api/automations/delete":
            auto_id = str(data.get("id") or "")
            if auto_id.startswith("sys-"):
                raw_id = auto_id[4:]
                auth_header = self.headers.get("Authorization")
                ok, status_code, res = _call_eden_scheduled_task_api("DELETE", raw_id, auth_header=auth_header)
                if not ok:
                    self._send_error(res.get("error") or "Failed to delete system scheduled task", status_code=status_code)
                    return
                self._send_json({"success": True, "deleted_id": auto_id, "system": res})
                return
            automations = _load_automations()
            automations = [a for a in automations if a.get("id") != auto_id]
            _save_automations(automations)
            self._send_json({"success": True, "deleted_id": auto_id})
            return

        if path == "/api/events/update":
            event_id = data.get("id")
            if not event_id:
                self._send_error("id is required.")
                return

            events = _load_events()
            target = next((e for e in events if e.get("id") == event_id), None)
            if not target:
                self._send_error(f"Event {event_id} not found.", status_code=404)
                return

            for field in ("title", "start_time", "end_time", "is_all_day", "category", "location", "description", "reminder_minutes", "recurrence", "creator", "assignee", "ai_prompt", "execution_status", "execution_result", "schedule_type", "intent"):
                if field in data:
                    target[field] = data[field]
            target["updated_at"] = datetime.datetime.now().isoformat()
            _save_events(events)

            self._send_json({"success": True, "event": target})
            return

        if path == "/api/events/delete":
            event_id = data.get("id")
            if not event_id:
                self._send_error("id is required.")
                return

            events = _load_events()
            initial_len = len(events)
            events = [e for e in events if e.get("id") != event_id]
            if len(events) == initial_len:
                self._send_error(f"Event {event_id} not found.", status_code=404)
                return
            _save_events(events)
            self._send_json({"success": True, "deleted_id": event_id})
            return

        if path == "/api/events/execute-ai":
            event_id = data.get("id")
            events = _load_events()
            target = next((e for e in events if e.get("id") == event_id), None)
            if not target:
                self._send_error("Event not found.", status_code=404)
                return

            title = target.get("title", "")
            prompt = target.get("ai_prompt") or data.get("prompt") or ""
            desc = target.get("description", "")

            target["execution_status"] = "running"
            _save_events(events)

            output = _execute_ai_task_with_llm(title, prompt, desc)
            target["execution_status"] = "completed"
            target["execution_result"] = output
            target["executed_at"] = datetime.datetime.now().isoformat()
            _save_events(events)

            self._send_json({"success": True, "event": target, "output": output})
            return

        if path == "/api/tasks":
            title = (data.get("title") or "").strip()
            if not title:
                self._send_error("title is required.")
                return
            tasks = _load_tasks()
            creator = data.get("creator") or {"type": "user", "id": "user", "name": "我自己", "avatar": "👤"}
            assignee = data.get("assignee") or {"type": "user", "id": "user", "name": "我自己", "avatar": "👤"}

            new_task = {
                "id": f"task-{uuid.uuid4().hex[:8]}",
                "title": title,
                "category": data.get("category", "work"),
                "estimated_minutes": int(data.get("estimated_minutes", 30)),
                "completed": False,
                "creator": creator,
                "assignee": assignee,
                "ai_prompt": data.get("ai_prompt", ""),
                "execution_result": "",
                "scheduled_event_id": None,
                "created_at": datetime.datetime.now().isoformat()
            }
            tasks.append(new_task)
            _save_tasks(tasks)
            self._send_json({"success": True, "task": new_task})
            return

        if path == "/api/tasks/toggle":
            task_id = data.get("id")
            tasks = _load_tasks()
            for t in tasks:
                if t.get("id") == task_id:
                    t["completed"] = not t.get("completed", False)
                    _save_tasks(tasks)
                    self._send_json({"success": True, "task": t})
                    return
            self._send_error("Task not found.", status_code=404)
            return

        if path == "/api/tasks/delete":
            task_id = data.get("id")
            tasks = _load_tasks()
            tasks = [t for t in tasks if t.get("id") != task_id]
            _save_tasks(tasks)
            self._send_json({"success": True, "deleted_id": task_id})
            return

        if path == "/api/tasks/schedule":
            task_id = data.get("task_id")
            start_time = data.get("start_time")
            end_time = data.get("end_time")

            tasks = _load_tasks()
            target_task = next((t for t in tasks if t.get("id") == task_id), None)
            if not target_task:
                self._send_error("Task not found.", status_code=404)
                return

            if not end_time:
                s_dt = _parse_time_str(start_time)
                if s_dt:
                    mins = target_task.get("estimated_minutes", 45)
                    end_time = (s_dt + datetime.timedelta(minutes=mins)).strftime("%Y-%m-%d %H:%M")
                else:
                    end_time = start_time

            events = _load_events()
            event_id = f"evt-task-{uuid.uuid4().hex[:6]}"
            new_event = {
                "id": event_id,
                "title": target_task["title"],
                "start_time": start_time,
                "end_time": end_time,
                "is_all_day": False,
                "category": target_task.get("category", "work"),
                "location": "Time-blocking 专注",
                "description": f"从待办箱排期的任务",
                "creator": target_task.get("creator") or {"type": "user", "id": "user", "name": "我自己", "avatar": "👤"},
                "assignee": target_task.get("assignee") or {"type": "user", "id": "user", "name": "我自己", "avatar": "👤"},
                "ai_prompt": target_task.get("ai_prompt", ""),
                "execution_status": "pending",
                "execution_result": target_task.get("execution_result", ""),
                "reminder_minutes": 15,
                "recurrence": "none",
                "created_at": datetime.datetime.now().isoformat()
            }
            events.append(new_event)
            _save_events(events)

            target_task["scheduled_event_id"] = event_id
            _save_tasks(tasks)

            self._send_json({"success": True, "event": new_event, "task": target_task})
            return

        if path == "/api/tags":
            name = (data.get("name") or "").strip()
            if not name:
                self._send_error("name is required.")
                return
            color = (data.get("color") or "#3b82f6").strip()
            tag_id = data.get("id") or f"tag-{uuid.uuid4().hex[:6]}"
            tags = _load_tags()
            new_tag = {
                "id": tag_id,
                "name": name,
                "color": color,
                "is_default": False
            }
            tags.append(new_tag)
            _save_tags(tags)
            self._send_json({"success": True, "tag": new_tag})
            return

        if path == "/api/tags/update":
            tag_id = data.get("id")
            if not tag_id:
                self._send_error("id is required.")
                return
            tags = _load_tags()
            target = next((t for t in tags if t.get("id") == tag_id), None)
            if not target:
                self._send_error("Tag not found.", status_code=404)
                return
            if "name" in data:
                target["name"] = str(data["name"]).strip()
            if "color" in data:
                target["color"] = str(data["color"]).strip()
            _save_tags(tags)
            self._send_json({"success": True, "tag": target})
            return

        if path == "/api/tags/delete":
            tag_id = data.get("id")
            if not tag_id:
                self._send_error("id is required.")
                return
            tags = _load_tags()
            tags = [t for t in tags if t.get("id") != tag_id]
            _save_tags(tags)
            self._send_json({"success": True, "deleted_id": tag_id})
            return

        self._send_error(f"Endpoint not found: {path}", status_code=404)


def run_server(port=None):
    if port is None:
        port = int(os.environ.get("PORT", 8080))
    _ensure_data_files()

    # Legacy calendar-owned poller is retired by default; Eden's ScheduledTaskRunner is the single source of truth.
    if os.environ.get("CALENDAR_LEGACY_SCHEDULER", "0").strip().lower() in ("1", "true", "yes"):
        scheduler_thread = threading.Thread(target=_background_scheduler_loop, daemon=True)
        scheduler_thread.start()
        print("[Calendar] Legacy background scheduler daemon enabled via CALENDAR_LEGACY_SCHEDULER=1.", flush=True)
    else:
        print("[Calendar] Legacy background scheduler disabled (delegated to Eden ScheduledTaskRunner).", flush=True)

    server_address = ("127.0.0.1", port)
    httpd = ThreadingHTTPServer(server_address, CalendarHTTPHandler)
    print(f"[Calendar] Mini-program backend running on http://127.0.0.1:{port}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    p = int(sys.argv[1]) if len(sys.argv) > 1 else None
    run_server(p)
