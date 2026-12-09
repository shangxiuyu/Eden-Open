"""Global instruction document (``~/.eden/EDEN.md``) loader and initializer.

Analogous to ``~/.claude/CLAUDE.md``, ``~/.codex/AGENTS.md``, and
``~/.gemini/GEMINI.md``, ``~/.eden/EDEN.md`` is the single user-owned global
instruction file injected into all built-in Eden agents. External skills such
as Tree sync their managed context block into ``<!-- TREE-CONTEXT:START -->``
... ``<!-- TREE-CONTEXT:END -->`` without intrusive coupling inside Eden.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

DEFAULT_EDEN_MD_TEMPLATE = """# EDEN.md — Eden 全局指令

> 本文件由 Eden 所有内置 Agent 在每次对话中自动加载。你可以在下方自由补充全局偏好与规矩；文末 `<!-- TREE-CONTEXT -->` 区块由 Tree Skill 自动同步维护，请勿手动修改该区块内容。

## 我的全局偏好
- 默认使用中文交流，直接给结论，少说空话套话。
<!-- 可按需继续补充，例如：回复风格、常用目录、禁忌项等 -->

## Eden 协同底线
- **先查证再回答**：能通过本地工具或已挂载 Skill 核实的信息，先查再说，不凭空猜测，也不把本可自己查的步骤丢给用户。
- **群聊分工不越权**：在多 Agent 群聊中聚焦自身职责；遇到明确属于其他专家领域的任务，可 `@` 对应 Agent 协作，不抢答凑数。
- **高风险动作先确认**：涉及不可逆删除、对外发布/发送消息、支付结算等操作，执行前必须先向用户确认。
- **承诺必排期**：答应用户“稍后/明天跟进或核查”时，直接调用 `eden task create` 落盘并交代一句；巡检类默认 `delivery_mode="notify_on_change"`（无变化静默跳过），`prompt` 自包含背景。

<!-- TREE-CONTEXT:START -->
<!-- 安装或更新 Tree Skill 后，此处将自动同步你的第 0 秒常驻底线与情境唤醒指令 -->
<!-- TREE-CONTEXT:END -->
"""


def get_eden_home() -> Path:
    raw = os.environ.get("EDEN_HOME", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return (Path.home().resolve() / ".eden").resolve()


def get_eden_instructions_path() -> Path:
    return get_eden_home() / "EDEN.md"


def ensure_eden_instructions_file() -> Path:
    """Create ``~/.eden/EDEN.md`` from the initial template if it does not exist."""
    path = get_eden_instructions_path()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(DEFAULT_EDEN_MD_TEMPLATE, encoding="utf-8")
    return path


def load_eden_instructions(max_chars: int = 12000) -> str:
    """Read ``~/.eden/EDEN.md`` for System Prompt injection.

    Returns an empty string if the file is missing or blank.
    """
    path = get_eden_instructions_path()
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    if not text:
        return ""
    if max_chars > 0 and len(text) > max_chars:
        return text[:max_chars].rstrip() + "\n\n...（EDEN.md 内容过长已截断）"
    return text


def format_eden_instructions_prompt(max_chars: int = 12000) -> str:
    """Return a ready-to-append System Prompt section for ``~/.eden/EDEN.md``."""
    content = load_eden_instructions(max_chars=max_chars)
    if not content:
        return ""
    path = get_eden_instructions_path()
    return (
        f"\n\n---\n"
        f"## 🌿 Eden 全局指令（来源：`{path}`）\n"
        f"{content}\n"
    )
