"""
Tree LLM Wiki linting.

The linter does not mutate user-facing Markdown. It inspects the local Wiki,
reports structural issues, and stores the latest report under .tree/lint.
"""

from __future__ import annotations

import json
import posixpath
import re
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import yaml

from ahub.tree_files import ensure_tree, resolve_tree_path


PROJECT_ROOT = "03-我正在探索与创造"
SOURCE_ROOT = "05-来源与证据"
# 01/02/04 采用两层专页（<分支>/<专页>.md），不应再包一层同名文件夹。
TOPIC_BRANCHES = ("01-我是谁", "02-我知道什么", "04-我如何工作")
PROJECT_VARIANT_SUFFIXES = ("小程序", "网站", "官网", "Web", "web", "App", "APP")
DEFAULT_PLACEHOLDER_MARKER = "这里会逐步沉淀"
OPEN_QUESTION_MARKERS = ("待确认", "开放问题", "仍待确认", "TODO", "To do", "待办")
DECISION_ACTION_MARKERS = ("选择", "使用", "采用", "不用", "放弃", "改用", "替换", "迁移")
PLATFORM_TERMS = (
    "腾讯云",
    "CloudBase",
    "EdgeOne",
    "Eden",
    "Vercel",
    "Netlify",
    "GitHub Pages",
    "Railway",
    "Render",
    "Supabase",
    "Firebase",
)
SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


def _utc_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _split_frontmatter(content: str) -> Tuple[Dict[str, Any], str]:
    if not content.startswith("---\n"):
        return {}, content
    end = content.find("\n---\n", 4)
    if end < 0:
        return {}, content
    try:
        data = yaml.safe_load(content[4:end]) or {}
    except yaml.YAMLError:
        return {}, content
    return (data if isinstance(data, dict) else {}), content[end + 5 :]


def _iter_markdown(root: Path) -> Iterable[Path]:
    internal = root / ".tree"
    for path in root.rglob("*.md"):
        if path.is_file() and internal not in path.parents:
            yield path


def _title_from_path(path: str) -> str:
    return Path(path).stem.strip() or "未命名"


def _as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _normalise_name(value: str) -> str:
    text = re.sub(r"[\s_\-·.。/\\]+", "", str(value or "")).lower()
    changed = True
    while changed:
        changed = False
        for suffix in PROJECT_VARIANT_SUFFIXES:
            lower_suffix = suffix.lower()
            if text.endswith(lower_suffix) and len(text) > len(lower_suffix):
                text = text[: -len(lower_suffix)]
                changed = True
    return text


def _is_placeholder(body: str) -> bool:
    stripped = body.strip()
    if not stripped:
        return True
    return DEFAULT_PLACEHOLDER_MARKER in stripped


def _document_records(root: Path) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for path in sorted(_iter_markdown(root), key=lambda item: item.as_posix().lower()):
        content = path.read_text(encoding="utf-8", errors="replace")
        metadata, body = _split_frontmatter(content)
        relative = path.relative_to(root).as_posix()
        records.append(
            {
                "path": relative,
                "title": str(metadata.get("title") or _title_from_path(relative)),
                "kind": str(metadata.get("kind") or ""),
                "metadata": metadata,
                "body": body,
                "placeholder": _is_placeholder(body),
            }
        )
    return records


def _issue(
    *,
    rule: str,
    severity: str,
    path: str,
    title: str,
    message: str,
    suggestion: str,
    evidence: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    stable = f"{rule}:{severity}:{path}:{message}"
    return {
        "id": f"lint-{uuid.uuid5(uuid.NAMESPACE_URL, stable).hex[:16]}",
        "rule": rule,
        "severity": severity,
        "path": path,
        "title": title,
        "message": message,
        "suggestion": suggestion,
        "evidence": list(evidence or []),
    }


def _parse_datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _extract_links(body: str) -> List[str]:
    links = []
    links.extend(match.group(1).strip() for match in re.finditer(r"\[\[([^\]]+)\]\]", body))
    links.extend(
        match.group(1).strip()
        for match in re.finditer(r"\[[^\]]+\]\(([^)#]+\.md(?:#[^)]*)?)\)", body)
    )
    return [link.split("#", 1)[0].strip() for link in links if link.strip()]


def _resolve_link(current_path: str, link: str) -> str:
    clean = link.replace("\\", "/").strip()
    if not clean or "://" in clean or clean.startswith("mailto:"):
        return ""
    if not clean.endswith(".md"):
        clean = f"{clean}.md"
    if clean.startswith("./") or clean.startswith("../") or "/" not in clean:
        base_dir = Path(current_path).parent.as_posix()
        joined = clean if base_dir in {"", "."} else f"{base_dir}/{clean}"
        norm = posixpath.normpath(joined)
        return "" if norm.startswith("..") else norm.lstrip("/")
    norm = posixpath.normpath(clean.lstrip("/"))
    return "" if norm.startswith("..") else norm


def _inbound_references(records: Sequence[Dict[str, Any]]) -> Dict[str, set[str]]:
    inbound: Dict[str, set[str]] = defaultdict(set)
    paths = {record["path"] for record in records}
    for record in records:
        for source_page in _as_list(record["metadata"].get("source_pages")):
            if source_page in paths:
                inbound[source_page].add(record["path"])
        for link in _extract_links(record["body"]):
            resolved = _resolve_link(record["path"], link)
            if resolved in paths:
                inbound[resolved].add(record["path"])
    return inbound


def _has_evidence(metadata: Dict[str, Any]) -> bool:
    return bool(
        _as_list(metadata.get("source_refs"))
        or _as_list(metadata.get("source_pages"))
        or _as_list(metadata.get("source_quotes"))
    )


def _project_from_path(relative: str) -> str:
    parts = Path(relative).parts
    if len(parts) >= 3 and parts[0] == PROJECT_ROOT:
        return parts[1]
    return ""


def _decision_conflicts(record: Dict[str, Any]) -> List[str]:
    text = record["body"]
    if not any(marker in text for marker in DECISION_ACTION_MARKERS):
        return []
    present = [term for term in PLATFORM_TERMS if term.lower() in text.lower()]
    if len(set(present)) < 2:
        return []
    negative_lines = [
        line.strip()
        for line in text.splitlines()
        if any(term.lower() in line.lower() for term in present)
        and any(marker in line for marker in ("不用", "放弃", "改用", "替换", "迁移"))
    ]
    positive_lines = [
        line.strip()
        for line in text.splitlines()
        if any(term.lower() in line.lower() for term in present)
        and any(marker in line for marker in ("选择", "使用", "采用"))
    ]
    if negative_lines or len(set(present)) >= 3:
        return [*positive_lines[:2], *negative_lines[:2]]
    return []


def run_tree_lint(root: Path, *, stale_days: int = 60) -> Dict[str, Any]:
    root = root.resolve()
    ensure_tree(root)
    records = _document_records(root)
    paths = {record["path"] for record in records}
    inbound = _inbound_references(records)
    issues: List[Dict[str, Any]] = []
    now = datetime.now(timezone.utc).astimezone()

    for record in records:
        metadata = record["metadata"]
        relative = record["path"]
        title = record["title"]
        for source_page in _as_list(metadata.get("source_pages")):
            try:
                resolved = resolve_tree_path(root, source_page)
                exists = resolved.is_file()
            except Exception:
                exists = False
            if not exists:
                issues.append(
                    _issue(
                        rule="broken_source_page",
                        severity="error",
                        path=relative,
                        title=title,
                        message=f"来源页不存在：{source_page}",
                        suggestion="检查 frontmatter 的 source_pages，或重新生成来源摘要页。",
                        evidence=[source_page],
                    )
                )

        if record["kind"] == "wiki_page" and not record["placeholder"] and not relative.startswith(f"{SOURCE_ROOT}/"):
            if not _has_evidence(metadata):
                issues.append(
                    _issue(
                        rule="missing_evidence",
                        severity="warning",
                        path=relative,
                        title=title,
                        message="这个 Wiki 页面没有 source_refs、source_pages 或 source_quotes。",
                        suggestion="补充来源页或证据引用；如果是用户手写页面，可在 frontmatter 标记 kind: manual_page。",
                    )
                )

        if (
            not record["placeholder"]
            and not relative.startswith(f"{SOURCE_ROOT}/")
            and Path(relative).name != "README.md"
            and not _has_evidence(metadata)
            and not inbound.get(relative)
        ):
            issues.append(
                _issue(
                    rule="orphan_page",
                    severity="info",
                    path=relative,
                    title=title,
                    message="这个页面没有被其他页面引用，也没有来源证据。",
                    suggestion="把它链接到相关项目/主题页，或补充来源证据；无价值时可以归档。",
                )
            )

        if record["placeholder"] and Path(relative).name != "README.md":
            issues.append(
                _issue(
                    rule="placeholder_page",
                    severity="info",
                    path=relative,
                    title=title,
                    message="这个页面仍是占位内容。",
                    suggestion="当有真实上下文后，让蒸馏流程写入具体页面，或删除不需要的占位页。",
                )
            )

        parts = Path(relative).parts
        if (
            len(parts) >= 3
            and parts[0] in TOPIC_BRANCHES
            and Path(relative).stem == parts[-2]
        ):
            parent_dir = (root / Path(relative).parent).resolve()
            sibling_mds = [p for p in parent_dir.iterdir() if p.is_file() and p.suffix.lower() == ".md"] if parent_dir.is_dir() else []
            if len(sibling_mds) <= 1 and not any(p.is_dir() for p in parent_dir.iterdir()):
                parent_rel = Path(*parts[:-2]).as_posix()
                issues.append(
                    _issue(
                        rule="redundant_topic_folder",
                        severity="info",
                        path=relative,
                        title=title,
                        message=f"这个目录下只有这 1 个同名页面，多套了一层空洞文件夹（{relative}）。",
                        suggestion=f"若暂无同类子页计划，可压平为 `{parent_rel}/{parts[-1]}` 并移除多余子文件夹；若有多个同类页则应聚入该目录。",
                    )
                )

        if (
            Path(relative).name != "README.md"
            and any(marker in record["body"] for marker in OPEN_QUESTION_MARKERS)
        ):
            updated_at = _parse_datetime(metadata.get("updated_at") or metadata.get("created_at"))
            if updated_at:
                if updated_at.tzinfo is None:
                    updated_at = updated_at.replace(tzinfo=now.tzinfo)
                age_days = (now - updated_at.astimezone(now.tzinfo)).days
                if age_days >= stale_days:
                    issues.append(
                        _issue(
                            rule="stale_open_question",
                            severity="warning",
                            path=relative,
                            title=title,
                            message=f"页面里有开放问题或待办，已 {age_days} 天没有更新。",
                            suggestion="复查这个问题是否已解决；解决则改写为进展/决策，未解决则保留下一步。",
                        )
                    )

        if Path(relative).name == "产品决策.md":
            conflicts = _decision_conflicts(record)
            if conflicts:
                issues.append(
                    _issue(
                        rule="possible_contradiction",
                        severity="warning",
                        path=relative,
                        title=title,
                        message="产品决策页里出现多个可能竞争的平台/方案决策。",
                        suggestion="保留历史，但明确当前生效方案、被替代方案和待确认点。",
                        evidence=conflicts,
                    )
                )

    projects: Dict[str, List[str]] = defaultdict(list)
    project_dir = root / PROJECT_ROOT
    if project_dir.exists():
        for child in project_dir.iterdir():
            if child.is_dir():
                normalised = _normalise_name(child.name)
                if normalised:
                    projects[normalised].append(child.name)
    for names in projects.values():
        unique_names = sorted(set(names))
        if len(unique_names) > 1:
            path = f"{PROJECT_ROOT}/{unique_names[0]}"
            issues.append(
                _issue(
                    rule="duplicate_project",
                    severity="warning",
                    path=path,
                    title=unique_names[0],
                    message=f"疑似重复项目分支：{'、'.join(unique_names)}",
                    suggestion="合并到一个项目目录，把小程序/网站/App 等形态写进项目页，而不是拆成多个根项目。",
                    evidence=unique_names,
                )
            )

    for branch in TOPIC_BRANCHES:
        branch_dir = root / branch
        if not branch_dir.is_dir():
            continue
        topics: Dict[str, List[str]] = defaultdict(list)
        for child in branch_dir.iterdir():
            if child.is_dir() and not child.name.startswith("."):
                normalised = _normalise_name(child.name)
                if normalised:
                    topics[normalised].append(child.name)
        for names in topics.values():
            unique_names = sorted(set(names))
            if len(unique_names) > 1:
                path = f"{branch}/{unique_names[0]}"
                issues.append(
                    _issue(
                        rule="duplicate_topic_folder",
                        severity="warning",
                        path=path,
                        title=unique_names[0],
                        message=f"疑似同义主题文件夹：{'、'.join(unique_names)}",
                        suggestion="合并成一个主题文件夹，同一个主题只留一个专页，不要围绕一件事反复新建近义文件夹。",
                        evidence=unique_names,
                    )
                )

    # 用户在会话里纠正过、但还未确认的页面：这是"消费即质检"攒下的待办
    try:
        from ahub.tree_usage import review_flags
        for flag in review_flags(root):
            issues.append(
                _issue(
                    rule="needs_review",
                    severity="warning",
                    path=flag["path"],
                    title=flag["title"],
                    message=f"用户在此前的讨论中纠正过这个页面：{flag['reason'] or '未记录原因'}",
                    suggestion="核对页面内容是否已过时或被推翻；确认无误后在「使用台账」里放行，需要修正则直接编辑该页。",
                    evidence=[flag["reason"]] if flag["reason"] else [],
                )
            )
    except Exception:
        pass

    issues.sort(key=lambda item: (SEVERITY_ORDER.get(item["severity"], 9), item["path"], item["rule"]))
    counts = Counter(issue["severity"] for issue in issues)
    by_rule = Counter(issue["rule"] for issue in issues)
    report = {
        "id": f"lint-{uuid.uuid4().hex}",
        "created_at": _utc_now(),
        "summary": {
            "issue_count": len(issues),
            "page_count": len(records),
            "by_severity": {
                "error": counts.get("error", 0),
                "warning": counts.get("warning", 0),
                "info": counts.get("info", 0),
            },
            "by_rule": dict(sorted(by_rule.items())),
        },
        "issues": issues,
    }
    lint_dir = root / ".tree" / "lint"
    lint_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write(lint_dir / "latest.json", json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return report
