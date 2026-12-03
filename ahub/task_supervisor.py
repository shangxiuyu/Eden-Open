"""Eden Task Supervisor & Lifecycle Watchdog for Super Agent.

Manages sub-task sessions spawned by the Secretary/Router, tracking their
live states (running, blocked_on_input, completed, failed, timeout),
parsing lifecycle protocol tags, maintaining progress heartbeats, and
running an active watchdog loop to detect hangs and notify the Secretary.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("ahub.task_supervisor")


@dataclass
class TaskRecord:
    session_id: str
    parent_session_id: str
    title: str
    agent_id: str
    agent_name: str
    owner_user_id: Optional[str] = None
    status: str = "running"  # running, blocked_on_input, completed, failed, timeout
    created_at: float = field(default_factory=time.time)
    last_heartbeat_at: float = field(default_factory=time.time)
    last_step: str = ""
    timeout_seconds: float = 600.0  # 10 minutes default
    completed_at: Optional[float] = None
    notified_timeout: bool = False
    notified_completion: bool = False


def classify_task_message(content: str) -> Tuple[str, str]:
    """Classify specialist message into lifecycle state and extracted payload.

    Returns:
        (kind, payload) where kind in:
        - "progress": Intermediate milestone / step text
        - "need_input": Blocking question / decision required from user
        - "failed": Execution error or failure reason
        - "delivered": Final deliverable content
    """
    if not content or not isinstance(content, str):
        return "progress", ""

    text = content.strip()

    # 1. Explicit Protocol Tags
    # 1.1 Delivered / Completed takes absolute priority!
    # Even if the message opened with [PROGRESS: ...] earlier, if [DELIVERED] is present,
    # the entire message constitutes the final substantive deliverable.
    # Avoid matching [DELIVERED] if it's merely mentioned in instructions/prompts
    # (e.g. `[DELIVERED]` or "标注 [DELIVERED]" or "输出 [DELIVERED]")
    clean_for_deliv = re.sub(r"`\[(?:DELIVERED|TASK_DONE|DONE|交付|完成)\]`", "", text, flags=re.IGNORECASE)
    clean_for_deliv = re.sub(r"(?:标注|输出|带有|写入|附带|提示|规约)\s*\[(?:DELIVERED|TASK_DONE|DONE|交付|完成)\]", "", clean_for_deliv, flags=re.IGNORECASE)
    deliv_match = re.search(
        r"\[(?:DELIVERED|TASK_DONE|DONE|交付|完成)\]",
        clean_for_deliv,
        re.IGNORECASE,
    )
    if deliv_match:
        clean_text = re.sub(
            r"\[(?:DELIVERED|TASK_DONE|DONE|交付|完成)\]",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
        clean_text = re.sub(
            r"\[(?:PROGRESS|进度|MILESTONE|里程碑)\s*[:：]\s*(.+?)\]",
            "",
            clean_text,
            flags=re.IGNORECASE,
        ).strip()
        return "delivered", clean_text or text

    # 1.2 Failed / Error
    failed_match = re.search(
        r"\[(?:TASK_FAILED|失败|ERROR|FAILED|执行失败)\s*[:：]\s*(.+?)\]",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if failed_match:
        return "failed", failed_match.group(1).strip()

    # 1.3 Need Input / Blocked
    input_match = re.search(
        r"\[(?:NEED_INPUT|等待输入|QUESTION|提问|CONFIRM|请确认|BLOCKED|阻塞)\s*[:：]\s*(.+?)\]",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if input_match:
        return "need_input", input_match.group(1).strip()

    # 1.4 Progress / Milestone
    prog_match = re.search(
        r"\[(?:PROGRESS|进度|MILESTONE|里程碑)\s*[:：]\s*(.+?)\]",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if prog_match:
        # If progress tag matched, check if it's purely a progress update or if agent forgot [DELIVERED]
        # but already output an entire multi-section report (e.g. >350 chars with markdown headings)
        clean_body = re.sub(
            r"\[(?:PROGRESS|进度|MILESTONE|里程碑)\s*[:：]\s*(.+?)\]",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
        if (len(clean_body) >= 120 and re.search(r"^#{1,3}\s+", clean_body, re.MULTILINE)) or len(clean_body) >= 300:
            return "delivered", clean_body
        return "progress", prog_match.group(1).strip()

    # 2. Heuristic Classifications (when agent uses no explicit tags)
    # 2.1 Explicit Error & Crash messages (including process exits and IPC pipe errors)
    failure_indicators = (
        "Error:",
        "Traceback (most recent call last)",
        "Command failed with exit code",
        "已退出",
        "没有完成",
        "未完成",
        "崩溃",
        "ENOBUFS",
        "进程退出",
        "异常退出",
        "SIGKILL",
        "SIGTERM",
        "Connection reset",
        "Broken pipe",
    )
    if any(ind in text for ind in failure_indicators):
        return "failed", text[:300]

    # 2.2 Short acknowledgement / in-progress opening (NOT completion!)
    if len(text) < 100:
        opening_patterns = (
            "好的", "收到", "明白", "正在", "开始", "稍等", "我来", "马上",
            "排查", "分析", "检查", "查询", "准备", "Working on", "Let me",
            "I'm on it", "Looking into", "I will",
        )
        if any(text.startswith(p) for p in opening_patterns) or any(p in text for p in ("正在分析", "正在检查", "开始执行", "正在搜索", "马上为您")):
            # It's an opening or interim step
            clean_step = text.replace("\n", " ").strip()
            return "progress", clean_step[:50]

    # 2.3 Questions asking for user input / clarification
    if len(text) < 350 and (text.endswith("?") or text.endswith("？")):
        question_keywords = ("请问", "是否需要", "想用哪种", "请提供", "哪个版本", "请确认", "您希望", "选择方案", "采用哪种")
        if any(kw in text for kw in question_keywords):
            return "need_input", text

    # 2.4 Substantive deliverable
    # If text is substantial (> 120 chars) or contains code block or structured markdown headers
    if len(text) >= 120 or "```" in text or re.search(r"^#{1,3}\s+", text, re.MULTILINE):
        return "delivered", text

    # 2.5 Short generic fallback -> Treat as progress to avoid false completion!
    return "progress", text[:50]


class TaskSupervisor:
    """Singleton task supervisor managing task session lifecycles & watchdog."""

    def __init__(self) -> None:
        self._tasks: Dict[str, TaskRecord] = {}
        self._watchdog_task: Optional[asyncio.Task] = None
        self._hub: Any = None
        self._stop_event = asyncio.Event()

    def set_hub(self, hub: Any) -> None:
        self._hub = hub

    def register_task(
        self,
        session_id: str,
        parent_session_id: str,
        title: str,
        agent_id: str,
        agent_name: str,
        owner_user_id: Optional[str] = None,
        timeout_seconds: float = 600.0,
    ) -> TaskRecord:
        """Register a new task session."""
        rec = TaskRecord(
            session_id=session_id,
            parent_session_id=parent_session_id,
            title=title,
            agent_id=agent_id,
            agent_name=agent_name,
            owner_user_id=owner_user_id,
            timeout_seconds=timeout_seconds,
            status="running",
        )
        self._tasks[session_id] = rec
        logger.info(
            "[TaskSupervisor] Registered task session %s (parent: %s, agent: %s, timeout: %ss)",
            session_id,
            parent_session_id,
            agent_name,
            timeout_seconds,
        )
        return rec

    def touch_heartbeat(self, session_id: str, step: str = "") -> None:
        """Record activity / heartbeat for a task session."""
        rec = self._tasks.get(session_id)
        if rec and rec.status in ("running", "blocked_on_input"):
            rec.last_heartbeat_at = time.time()
            if step:
                rec.last_step = step
            if rec.status == "blocked_on_input":
                rec.status = "running"

    def mark_blocked(self, session_id: str, question: str) -> None:
        rec = self._tasks.get(session_id)
        if rec:
            rec.status = "blocked_on_input"
            rec.last_heartbeat_at = time.time()
            rec.last_step = question[:60]

    def mark_failed(self, session_id: str, reason: str) -> None:
        rec = self._tasks.get(session_id)
        if rec:
            rec.status = "failed"
            rec.completed_at = time.time()
            rec.last_step = reason[:60]

    def mark_completed(self, session_id: str) -> None:
        rec = self._tasks.get(session_id)
        if rec:
            rec.status = "completed"
            rec.completed_at = time.time()
            rec.notified_completion = True

    def is_completed(self, session_id: str) -> bool:
        rec = self._tasks.get(session_id)
        return bool(rec and rec.status == "completed")

    def get_task(self, session_id: str) -> Optional[TaskRecord]:
        return self._tasks.get(session_id)

    def list_active_tasks(self, parent_session_id: Optional[str] = None) -> List[TaskRecord]:
        return [
            t for t in self._tasks.values()
            if t.status in ("running", "blocked_on_input")
            and (parent_session_id is None or t.parent_session_id == parent_session_id)
        ]

    async def start_watchdog(self, hub: Any) -> None:
        """Start the background watchdog loop."""
        self._hub = hub
        if self._watchdog_task and not self._watchdog_task.done():
            return
        self._stop_event.clear()
        self._watchdog_task = asyncio.create_task(self._watchdog_loop())
        logger.info("[TaskSupervisor] Watchdog loop started.")

    async def stop_watchdog(self) -> None:
        """Stop the background watchdog loop."""
        self._stop_event.set()
        if self._watchdog_task:
            self._watchdog_task.cancel()
            try:
                await self._watchdog_task
            except asyncio.CancelledError:
                pass
            self._watchdog_task = None
        logger.info("[TaskSupervisor] Watchdog loop stopped.")

    async def _watchdog_loop(self) -> None:
        """Periodic loop checking running tasks for timeouts / hangs."""
        while not self._stop_event.is_set():
            try:
                await asyncio.sleep(25)
                await self._check_timeouts()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("[TaskSupervisor] Watchdog error: %s", e, exc_info=True)

    async def _check_timeouts(self) -> None:
        now = time.time()
        for task in list(self._tasks.values()):
            if task.status != "running" or task.notified_timeout:
                continue

            elapsed = now - task.last_heartbeat_at
            if elapsed > task.timeout_seconds:
                task.status = "timeout"
                task.notified_timeout = True
                logger.warning(
                    "[TaskSupervisor] Task session %s (%s) timed out after %.1fs",
                    task.session_id,
                    task.title,
                    elapsed,
                )
                await self._handle_timeout(task, elapsed)

    async def _handle_timeout(self, task: TaskRecord, elapsed: float) -> None:
        """Update memo and notify Secretary when a subtask hangs or times out."""
        # 1. Update parent task memo to reflect timeout status
        from ahub.memo_manager import memo_manager
        escaped_id = re.escape(task.session_id)
        try:
            parent_task_memo = await memo_manager.get_memo(
                task.parent_session_id, "task", tenant_id=task.owner_user_id
            )
            if parent_task_memo and parent_task_memo.get("content"):
                cur_content = parent_task_memo["content"]
                # Update status label to timeout warning
                new_content = re.sub(
                    rf"-\s*\[\s*\]\s*(.*?session://{escaped_id}.*?)(?:🚀\s*\(进行中\)|⏳\s*\[.*?\])",
                    rf"- [!] \1⏰ (执行超时: 超过{int(elapsed // 60)}分钟无响应)",
                    cur_content,
                )
                if new_content != cur_content:
                    await memo_manager.save_memo(
                        session_id=task.parent_session_id,
                        memo_id="eden.builtin.task",
                        content=new_content,
                        updated_by="system:task-supervisor",
                        tenant_id=task.owner_user_id,
                    )
        except Exception as e:
            logger.debug("[TaskSupervisor] Failed to update parent task memo on timeout: %s", e)

        # 2. Notify Secretary in parent room
        if not self._hub:
            return
        parent_room = self._hub.get_room(task.parent_session_id)
        if not parent_room:
            return

        secretary = None
        for ag in parent_room.agents.values():
            if getattr(ag, "metadata", {}).get("is_secretary") or ag.name == "秘书":
                secretary = ag
                break
        if not secretary and self._hub:
            sec = self._hub.get_agent("secretary@suhe.ai")
            if not sec and hasattr(self._hub, "agents"):
                for ag in self._hub.agents.values():
                    if getattr(ag, "metadata", {}).get("is_secretary") or ag.name == "秘书":
                        sec = ag
                        break
            if sec:
                parent_room.add_agent(sec)
                secretary = sec

        if secretary:
            import uuid
            from ahub.core import Message, active_session_id

            prompt = (
                f"[Eden 专项支线超时/疑似卡死告警]\n"
                f"你派发给【{task.agent_name}】的专项任务会话「{task.title}」(ID: {task.session_id}) "
                f"已超过 {int(elapsed // 60)} 分钟没有任何输出或进度更新，疑似进程挂起或卡死。\n\n"
                f"请作为用户的专属私人秘书，立即向用户汇报此异常状况：\n"
                f"1. 简要说明任务目前停滞的情况；\n"
                f"2. 给出自愈操作建议：\n"
                f"   - 建议 A：继续等待，或由你向该会话发送唤醒督办；\n"
                f"   - 建议 B：更换备用专家重新派工；\n"
                f"   - 建议 C：提供现场直达链接供用户亲自排查：[📌 点击进入专项现场](session://{task.session_id})。"
            )
            wake_msg = Message(
                id=str(uuid.uuid4()),
                sender_id="system",
                session_id=task.parent_session_id,
                type="chat",
                content=f"@{secretary.name} {prompt}",
                metadata={
                    "target_agent_ids": [secretary.id],
                    "hidden_from_ui": True,
                    "is_system_trigger": True,
                    "taskSessionId": task.session_id,
                    "taskKind": "timeout",
                    "ahub_channel": {"kind": "system_event", "durable": False, "promptable": True},
                },
            )
            token = active_session_id.set(task.parent_session_id)
            try:
                if hasattr(parent_room, "broadcast"):
                    res = parent_room.broadcast(wake_msg)
                    if asyncio.iscoroutine(res) or hasattr(res, "__await__"):
                        await res
                elif hasattr(secretary, "process"):
                    res = secretary.process(wake_msg)
                    if asyncio.iscoroutine(res) or hasattr(res, "__await__"):
                        await res
            finally:
                active_session_id.reset(token)


task_supervisor = TaskSupervisor()
