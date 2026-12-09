"""Native JSONL terminal transcript mirror for LocalRuntimeAgent (Claude & Codex).

Tails the CLI's structured session JSONL file while terminal mode is active and
projects only NEW, visible user/assistant turns back into the Eden chat room
without scraping raw ANSI terminal screens.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


def resolve_claude_transcript_file(session_id: Optional[str]) -> Optional[Path]:
    """Locate Claude Code's `<session_id>.jsonl` under `~/.claude/projects/`."""
    if not session_id:
        return None
    projects_dir = Path.home() / ".claude" / "projects"
    if not projects_dir.is_dir():
        return None
    try:
        matches = list(projects_dir.glob(f"*/{session_id}.jsonl"))
    except OSError:
        return None
    if not matches:
        return None
    return max(matches, key=lambda p: p.stat().st_mtime if p.exists() else 0)


def resolve_codex_transcript_file(session_id: Optional[str]) -> Optional[Path]:
    """Locate Codex rollout JSONL matching `<session_id>` under `~/.codex/sessions/`."""
    if not session_id:
        return None
    sessions_dir = Path.home() / ".codex" / "sessions"
    if not sessions_dir.is_dir():
        return None
    try:
        matches = list(sessions_dir.rglob(f"*{session_id}*.jsonl"))
    except OSError:
        return None
    if not matches:
        return None
    return max(matches, key=lambda p: p.stat().st_mtime if p.exists() else 0)


def resolve_transcript_file(runtime_id: str, session_id: Optional[str]) -> Optional[Path]:
    rid = (runtime_id or "").strip().lower()
    if rid == "claude":
        return resolve_claude_transcript_file(session_id)
    if rid == "codex":
        return resolve_codex_transcript_file(session_id)
    return None


def _extract_claude_visible(record: Dict[str, Any]) -> Tuple[Optional[str], str]:
    rec_type = str(record.get("type") or "")
    if rec_type not in ("user", "assistant"):
        return None, ""
    if record.get("isMeta") or record.get("isSidechain"):
        return None, ""
    msg = record.get("message")
    if not isinstance(msg, dict):
        return None, ""
    content = msg.get("content")
    texts: List[str] = []
    if isinstance(content, str):
        texts.append(content)
    elif isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                t = str(block.get("text") or "").strip()
                if t:
                    texts.append(t)
    joined = "\n".join(t for t in texts if t).strip()
    if not joined or joined.startswith("<command-name>") or joined.startswith("<local-command"):
        return None, ""
    return rec_type, joined


def _extract_codex_visible(record: Dict[str, Any]) -> Tuple[Optional[str], str]:
    rec_type = str(record.get("type") or "")
    payload = record.get("payload") if isinstance(record.get("payload"), dict) else {}

    if rec_type == "event_msg":
        ev_type = str(payload.get("type") or "")
        if ev_type == "user_message":
            return "user", str(payload.get("message") or "").strip()
        if ev_type == "agent_message":
            return "assistant", str(payload.get("message") or "").strip()
        return None, ""

    if rec_type == "response_item":
        role = str(payload.get("role") or "")
        if role not in ("user", "assistant"):
            return None, ""
        texts: List[str] = []
        for block in payload.get("content") or ():
            if isinstance(block, dict) and block.get("type") in ("input_text", "output_text", "text"):
                t = str(block.get("text") or "").strip()
                if t:
                    texts.append(t)
        return role, "\n".join(texts).strip()

    return None, ""


def extract_visible_transcript_record(
    runtime_id: str, record: Dict[str, Any]
) -> Tuple[Optional[str], str]:
    rid = (runtime_id or "").strip().lower()
    if rid == "claude":
        return _extract_claude_visible(record)
    if rid == "codex":
        return _extract_codex_visible(record)
    return None, ""


def record_dedup_key(record: Dict[str, Any], role: str, text: str) -> str:
    uid = record.get("uuid") or record.get("id") or record.get("timestamp") or ""
    return f"{role}:{uid}:{text}"


def prime_jsonl_transcript(runtime_id: str, path: Path, seen: Set[str]) -> int:
    if not path.exists():
        return 0
    try:
        for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            try:
                rec = json.loads(raw)
            except Exception:
                continue
            if not isinstance(rec, dict):
                continue
            role, text = extract_visible_transcript_record(runtime_id, rec)
            if role and text:
                seen.add(record_dedup_key(rec, role, text))
        return path.stat().st_size
    except OSError:
        return 0


def read_new_jsonl_records(
    runtime_id: str,
    path: Path,
    offset: int,
    seen: Set[str],
) -> Tuple[int, List[Tuple[str, str]]]:
    """Read appended complete JSONL lines from `offset`, returning `(new_offset, [(role, text)])`."""
    if not path.exists():
        return offset, []
    try:
        size = path.stat().st_size
    except OSError:
        return offset, []
    if size <= offset:
        return offset, []

    try:
        with path.open("rb") as fh:
            fh.seek(offset)
            chunk = fh.read(size - offset)
    except OSError:
        return offset, []

    last_nl = chunk.rfind(b"\n")
    if last_nl == -1:
        return offset, []

    complete = chunk[: last_nl + 1]
    new_offset = offset + len(complete)
    emitted: List[Tuple[str, str]] = []

    for line in complete.decode("utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if not isinstance(rec, dict):
            continue
        role, text = extract_visible_transcript_record(runtime_id, rec)
        if not role or not text:
            continue
        key = record_dedup_key(rec, role, text)
        if key in seen:
            continue
        seen.add(key)
        emitted.append((role, text))

    return new_offset, emitted
