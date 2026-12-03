"""Multi-agent search broadcast & summarization orchestrator."""

from __future__ import annotations

import asyncio
from typing import Any, List

from ahub.core import Message

SEARCH_AGENT_WAIT_TIMEOUT = 120  # 秒：单次搜一搜等待各 AI 出结果的兜底上限


async def broadcast_and_maybe_summarize_for_hub(
    hub: Any,
    room: Any,
    msg: Message,
    summarizer_id: str,
    searcher_agent_ids: List[str],
    *,
    timeout: float = SEARCH_AGENT_WAIT_TIMEOUT,
) -> None:
    """搜一搜：广播查询消息给所有参与 agent 并行搜索，等它们各自出完结果后，
    自动 @ 指定的总结者 agent 做一次综合总结。"""
    await room.broadcast(msg)
    tasks = [
        room.active_agent_tasks[aid]
        for aid in searcher_agent_ids
        if aid in room.active_agent_tasks
    ]
    if tasks:
        _done, pending = await asyncio.wait(tasks, timeout=timeout)
        if pending:
            print(
                f"[Search] {len(pending)} agent(s) still running after {timeout}s, "
                f"summarizing with partial results now (they keep running in the background)",
                flush=True,
            )
    summarizer = hub.get_agent(summarizer_id)
    if not summarizer:
        return
    directive = Message(
        sender_id="WebUser",
        content=(
            f"@{summarizer.name} 以上是大家刚刚针对这次搜索请求分别给出的结果，"
            f"请你综合大家的信息，去伪存真、整合成一份简洁、有条理的最终答案，"
            f"并标注不同来源之间的共识与分歧。"
        ),
        metadata={"search_directive": True},
    )
    await room.broadcast(directive)

