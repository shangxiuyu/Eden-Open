import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional


MAX_TEXT_CHARS = 20000
MAX_DB_ROWS = 8


def _home() -> Path:
    return Path.home()


def _safe_stat(path: Path) -> Dict[str, Any]:
    st = path.stat()
    return {
        "path": str(path),
        "size": st.st_size,
        "updatedAt": int(st.st_mtime * 1000),
        "exists": True,
    }


def _read_text(path: Path, max_chars: int = MAX_TEXT_CHARS) -> Dict[str, Any]:
    meta = _safe_stat(path)
    with path.open("r", encoding="utf-8", errors="replace") as f:
        text = f.read(max_chars + 1)
    truncated = len(text) > max_chars
    meta.update({
        "content": text[:max_chars],
        "truncated": truncated,
        "contentLength": meta["size"],
    })
    return meta


def _count_table(conn: sqlite3.Connection, table: str) -> Optional[int]:
    try:
        row = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()
        return int(row[0]) if row else None
    except sqlite3.Error:
        return None


def _sqlite_summary(path: Path, interesting: Optional[List[str]] = None) -> Dict[str, Any]:
    meta = _safe_stat(path)
    uri = f"file:{path}?mode=ro"
    tables: List[Dict[str, Any]] = []
    samples: List[Dict[str, Any]] = []
    with sqlite3.connect(uri, uri=True, timeout=1.0) as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view') ORDER BY name"
        ).fetchall()
        names = [r[0] for r in rows if not str(r[0]).startswith("__drizzle")]
        for name in names:
            tables.append({"name": name, "count": _count_table(conn, name)})

        for table in interesting or []:
            if table not in names:
                continue
            try:
                if table == "memory_fts":
                    for row in conn.execute(
                        "SELECT path, scope, type, body, last_indexed_at FROM memory_fts "
                        "ORDER BY last_indexed_at DESC LIMIT ?",
                        (MAX_DB_ROWS,),
                    ):
                        body = row[3] or ""
                        samples.append({
                            "table": table,
                            "title": os.path.basename(row[0] or "") or row[2] or table,
                            "path": row[0],
                            "meta": " · ".join([x for x in [row[1], row[2]] if x]),
                            "content": body[:MAX_TEXT_CHARS],
                            "truncated": len(body) > MAX_TEXT_CHARS,
                            "updatedAt": int(row[4]) if row[4] else None,
                        })
                elif table == "stage1_outputs":
                    for row in conn.execute(
                        "SELECT thread_id, raw_memory, rollout_summary, generated_at "
                        "FROM stage1_outputs ORDER BY generated_at DESC LIMIT ?",
                        (MAX_DB_ROWS,),
                    ):
                        body = row[1] or row[2] or ""
                        samples.append({
                            "table": table,
                            "title": row[0],
                            "meta": "Codex memory",
                            "content": body[:MAX_TEXT_CHARS],
                            "truncated": len(body) > MAX_TEXT_CHARS,
                            "updatedAt": int(row[3]) if row[3] else None,
                        })
            except sqlite3.Error as e:
                samples.append({"table": table, "error": str(e)})

    meta.update({"tables": tables[:40], "samples": samples})
    return meta


def _add_text(items: List[Dict[str, Any]], title: str, path: Path, source_type: str = "markdown"):
    if not path.exists() or not path.is_file():
        return
    try:
        data = _read_text(path)
        items.append({
            "id": f"{source_type}:{path}",
            "title": title,
            "kind": source_type,
            "status": "available",
            **data,
        })
    except Exception as e:
        items.append({
            "id": f"{source_type}:{path}",
            "title": title,
            "kind": source_type,
            "status": "error",
            "path": str(path),
            "error": str(e),
        })


def _add_sqlite(items: List[Dict[str, Any]], title: str, path: Path, interesting: Optional[List[str]] = None):
    if not path.exists() or not path.is_file():
        return
    try:
        data = _sqlite_summary(path, interesting=interesting)
        items.append({
            "id": f"sqlite:{path}",
            "title": title,
            "kind": "sqlite",
            "status": "available",
            **data,
        })
    except Exception as e:
        items.append({
            "id": f"sqlite:{path}",
            "title": title,
            "kind": "sqlite",
            "status": "error",
            "path": str(path),
            "error": str(e),
        })


def _claude_project_slug(workdir: Optional[str]) -> Optional[str]:
    if not workdir:
        return None
    import re
    return re.sub(r"[^a-zA-Z0-9]", "-", os.path.realpath(os.path.expanduser(workdir)))


def _agent_tokens(agent: Dict[str, Any]) -> str:
    return " ".join(
        str(agent.get(k) or "").lower()
        for k in ("id", "name", "type", "className")
    )


def _agent_identity(agent: Dict[str, Any]) -> str:
    return " ".join(str(agent.get(k) or "").lower() for k in ("id", "name"))


def build_native_memory(agent: Dict[str, Any]) -> Dict[str, Any]:
    """Return read-only native long-term memory sources for an AHub agent.

    The scanner intentionally reports local files/databases already owned by the
    agent. It does not mutate memory stores and caps large text payloads.
    """
    home = _home()
    token = _agent_tokens(agent)
    identity = _agent_identity(agent)
    metadata = agent.get("metadata") or {}
    items: List[Dict[str, Any]] = []

    if "mimo" in identity:
        base = home / ".local" / "share" / "mimocode"
        memory_root = base / "memory"
        for p in sorted(memory_root.glob("projects/*/MEMORY.md")):
            _add_text(items, "项目记忆 (MEMORY.md)", p)
        _add_text(items, "全局记忆 (MEMORY.md)", memory_root / "global" / "MEMORY.md")
        _add_text(items, "会话检查点 (checkpoint.md)", memory_root / "checkpoint.md")
        _add_text(items, "会话笔记 (notes.md)", memory_root / "notes.md")
        _add_sqlite(items, "MiMo 记忆数据库", base / "mimocode.db", interesting=["memory_fts"])

    if "opencode" in identity:
        # OpenCode keeps sessions/history in ~/.local/share/opencode/opencode.db,
        # but this build does not expose a distinct long-term memory table/file.
        # Avoid showing raw conversation history as "memory".
        pass

    if "hermes" in token:
        base = home / ".hermes"
        _add_text(items, "Hermes 工作记忆", base / "memories" / "MEMORY.md")
        _add_text(items, "Hermes 用户画像", base / "memories" / "USER.md")
        _add_text(items, "Hermes SOUL", base / "SOUL.md")

    if "nanobot" in token:
        base = home / ".nanobot" / "workspace"
        _add_text(items, "Nanobot 记忆", base / "memory" / "MEMORY.md")
        _add_text(items, "Nanobot SOUL", base / "SOUL.md")

    if "her-id" in token or token.split().count("her") or "herear" in token:
        base = home / "Library" / "Application Support" / "cn.herear.salon" / "system"
        _add_text(items, "Her 系统记忆", base / "MEMORY.md")
        _add_text(items, "Her SOUL", base / "SOUL.md")
        _add_text(items, "Her 官方记忆", base / ".her-pa" / "official" / "current" / "MEMORY.md")
        _add_text(items, "Her 官方 SOUL", base / ".her-pa" / "official" / "current" / "SOUL.md")

    if "claude" in token:
        workdir = metadata.get("workingDir") or metadata.get("working_dir") or metadata.get("cwd")
        workdir = workdir or str(Path.cwd())
        slug = _claude_project_slug(workdir)
        if slug:
            _add_text(items, "Claude 项目记忆", home / ".claude" / "projects" / slug / "memory" / "MEMORY.md")

    if "codex" in token:
        base = home / ".codex"
        _add_sqlite(items, "Codex 记忆数据库", base / "memories_1.sqlite", interesting=["stage1_outputs"])

    if "antigravity" in token or "gemini" in token:
        for root in [
            home / ".gemini" / "antigravity" / "brain" / "ai_memory_system_ref" / "AI_MEMORY",
            home / ".gemini" / "antigravity-ide" / "brain" / "ai_memory_system_ref" / "AI_MEMORY",
            home / ".gemini" / "antigravity-backup" / "brain" / "ai_memory_system_ref" / "AI_MEMORY",
        ]:
            _add_text(items, "Antigravity AI_MEMORY", root, "memory")

    total_bytes = sum(i.get("size") or 0 for i in items if i.get("status") == "available")
    return {
        "agentId": agent.get("id"),
        "agentName": agent.get("name"),
        "memories": items,
        "total": len(items),
        "available": sum(1 for i in items if i.get("status") == "available"),
        "totalBytes": total_bytes,
    }
