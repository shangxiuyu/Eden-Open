"""
Eden Universal Session Memo Manager
统一会话便签状态管理与持久化模块
"""

import asyncio
import json
import logging
import time
from typing import Any, Callable, Dict, List, Optional
from sqlalchemy.future import select

logger = logging.getLogger(__name__)

# 内置与已知便签元数据字典（便签能力画像）
BUILTIN_EXTENSIONS: Dict[str, Dict[str, Any]] = {
    "eden.builtin.blackboard": {
        "name": "黑板",
        "alias": "blackboard",
        "contentType": "text/markdown",
        "defaultRole": "会话纪要、结论拍板与 Action Items 案头看板",
        "description": "群聊核心大纲索引、研讨关键结论与 Action Items 待办一览",
        "whenToUse": "讨论达成方案共识、排期分工、拍板决策或形成阶段性待办清单时主动写入；用户抬头即见，免翻聊天记录",
        "scenarios": ["研讨阶段性总结与拍板定案", "Action Items 待办任务清单梳理", "长对话的核心共识与大纲索引维护"],
    },
    "eden.builtin.task": {
        "name": "支线",
        "alias": "task",
        "contentType": "text/markdown",
        "defaultRole": "支线任务规约与执行追踪底稿",
        "description": "主线会话与支线任务会话列表及上下文追踪",
        "whenToUse": "复杂议题派生出独立长任务，或需要维护一份专用的技术需求规格说明(Spec)、执行底稿与阶段追踪时使用",
        "scenarios": ["派生专项子任务与执行追踪", "编写独立需求规约与技术设计底稿", "隔离主线讨论与子任务上下文"],
    },
    "eden.builtin.tree": {
        "name": "Tree 维基",
        "alias": "tree",
        "contentType": "text/markdown",
        "defaultRole": "本地知识树与会话提炼知识库",
        "description": "本地 LLM Wiki 知识树，将聊天对话智能提炼并沉淀为可编辑、可溯源的个人维基页面",
        "whenToUse": "讨论沉淀出值得跨会话长期固化、团队/个人可复用的 SOP、通用代码规范、设计模式与维基知识页面时使用",
        "scenarios": ["通用工作流与 SOP 固化沉淀", "架构模式与开发规范沉淀", "个人或项目的维基知识树维护"],
    },
    "eden.builtin.question": {
        "name": "审批",
        "alias": "approval",
        "contentType": "application/json",
        "defaultRole": "AI 权限申请、敏感操作审批与 Ask User 决策案头便签",
        "description": "AI 权限申请、敏感操作审批、方案二选一与 Ask User 案头交互",
        "whenToUse": "AI 遇到敏感操作（如执行高危命令/修改关键文件）、关键决策分叉点、或需要向用户发起 Ask User 询问/权限审批时主动写入",
        "scenarios": [
            "敏感指令与高危写操作前向用户发起权限审批",
            "方案二选一/多选一与技术路径拍板定夺",
            "缺少关键参数或意图模糊时的阻塞性确认与 Ask User 交互",
        ],
    },
}


class MemoManager:
    _instance: Optional["MemoManager"] = None

    def __init__(self, db_manager=None, broadcast_fn: Optional[Callable[[Dict[str, Any]], Any]] = None):
        self._db_manager = db_manager
        self._broadcast_fn = broadcast_fn
        # In-memory fallback cache for ephemeral or quick read: { f"{session_id}:{memo_id}": memo_dict }
        self._memory_cache: Dict[str, Dict[str, Any]] = {}
        self._mounted_cache: Dict[str, List[str]] = {}
        self._memory_lock = asyncio.Lock()

    @classmethod
    def get_instance(cls) -> "MemoManager":
        if cls._instance is None:
            cls._instance = MemoManager()
        return cls._instance

    def set_dependencies(self, db_manager, broadcast_fn: Optional[Callable[[Dict[str, Any]], Any]] = None):
        self._db_manager = db_manager
        if broadcast_fn:
            self._broadcast_fn = broadcast_fn

    def set_broadcaster(self, broadcast_fn: Callable[[Dict[str, Any]], Any]):
        self._broadcast_fn = broadcast_fn

    def _canonical_tenant(self, tenant_id: Optional[str]) -> Optional[str]:
        from ahub.principal import LOCAL_TENANT_ID
        if not tenant_id or tenant_id == LOCAL_TENANT_ID:
            return None
        return tenant_id

    def _cache_key(self, session_id: str, memo_id: str, tenant_id: Optional[str] = None) -> str:
        t = self._canonical_tenant(tenant_id)
        if t:
            return f"{t}:{session_id}:{memo_id}"
        return f"{session_id}:{memo_id}"

    def _cache_prefix(self, session_id: str, tenant_id: Optional[str] = None) -> str:
        t = self._canonical_tenant(tenant_id)
        return f"{t}:{session_id}:" if t else f"{session_id}:"

    @staticmethod
    async def _get_room(session, session_id: str, tenant_id: Optional[str] = None, *, for_update: bool = False):
        """Load a room through a tenant predicate when called from a trust boundary."""
        from ahub.persistence import RoomRecord
        from ahub.principal import LOCAL_TENANT_ID

        if tenant_id and tenant_id != LOCAL_TENANT_ID:
            stmt = (
                select(RoomRecord)
                .where(RoomRecord.id == session_id)
                .where(RoomRecord.tenant_id == tenant_id)
            )
            if for_update:
                stmt = stmt.with_for_update()
            return (await session.execute(stmt)).scalar_one_or_none()
        return await session.get(RoomRecord, session_id)

    def canonical_memo_id(self, memo_id: str) -> str:
        s = (memo_id or "").strip()
        if s in ("blackboard", "黑板"):
            return "eden.builtin.blackboard"
        if s in ("task", "Task", "任务", "支线"):
            return "eden.builtin.task"
        if s in ("tree", "Tree", "维基", "知识树"):
            return "eden.builtin.tree"
        if s in ("question", "Question", "提问", "approval", "Approval", "审批", "approve"):
            return "eden.builtin.question"
        return s

    async def get_mounted_extensions(self, session_id: str, tenant_id: Optional[str] = None) -> List[str]:
        """获取当前房间已启用的挂载便签 ID 列表"""
        if not session_id:
            return []
        if self._db_manager:
            try:
                from ahub.persistence import RoomRecord
                async with self._db_manager.async_session() as session:
                    room = await self._get_room(session, session_id, tenant_id)
                    if room:
                        meta = room.metadata_json or {}
                        mounted = meta.get("mounted_extensions")
                        if isinstance(mounted, list):
                            return [str(x) for x in mounted if x]
                        elif isinstance(mounted, dict):
                            return [str(k) for k, v in mounted.items() if v and k]
            except Exception as e:
                logger.warning(f"[MemoManager] Failed to get mounted extensions for {session_id}: {e}")
        return list(self._mounted_cache.get(session_id, []))

    async def set_mounted_extensions(
        self, session_id: str, extensions: List[str], tenant_id: Optional[str] = None
    ) -> List[str]:
        """设置当前房间挂载的便签列表并持久化"""
        if not session_id:
            return []
        clean_exts = [str(x).strip() for x in extensions if str(x).strip()]
        if self._db_manager:
            try:
                from ahub.persistence import RoomRecord
                async with self._db_manager.async_session() as session:
                    async with session.begin():
                        room = await self._get_room(
                            session, session_id, tenant_id, for_update=True
                        )
                        if room is None and tenant_id:
                            any_room = await session.get(RoomRecord, session_id)
                            if any_room is not None and any_room.tenant_id != tenant_id:
                                raise PermissionError("Room not found")
                        if room:
                            meta = dict(room.metadata_json or {})
                            meta["mounted_extensions"] = clean_exts
                            room.metadata_json = meta
            except Exception as e:
                logger.error(f"[MemoManager] Failed to set mounted extensions for {session_id}: {e}")
                if tenant_id:
                    raise

        self._mounted_cache[session_id] = clean_exts

        # 广播便签挂载更新通知
        await self._broadcast_change(session_id, {
            "sessionId": session_id,
            "type": "mounted_extensions_updated",
            "mountedExtensions": clean_exts,
            "updatedAt": time.time(),
        })
        return clean_exts

    async def get_memo(
        self, session_id: str, memo_id: str, tenant_id: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """获取指定会话中的特定便签"""
        if not session_id or not memo_id:
            return None

        real_id = self.canonical_memo_id(memo_id)

        # 1. 尝试从数据库读取
        if self._db_manager:
            try:
                from ahub.persistence import RoomRecord
                async with self._db_manager.async_session() as session:
                    room = await self._get_room(session, session_id, tenant_id)
                    if room:
                        meta = room.metadata_json or {}
                        memos = meta.get("memos") or {}
                        memo = memos.get(real_id) or (memos.get(memo_id) if real_id != memo_id else None)
                        if memo:
                            # 同步到内存缓存
                            self._memory_cache[self._cache_key(session_id, real_id, tenant_id)] = memo
                            return memo
            except Exception as e:
                logger.warning(f"[MemoManager] Failed to read memo from DB for {session_id}:{memo_id}: {e}")

        # 2. 回退内存缓存
        cached = self._memory_cache.get(self._cache_key(session_id, real_id, tenant_id)) or self._memory_cache.get(self._cache_key(session_id, memo_id, tenant_id))
        if cached:
            return cached

        # 3. 如果是内置便签但尚未写入独立内容，仅在房间已挂载时生成动态状态视图
        mounted_ids = await self.get_mounted_extensions(session_id, tenant_id=tenant_id)
        if real_id in BUILTIN_EXTENSIONS and real_id in mounted_ids:
            info = BUILTIN_EXTENSIONS[real_id]
            desc = info.get("description", "")
            dynamic_content = f"【{info.get('name')}】当前已挂载在聊天室中。\n功能描述：{desc}\n（提示：AI 或用户可随时使用 save_session_memo 向其写入更新内容）"

            # 针对 Tree 维基，尝试获取本地提炼状态
            if real_id == "eden.builtin.tree":
                try:
                    from ahub.tree_distill import list_distill_runs
                    from ahub.server import tree_root
                    runs = list_distill_runs(tree_root(), limit=3)
                    session_run = next((r for r in runs if r.get("room_id") == session_id), None)
                    if session_run:
                        dynamic_content += f"\n\n### 知识树提炼记录\n- 最近提炼状态: {session_run.get('status', '未知')}\n- 项目/标题: {session_run.get('project_hint') or '未命名'}\n- 待确认提案数: {len(session_run.get('candidates', []))}"
                except Exception:
                    pass

            return {
                "sessionId": session_id,
                "memoId": real_id,
                "name": info.get("name", real_id),
                "contentType": info.get("contentType", "text/markdown"),
                "content": dynamic_content,
                "version": 0,
                "updatedAt": 0,
                "updatedBy": "system:mounted",
                "isMounted": True,
            }

        return None

    async def list_memos(
        self, session_id: str, tenant_id: Optional[str] = None, include_catalog: bool = False
    ) -> List[Dict[str, Any]]:
        """获取指定会话下的全部便签列表（包含房间已挂载的所有便签）"""
        if not session_id:
            return []

        memos_map: Dict[str, Dict[str, Any]] = {}
        mounted_ids: List[str] = []

        # 1. 从 DB 读取
        if self._db_manager:
            try:
                from ahub.persistence import RoomRecord
                async with self._db_manager.async_session() as session:
                    room = await self._get_room(session, session_id, tenant_id)
                    if room:
                        meta = room.metadata_json or {}
                        db_memos = meta.get("memos") or {}
                        if isinstance(db_memos, dict):
                            memos_map.update(db_memos)
                        mounted = meta.get("mounted_extensions")
                        if isinstance(mounted, list):
                            mounted_ids = [str(x).strip() for x in mounted if str(x).strip()]
                        elif isinstance(mounted, dict):
                            mounted_ids = [str(k).strip() for k, v in mounted.items() if v and str(k).strip()]
            except Exception as e:
                logger.warning(f"[MemoManager] Failed to list memos from DB for {session_id}: {e}")

        # 2. 合并内存缓存中的该会话项
        prefix = self._cache_prefix(session_id, tenant_id)
        for k, v in self._memory_cache.items():
            if k.startswith(prefix):
                m_id = v.get("memoId") or k[len(prefix):]
                if m_id not in memos_map:
                    memos_map[m_id] = v

        results: List[Dict[str, Any]] = []
        seen_ids = set()

        # 3. 优先装载房间已挂载或已有内容的便签
        for m_id in mounted_ids:
            seen_ids.add(m_id)
            info = BUILTIN_EXTENSIONS.get(m_id, {})
            if m_id in memos_map:
                item = dict(memos_map[m_id])
                item["isMounted"] = True
                if info:
                    item.setdefault("defaultRole", info.get("defaultRole"))
                    item.setdefault("whenToUse", info.get("whenToUse"))
                    item.setdefault("scenarios", info.get("scenarios"))
                results.append(item)
            else:
                # 已挂载但尚未被写入个性化内容的便签
                name = info.get("name") or m_id
                content_type = info.get("contentType", "text/markdown")
                desc = info.get("description", "")
                results.append({
                    "sessionId": session_id,
                    "memoId": m_id,
                    "name": name,
                    "contentType": content_type,
                    "content": f"（已挂载在当前聊天室。说明：{desc}）" if desc else "（已挂载在当前聊天室）",
                    "defaultRole": info.get("defaultRole"),
                    "whenToUse": info.get("whenToUse"),
                    "scenarios": info.get("scenarios"),
                    "version": 0,
                    "updatedAt": 0,
                    "updatedBy": "system:mounted",
                    "isMounted": True,
                })

        # 4. 追加有内容但未显式记录在 mounted_ids 中的便签
        for m_id, memo in memos_map.items():
            if m_id not in seen_ids:
                item = dict(memo)
                info = BUILTIN_EXTENSIONS.get(m_id, {})
                if info:
                    item.setdefault("defaultRole", info.get("defaultRole"))
                    item.setdefault("whenToUse", info.get("whenToUse"))
                    item.setdefault("scenarios", info.get("scenarios"))
                item["isMounted"] = True if not mounted_ids else False
                results.append(item)
                seen_ids.add(m_id)

        # 5. 渐进式发现：若显式要求包含全量能力字典，将所有尚未写入或未挂载的内置便签以候选能力形式附带
        if include_catalog:
            for b_id, b_info in BUILTIN_EXTENSIONS.items():
                if b_id not in seen_ids:
                    results.append({
                        "sessionId": session_id,
                        "memoId": b_id,
                        "name": b_info.get("name", b_id),
                        "contentType": b_info.get("contentType", "text/markdown"),
                        "content": "",
                        "defaultRole": b_info.get("defaultRole"),
                        "whenToUse": b_info.get("whenToUse"),
                        "scenarios": b_info.get("scenarios"),
                        "version": 0,
                        "updatedAt": 0,
                        "updatedBy": "system:catalog",
                        "isMounted": False,
                        "isAvailable": True,
                    })
                    seen_ids.add(b_id)

        return results

    def get_memo_capability_catalog(self) -> List[Dict[str, Any]]:
        """获取所有核心便签的能力画像、决策树与适用场景"""
        return [
            {
                "memoId": k,
                "name": v.get("name"),
                "alias": v.get("alias"),
                "defaultRole": v.get("defaultRole"),
                "description": v.get("description"),
                "whenToUse": v.get("whenToUse"),
                "scenarios": v.get("scenarios"),
                "contentType": v.get("contentType"),
            }
            for k, v in BUILTIN_EXTENSIONS.items()
        ]

    def _merge_memo_content(self, mode: str, content: str, old_content: str, content_type: str) -> str:
        """根据写入模式（overwrite/append/patch）计算合并后的正文内容"""
        new_content = content
        if mode == "append":
            if old_content.strip() and not old_content.startswith("（已挂载"):
                new_content = f"{old_content.rstrip()}\n\n{content.strip()}"
            else:
                new_content = content.strip()
        elif mode == "patch":
            if content_type == "application/json":
                try:
                    old_obj = json.loads(old_content) if old_content and not old_content.startswith("（") else {}
                    new_obj = json.loads(content) if isinstance(content, str) else dict(content)
                    if isinstance(old_obj, dict) and isinstance(new_obj, dict):
                        old_obj.update(new_obj)
                        new_content = json.dumps(old_obj, ensure_ascii=False, indent=2)
                    else:
                        new_content = str(content)
                except Exception as e:
                    logger.warning(f"[MemoManager] Failed to patch JSON memo: {e}")
                    new_content = str(content)
            else:
                # 当便签为 Markdown 文本时的 patch 智能局部合并：
                # 如果传入的内容是 JSON 结构（如 {"status": "testing", "owner": "Alice"}），
                # 则将其视为结构化字段/属性，智能合并入 Markdown，而不是抹掉原始文档！
                json_dict = None
                if isinstance(content, dict):
                    json_dict = content
                elif isinstance(content, str) and content.strip().startswith("{") and content.strip().endswith("}"):
                    try:
                        parsed = json.loads(content)
                        if isinstance(parsed, dict):
                            json_dict = parsed
                    except Exception:
                        pass

                if json_dict is not None:
                    base_text = old_content.strip() if (old_content.strip() and not old_content.startswith("（已挂载")) else ""
                    updated_text = base_text
                    unmatched_keys = []
                    import re
                    for k, v in json_dict.items():
                        pattern = re.compile(rf"^([ \t]*[-*•]?\s*\*\*?{re.escape(str(k))}\*\*?\s*[:：]\s*)(.*)$", re.MULTILINE | re.IGNORECASE)
                        if pattern.search(updated_text):
                            updated_text = pattern.sub(lambda m: m.group(1) + str(v), updated_text)
                        else:
                            unmatched_keys.append((k, v))

                    if unmatched_keys:
                        patch_block = "\n".join([f"- **{k}**: {v}" for k, v in unmatched_keys])
                        if not updated_text:
                            updated_text = f"### 状态与属性\n{patch_block}"
                        elif "### 状态与属性" in updated_text or "### 任务属性" in updated_text:
                            updated_text = updated_text.rstrip() + f"\n{patch_block}"
                        else:
                            updated_text = updated_text.rstrip() + f"\n\n### 状态与属性\n{patch_block}"
                    new_content = updated_text
                else:
                    # 纯 Markdown 文本 patch：若包含小节标题，尝试小节替换；否则追加
                    if old_content.strip() and not old_content.startswith("（已挂载"):
                        lines = content.strip().split("\n")
                        first_line = lines[0].strip() if lines else ""
                        if first_line.startswith("#") and first_line in old_content:
                            parts = old_content.split(first_line)
                            new_content = parts[0].rstrip() + "\n\n" + content.strip()
                        else:
                            new_content = f"{old_content}\n\n{content.strip()}"
                    else:
                        new_content = content.strip()
        return new_content

    async def save_memo(
        self,
        session_id: str,
        memo_id: str,
        content: str,
        name: str = "",
        content_type: str = "text/markdown",
        mode: str = "overwrite",
        updated_by: str = "system",
        metadata: Optional[Dict[str, Any]] = None,
        tenant_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        保存或更新便签状态，支持 overwrite(覆盖), append(追加), patch(JSON合并或局部修改)
        """
        if not session_id or not memo_id:
            raise ValueError("session_id and memo_id must not be empty")

        real_id = self.canonical_memo_id(memo_id)
        now = time.time()
        info = BUILTIN_EXTENSIONS.get(real_id, {})

        def build_record(existing: Optional[Dict[str, Any]]) -> Dict[str, Any]:
            current_version = existing.get("version", 0) if (existing and existing.get("version", 0) > 0) else 0
            old_content = existing.get("content", "") if existing else ""
            resolved_name = name or (existing.get("name") if existing else (info.get("name") or real_id))

            # 严格锁定内置便签的规范类型（如 Task 与 Blackboard 恒为 text/markdown，审批为 application/json）
            builtin_content_type = info.get("contentType")
            if builtin_content_type:
                resolved_content_type = builtin_content_type
            elif content_type and content_type != "text/markdown":
                resolved_content_type = content_type
            elif existing and existing.get("contentType"):
                resolved_content_type = existing["contentType"]
            elif str(content).strip().startswith(("{", "[")) and str(content).strip().endswith(("}", "]")):
                try:
                    json.loads(content)
                    resolved_content_type = "application/json"
                except Exception:
                    resolved_content_type = content_type or "text/markdown"
            else:
                resolved_content_type = content_type or "text/markdown"

            new_content = self._merge_memo_content(mode, content, old_content, resolved_content_type)

            record: Dict[str, Any] = {
                "sessionId": session_id,
                "memoId": real_id,
                "name": resolved_name,
                "contentType": resolved_content_type,
                "content": new_content,
                "version": current_version + 1,
                "updatedAt": now,
                "updatedBy": updated_by,
                "isMounted": True,
            }
            if metadata:
                record["metadata"] = metadata
            return record

        cache_k = self._cache_key(session_id, real_id, tenant_id)

        # 1. 持久化到 DB。锁内重新读取房间最新状态并计算合并结果，避免两次并发写入
        # 之间读到同一份旧内容而发生 lost-update。
        if self._db_manager:
            memo_record: Optional[Dict[str, Any]] = None
            try:
                from ahub.persistence import RoomRecord
                async with self._db_manager.async_session() as session:
                    async with session.begin():
                        room = await self._get_room(
                            session, session_id, tenant_id, for_update=True
                        )
                        if room is None and tenant_id:
                            any_room = await session.get(RoomRecord, session_id)
                            if any_room is not None and any_room.tenant_id != tenant_id:
                                raise PermissionError("Room not found")
                        if room:
                            meta = dict(room.metadata_json or {})
                            memos = dict(meta.get("memos") or {})
                            existing = memos.get(real_id)
                            memo_record = build_record(existing)
                            memos[real_id] = memo_record
                            meta["memos"] = memos

                            # 写入便签时自动确保其挂载在房间便签列表中
                            mounted = list(meta.get("mounted_extensions") or [])
                            if real_id not in mounted:
                                mounted.append(real_id)
                                meta["mounted_extensions"] = mounted

                            room.metadata_json = meta
                            memo_record["mountedExtensions"] = mounted
            except Exception as e:
                logger.error(f"[MemoManager] Failed to persist memo {session_id}:{real_id}: {e}")
                raise

            if memo_record is None:
                # 房间未持久化到 DB（如纯内存/测试/瞬时会话）：退化为内存锁保护计算
                async with self._memory_lock:
                    existing = await self.get_memo(session_id, real_id, tenant_id=tenant_id)
                    memo_record = build_record(existing)
                    self._memory_cache[cache_k] = memo_record
                    cur_mounted = list(self._mounted_cache.get(session_id, []))
                    if real_id not in cur_mounted:
                        cur_mounted.append(real_id)
                        self._mounted_cache[session_id] = cur_mounted
        else:
            # 无 DB 的内存 fallback 路径：使用 _memory_lock 确保并发安全
            async with self._memory_lock:
                existing = await self.get_memo(session_id, real_id, tenant_id=tenant_id)
                memo_record = build_record(existing)
                self._memory_cache[cache_k] = memo_record
                cur_mounted = list(self._mounted_cache.get(session_id, []))
                if real_id not in cur_mounted:
                    cur_mounted.append(real_id)
                    self._mounted_cache[session_id] = cur_mounted

        # 2. 数据库成功后再更新缓存。
        if self._db_manager and memo_record:
            self._memory_cache[cache_k] = memo_record
            cur_mounted = list(self._mounted_cache.get(session_id, []))
            if real_id not in cur_mounted:
                cur_mounted.append(real_id)
                self._mounted_cache[session_id] = cur_mounted

        # 3. 广播实时变更通知 (WebSocket)
        await self._broadcast_change(session_id, memo_record)

        return memo_record

    async def delete_memo(
        self, session_id: str, memo_id: str, tenant_id: Optional[str] = None
    ) -> bool:
        """删除指定的便签内容"""
        real_id = self.canonical_memo_id(memo_id)
        cache_k = self._cache_key(session_id, real_id, tenant_id)

        if self._db_manager:
            try:
                from ahub.persistence import RoomRecord
                async with self._db_manager.async_session() as session:
                    async with session.begin():
                        room = await self._get_room(
                            session, session_id, tenant_id, for_update=True
                        )
                        if room is None and tenant_id:
                            any_room = await session.get(RoomRecord, session_id)
                            if any_room is not None and any_room.tenant_id != tenant_id:
                                raise PermissionError("Room not found")
                        if room:
                            meta = dict(room.metadata_json or {})
                            memos = dict(meta.get("memos") or {})
                            if real_id in memos:
                                del memos[real_id]
                                meta["memos"] = memos
                            mounted = list(meta.get("mounted_extensions") or [])
                            if real_id in mounted:
                                meta["mounted_extensions"] = [x for x in mounted if x != real_id]
                            room.metadata_json = meta
            except Exception as e:
                logger.error(f"[MemoManager] Failed to delete memo {session_id}:{real_id}: {e}")
                if tenant_id:
                    raise
                return False

        self._memory_cache.pop(cache_k, None)
        if session_id in self._mounted_cache:
            self._mounted_cache[session_id] = [
                x for x in self._mounted_cache[session_id] if x != real_id
            ]

        # 广播删除通知
        await self._broadcast_change(session_id, {
            "sessionId": session_id,
            "memoId": real_id,
            "deleted": True,
            "updatedAt": time.time(),
        })
        return True

    async def _broadcast_change(self, session_id: str, payload: Dict[str, Any]):
        """向客户端广播便签变更"""
        if self._broadcast_fn:
            try:
                msg = {
                    "type": "eden:memo:updated",
                    "sessionId": session_id,
                    "payload": payload,
                }
                res = self._broadcast_fn(msg)
                if asyncio.iscoroutine(res):
                    await res
            except Exception as e:
                logger.warning(f"[MemoManager] Broadcast change failed: {e}")


# Global convenience helper
memo_manager = MemoManager.get_instance()
