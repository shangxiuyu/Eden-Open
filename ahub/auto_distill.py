"""
Auto Distillation Coordinator for Tree.

Monitors active chat rooms, applies debounce idle gates, triggers incremental
distillation in the background, and automatically applies safe patches to
user Markdown pages with revision snapshots.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ahub.agent_address import default_agent_domain
from ahub.tree_files import ensure_tree, resolve_tree_path


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


# 蒸馏失败之后要等多久才再试：60s、120s、240s…… 翻倍，封顶 1 小时。
_RETRY_BACKOFF_BASE_SECONDS = 60.0
_RETRY_BACKOFF_MAX_SECONDS = 3600.0
# 连续失败这么多次、且期间没有任何新内容，就不再自动重试，等有新消息再说。
# 光靠退避兜不住：一个房间每小时 2 次调用，一百个静默房间一天照样烧掉几十万 Token。
_RETRY_PARK_AFTER = 5


class AutoDistillCoordinator:
    """
    Coordinates pure daily background scheduled distillation from Seed into Tree.
    """

    def __init__(
        self,
        tree_root_getter: Callable[[], Path],
        hub_getter: Optional[Callable[[], Any]] = None,
        db_getter: Optional[Callable[[], Any]] = None,
    ):
        self._tree_root_getter = tree_root_getter
        self._hub_getter = hub_getter
        self._db_getter = db_getter
        self._loop_task: Optional[asyncio.Task] = None
        self._is_running = False
        self._daily_batch_running = False
        self._in_progress_rooms: set[str] = set()
        self._active_tasks: set[asyncio.Task] = set()
        self._state_lock: Optional[asyncio.Lock] = None
        self._tree_write_lock: Optional[asyncio.Lock] = None

        # In-memory tracking: room_id -> {"last_active_time": float, "pending_count": int, "project_hint": str}
        # Used when db_getter is absent (e.g. DB-less unit tests) and for live status telemetry.
        self._room_activity: Dict[str, Dict[str, Any]] = {}
        self._dirty_rooms: set[str] = set()
        self._rooms_backfilled: bool = False

        # 失败记账，按 Seed 会话 id（或无库模式下的房间 id）。见 `retry_blocked`。
        self._failures: Dict[str, int] = {}
        self._retry_after: Dict[str, float] = {}
        self._failure_signal: Dict[str, int] = {}

    @property
    def root(self) -> Path:
        return self._tree_root_getter().resolve()

    def _config_file(self) -> Path:
        return self.root / ".tree" / "auto_distill_config.json"

    def _state_file(self) -> Path:
        return self.root / ".tree" / "auto_distill_state.json"

    def _history_file(self) -> Path:
        return self.root / ".tree" / "auto_distill_history.jsonl"

    DEFAULT_CONFIG: Dict[str, Any] = {
        "enabled": True,
        "mode": "daily_schedule",
        "daily_hour": 3,
        "daily_minute": 0,
        "excluded_room_ids": [],
        "excluded_conversation_ids": [],
    }

    @classmethod
    def _normalize_config(cls, raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        defaults = cls.DEFAULT_CONFIG
        stored = raw if isinstance(raw, dict) else {}

        try:
            daily_hour = int(stored.get("daily_hour", defaults["daily_hour"]))
        except (TypeError, ValueError):
            daily_hour = defaults["daily_hour"]
        daily_hour = max(0, min(23, daily_hour))

        try:
            daily_minute = int(stored.get("daily_minute", defaults["daily_minute"]))
        except (TypeError, ValueError):
            daily_minute = defaults["daily_minute"]
        daily_minute = max(0, min(59, daily_minute))

        excluded_rooms = [str(item) for item in (stored.get("excluded_room_ids") or []) if item]
        raw_excluded_convs = stored.get("excluded_conversation_ids")
        if raw_excluded_convs is None and isinstance(stored.get("captures"), dict):
            raw_excluded_convs = stored["captures"].get("excluded_conversation_ids")
        excluded_convs = [str(item) for item in (raw_excluded_convs or []) if item]

        return {
            "enabled": bool(stored.get("enabled", defaults["enabled"])),
            "mode": "daily_schedule",
            "daily_hour": daily_hour,
            "daily_minute": daily_minute,
            "excluded_room_ids": excluded_rooms,
            "excluded_conversation_ids": excluded_convs,
        }

    def get_config(self) -> Dict[str, Any]:
        path = self._config_file()
        if path.exists():
            try:
                stored = json.loads(path.read_text(encoding="utf-8"))
                return self._normalize_config(stored)
            except Exception:
                pass
        return self._normalize_config(None)

    def update_config(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        cfg = self.get_config()
        if isinstance(updates, dict):
            for key in ("enabled", "daily_hour", "daily_minute", "excluded_room_ids", "excluded_conversation_ids"):
                if key in updates:
                    cfg[key] = updates[key]
            if isinstance(updates.get("captures"), dict) and "excluded_conversation_ids" in updates["captures"]:
                cfg["excluded_conversation_ids"] = updates["captures"]["excluded_conversation_ids"]
        normalized = self._normalize_config(cfg)
        path = self._config_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
        return normalized

    def is_daily_due(self, now_ts: Optional[float] = None) -> bool:
        """今天是否已到达预定每日蒸馏时间且尚未执行（含睡眠唤醒补跑）。"""
        config = self.get_config()
        if not config.get("enabled", True):
            return False
        now_dt = datetime.fromtimestamp(time.time() if now_ts is None else now_ts)
        today_str = now_dt.strftime("%Y-%m-%d")
        state = self._get_state()
        if state.get("last_daily_run_date") == today_str:
            return False
        scheduled_today = now_dt.replace(
            hour=int(config.get("daily_hour", 3)),
            minute=int(config.get("daily_minute", 0)),
            second=0,
            microsecond=0,
        )
        return now_dt >= scheduled_today

    async def _mark_daily_run(self, run_date: str, run_at: str) -> None:
        async with self._get_state_lock():
            state = self._get_state()
            state["last_daily_run_date"] = run_date
            state["last_daily_run_at"] = run_at
            self._save_state(state)

    def get_schedule_status(self) -> Dict[str, Any]:
        cfg = self.get_config()
        state = self._get_state()
        hour = int(cfg.get("daily_hour", 3))
        minute = int(cfg.get("daily_minute", 0))
        return {
            "mode": "daily_schedule",
            "daily_hour": hour,
            "daily_minute": minute,
            "schedule_time": f"{hour:02d}:{minute:02d}",
            "last_daily_run_date": state.get("last_daily_run_date"),
            "last_daily_run_at": state.get("last_daily_run_at"),
            "is_distilling": bool(self._in_progress_rooms or self._daily_batch_running),
        }

    def _get_state(self) -> Dict[str, Any]:
        path = self._state_file()
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"rooms": {}}

    def _get_state_lock(self) -> asyncio.Lock:
        if self._state_lock is None:
            self._state_lock = asyncio.Lock()
        return self._state_lock

    def _get_tree_write_lock(self) -> asyncio.Lock:
        if self._tree_write_lock is None:
            self._tree_write_lock = asyncio.Lock()
        return self._tree_write_lock

    def _spawn_background_task(self, coro: Any) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._active_tasks.add(task)
        task.add_done_callback(self._active_tasks.discard)
        return task

    def _save_state(self, state: Dict[str, Any]) -> None:
        path = self._state_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        tmp_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(path)

    # --- 失败退避 ---------------------------------------------------------------

    def clear_failures(self, key: str) -> None:
        """忘掉 `key` 的失败史。成功一次、或来了新内容时调用。"""
        self._failures.pop(key, None)
        self._retry_after.pop(key, None)
        self._failure_signal.pop(key, None)

    def signal_changed(self, key: str, signal: int) -> bool:
        """待蒸馏内容相比上次失败时变了没有。变了就是一件新活儿。

        没有这一步，退避会把一个「用户后来又聊了几句」的房间按在停机状态里 ——
        新内容值得一次干净的重试，而不是继承上一批的失败次数。
        """
        if key not in self._failures:
            return False
        return self._failure_signal.get(key) != signal

    def retry_blocked(self, key: str) -> bool:
        """这一轮该不该跳过 `key`。退避未到、或已停机，都返回 True。"""
        failures = self._failures.get(key, 0)
        if not failures:
            return False
        if failures >= _RETRY_PARK_AFTER:
            return True
        return time.time() < self._retry_after.get(key, 0.0)

    def note_failure(self, key: str, signal: int) -> None:
        """记一次失败并按次数排下一次重试。`signal` 供 `signal_changed` 比对。"""
        failures = self._failures[key] = self._failures.get(key, 0) + 1
        self._failure_signal[key] = signal
        if failures >= _RETRY_PARK_AFTER:
            self._retry_after.pop(key, None)
            print(
                f"[AutoDistill] {key} 已连续失败 {failures} 次且没有新内容，"
                f"停止自动重试（有新消息才会再试）"
            )
            return
        delay = min(
            _RETRY_BACKOFF_BASE_SECONDS * (2 ** (failures - 1)),
            _RETRY_BACKOFF_MAX_SECONDS,
        )
        self._retry_after[key] = time.time() + delay
        print(f"[AutoDistill] {key} 蒸馏失败 {failures} 次，{int(delay)} 秒后再试")

    def get_room_status(self, room_id: str) -> Dict[str, Any]:
        state = self._get_state()
        room_state = state.get("rooms", {}).get(room_id, {})
        mem = self._room_activity.get(room_id, {})
        return {
            "room_id": room_id,
            "pending_count": mem.get("pending_count", 0),
            "last_active_time": mem.get("last_active_time"),
            "last_distilled_time": room_state.get("last_distilled_time"),
            "last_distilled_message_id": room_state.get("last_distilled_message_id"),
            "last_run_id": room_state.get("last_run_id"),
            "last_summary": room_state.get("last_summary", ""),
            "is_distilling": room_id in self._in_progress_rooms,
            "consecutive_failures": self._failures.get(room_id, 0),
            "retry_after": self._retry_after.get(room_id),
        }

    def list_history(self, limit: int = 30) -> List[Dict[str, Any]]:
        path = self._history_file()
        if not path.exists():
            return []
        try:
            lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
            records = [json.loads(line) for line in reversed(lines[-limit:])]
            return records
        except Exception:
            return []

    def _append_history(self, record: Dict[str, Any]) -> None:
        path = self._history_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    @staticmethod
    def _extract_room_messages(room: Any) -> List[Dict[str, Any]]:
        raw_messages = list(getattr(room, "history", []) or [])
        messages: List[Dict[str, Any]] = []
        for m in raw_messages:
            if isinstance(m, dict):
                messages.append(m)
            elif hasattr(m, "model_dump"):
                messages.append(m.model_dump())
            elif hasattr(m, "dict"):
                messages.append(m.dict())
            else:
                messages.append({
                    "id": getattr(m, "id", str(uuid.uuid4())),
                    "sender_id": getattr(m, "sender_id", "") or getattr(m, "sender", ""),
                    "sender": getattr(m, "sender", "") or getattr(m, "sender_id", ""),
                    "content": getattr(m, "content", ""),
                    "type": getattr(m, "type", "chat") or "chat",
                    "metadata": getattr(m, "metadata", {}) or {},
                    "timestamp": getattr(m, "timestamp", None),
                })
        return messages

    @staticmethod
    def _slice_after_watermark(
        all_messages: List[Dict[str, Any]],
        room_state: Dict[str, Any],
        pending_fallback: int = 0,
    ) -> List[Dict[str, Any]]:
        last_watermark_id = room_state.get("last_distilled_message_id")
        if not last_watermark_id:
            return all_messages

        for idx, msg in enumerate(all_messages):
            if msg.get("id") == last_watermark_id:
                return all_messages[idx + 1 :]

        last_distilled_ids = {
            str(item) for item in (room_state.get("last_distilled_ids") or []) if item
        }
        if last_distilled_ids:
            matched_idx = -1
            for idx, msg in enumerate(all_messages):
                if msg.get("id") in last_distilled_ids:
                    matched_idx = idx
            if matched_idx >= 0:
                return all_messages[matched_idx + 1 :]

        last_distilled_ts = room_state.get("last_distilled_ts")
        if last_distilled_ts is not None and any(
            isinstance(msg.get("timestamp"), (int, float)) for msg in all_messages
        ):
            return [
                msg
                for msg in all_messages
                if isinstance(msg.get("timestamp"), (int, float))
                and float(msg["timestamp"]) > float(last_distilled_ts)
            ]

        return all_messages[-pending_fallback:] if pending_fallback > 0 else []

    def _sync_untracked_rooms(self, now: float) -> None:
        """启动恢复：把尚未进入内存活跃表但存在未蒸馏历史的房间补录进来。"""
        hub = self._hub_getter() if self._hub_getter else None
        if not hub and hasattr(self, "_server_hub"):
            hub = self._server_hub
        rooms = getattr(hub, "rooms", None) if hub else None
        if not rooms:
            return

        state_rooms = self._get_state().get("rooms", {})
        for room_id, room in list(rooms.items()):
            if not room_id or room_id in self._room_activity or getattr(room, "ephemeral", False):
                continue
            all_messages = self._extract_room_messages(room)
            unread = self._slice_after_watermark(
                all_messages, dict(state_rooms.get(room_id) or {})
            )
            substantive = [
                msg
                for msg in unread
                if msg.get("type", "chat") != "system"
                and str(msg.get("content") or "").strip()
            ]
            timestamps = [
                float(msg["timestamp"])
                for msg in substantive
                if isinstance(msg.get("timestamp"), (int, float)) and float(msg["timestamp"]) > 0
            ]
            self._room_activity[room_id] = {
                "last_active_time": max(timestamps) if timestamps else (now if substantive else 0.0),
                "pending_count": len(substantive),
                "project_hint": "",
            }

    def _get_hub(self) -> Any:
        hub = self._hub_getter() if self._hub_getter else None
        if not hub and hasattr(self, "_server_hub"):
            hub = self._server_hub
        return hub

    def _get_db(self) -> Any:
        return self._db_getter() if self._db_getter else None

    async def _sync_single_room_to_seed(
        self, room_id: str, *, extra_messages: Optional[List[Any]] = None
    ) -> Optional[str]:
        db = self._get_db()
        if db is None or not room_id:
            return None
        from ahub.seed_intake import (
            _build_room_metadata_from_live,
            ingest_room_messages,
            resolve_room_conversation_pk,
            sync_db_room_to_seed,
        )

        hub = self._get_hub()
        rooms = getattr(hub, "rooms", None) if hub else None
        room = rooms.get(room_id) if isinstance(rooms, dict) else None
        if room is not None and not getattr(room, "ephemeral", False):
            msgs = list(extra_messages) if extra_messages is not None else self._extract_room_messages(room)
            if msgs:
                res = await ingest_room_messages(
                    db,
                    room_id=room_id,
                    room_name=str(getattr(room, "name", "") or room_id),
                    messages=msgs,
                    room_metadata=_build_room_metadata_from_live(room),
                )
                if res.get("conversationPk"):
                    return str(res["conversationPk"])
        elif extra_messages:
            res = await ingest_room_messages(
                db,
                room_id=room_id,
                room_name=room_id,
                messages=extra_messages,
            )
            if res.get("conversationPk"):
                return str(res["conversationPk"])
        else:
            synced_pk = await sync_db_room_to_seed(db, room_id)
            if synced_pk:
                return synced_pk
        return await resolve_room_conversation_pk(db, room_id)

    async def _sync_rooms_to_seed(self, db: Any) -> None:
        from ahub.seed_intake import backfill_eden_rooms_to_seed

        if not self._rooms_backfilled:
            try:
                await backfill_eden_rooms_to_seed(db, hub=self._get_hub())
                self._rooms_backfilled = True
            except Exception as err:
                print(f"[AutoDistill] 初始化回填站内对话到 Seed 失败: {err}")

        dirty = list(self._dirty_rooms)
        if not dirty:
            return
        for rid in dirty:
            self._dirty_rooms.discard(rid)
            try:
                await self._sync_single_room_to_seed(rid)
            except Exception as err:
                print(f"[AutoDistill] 同步房间 {rid} 到 Seed 失败: {err}")

    def notify_room_activity(self, room_id: str, message: Any = None) -> None:
        """新消息进入房间时记录活跃并实时镜像进 Seed（全源上下文入口）。"""
        if not room_id:
            return
        now = time.time()
        info = self._room_activity.setdefault(room_id, {
            "last_active_time": now,
            "pending_count": 0,
            "project_hint": "",
        })
        info["last_active_time"] = now

        is_substantive = True
        if message is not None:
            content = getattr(message, "content", None) or (message.get("content") if isinstance(message, dict) else str(message))
            if isinstance(content, str) and not content.strip():
                is_substantive = False

        if is_substantive:
            info["pending_count"] = int(info.get("pending_count", 0)) + 1

        self._dirty_rooms.add(room_id)
        if is_substantive and self._get_db() is not None:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return
            extra = [message] if message is not None else None
            self._spawn_background_task(
                self._sync_single_room_to_seed(room_id, extra_messages=extra)
            )

    def notify_session_focus(self, active_room_id: Optional[str], previous_room_id: Optional[str] = None) -> None:
        """兼容保留接口：统一只按房间自身空闲时间触发，不再区分前后台缓刑期。"""
        return None

    async def start(self) -> None:
        if self._is_running:
            return
        self._is_running = True
        self._loop_task = asyncio.create_task(self._schedule_loop())
        print("[AutoDistill] Coordinator started.")

    async def stop(self) -> None:
        self._is_running = False
        if self._loop_task:
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
            self._loop_task = None
        for task in list(self._active_tasks):
            task.cancel()
        if self._active_tasks:
            await asyncio.gather(*list(self._active_tasks), return_exceptions=True)
            self._active_tasks.clear()
        print("[AutoDistill] Coordinator stopped.")

    async def _schedule_loop(self) -> None:
        while self._is_running:
            try:
                await asyncio.sleep(30)  # 每 30 秒检查一次每日定时窗口（未到点零数据库开销）
                await self._evaluate_and_trigger()
            except asyncio.CancelledError:
                break
            except Exception as err:
                print(f"[AutoDistill] Loop error: {err}")

    async def _evaluate_and_trigger(self, *, force: bool = False) -> None:
        config = self.get_config()
        if not config.get("enabled", True):
            return
        if not force and not self.is_daily_due():
            return
        if self._daily_batch_running:
            return

        now_ts = time.time()
        now_dt = datetime.fromtimestamp(now_ts)
        await self._mark_daily_run(now_dt.strftime("%Y-%m-%d"), _utc_now())

        db = self._get_db()
        if db is not None:
            # 统一入口：每天定时先同步站内房间与本机外部客户端增量到 Seed，再由 Seed 单一管道统一蒸馏
            await self._sync_rooms_to_seed(db)
            try:
                from ahub.external_seed_scanner import sync_external_histories_to_seed

                excluded_rooms = set(config.get("excluded_room_ids") or [])
                await sync_external_histories_to_seed(db, excluded_keys=excluded_rooms)
            except Exception as err:
                print(f"[AutoDistill] 同步外部本地客户端历史到 Seed 失败: {err}")
            await self._evaluate_seed_candidates(config)
            return

        # 无数据库时（如纯内存单测）保留最小内存兜底路径
        excluded = set(config.get("excluded_room_ids") or [])
        self._sync_untracked_rooms(now_ts)
        candidates: List[str] = []

        for room_id, info in list(self._room_activity.items()):
            if room_id in excluded or room_id in self._in_progress_rooms:
                continue

            pending = int(info.get("pending_count", 0))
            if pending < 1:
                continue

            if self.signal_changed(room_id, pending):
                self.clear_failures(room_id)
            if self.retry_blocked(room_id):
                continue

            print(
                f"[AutoDistill] 每日定时检查：房间 {room_id} 有 {pending} 条待蒸馏消息，加入本日批次"
            )
            candidates.append(room_id)

        for room_id in candidates:
            self._spawn_background_task(self.distill_room_silently(room_id))

    async def _evaluate_capture_candidates(self, config: Dict[str, Any]) -> None:
        """兼容保留方法：内部转入统一的 Seed 候选评估流水线。"""
        await self._evaluate_seed_candidates(config)

    async def _evaluate_seed_candidates(self, config: Dict[str, Any]) -> None:
        """每日定时从 Seed 统一拉取全部待蒸馏会话（站内对话 + 网页/CLI 采集）。"""
        db = self._get_db()
        if db is None:
            return

        excluded_rooms = set(config.get("excluded_room_ids") or [])
        excluded_convs = set(config.get("excluded_conversation_ids") or [])

        from ahub.external_seed_scanner import EXTERNAL_CAPTURE_PREFIX, is_external_source_excluded
        from ahub.seed_intake import (
            EDEN_ROOM_SOURCE_KIND,
            EXTERNAL_CLI_SOURCE_KIND,
            pending_conversations,
        )

        try:
            pending = await pending_conversations(
                db,
                idle_seconds=0,
                min_new_messages=1,
                limit=100,
            )
        except Exception as err:
            print(f"[AutoDistill] Seed 候选查询失败: {err}")
            return

        use_capture_hook = "distill_capture_silently" in self.__dict__
        batch: List[tuple[Dict[str, Any], str]] = []
        for candidate in pending:
            conversation_pk = candidate.get("id")
            if not conversation_pk or conversation_pk in self._in_progress_rooms:
                continue
            if conversation_pk in excluded_convs:
                continue

            source_kind = str(candidate.get("sourceKind") or "").strip().lower()
            if source_kind == EDEN_ROOM_SOURCE_KIND:
                conv_room_id = str(candidate.get("conversationId") or "")
                if conv_room_id in excluded_rooms or conv_room_id in self._in_progress_rooms:
                    continue
            elif source_kind == EXTERNAL_CLI_SOURCE_KIND:
                cap_key = str(candidate.get("captureKey") or "")
                ext_source = cap_key[len(EXTERNAL_CAPTURE_PREFIX):] if cap_key.startswith(EXTERNAL_CAPTURE_PREFIX) else cap_key
                conv_ext_id = str(candidate.get("conversationId") or "")
                if is_external_source_excluded(ext_source, excluded_rooms, conversation_id=conv_ext_id):
                    continue

            signal = int(candidate.get("pendingCount") or 0)
            if signal < 1:
                continue

            if self.signal_changed(conversation_pk, signal):
                self.clear_failures(conversation_pk)
            if self.retry_blocked(conversation_pk):
                continue

            batch.append((candidate, source_kind))

        if not batch:
            try:
                from ahub.tree_git_sync import sync_tree_to_remote_safe
                await asyncio.to_thread(sync_tree_to_remote_safe, self.root)
            except Exception as err:
                print(f"[AutoDistill] 每日 Git 远端同步异常: {err}")
            return

        print(f"[AutoDistill] 开始每日定时 Seed 蒸馏批次：共 {len(batch)} 个待沉淀会话")

        async def _run_batch() -> None:
            self._daily_batch_running = True
            try:
                for candidate, source_kind in batch:
                    conversation_pk = candidate.get("id")
                    runner = (
                        self.distill_capture_silently(conversation_pk)
                        if use_capture_hook and source_kind != EDEN_ROOM_SOURCE_KIND
                        else self.distill_seed_conversation(conversation_pk)
                    )
                    try:
                        await runner
                    except Exception as err:
                        print(f"[AutoDistill] 每日批处理会话 {conversation_pk} 异常: {err}")
            finally:
                self._daily_batch_running = False
                try:
                    from ahub.tree_git_sync import sync_tree_to_remote_safe
                    await asyncio.to_thread(sync_tree_to_remote_safe, self.root)
                except Exception as err:
                    print(f"[AutoDistill] 每日 Git 远端同步异常: {err}")

        self._spawn_background_task(_run_batch())

    async def distill_capture_silently(self, conversation_pk: str) -> Optional[Dict[str, Any]]:
        """兼容保留方法：转入统一的 `distill_seed_conversation`。"""
        return await self.distill_seed_conversation(conversation_pk)

    async def distill_seed_conversation(self, conversation_pk: str) -> Optional[Dict[str, Any]]:
        """统一从 Seed 增量蒸馏任意会话（站内对话与网页 AI 采集共走此通道）。"""
        if conversation_pk in self._in_progress_rooms:
            return None

        db = self._get_db()
        if db is None:
            return None

        from ahub.seed_intake import (
            EDEN_ROOM_SOURCE_KIND,
            advance_cursor,
            claim_lease,
            conversation_for_distillation,
            get_cursor,
            release_lease,
        )

        self._in_progress_rooms.add(conversation_pk)
        pending_seen = 0
        lease_claimed = False
        try:
            try:
                if not await claim_lease(db, conversation_pk, seconds=600):
                    return None
                lease_claimed = True
            except Exception as err:
                print(f"[AutoDistill] Seed 会话 {conversation_pk} 抢租约失败: {err}")
                return None

            cursor = await get_cursor(db, conversation_pk)
            since_seq = int((cursor or {}).get("lastDistilledSeq") or 0)
            read = await conversation_for_distillation(
                db, conversation_pk, since_seq=since_seq
            )
            conversation = read["conversation"]
            pending_rows = [
                row for row in read["messages"] if int(row["seq"]) > since_seq
            ]
            pending_seen = len(pending_rows)
            if len(pending_rows) < 2:
                return None

            from ahub.tree_distill import (
                SOURCE_TYPE_CAPTURE,
                SOURCE_TYPE_CHAT,
                auto_apply_safe_patches,
                captured_messages_for_distillation,
                captured_source_id,
                create_distill_run,
            )

            messages = captured_messages_for_distillation(conversation, pending_rows)
            messages = [message for message in messages if message.get("id")]
            if len(messages) < 2:
                self.note_failure(conversation_pk, pending_seen)
                return None

            provider, model, billing_model = self._resolve_provider()
            if not provider:
                print(f"[AutoDistill] 跳过 Seed 会话 {conversation_pk}：无 Eden 内置模型凭据")
                self.note_failure(conversation_pk, pending_seen)
                return None

            is_eden_room = (
                str(conversation.get("sourceKind") or "").strip().lower()
                == EDEN_ROOM_SOURCE_KIND
            )
            target_room_id = (
                str(conversation.get("conversationId") or conversation_pk)
                if is_eden_room
                else captured_source_id(conversation_pk)
            )
            room_name = str(
                conversation.get("title")
                or (target_room_id if is_eden_room else conversation.get("sourceHost"))
                or "对话记录"
            )
            source_type = SOURCE_TYPE_CHAT if is_eden_room else SOURCE_TYPE_CAPTURE

            root = self.root
            ensure_tree(root)
            run = await create_distill_run(
                root=root,
                room_id=target_room_id,
                room_name=room_name,
                messages=messages,
                provider=provider,
                model=model,
                project_hint="",
                agent_name="Eden",
                source_type=source_type,
                source_host="" if is_eden_room else str(conversation.get("sourceHost") or ""),
                source_ref=conversation_pk,
                bill_tokens=True,
                billing_model=billing_model,
            )

            run_id = run.get("id")
            if not run_id:
                self.note_failure(conversation_pk, pending_seen)
                return None

            async with self._get_tree_write_lock():
                apply_res = await asyncio.to_thread(
                    auto_apply_safe_patches, root=root, run_id=run_id
                )
            applied_count = apply_res.get("applied_count", 0)
            skipped_count = apply_res.get("skipped_count", 0)
            changed_paths = apply_res.get("changed_paths", [])

            last_row = pending_rows[-1]
            if not last_row.get("messageKey"):
                print(f"[AutoDistill] Seed 会话 {conversation_pk} 末条消息缺少 key，不推进水位线")
                self.note_failure(conversation_pk, pending_seen)
                return None
            if applied_count > 0:
                cursor_summary = f"Eden 增量提炼了 {applied_count} 个页面"
            elif skipped_count > 0:
                cursor_summary = f"Eden 生成了 {skipped_count} 条待人工审阅提案"
            else:
                cursor_summary = "已分析新增对话，暂无新结构化变更"
            await advance_cursor(
                db,
                conversation_pk,
                last_seq=int(last_row["seq"]),
                last_message_key=str(last_row["messageKey"]),
                run_id=run_id,
                summary=cursor_summary,
            )
            self.clear_failures(conversation_pk)
            if is_eden_room:
                self.clear_failures(target_room_id)
                if target_room_id in self._room_activity:
                    self._room_activity[target_room_id]["pending_count"] = 0

            if applied_count > 0:
                summary = f"Eden 增量提炼并更新了 {applied_count} 个页面"
            elif skipped_count > 0:
                summary = f"Eden 生成 {skipped_count} 条待审阅提案（因锁定或冲突暂未自动写入）"
            else:
                summary = "Eden 已分析新增对话，暂无新结构化变更"
            if changed_paths:
                summary += f" ({', '.join([Path(p).name for p in changed_paths[:3]])})"

            if is_eden_room:
                async with self._get_state_lock():
                    latest_state = self._get_state()
                    latest_room_state = latest_state.setdefault("rooms", {}).setdefault(target_room_id, {})
                    latest_room_state["last_distilled_time"] = _utc_now()
                    latest_room_state["last_distilled_message_id"] = str(
                        (last_row.get("metadata") or {}).get("source_message_id")
                        or last_row.get("messageKey")
                    )
                    latest_room_state["last_run_id"] = run_id
                    latest_room_state["last_summary"] = summary
                    self._save_state(latest_state)

            self._append_history(
                {
                    "id": f"autohist-{uuid.uuid4().hex[:12]}",
                    "source": "chat_room" if is_eden_room else "web_capture",
                    "run_id": run_id,
                    "room_id": target_room_id if is_eden_room else None,
                    "room_name": room_name if is_eden_room else None,
                    "conversation_id": conversation_pk,
                    "conversation_title": run.get("room_name"),
                    "source_host": "" if is_eden_room else conversation.get("sourceHost"),
                    "timestamp": _utc_now(),
                    "applied_count": applied_count,
                    "skipped_count": skipped_count,
                    "changed_paths": list(changed_paths),
                    "summary": summary,
                    "agent": "Eden" if is_eden_room else None,
                }
            )
            return {
                "run_id": run_id,
                "applied_count": applied_count,
                "skipped_count": skipped_count,
                "changed_paths": list(changed_paths),
                "summary": summary,
            }
        except Exception as err:
            print(f"[AutoDistill] Seed 会话 {conversation_pk} 蒸馏失败: {err}")
            self.note_failure(conversation_pk, pending_seen)
            return None
        finally:
            self._in_progress_rooms.discard(conversation_pk)
            if lease_claimed:
                try:
                    await release_lease(db, conversation_pk)
                except Exception:
                    pass

    def _eden_model_tier(self) -> str:
        """Eden 绑定的模型档位（eden-code）。取自 agent 本身，取不到就退回默认。"""
        hub = self._hub_getter() if self._hub_getter else None
        if hub is not None and hasattr(hub, "get_agent"):
            dynamic_eden = f"eden@{default_agent_domain()}"
            for key in (dynamic_eden, "eden@suhe.ai", "eden"):
                agent = hub.get_agent(key)
                tier = getattr(agent, "model", None) if agent else None
                if tier:
                    return str(tier)
        return "eden-code"

    def _resolve_provider(self):
        """取 Eden 的内置模型通道，返回 (provider, 后端模型名, 档位名)。

        档位名要单独带出来：计费按档位（eden-code）算，价格表里档位带官方加价，
        跟后端模型名（deepseek-chat）不是一个价。Eden 自己的聊天也是按档位计的。

        Eden / Eve 只能走 Eden 官方内置模型，所以这里照 `agent_adapters/eden.py`
        的同一套来：档位取自 agent 自己的绑定，通道与凭据交给
        `get_eden_builtin_credentials`（设备连了 Eden 账号就走 Eden 网关）。

        以前这里直接读 llm_config 自己 new 一个 OpenAIProvider —— 那会**整条绕过
        Eden 通道**：即便设备已连 Eden 账号，蒸馏也照样花模型设置里那把 key。
        """
        from ahub.eden_gateway import get_eden_builtin_credentials, is_eden_model
        from ahub.providers.openai_provider import OpenAIProvider

        tier = self._eden_model_tier()
        if not is_eden_model(tier):
            tier = "eden-code"
        try:
            model, _provider_name, base_url, api_key = get_eden_builtin_credentials(tier)
        except Exception as err:
            print(f"[AutoDistill] 取 Eden 内置模型凭据失败: {err}")
            return None, None, tier
        if not api_key:
            return None, None, tier
        return (
            OpenAIProvider(
                api_key=api_key,
                base_url=base_url or "https://api.deepseek.com/v1",
            ),
            model,
            tier,
        )

    async def distill_room_silently(self, room_id: str) -> Optional[Dict[str, Any]]:
        """将房间同步进 Seed 并转入统一的 Seed 增量蒸馏通道；无数据库时降级为内存模式。"""
        if self._get_db() is not None:
            conversation_pk = await self._sync_single_room_to_seed(room_id)
            if not conversation_pk:
                self._room_activity.pop(room_id, None)
                self.clear_failures(room_id)
                return None
            return await self.distill_seed_conversation(conversation_pk)

        if room_id in self._in_progress_rooms:
            return None
        self._in_progress_rooms.add(room_id)

        try:
            hub = self._get_hub()
            room = hub.rooms.get(room_id) if hub and hasattr(hub, "rooms") else None
            if not room:
                self._room_activity.pop(room_id, None)
                self.clear_failures(room_id)
                return None

            room_name = getattr(room, "name", "") or "当前会话"
            all_messages = self._extract_room_messages(room)
            if not all_messages:
                return None

            # 增量截取：定位水位线 Checkpoint（加锁读取并保留降级锚点防历史截断重蒸）
            async with self._get_state_lock():
                state = self._get_state()
                room_state = dict(state.get("rooms", {}).get(room_id) or {})

            pending_fallback = int(self._room_activity.get(room_id, {}).get("pending_count", 0))
            messages = self._slice_after_watermark(
                all_messages, room_state, pending_fallback=pending_fallback
            )

            # 仅对实质新增内容进行分析
            if len(messages) < 2:
                # 新增消息不足，重置 pending_count 防止被 20s 调度循环重复扫描
                if room_id in self._room_activity:
                    self._room_activity[room_id]["pending_count"] = 0
                self.clear_failures(room_id)
                return None

            provider, model, billing_model = self._resolve_provider()
            if not provider:
                print(f"[AutoDistill] 跳过房间 {room_name}({room_id})：无 Eden 内置模型凭据")
                self.note_failure(
                    room_id,
                    int(self._room_activity.get(room_id, {}).get("pending_count", 0)),
                )
                return None

            # 导入核心蒸馏方法（由 Eden 主导执行）
            from ahub.tree_distill import auto_apply_safe_patches, create_distill_run

            root = self.root
            ensure_tree(root)

            # 执行抽取并标记由 Eden 提炼
            run = await create_distill_run(
                root=root,
                room_id=room_id,
                room_name=room_name,
                messages=messages,
                provider=provider,
                model=model,
                project_hint="",
                agent_name="Eden",
                bill_tokens=True,
                billing_model=billing_model,
            )

            run_id = run.get("id")
            if not run_id:
                self.note_failure(
                    room_id,
                    int(self._room_activity.get(room_id, {}).get("pending_count", 0)),
                )
                return None

            # 安全自动合入（仅合入高置信度增量与日志追加）
            async with self._get_tree_write_lock():
                apply_res = await asyncio.to_thread(
                    auto_apply_safe_patches, root=root, run_id=run_id
                )
            applied_count = apply_res.get("applied_count", 0)
            skipped_count = apply_res.get("skipped_count", 0)
            changed_paths = apply_res.get("changed_paths", [])

            # 更新水位线 Checkpoint：仅合入当前 room_id 字段，避免覆盖并发任务写入的其他房间状态
            last_processed_msg_id = messages[-1].get("id")
            numeric_timestamps = [
                float(msg["timestamp"])
                for msg in messages
                if isinstance(msg.get("timestamp"), (int, float))
            ]
            recent_ids = [str(msg["id"]) for msg in all_messages[-50:] if msg.get("id")]
            if applied_count > 0:
                summary = f"Eden 增量提炼并更新了 {applied_count} 个页面"
            elif skipped_count > 0:
                summary = f"Eden 生成 {skipped_count} 条待审阅提案（因锁定或冲突暂未自动写入）"
            else:
                summary = "Eden 已分析新增对话，暂无新结构化变更"
            if changed_paths:
                summary += f" ({', '.join([Path(p).name for p in changed_paths[:3]])})"

            async with self._get_state_lock():
                latest_state = self._get_state()
                latest_room_state = latest_state.setdefault("rooms", {}).setdefault(room_id, {})
                latest_room_state["last_distilled_time"] = _utc_now()
                latest_room_state["last_distilled_message_id"] = last_processed_msg_id
                latest_room_state["last_distilled_ids"] = recent_ids
                if numeric_timestamps:
                    latest_room_state["last_distilled_ts"] = max(numeric_timestamps)
                latest_room_state["last_run_id"] = run_id
                latest_room_state["last_summary"] = summary
                self._save_state(latest_state)

            # 重置内存状态
            if room_id in self._room_activity:
                self._room_activity[room_id]["pending_count"] = 0
            self.clear_failures(room_id)

            # 记录历史流水
            hist_item = {
                "id": f"autohist-{uuid.uuid4().hex[:12]}",
                # 历史是共用的一个文件，没有这个字段两个来源在 UI 上分不开
                "source": "chat_room",
                "run_id": run_id,
                "room_id": room_id,
                "room_name": room_name,
                "timestamp": _utc_now(),
                "applied_count": applied_count,
                "skipped_count": skipped_count,
                "changed_paths": changed_paths,
                "summary": summary,
                "agent": "Eden",
                "last_message_id": last_processed_msg_id,
            }
            self._append_history(hist_item)

            print(f"[AutoDistill] 房间 {room_name} 自动增量收归完成（Eden）：{summary}")
            return hist_item

        except Exception as err:
            print(f"[AutoDistill] 房间 {room_id} 蒸馏失败: {err}")
            self.note_failure(
                room_id,
                int(self._room_activity.get(room_id, {}).get("pending_count", 0)),
            )
            return None
        finally:
            self._in_progress_rooms.discard(room_id)

    async def mark_room_distilled(
        self,
        *,
        room_id: str,
        last_message_id: str = "",
        run_id: str = "",
        changed_paths: Optional[List[str]] = None,
    ) -> None:
        """手动采纳某次会话的蒸馏提案后，同步推进该房间的自动蒸馏水位线，防止重复提炼。"""
        if not room_id:
            return
        hub = self._hub_getter() if self._hub_getter else None
        rooms = getattr(hub, "rooms", {}) if hub else {}
        room = rooms.get(room_id)
        raw_history = getattr(room, "history", []) if room else []
        all_messages = [
            msg for msg in raw_history
            if (msg.get("type") if isinstance(msg, dict) else getattr(msg, "type", "chat")) != "system"
        ]
        msg_ids = [
            str(msg.get("id") if isinstance(msg, dict) else getattr(msg, "id", ""))
            for msg in all_messages
        ]

        # 计算该 run 之后是否仍有未处理的新消息
        remaining_pending = 0
        recent_ids: List[str] = []
        if last_message_id and last_message_id in msg_ids:
            idx = len(msg_ids) - 1 - msg_ids[::-1].index(last_message_id)
            remaining_pending = max(0, len(msg_ids) - 1 - idx)
            recent_ids = [mid for mid in msg_ids[max(0, idx - 49):idx + 1] if mid]
        elif msg_ids:
            recent_ids = [mid for mid in msg_ids[-50:] if mid]

        resolved_last_id = last_message_id or (msg_ids[-1] if msg_ids else "")
        changed = list(changed_paths or [])
        summary = (
            f"已手动审阅合入 {len(changed)} 个页面"
            if changed
            else "已手动完成本批对话的维基提案审阅"
        )

        async with self._get_state_lock():
            latest_state = self._get_state()
            room_state = latest_state.setdefault("rooms", {}).setdefault(room_id, {})
            room_state["last_distilled_time"] = _utc_now()
            if resolved_last_id:
                room_state["last_distilled_message_id"] = resolved_last_id
            if recent_ids:
                room_state["last_distilled_ids"] = recent_ids
            if run_id:
                room_state["last_run_id"] = run_id
            room_state["last_summary"] = summary
            self._save_state(latest_state)

        if room_id in self._room_activity:
            self._room_activity[room_id]["pending_count"] = remaining_pending
        self.clear_failures(room_id)

        db = self._get_db()
        if db is not None:
            try:
                from ahub.seed_intake import (
                    advance_cursor,
                    conversation_for_distillation,
                    resolve_room_conversation_pk,
                )

                conversation_pk = await self._sync_single_room_to_seed(room_id) or await resolve_room_conversation_pk(db, room_id)
                if conversation_pk:
                    read = await conversation_for_distillation(db, conversation_pk, since_seq=0)
                    rows = read.get("messages") or []
                    target_seq = 0
                    target_key = None
                    if resolved_last_id:
                        for row in rows:
                            meta = row.get("metadata") or {}
                            if meta.get("source_message_id") == resolved_last_id or row.get("messageKey") == resolved_last_id:
                                target_seq = int(row["seq"])
                                target_key = str(row["messageKey"])
                                break
                    if not target_seq and rows:
                        target_seq = int(rows[-1]["seq"])
                        target_key = str(rows[-1]["messageKey"])
                    if target_seq >= 1:
                        await advance_cursor(
                            db,
                            conversation_pk,
                            last_seq=target_seq,
                            last_message_key=target_key,
                            run_id=run_id or None,
                            summary=summary,
                        )
                    self.clear_failures(conversation_pk)
            except Exception as err:
                print(f"[AutoDistill] 同步推进 Seed 游标失败 ({room_id}): {err}")


_GLOBAL_COORDINATOR: Optional[AutoDistillCoordinator] = None


def get_auto_distill_coordinator(
    tree_root: Optional[Callable[[], Path]] = None,
    hub: Optional[Any] = None,
) -> AutoDistillCoordinator:
    global _GLOBAL_COORDINATOR
    if _GLOBAL_COORDINATOR is None:
        def _get_root():
            try:
                from ahub.server import _tree_root_path as tr
                return tr()
            except Exception:
                from ahub.tree_files import tree_root as tr
                return tr("ahub.db")

        def _get_hub():
            try:
                from ahub.server import hub as h
                return h
            except Exception:
                return None

        def _get_db():
            try:
                from ahub.server import db_manager as dbm
                return dbm
            except Exception:
                return None

        root_getter = tree_root or _get_root
        hub_getter = (lambda: hub) if hub else _get_hub
        _GLOBAL_COORDINATOR = AutoDistillCoordinator(root_getter, hub_getter, _get_db)
    return _GLOBAL_COORDINATOR
