"""Tree 页面使用台账：记录页面被谁读过、被纠正过，并回写复审标记。

Tree 的复利机制要求分清"哪些页面真在被使用、哪些只是堆积"。本模块把消费信号
（AI 读取、用户打开、用户纠正）追加到本地台账，并把纠正落成页面 frontmatter 的
复审标记，供 lint 与「我的树」门面消费。台账只增不改，聚合在读取时计算。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from ahub.tree_files import ensure_tree, resolve_tree_path

LEDGER_NAME = "page-usage.jsonl"
MAX_LEDGER_LINES = 5_000
STALE_DAYS = 60
_TAIL_BYTES = 1_000_000

AI_READ = "ai_read"
USER_READ = "user_read"
CORRECTED = "corrected"
REVIEW_CLEARED = "review_cleared"

# 只有 01-04 的实质知识页参与统计：README 是分区说明、05 是溯源层、
# 模板占位页还没有内容，三者都不是"该被消费"的对象。
_TRACKED_BRANCHES = frozenset({
    "01-我是谁",
    "02-我知道什么",
    "03-我正在探索与创造",
    "04-我如何工作",
})

# 纠正信号：只认明确的否定表述，避免把正常讨论误判成纠错。
_CORRECTION_PATTERNS = (
    "不对",
    "不是这样",
    "不是这个意思",
    "你记错",
    "记错了",
    "搞错",
    "弄错",
    "说错",
    "有误",
    "不是的",
    "错了",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _ledger_path(root: Path) -> Path:
    return root / ".tree" / LEDGER_NAME


def looks_like_correction(text: str) -> bool:
    """判断一条用户消息是否包含纠正信号。"""
    clean = str(text or "").strip()
    if not clean or len(clean) > 500:
        return False
    return any(pattern in clean for pattern in _CORRECTION_PATTERNS)


def _is_tracked_page(root: Path, path: Path) -> bool:
    """判定一个文件是否属于「参与统计的知识页」。

    统计口径只此一处：台账写入、使用排行、从未被读清单都走这个判断，
    否则同一页可能出现在排行榜里却不在候选集里，两边互相矛盾。
    """
    from ahub.tree_files import PLACEHOLDER_MARKER

    if path.suffix.lower() != ".md" or not path.is_file():
        return False
    try:
        relative = path.relative_to(root).as_posix()
    except ValueError:
        return False
    if relative.split("/", 1)[0] not in _TRACKED_BRANCHES:
        return False
    if path.name == "README.md":
        return False
    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:600]
    except OSError:
        return False
    return PLACEHOLDER_MARKER not in head


def record_usage(
    root: Path,
    path: str,
    event: str,
    *,
    actor: str = "",
    room_id: str = "",
    note: str = "",
) -> None:
    """追加一条使用记录。失败不抛出，避免影响主流程。"""
    try:
        root = root.resolve()
        ensure_tree(root)
        # 只记录真实存在且参与统计的页面，防止脏路径与分区说明页污染台账
        target = resolve_tree_path(root, path)
        if not _is_tracked_page(root, target):
            return
        record = {
            "at": _utc_now(),
            "path": target.relative_to(root).as_posix(),
            "event": str(event or "").strip(),
            "actor": str(actor or "").strip()[:80],
            "room_id": str(room_id or "").strip()[:80],
            "note": str(note or "").strip()[:200],
        }
        ledger = _ledger_path(root)
        ledger.parent.mkdir(parents=True, exist_ok=True)
        with ledger.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _read_records(root: Path, *, limit: int = MAX_LEDGER_LINES) -> List[Dict[str, Any]]:
    ledger = _ledger_path(root)
    if not ledger.is_file():
        return []
    try:
        with ledger.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - _TAIL_BYTES))
            raw = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    records: List[Dict[str, Any]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return records[-limit:]


def recent_room_reads(root: Path, room_id: str, *, within_seconds: int = 3600) -> List[str]:
    """取某会话近期被 AI 读过的页面路径，最近读的排在前面。"""
    room_id = str(room_id or "").strip()
    if not room_id:
        return []
    cutoff = datetime.now(timezone.utc).astimezone() - timedelta(seconds=within_seconds)
    seen: List[str] = []
    for record in reversed(_read_records(root)):
        if record.get("room_id") != room_id or record.get("event") != AI_READ:
            continue
        at = _parse_at(record.get("at"))
        if at and at < cutoff:
            break
        path = str(record.get("path") or "")
        if path and path not in seen:
            seen.append(path)
    return seen


def _parse_at(value: Any) -> Optional[datetime]:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def usage_summary(root: Path) -> Dict[str, Any]:
    """聚合台账，返回每页的使用统计与从未被使用的页面清单。"""
    root = root.resolve()
    ensure_tree(root)
    stale_cutoff = datetime.now(timezone.utc).astimezone() - timedelta(days=STALE_DAYS)

    pages: Dict[str, Dict[str, Any]] = {}
    for record in _read_records(root):
        path = str(record.get("path") or "")
        event = str(record.get("event") or "")
        if not path or not event:
            continue
        item = pages.setdefault(
            path,
            {
                "path": path,
                "ai_reads": 0,
                "user_reads": 0,
                "corrections": 0,
                "last_read_at": "",
                "last_corrected_at": "",
                "actors": [],
            },
        )
        at = str(record.get("at") or "")
        if event == AI_READ:
            item["ai_reads"] += 1
            if at > item["last_read_at"]:
                item["last_read_at"] = at
        elif event == USER_READ:
            item["user_reads"] += 1
            if at > item["last_read_at"]:
                item["last_read_at"] = at
        elif event == CORRECTED:
            item["corrections"] += 1
            if at > item["last_corrected_at"]:
                item["last_corrected_at"] = at
        actor = str(record.get("actor") or "").strip()
        if actor and event == AI_READ and actor not in item["actors"]:
            item["actors"].append(actor)

    # 待复审是当前状态而非累计次数：放行过的页面要立刻从待办里消失，
    # 所以这里读的是 frontmatter 标记，而不是 corrections 历史计数。
    pending = {flag["path"]: flag for flag in review_flags(root)}

    # 待复审页面即使一条台账都没有也必须出现在待办里，否则用户看不见它。
    for path in pending:
        pages.setdefault(
            path,
            {
                "path": path,
                "ai_reads": 0,
                "user_reads": 0,
                "corrections": 0,
                "last_read_at": "",
                "last_corrected_at": "",
                "actors": [],
            },
        )

    for item in pages.values():
        item["total_reads"] = item["ai_reads"] + item["user_reads"]
        last = _parse_at(item["last_read_at"])
        item["stale"] = bool(last and last < stale_cutoff)
        flag = pending.get(item["path"])
        item["needs_review"] = flag is not None
        item["review_reason"] = flag["reason"] if flag else ""

    # 从未被任何入口读过的实质页面，是清理候选
    never_read = [path for path in _candidate_pages(root) if path not in pages]

    ranked = sorted(
        pages.values(),
        key=lambda item: (-item["needs_review"], -item["corrections"], -item["total_reads"], item["path"]),
    )
    return {
        "generated_at": _utc_now(),
        "stale_days": STALE_DAYS,
        "pages": ranked,
        "never_read": sorted(never_read),
        "totals": {
            "tracked_pages": len(pages),
            "never_read_pages": len(never_read),
            "total_reads": sum(item["total_reads"] for item in pages.values()),
            "total_corrections": sum(item["corrections"] for item in pages.values()),
            "pending_review_pages": len(pending),
        },
    }


def _candidate_pages(root: Path) -> List[str]:
    """可纳入使用统计的页面：01-04 下的非模板 wiki 页。"""
    from ahub.tree_files import PLACEHOLDER_MARKER

    internal = root / ".tree"
    candidates: List[str] = []
    for path in sorted(root.rglob("*.md")):
        if not path.is_file() or internal in path.parents:
            continue
        relative = path.relative_to(root).as_posix()
        if relative.split("/", 1)[0] not in {
            "01-我是谁",
            "02-我知道什么",
            "03-我正在探索与创造",
            "04-我如何工作",
        }:
            continue
        if path.name == "README.md":
            continue
        try:
            head = path.read_text(encoding="utf-8", errors="replace")[:600]
        except OSError:
            continue
        if PLACEHOLDER_MARKER in head:
            continue
        candidates.append(relative)
    return candidates


def _read_page(path: Path) -> tuple:
    """读页面的 frontmatter 与正文。

    复用蒸馏器的解析/渲染实现，保证「复审标记」与蒸馏写入的 frontmatter 格式
    完全一致，避免两个写入方各自漂移。
    """
    from ahub.tree_distill import _split_frontmatter

    return _split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))


def _write_page(path: Path, metadata: Dict[str, Any], body: str) -> None:
    from ahub.tree_distill import _render_frontmatter

    path.write_text(_render_frontmatter(metadata, body), encoding="utf-8")


def flag_for_review(root: Path, path: str, reason: str = "") -> bool:
    """把页面标记为待复审，供用户确认后修正或放行。"""
    root = root.resolve()
    ensure_tree(root)
    target = resolve_tree_path(root, path)
    if not target.is_file():
        return False
    metadata, body = _read_page(target)
    metadata["needs_review"] = True
    if reason:
        metadata["review_reason"] = str(reason)[:200]
    metadata["review_flagged_at"] = _utc_now()
    _write_page(target, metadata, body)
    record_usage(root, path, CORRECTED, note=reason)
    return True


def clear_review(root: Path, path: str, *, actor: str = "") -> bool:
    """用户确认页面无需修改后，清掉复审标记。"""
    root = root.resolve()
    ensure_tree(root)
    target = resolve_tree_path(root, path)
    if not target.is_file():
        return False
    metadata, body = _read_page(target)
    for key in ("needs_review", "review_reason", "review_flagged_at"):
        metadata.pop(key, None)
    metadata["reviewed_at"] = _utc_now()
    _write_page(target, metadata, body)
    record_usage(root, path, REVIEW_CLEARED, actor=actor)
    return True


def review_flags(root: Path) -> List[Dict[str, Any]]:
    """列出所有带复审标记的页面。"""
    root = root.resolve()
    ensure_tree(root)
    flagged: List[Dict[str, Any]] = []
    for relative in _candidate_pages(root):
        target = resolve_tree_path(root, relative)
        metadata, _ = _read_page(target)
        if metadata.get("needs_review") is True:
            flagged.append(
                {
                    "path": relative,
                    "title": str(metadata.get("title") or Path(relative).stem),
                    "reason": str(metadata.get("review_reason") or ""),
                    "flagged_at": str(metadata.get("review_flagged_at") or ""),
                }
            )
    return flagged
