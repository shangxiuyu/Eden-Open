"""Task-aware retrieval for the local Tree LLM Wiki.

Tree pages remain the primary context source. This module selects a compact,
traceable set of pages for one task without asking an LLM or mutating Wiki
content. Every package is recorded locally so later maintenance can see which
context was actually consumed.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple

import yaml

from ahub.tree_files import ensure_tree


SOURCE_ROOT = "05-来源与证据"
DEFAULT_MAX_CHARS = 6_000
MAX_MAX_CHARS = 16_000
STOP_TERMS = {
    "这个",
    "那个",
    "我们",
    "你们",
    "用户",
    "项目",
    "需要",
    "继续",
    "帮我",
    "一下",
    "关于",
    "进行",
    "当前",
    "现在",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _split_frontmatter(content: str) -> Tuple[Dict[str, Any], str]:
    if not content.startswith("---\n"):
        return {}, content
    end = content.find("\n---\n", 4)
    if end < 0:
        return {}, content
    try:
        metadata = yaml.safe_load(content[4:end]) or {}
    except yaml.YAMLError:
        metadata = {}
    return (metadata if isinstance(metadata, dict) else {}), content[end + 5 :]


def _as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    if str(value).strip():
        return [str(value).strip()]
    return []


def _iter_pages(root: Path) -> Iterable[Dict[str, Any]]:
    internal = root / ".tree"
    for path in sorted(root.rglob("*.md"), key=lambda item: item.as_posix().lower()):
        if not path.is_file() or internal in path.parents:
            continue
        relative = path.relative_to(root).as_posix()
        if relative.startswith(f"{SOURCE_ROOT}/"):
            continue
        metadata, body = _split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
        if metadata.get("kind") == "wiki_index":
            continue
        if path.name == "README.md":
            continue
        clean_body = body.strip()
        if not clean_body or "这里会逐步沉淀" in clean_body:
            continue
        yield {
            "path": relative,
            "title": str(metadata.get("title") or path.stem).strip(),
            "body": clean_body,
            "metadata": metadata,
        }


def _terms(value: str) -> List[str]:
    terms: List[str] = []
    lower = str(value or "").lower()
    for word in re.findall(r"[a-z0-9][a-z0-9_.-]{1,}|[\u4e00-\u9fff]{2,}", lower):
        if word in STOP_TERMS:
            continue
        terms.append(word)
        if re.fullmatch(r"[\u4e00-\u9fff]{3,}", word):
            terms.extend(word[index : index + 2] for index in range(len(word) - 1))
    return list(dict.fromkeys(terms))[:48]


def _normalise_project_name(value: str) -> str:
    return re.sub(r"[\s_\-·.。/\\]+", "", str(value or "")).lower()


def _page_score(page: Dict[str, Any], task_terms: Sequence[str], project_name: str) -> Tuple[float, List[str]]:
    title = page["title"].lower()
    path = page["path"].lower()
    body = page["body"].lower()
    corpus = f"{title}\n{path}\n{body}"
    score = 0.0
    reasons: List[str] = []
    for term in task_terms:
        if term not in corpus:
            continue
        weight = 1.0
        if term in title:
            weight += 4.0
        if term in path:
            weight += 2.0
        score += weight
        if len(reasons) < 4 and (len(term) >= 3 or re.fullmatch(r"[a-z0-9_.-]+", term)):
            reasons.append(f"匹配“{term}”")
    project = _normalise_project_name(project_name)
    if project:
        project_path = _normalise_project_name(page["path"])
        declared = _normalise_project_name(page["metadata"].get("project_name") or "")
        if project in project_path or project == declared:
            score += 20.0
            reasons.insert(0, f"属于项目“{project_name}”")
    if page["path"].startswith("01-我是谁/") and score:
        score += 1.5
        reasons.append("补充个人工作上下文")
    return score, reasons


def _page_excerpt(body: str, remaining: int) -> str:
    text = body.strip()
    if len(text) <= remaining:
        return text
    cutoff = max(80, remaining - 1)
    return text[:cutoff].rstrip() + "…"


def _append_read_audit(root: Path, package: Dict[str, Any], consumer: str) -> None:
    path = root / ".tree" / "context-reads.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "created_at": _utc_now(),
        "consumer": str(consumer or "").strip()[:120],
        "task": package["task"],
        "project_name": package["project_name"],
        "max_chars": package["max_chars"],
        "used_chars": package["used_chars"],
        "page_paths": [page["path"] for page in package["pages"]],
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def build_context_package(
    root: Path,
    *,
    task: str,
    project_name: str = "",
    max_chars: int = DEFAULT_MAX_CHARS,
    consumer: str = "",
) -> Dict[str, Any]:
    """Select local Wiki pages for a task and return prompt-ready context.

    This is deliberately deterministic: selection must stay inspectable and
    stable even when the configured model is unavailable.
    """
    root = root.resolve()
    ensure_tree(root)
    task = str(task or "").strip()
    if not task:
        raise ValueError("任务描述不能为空")
    project_name = str(project_name or "").strip()[:100]
    max_chars = max(800, min(int(max_chars or DEFAULT_MAX_CHARS), MAX_MAX_CHARS))
    task_terms = _terms(f"{task} {project_name}")

    ranked = []
    for page in _iter_pages(root):
        score, reasons = _page_score(page, task_terms, project_name)
        if score <= 0:
            continue
        ranked.append((score, page["path"], page, reasons))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    if project_name:
        overview_index = next(
            (
                index
                for index, (_, path, _, _) in enumerate(ranked)
                if path.endswith("/项目概览.md")
                and _normalise_project_name(project_name) in _normalise_project_name(path)
            ),
            None,
        )
        if overview_index is not None:
            ranked.insert(0, ranked.pop(overview_index))

    selected: List[Dict[str, Any]] = []
    used_chars = 0
    for score, _, page, reasons in ranked:
        # Reserve room for headings and provenance in the rendered package.
        remaining = max_chars - used_chars - 160
        if remaining < 160:
            break
        excerpt = _page_excerpt(page["body"], min(1_800, remaining))
        if not excerpt:
            continue
        item = {
            "path": page["path"],
            "title": page["title"],
            "score": round(score, 2),
            "reasons": reasons or ["与当前任务相关"],
            "content": excerpt,
            "source_pages": _as_list(page["metadata"].get("source_pages")),
            "source_quotes": _as_list(page["metadata"].get("source_quotes"))[:3],
        }
        selected.append(item)
        used_chars += len(excerpt) + len(item["title"]) + 80

    prompt_sections = [
        "# Tree Context Package",
        f"任务：{task}",
        f"项目：{project_name or '未指定'}",
        "",
    ]
    for page in selected:
        prompt_sections.extend(
            [
                f"## {page['title']}",
                f"来源页：{', '.join(page['source_pages']) or '本地 Wiki 页面'}",
                page["content"],
                "",
            ]
        )
    package = {
        "task": task,
        "project_name": project_name,
        "max_chars": max_chars,
        "used_chars": used_chars,
        "pages": selected,
        "prompt": "\n".join(prompt_sections).strip() + "\n",
    }
    _append_read_audit(root, package, consumer)
    if selected and str(consumer or "").strip():
        from ahub.tree_usage import AI_READ, record_usage
        actor_name = str(consumer).strip()
        for page in selected:
            record_usage(root, page["path"], AI_READ, actor=actor_name)
    return package
