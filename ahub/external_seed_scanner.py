"""Read-only scanner, SQLite persistent index & Seed bridge for local AI histories.

Design goals:
1. Persistent local SQLite index (`~/.eden/external_seed_index.db` by default)
   so restarts never re-parse unchanged files and queries/pagination run in
   milliseconds.
2. Initial scan caps each external source at `INITIAL_MAX_PER_SOURCE` (1000)
   most-recent conversations, then grows organically as the user chats in new
   sessions without dragging tens of thousands of ancient sessions into UI.
3. Read-only access to all source apps; full conversation transcripts are
   loaded on demand only when opened or synced into Seed/Tree.
"""

from __future__ import annotations

import asyncio
import datetime
import importlib.util
import json
import os
import re
import sqlite3
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

EXTERNAL_CAPTURE_PREFIX = "external:"
INITIAL_MAX_PER_SOURCE = 1000

EXTERNAL_SOURCE_DEFS: Dict[str, Dict[str, Any]] = {
    "claude": {
        "label": "Claude Code",
        "merge_agent_ids": ("claude-code", "claude"),
        "capture_key": "external:claude",
        "source_host": "claude.local",
    },
    "codex": {
        "label": "Codex",
        "merge_agent_ids": ("codex",),
        "capture_key": "external:codex",
        "source_host": "codex.local",
    },
    "hermes": {
        "label": "Hermes",
        "merge_agent_ids": ("hermes",),
        "capture_key": "external:hermes",
        "source_host": "hermes.local",
    },
    "antigravity": {
        "label": "Antigravity",
        "merge_agent_ids": ("antigravity",),
        "capture_key": "external:antigravity",
        "source_host": "antigravity.local",
    },
    "cursor": {
        "label": "Cursor",
        "merge_agent_ids": ("cursor",),
        "capture_key": "external:cursor",
        "source_host": "cursor.local",
    },
    "trae": {
        "label": "Trae IDE",
        "merge_agent_ids": ("trae",),
        "capture_key": "external:trae",
        "source_host": "trae.local",
    },
    "workbuddy": {
        "label": "WorkBuddy",
        "merge_agent_ids": ("workbuddy",),
        "capture_key": "external:workbuddy",
        "source_host": "workbuddy.local",
    },
    "douchat": {
        "label": "豆包工作",
        "merge_agent_ids": ("douchat",),
        "capture_key": "external:douchat",
        "source_host": "douchat.local",
    },
    "deepseek": {
        "label": "DeepSeek",
        "merge_agent_ids": ("deepseek",),
        "capture_key": "external:deepseek",
        "source_host": "deepseek.local",
    },
    "openclaw": {
        "label": "OpenClaw",
        "merge_agent_ids": ("openclaw",),
        "capture_key": "external:openclaw",
        "source_host": "openclaw.local",
    },
}

_TREE_SEED_MOD: Any = None
_REFRESH_TTL_SECONDS = 120.0
_LAST_SCAN_MONO = 0.0
_INDEX_LOCK = threading.Lock()
_HEAD_READ_BYTES = 65536


def _default_index_db_path() -> Path:
    override = os.environ.get("EDEN_EXTERNAL_SEED_INDEX_DB", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".eden" / "external_seed_index.db"


def _open_index_db(db_path: Optional[Path] = None) -> sqlite3.Connection:
    path = db_path or _default_index_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS external_conversations (
            source TEXT NOT NULL,
            conv_id TEXT NOT NULL,
            title TEXT NOT NULL,
            preview TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            mtime REAL NOT NULL DEFAULT 0,
            file_path TEXT NOT NULL DEFAULT '',
            file_size INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (source, conv_id)
        );
        CREATE INDEX IF NOT EXISTS idx_ext_conv_source_mtime
            ON external_conversations (source, mtime DESC);
        CREATE INDEX IF NOT EXISTS idx_ext_conv_mtime
            ON external_conversations (mtime DESC);

        CREATE TABLE IF NOT EXISTS external_source_state (
            source TEXT PRIMARY KEY,
            initialized_at REAL NOT NULL DEFAULT 0,
            last_scanned_at REAL NOT NULL DEFAULT 0,
            watermark_mtime REAL NOT NULL DEFAULT 0
        );
        """
    )
    return conn


def _load_tree_seed() -> Any:
    global _TREE_SEED_MOD
    if _TREE_SEED_MOD is not None:
        return _TREE_SEED_MOD
    script_path = Path(__file__).resolve().parent / "agent_skills" / "tree" / "scripts" / "tree_seed.py"
    if not script_path.is_file():
        raise FileNotFoundError(f"tree_seed.py not found at {script_path}")
    spec = importlib.util.spec_from_file_location("_ahub_tree_seed", script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load module spec for {script_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _TREE_SEED_MOD = module
    return module


def external_capture_key(source: str) -> str:
    sid = str(source or "").strip().lower()
    meta = EXTERNAL_SOURCE_DEFS.get(sid)
    if meta:
        return str(meta["capture_key"])
    return f"{EXTERNAL_CAPTURE_PREFIX}{sid}"


def is_external_source_excluded(
    source: str,
    excluded_keys: Optional[Iterable[str]] = None,
    conversation_id: str = "",
) -> bool:
    if not excluded_keys:
        return False
    excluded = {str(item).strip() for item in excluded_keys if item}
    if not excluded:
        return False
    sid = str(source or "").strip().lower()
    cap_key = external_capture_key(sid)
    if cap_key in excluded or sid in excluded:
        return True
    meta = EXTERNAL_SOURCE_DEFS.get(sid) or {}
    for agent_id in meta.get("merge_agent_ids") or ():
        if str(agent_id) in excluded:
            return True
    if conversation_id and str(conversation_id) in excluded:
        return True
    return False


def _mtime_to_iso(mtime: Any) -> str:
    try:
        ts = float(mtime or 0)
    except (TypeError, ValueError):
        ts = 0.0
    if ts <= 0:
        return datetime.datetime.now().isoformat(timespec="seconds")
    try:
        return datetime.datetime.fromtimestamp(ts).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return datetime.datetime.now().isoformat(timespec="seconds")


_USER_REQUEST_RE = re.compile(r"<USER_REQUEST>\s*([\s\S]*?)\s*</USER_REQUEST>", re.IGNORECASE)
_PLACEHOLDER_TITLE_RE = re.compile(r"^(?:conversation:[0-9a-f-]+|session\s+[0-9a-f-]+)$", re.IGNORECASE)
_ABS_PATH_SUFFIX_RE = re.compile(r"\s*\(/(?:Users|home|var|tmp|opt|etc)/[^)]*\)\s*$")


def _clean_display_title(raw_title: str, first_user: str) -> str:
    t = str(raw_title or "").replace("\n", " ").strip()
    u = str(first_user or "").replace("\n", " ").strip()

    if _PLACEHOLDER_TITLE_RE.match(t):
        t = ""
    t = _ABS_PATH_SUFFIX_RE.sub("", t).strip()

    # If title is only a bare filesystem path or workspace folder name and we have a real user utterance,
    # prefer the user utterance so cards show what the chat is actually about.
    if u:
        if not t or t.startswith("/") or len(t) <= 2 or t.lower() == u.lower() or u.lower().startswith(t.lower()):
            return u[:95]
        # Avoid repeating the same text as "A | A"
        if t.lower().startswith(u[:20].lower()):
            return t[:95]
        return f"{u[:70]}"
    return t[:95]


def _extract_fast_title_from_jsonl(tree_seed: Any, sid: str, path: Path) -> str:
    """Read the head of a JSONL session file to extract a clean human-readable title."""
    title = ""
    first_user = ""
    try:
        if sid == "deepseek":
            _, parsed_title, umsgs = tree_seed.parse_deepseek_session(path)
            title = parsed_title or ""
            first_user = umsgs[0][:95] if umsgs else ""
        else:
            # Codex sessions often start with large system/MCP declarations; read up to 256KB for codex
            read_bytes = 262144 if sid == "codex" else _HEAD_READ_BYTES
            with path.open("rb") as fh:
                chunk = fh.read(read_bytes)
            lines = chunk.decode("utf-8", errors="ignore").splitlines()
            for raw_line in lines[:240]:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue

                if sid == "antigravity":
                    otype = str(obj.get("type") or "").upper()
                    role = str(obj.get("role") or "").lower()
                    if otype in ("USER_INPUT", "USER") or role == "user":
                        raw = obj.get("content") or obj.get("text") or obj.get("message")
                        raw_str = tree_seed.extract_text_from_content(raw)
                        m = _USER_REQUEST_RE.search(raw_str)
                        extracted = m.group(1) if m else raw_str
                        txt = tree_seed.clean_chat_text(extracted, max_len=160)
                        if txt:
                            first_user = txt
                            break
                elif sid == "claude":
                    if obj.get("type") == "summary" and not title:
                        title = str(obj.get("summary") or "").strip()
                    elif obj.get("type") == "user":
                        msg = obj.get("message") or {}
                        raw = msg.get("content") if isinstance(msg, dict) else msg
                        txt = tree_seed.clean_chat_text(tree_seed.extract_text_from_content(raw), max_len=160)
                        if txt:
                            first_user = txt
                            break
                elif sid == "codex":
                    otype = obj.get("type")
                    payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
                    if otype == "session_meta" and not title:
                        cwd = str(payload.get("cwd") or "").strip()
                        if cwd:
                            title = Path(cwd).name
                    elif otype == "event_msg" and payload.get("type") == "user_message":
                        txt = tree_seed.clean_chat_text(str(payload.get("message") or ""), max_len=160)
                        if txt:
                            first_user = txt
                            break
                    elif otype == "response_item" and payload.get("role") == "user":
                        txt = tree_seed.clean_chat_text(
                            tree_seed.extract_text_from_content(payload.get("content")),
                            max_len=160,
                        )
                        if txt:
                            first_user = txt
                            break
                elif sid == "workbuddy":
                    role = str(obj.get("role") or obj.get("type") or "").lower()
                    if role == "user":
                        raw = obj.get("content") or obj.get("text") or (obj.get("message") or {}).get("content")
                        txt = tree_seed.clean_chat_text(tree_seed.extract_text_from_content(raw), max_len=160)
                        if txt:
                            first_user = txt
                            break
    except Exception:
        pass

    if not first_user:
        try:
            if sid == "claude":
                _, parsed_title, umsgs = tree_seed.parse_claude_session(path)
                title = title or parsed_title
            elif sid == "codex":
                _, parsed_title, umsgs = tree_seed.parse_codex_session(path)
                title = title or parsed_title
            elif sid == "antigravity":
                _, parsed_title, umsgs = tree_seed.parse_antigravity_session(path)
                title = title or parsed_title
            elif sid == "workbuddy":
                _, parsed_title, umsgs = tree_seed.parse_workbuddy_session(path)
                title = title or parsed_title
            else:
                umsgs = []
            first_user = umsgs[0][:95] if umsgs else ""
        except Exception:
            pass

    display = _clean_display_title(title, first_user)
    return tree_seed.redact_all(display)[:95] if display else ""


def _upsert_source_rows(
    conn: sqlite3.Connection,
    source: str,
    candidates: List[Dict[str, Any]],
    *,
    init_cap: int = INITIAL_MAX_PER_SOURCE,
) -> int:
    """Apply initial-cap or incremental-growth upsert into SQLite index."""
    now = time.time()
    state_row = conn.execute(
        "SELECT initialized_at, watermark_mtime FROM external_source_state WHERE source = ?",
        (source,),
    ).fetchone()

    candidates_sorted = sorted(candidates, key=lambda c: float(c.get("mtime") or 0.0), reverse=True)
    is_initial = state_row is None or float(state_row["initialized_at"] or 0.0) <= 0.0

    if is_initial:
        selected = candidates_sorted[: max(1, int(init_cap))]
        watermark = float(selected[-1]["mtime"]) if selected else now
    else:
        watermark = float(state_row["watermark_mtime"] or 0.0)
        # Existing rows + any new sessions newer than the initial watermark
        existing_ids = {
            r[0]
            for r in conn.execute(
                "SELECT conv_id FROM external_conversations WHERE source = ?",
                (source,),
            ).fetchall()
        }
        selected = [
            c
            for c in candidates_sorted
            if c["conv_id"] in existing_ids or float(c.get("mtime") or 0.0) >= watermark
        ]

    upserted = 0
    if selected:
        conn.executemany(
            """
            INSERT INTO external_conversations
                (source, conv_id, title, preview, updated_at, mtime, file_path, file_size)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source, conv_id) DO UPDATE SET
                title = excluded.title,
                preview = excluded.preview,
                updated_at = excluded.updated_at,
                mtime = excluded.mtime,
                file_path = excluded.file_path,
                file_size = excluded.file_size
            """,
            [
                (
                    source,
                    c["conv_id"],
                    c["title"],
                    c["preview"],
                    _mtime_to_iso(c["mtime"]),
                    float(c["mtime"] or 0.0),
                    str(c.get("file_path") or ""),
                    int(c.get("file_size") or 0),
                )
                for c in selected
            ],
        )
        upserted = len(selected)

    conn.execute(
        """
        INSERT INTO external_source_state (source, initialized_at, last_scanned_at, watermark_mtime)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(source) DO UPDATE SET
            last_scanned_at = excluded.last_scanned_at
        """,
        (source, now, now, watermark),
    )
    return upserted


def _refresh_index_sync(
    *,
    force_refresh: bool = False,
    db_path: Optional[Path] = None,
    init_cap: int = INITIAL_MAX_PER_SOURCE,
) -> None:
    global _LAST_SCAN_MONO
    now_mono = time.monotonic()
    with _INDEX_LOCK:
        if not force_refresh and _LAST_SCAN_MONO > 0 and (now_mono - _LAST_SCAN_MONO) < _REFRESH_TTL_SECONDS:
            return

        conn = _open_index_db(db_path)
        try:
            tree_seed = _load_tree_seed()
            discovered = tree_seed.scan_all_local_sources(None)

            # Preload existing file stats per source so unchanged files are skipped in O(1)
            existing_meta: Dict[Tuple[str, str], Tuple[float, int, str]] = {}
            for row in conn.execute(
                "SELECT source, conv_id, mtime, file_size, title FROM external_conversations"
            ).fetchall():
                existing_meta[(row["source"], row["conv_id"])] = (
                    float(row["mtime"] or 0.0),
                    int(row["file_size"] or 0),
                    str(row["title"] or ""),
                )

            # 1. File-based JSONL sources
            for sid in ("claude", "codex", "antigravity", "workbuddy", "deepseek"):
                info = discovered.get(sid)
                if not info or not info.get("available"):
                    continue
                state_row = conn.execute(
                    "SELECT initialized_at, watermark_mtime FROM external_source_state WHERE source = ?",
                    (sid,),
                ).fetchone()
                is_initial = state_row is None or float(state_row["initialized_at"] or 0.0) <= 0.0
                watermark = float(state_row["watermark_mtime"] or 0.0) if not is_initial else 0.0

                # Stat and sort newest first before parsing file heads so init_cap skips ancient files immediately
                file_entries: List[Tuple[float, int, str, Path]] = []
                for fp_str in info.get("chat_files") or []:
                    p = Path(fp_str)
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    if sid == "antigravity":
                        raw_id = p.parent.parent.parent.name if len(p.parents) >= 3 else p.stem
                    elif sid == "deepseek":
                        raw_id = p.parent.name
                    else:
                        raw_id = p.stem
                    file_entries.append((st.st_mtime, st.st_size, raw_id, p))

                file_entries.sort(key=lambda item: item[0], reverse=True)
                candidates: List[Dict[str, Any]] = []
                for mtime, fsize, raw_id, p in file_entries:
                    if is_initial and len(candidates) >= init_cap:
                        break
                    cached = existing_meta.get((sid, raw_id))
                    if not is_initial and cached is None and mtime < watermark:
                        # Older than initial watermark and never indexed -> skip
                        continue
                    if cached and abs(cached[0] - mtime) < 1e-3 and cached[1] == fsize and cached[2]:
                        # Unchanged file -> already up to date in SQLite, keep in candidate set with zero I/O
                        candidates.append(
                            {
                                "conv_id": raw_id,
                                "title": cached[2],
                                "preview": cached[2],
                                "mtime": mtime,
                                "file_path": str(p),
                                "file_size": fsize,
                            }
                        )
                        continue
                    display = _extract_fast_title_from_jsonl(tree_seed, sid, p)
                    if not display:
                        continue
                    candidates.append(
                        {
                            "conv_id": raw_id,
                            "title": display,
                            "preview": display,
                            "mtime": mtime,
                            "file_path": str(p),
                            "file_size": fsize,
                        }
                    )
                _upsert_source_rows(conn, sid, candidates, init_cap=init_cap)

            # 2. Trae workspaceStorage
            if discovered.get("trae", {}).get("base_path"):
                ws_dir = Path(discovered["trae"]["base_path"]) / "User/workspaceStorage"
                trae_candidates: List[Dict[str, Any]] = []
                if ws_dir.is_dir():
                    for ws in ws_dir.iterdir():
                        st_path = ws / "state.vscdb"
                        if not st_path.is_file():
                            continue
                        try:
                            ws_json = ws / "workspace.json"
                            ws_label = ""
                            if ws_json.is_file():
                                try:
                                    fld = json.loads(ws_json.read_text(encoding="utf-8")).get("folder", "")
                                    if fld:
                                        ws_label = urllib.parse.unquote(fld.split("/")[-1])
                                except Exception:
                                    pass
                            sconn = tree_seed._connect_sqlite_ro(st_path)
                            rows = sconn.execute(
                                "SELECT value FROM ItemTable WHERE key LIKE 'memento/icube-ai-%chat-storage-%'"
                            ).fetchall()
                            sconn.close()
                            for (v,) in rows:
                                try:
                                    obj = json.loads(v)
                                except Exception:
                                    continue
                                if not isinstance(obj, dict):
                                    continue
                                for s in obj.get("list", []):
                                    if not isinstance(s, dict):
                                        continue
                                    msgs = s.get("messages")
                                    if not isinstance(msgs, list) or not msgs:
                                        continue
                                    raw_id = str(s.get("sessionId") or s.get("id") or "").strip()
                                    if not raw_id:
                                        continue
                                    title = str(s.get("title") or s.get("name") or "").replace("\n", " ").strip()
                                    mtime = tree_seed._ts_to_seconds(s.get("updatedAt") or s.get("createdAt") or 0)
                                    first_user_msg = ""
                                    for m in msgs:
                                        if isinstance(m, dict) and str(m.get("role", "")).lower() == "user":
                                            first_user_msg = tree_seed.extract_text_from_content(
                                                m.get("content") or m.get("text")
                                            ).strip()
                                            if first_user_msg:
                                                break
                                    display = title or (first_user_msg[:60] if first_user_msg else f"Session {raw_id[:8]}")
                                    if ws_label and ws_label not in display:
                                        display = f"{display} ({ws_label})"
                                    display = tree_seed.redact_all(display)[:95]
                                    trae_candidates.append(
                                        {
                                            "conv_id": raw_id,
                                            "title": display,
                                            "preview": display,
                                            "mtime": mtime,
                                            "file_path": str(st_path),
                                            "file_size": 0,
                                        }
                                    )
                        except Exception:
                            pass
                _upsert_source_rows(conn, "trae", trae_candidates, init_cap=init_cap)

            # 3. Cursor SQLite
            if discovered.get("cursor", {}).get("db_path"):
                db_p = discovered["cursor"]["db_path"]
                cursor_candidates: List[Dict[str, Any]] = []
                try:
                    sconn = tree_seed._connect_sqlite_ro(db_p)
                    rows = sconn.execute(
                        "SELECT key, value FROM cursorDiskKV WHERE key LIKE 'composerData:%' ORDER BY rowid DESC"
                    ).fetchall()
                    sconn.close()
                    for key, val in rows:
                        try:
                            obj = json.loads(val or "{}")
                        except Exception:
                            continue
                        if not isinstance(obj, dict):
                            continue
                        has_conv = isinstance(obj.get("conversation"), list) and len(obj["conversation"]) > 0
                        has_headers = (
                            isinstance(obj.get("fullConversationHeadersOnly"), list)
                            and len(obj["fullConversationHeadersOnly"]) > 0
                        )
                        if not (has_conv or has_headers):
                            continue
                        cid = str(obj.get("composerId") or key.split(":", 1)[-1]).strip()
                        if not cid:
                            continue
                        mtime = tree_seed._ts_to_seconds(obj.get("lastUpdatedAt") or obj.get("createdAt") or 0)
                        title = tree_seed.redact_all(
                            str(obj.get("name") or obj.get("text") or "").replace("\n", " ").strip()
                        )[:95]
                        if not title:
                            title = f"Composer {cid[:8]}"
                        cursor_candidates.append(
                            {
                                "conv_id": cid,
                                "title": title,
                                "preview": title,
                                "mtime": mtime,
                                "file_path": str(db_p),
                                "file_size": 0,
                            }
                        )
                except Exception:
                    pass
                _upsert_source_rows(conn, "cursor", cursor_candidates, init_cap=init_cap)

            # 4. Douchat SQLite
            if discovered.get("douchat", {}).get("db_path"):
                db_p = discovered["douchat"]["db_path"]
                douchat_candidates: List[Dict[str, Any]] = []
                try:
                    sconn = tree_seed._connect_sqlite_ro(db_p)
                    rows = sconn.execute("SELECT id, updatedAt, data FROM conversations ORDER BY updatedAt DESC").fetchall()
                    sconn.close()
                    for cid, updated_at, cdata in rows:
                        try:
                            cobj = json.loads(cdata or "{}")
                        except Exception:
                            cobj = {}
                        if not isinstance(cobj, dict):
                            cobj = {}
                        cid_str = str(cid or "").strip()
                        if not cid_str:
                            continue
                        cname = tree_seed.redact_all(str(cobj.get("name") or cid_str))[:95]
                        mtime = tree_seed._ts_to_seconds(updated_at or 0)
                        douchat_candidates.append(
                            {
                                "conv_id": cid_str,
                                "title": cname,
                                "preview": cname,
                                "mtime": mtime,
                                "file_path": str(db_p),
                                "file_size": 0,
                            }
                        )
                except Exception:
                    pass
                _upsert_source_rows(conn, "douchat", douchat_candidates, init_cap=init_cap)

            # 5. Hermes SQLite
            if discovered.get("hermes", {}).get("db_path"):
                db_p = discovered["hermes"]["db_path"]
                hermes_candidates: List[Dict[str, Any]] = []
                try:
                    sconn = tree_seed._connect_sqlite_ro(db_p)
                    norm_ts_expr = (
                        "CASE WHEN COALESCE(last_activity_at, started_at, 0) > 1000000000000 "
                        "THEN COALESCE(last_activity_at, started_at, 0) / 1000.0 "
                        "ELSE COALESCE(last_activity_at, started_at, 0) END"
                    )
                    rows = sconn.execute(
                        f"SELECT id, COALESCE(title, id), ({norm_ts_expr}) AS ts, COALESCE(message_count, 0) "
                        "FROM sessions WHERE COALESCE(message_count, 0) > 0 ORDER BY ts DESC"
                    ).fetchall()
                    sconn.close()
                    for sid_val, stitle, ts, mcnt in rows:
                        stitle_str = str(stitle or "")
                        low_title = stitle_str.strip().lower()
                        if low_title.startswith(("[eden runtime context]", "这是 ahub 的私有 ai 主动检查")):
                            continue
                        raw_id = str(sid_val or "").strip()
                        if not raw_id:
                            continue
                        sec = tree_seed._ts_to_seconds(ts)
                        title = f"{tree_seed.redact_all(stitle_str)[:75]} ({mcnt} 条消息)"
                        hermes_candidates.append(
                            {
                                "conv_id": raw_id,
                                "title": title,
                                "preview": title,
                                "mtime": sec,
                                "file_path": str(db_p),
                                "file_size": 0,
                            }
                        )
                except Exception:
                    pass
                _upsert_source_rows(conn, "hermes", hermes_candidates, init_cap=init_cap)

            conn.commit()
            _LAST_SCAN_MONO = time.monotonic()
        finally:
            conn.close()


def _row_to_conversation_dict(row: sqlite3.Row) -> Dict[str, Any]:
    sid = str(row["source"])
    meta = EXTERNAL_SOURCE_DEFS.get(sid) or {
        "label": sid,
        "merge_agent_ids": (sid,),
        "capture_key": external_capture_key(sid),
        "source_host": f"{sid}.local",
    }
    raw_id = str(row["conv_id"])
    return {
        "source": sid,
        "sourceLabel": meta["label"],
        "captureKey": meta["capture_key"],
        "sourceHost": meta["source_host"],
        "mergeAgentIds": list(meta["merge_agent_ids"]),
        "convId": raw_id,
        "ref": f"{sid}:{raw_id[:12]}",
        "title": str(row["title"] or ""),
        "preview": str(row["preview"] or row["title"] or ""),
        "updatedAt": str(row["updated_at"] or ""),
        "mtime": float(row["mtime"] or 0.0),
        "isExternal": True,
    }


def _query_sources_sync(
    *,
    force_refresh: bool = False,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    _refresh_index_sync(force_refresh=force_refresh, db_path=db_path)
    conn = _open_index_db(db_path)
    try:
        rows = conn.execute(
            """
            SELECT source, COUNT(*) AS cnt, MAX(mtime) AS max_mtime, MAX(updated_at) AS max_updated
            FROM external_conversations
            GROUP BY source
            ORDER BY max_mtime DESC
            """
        ).fetchall()
    finally:
        conn.close()

    sources: List[Dict[str, Any]] = []
    for r in rows:
        sid = str(r["source"])
        meta = EXTERNAL_SOURCE_DEFS.get(sid)
        if not meta:
            continue
        cnt = int(r["cnt"] or 0)
        if cnt <= 0:
            continue
        sources.append(
            {
                "source": sid,
                "label": meta["label"],
                "captureKey": meta["capture_key"],
                "sourceHost": meta["source_host"],
                "mergeAgentIds": list(meta["merge_agent_ids"]),
                "available": True,
                "totalCount": cnt,
                "loadedCount": cnt,
                "updatedAt": str(r["max_updated"] or _mtime_to_iso(r["max_mtime"])),
                "latestMtime": float(r["max_mtime"] or 0.0),
            }
        )
    return {
        "sources": sources,
        "scannedAt": datetime.datetime.now().isoformat(timespec="seconds"),
    }


def _query_conversations_sync(
    *,
    source: str = "",
    query: str = "",
    offset: int = 0,
    limit: int = 50,
    force_refresh: bool = False,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    _refresh_index_sync(force_refresh=force_refresh, db_path=db_path)

    src_list = [s.strip().lower() for s in str(source or "").split(",") if s.strip()]
    q = str(query or "").strip()
    safe_offset = max(0, int(offset or 0))
    safe_limit = int(limit or 0)

    where_clauses: List[str] = []
    params: List[Any] = []
    if src_list:
        placeholders = ",".join("?" for _ in src_list)
        where_clauses.append(f"source IN ({placeholders})")
        params.extend(src_list)
    if q:
        like_pat = f"%{q}%"
        where_clauses.append("(title LIKE ? COLLATE NOCASE OR conv_id LIKE ? COLLATE NOCASE)")
        params.extend([like_pat, like_pat])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    conn = _open_index_db(db_path)
    try:
        total = int(
            conn.execute(f"SELECT COUNT(*) FROM external_conversations {where_sql}", params).fetchone()[0]
        )
        source_counts: Dict[str, int] = {}
        if q:
            q_pat = f"%{q}%"
            for r in conn.execute(
                """
                SELECT source, COUNT(*) AS cnt
                FROM external_conversations
                WHERE title LIKE ? COLLATE NOCASE OR conv_id LIKE ? COLLATE NOCASE
                GROUP BY source
                """,
                (q_pat, q_pat),
            ).fetchall():
                source_counts[str(r["source"])] = int(r["cnt"] or 0)

        sql = f"SELECT * FROM external_conversations {where_sql} ORDER BY mtime DESC"
        query_params = list(params)
        if safe_limit > 0:
            sql += " LIMIT ? OFFSET ?"
            query_params.extend([safe_limit, safe_offset])
        rows = conn.execute(sql, query_params).fetchall()
    finally:
        conn.close()

    convs = [_row_to_conversation_dict(r) for r in rows]
    has_more = (safe_offset + len(convs)) < total if safe_limit > 0 else False
    sources_info = _query_sources_sync(force_refresh=False, db_path=db_path)
    return {
        "sources": sources_info["sources"],
        "conversations": convs,
        "total": total,
        "offset": safe_offset,
        "limit": safe_limit,
        "hasMore": has_more,
        "sourceCounts": source_counts,
        "scannedAt": sources_info["scannedAt"],
    }


async def list_external_sources(
    *,
    force_refresh: bool = False,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    return await asyncio.to_thread(
        _query_sources_sync,
        force_refresh=force_refresh,
        db_path=db_path,
    )


async def scan_external_conversations(
    *,
    source: str = "",
    query: str = "",
    offset: int = 0,
    limit: int = 50,
    force_refresh: bool = False,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    return await asyncio.to_thread(
        _query_conversations_sync,
        source=source,
        query=query,
        offset=offset,
        limit=limit,
        force_refresh=force_refresh,
        db_path=db_path,
    )


def _read_external_detail_sync(source: str, conv_id: str) -> Dict[str, Any]:
    sid = str(source or "").strip().lower()
    cid = str(conv_id or "").strip()
    if sid not in EXTERNAL_SOURCE_DEFS:
        raise ValueError(f"Unsupported external source: {sid}")
    if not cid:
        raise ValueError("conv_id is required")

    tree_seed = _load_tree_seed()
    title, turns = tree_seed._read_session_turns(sid, cid, keep_code=True)
    meta = EXTERNAL_SOURCE_DEFS[sid]
    messages: List[Dict[str, Any]] = []
    for idx, (role, text) in enumerate(turns or []):
        norm_role = "user" if str(role or "").strip().lower() in ("user", "human") else "assistant"
        content = str(text or "").strip()
        if not content:
            continue
        messages.append(
            {
                "id": f"{sid}-{cid[:12]}-{idx}",
                "role": norm_role,
                "senderName": "" if norm_role == "user" else meta["label"],
                "content": content,
            }
        )

    return {
        "source": sid,
        "sourceLabel": meta["label"],
        "captureKey": meta["capture_key"],
        "sourceHost": meta["source_host"],
        "convId": cid,
        "title": str(title or "").strip() or f"{meta['label']} 对话",
        "messages": messages,
    }


async def read_external_conversation_messages(source: str, conv_id: str) -> Dict[str, Any]:
    return await asyncio.to_thread(_read_external_detail_sync, source, conv_id)


async def sync_external_histories_to_seed(
    db_manager: Any,
    *,
    excluded_keys: Optional[Iterable[str]] = None,
    max_per_source: int = 15,
    max_total: int = 80,
    days: int = 30,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Incrementally mirror recent external client conversations into Seed DB.

    Enabled by default for all detected external clients unless explicitly
    excluded in `excluded_room_ids`. Safe and idempotent: `ingest_conversation`
    deduplicates by message content hash and preserves distillation cursors.
    """
    from ahub.seed_intake import EXTERNAL_CLI_SOURCE_KIND, ingest_conversation

    scanned = await scan_external_conversations(limit=500, force_refresh=force_refresh)
    cutoff_ts = (time.time() - days * 86400.0) if days and days > 0 else 0.0

    per_source_count: Dict[str, int] = {}
    synced = 0
    skipped_excluded = 0
    skipped_empty = 0
    errors = 0

    for item in scanned.get("conversations") or []:
        if synced >= max_total:
            break
        sid = str(item.get("source") or "").strip().lower()
        conv_id = str(item.get("convId") or "").strip()
        if not sid or not conv_id:
            continue
        if is_external_source_excluded(sid, excluded_keys, conversation_id=conv_id):
            skipped_excluded += 1
            continue
        if per_source_count.get(sid, 0) >= max_per_source:
            continue
        mtime = float(item.get("mtime") or 0.0)
        if cutoff_ts > 0 and mtime > 0 and mtime < cutoff_ts:
            continue

        try:
            detail = await read_external_conversation_messages(sid, conv_id)
        except Exception:
            errors += 1
            continue

        messages = detail.get("messages") or []
        if not messages:
            skipped_empty += 1
            continue

        meta = EXTERNAL_SOURCE_DEFS.get(sid) or {}
        payload = {
            "captureKey": detail["captureKey"],
            "sourceHost": detail["sourceHost"],
            "sourceKind": EXTERNAL_CLI_SOURCE_KIND,
            "conversationId": conv_id,
            "title": detail.get("title") or item.get("title") or "",
            "sourceUpdatedAt": item.get("updatedAt"),
            "messages": messages,
            "metadata": {
                "isExternal": True,
                "externalSource": sid,
                "sourceLabel": detail["sourceLabel"],
                "mergeAgentIds": list(meta.get("merge_agent_ids") or ()),
            },
        }
        try:
            res = await ingest_conversation(db_manager, payload)
            if res.get("accepted"):
                synced += 1
                per_source_count[sid] = per_source_count.get(sid, 0) + 1
        except Exception:
            errors += 1

    return {
        "synced": synced,
        "skippedExcluded": skipped_excluded,
        "skippedEmpty": skipped_empty,
        "errors": errors,
        "perSource": per_source_count,
    }
