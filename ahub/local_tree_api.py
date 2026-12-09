"""Local-only knowledge-tree filesystem API."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, HTTPException

from ahub.security import CapabilityDenied, require_capability


TreeRoot = Callable[[], Path]


def _require_local_tree() -> None:
    try:
        require_capability("local_filesystem")
    except CapabilityDenied as exc:
        raise HTTPException(status_code=403, detail="Tree is available only in local mode") from exc


def create_router(tree_root: TreeRoot) -> APIRouter:
    router = APIRouter()

    @router.get("/api/tree/status")
    async def get_tree_status():
        _require_local_tree()
        from ahub.tree_skill import get_tree_skill_status

        return {"success": True, "status": await asyncio.to_thread(get_tree_skill_status)}

    @router.post("/api/tree/install")
    async def install_tree_skill():
        _require_local_tree()
        from ahub.tree_skill import ensure_tree_skill_installed

        status = await asyncio.to_thread(ensure_tree_skill_installed)
        return {"success": True, "status": status}

    @router.get("/api/tree")
    async def get_tree():
        _require_local_tree()
        from ahub.tree_files import read_tree
        from ahub.tree_skill import get_tree_skill_status

        root = tree_root()
        status = await asyncio.to_thread(get_tree_skill_status)
        if not root.exists():
            return {"success": True, "rootPath": str(root), "tree": [], "status": status}
        return {
            "success": True,
            "rootPath": str(root),
            "tree": await asyncio.to_thread(read_tree, root),
            "status": status,
        }

    @router.get("/api/tree/file")
    async def get_tree_file(path: str):
        _require_local_tree()
        from ahub.tree_files import read_markdown
        try:
            return {"success": True, "file": await asyncio.to_thread(read_markdown, tree_root(), path)}
        except (OSError, ValueError) as exc:
            return {"success": False, "error": str(exc)}

    @router.post("/api/tree/file")
    async def save_tree_file(payload: dict):
        _require_local_tree()
        from ahub.tree_files import read_tree, write_markdown
        root = tree_root()
        try:
            saved = await asyncio.to_thread(write_markdown, root, payload.get("path"), payload.get("content") or "")
            return {"success": True, "file": saved, "tree": await asyncio.to_thread(read_tree, root)}
        except (OSError, ValueError) as exc:
            return {"success": False, "error": str(exc)}

    @router.post("/api/tree/dir")
    async def create_tree_directory(payload: dict):
        _require_local_tree()
        from ahub.tree_files import create_tree_dir, read_tree
        root = tree_root()
        try:
            created = await asyncio.to_thread(create_tree_dir, root, payload.get("path") or "")
            return {**created, "tree": await asyncio.to_thread(read_tree, root)}
        except (OSError, ValueError) as exc:
            return {"success": False, "error": str(exc)}

    @router.post("/api/tree/rename")
    async def rename_tree_item(payload: dict):
        _require_local_tree()
        from ahub.tree_files import read_tree, rename_tree_path
        root = tree_root()
        try:
            renamed = await asyncio.to_thread(
                rename_tree_path,
                root,
                payload.get("path") or "",
                payload.get("newName") or payload.get("new_name") or "",
            )
            return {**renamed, "tree": await asyncio.to_thread(read_tree, root)}
        except (OSError, ValueError) as exc:
            return {"success": False, "error": str(exc)}

    @router.post("/api/tree/delete")
    async def delete_tree_item(payload: dict):
        _require_local_tree()
        from ahub.tree_files import delete_tree_path, read_tree
        root = tree_root()
        try:
            deleted = await asyncio.to_thread(delete_tree_path, root, payload.get("path") or "")
            return {**deleted, "tree": await asyncio.to_thread(read_tree, root)}
        except (OSError, ValueError) as exc:
            return {"success": False, "error": str(exc)}

    @router.post("/api/tree/context-package")
    async def create_tree_context_package(payload: dict):
        _require_local_tree()
        from ahub.tree_context import build_context_package
        try:
            package = await asyncio.to_thread(
                build_context_package,
                tree_root(),
                task=payload.get("task") or "",
                project_name=payload.get("projectName") or payload.get("project_name") or "",
                max_chars=payload.get("maxChars") or payload.get("max_chars") or 6000,
                consumer=payload.get("consumer") or "",
            )
            return {"success": True, "package": package}
        except (OSError, TypeError, ValueError) as exc:
            return {"success": False, "error": str(exc)}

    @router.get("/api/tree/lint")
    async def lint_tree():
        _require_local_tree()
        from ahub.tree_lint import run_tree_lint
        root = tree_root()
        try:
            return {"success": True, "report": await asyncio.to_thread(run_tree_lint, root)}
        except (OSError, ValueError) as exc:
            return {"success": False, "error": str(exc)}

    @router.get("/api/tree/usage")
    async def tree_usage_summary():
        _require_local_tree()
        from ahub.tree_usage import usage_summary
        root = tree_root()
        try:
            return {"success": True, "report": await asyncio.to_thread(usage_summary, root)}
        except (OSError, ValueError) as exc:
            return {"success": False, "error": str(exc)}

    @router.post("/api/tree/usage/read")
    async def track_tree_read(payload: dict):
        _require_local_tree()
        from ahub.tree_usage import USER_READ, record_usage
        path = payload.get("path") or ""
        if not path:
            return {"success": False, "error": "缺少 path 参数"}
        await asyncio.to_thread(
            record_usage,
            tree_root(),
            path,
            USER_READ,
            actor=payload.get("actor") or "user",
        )
        return {"success": True}

    @router.post("/api/tree/usage/clear-review")
    async def clear_tree_review(payload: dict):
        _require_local_tree()
        from ahub.tree_usage import clear_review
        path = payload.get("path") or ""
        if not path:
            return {"success": False, "error": "缺少 path 参数"}
        try:
            cleared = await asyncio.to_thread(
                clear_review,
                tree_root(),
                path,
                actor=payload.get("actor") or "user",
            )
            return {"success": True, "cleared": cleared}
        except (OSError, ValueError) as exc:
            return {"success": False, "error": str(exc)}

    @router.get("/api/tree/auto-distill/status")
    async def get_auto_distill_status(roomId: str = ""):
        _require_local_tree()
        try:
            if roomId:
                from ahub.auto_distill import get_auto_distill_coordinator
                coordinator = get_auto_distill_coordinator()
                return {"success": True, "status": coordinator.get_room_status(roomId)}
            from ahub.tree_tidy import get_tree_tidy_status
            return {"success": True, "status": await get_tree_tidy_status(tree_root())}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    @router.get("/api/tree/sessions")
    async def list_tree_sessions():
        _require_local_tree()
        try:
            from ahub import server as app_server
            hub = getattr(app_server, "hub", None)
            rooms = []
            if hub and hasattr(hub, "rooms"):
                for r in hub.rooms.values():
                    if not getattr(r, "ephemeral", False):
                        rooms.append({
                            "id": getattr(r, "id", ""),
                            "name": getattr(r, "name", "") or getattr(r, "id", ""),
                            "messageCount": len(getattr(r, "history", [])),
                        })
            return {"success": True, "sessions": rooms}
        except Exception as exc:
            return {"success": False, "error": str(exc), "sessions": []}

    @router.post("/api/tree/distill")
    async def run_tree_distill(payload: dict):
        _require_local_tree()
        import uuid
        from ahub.auto_distill import get_auto_distill_coordinator
        from ahub.tree_distill import create_distill_run

        # 总开关必须同时管住手动入口。只管自动那一路的话，「关掉就不再蒸馏」
        # 就是一句假话 —— 按钮还点得动，内容照样进 Tree。
        # mode=manual_only 是「只许手动」，不该被这里拦。
        if not get_auto_distill_coordinator().get_config().get("enabled", True):
            return {
                "success": False,
                "error": "沉淀总开关已关闭，本次未做任何蒸馏。请在 Tree 的「自动沉淀」设置里重新开启。",
            }

        root = tree_root()
        room_id = payload.get("roomId") or payload.get("sessionId") or ""
        conversation_pk = payload.get("conversationPk") or payload.get("seedConversationId") or ""
        project_hint = payload.get("projectName") or payload.get("projectHint") or ""
        message_limit = int(payload.get("messageLimit") or 120)

        try:
            import sys
            from ahub.tree_distill import (
                SOURCE_TYPE_CAPTURE,
                SOURCE_TYPE_CHAT,
                captured_messages_for_distillation,
                captured_source_id,
            )

            app_server = sys.modules.get("ahub.server")
            hub = getattr(app_server, "hub", None) if app_server else None
            db_conn = getattr(app_server, "db_manager", None) if app_server else None
            coordinator = get_auto_distill_coordinator()
            if db_conn is None and coordinator._get_db() is not None:
                db_conn = coordinator._get_db()

            room = hub.rooms.get(room_id) if (hub and hasattr(hub, "rooms") and room_id) else None
            room_name = getattr(room, "name", "") or "当前会话"
            source_type = SOURCE_TYPE_CHAT
            source_host = ""
            source_ref = ""
            messages = []

            if db_conn is not None and (conversation_pk or room_id):
                from ahub.seed_intake import (
                    EDEN_ROOM_SOURCE_KIND,
                    _build_room_metadata_from_live,
                    conversation_for_distillation,
                    ingest_room_messages,
                    resolve_room_conversation_pk,
                )

                if not conversation_pk and room_id:
                    if room is not None and not getattr(room, "ephemeral", False):
                        raw_msgs = coordinator._extract_room_messages(room)
                        if raw_msgs:
                            res = await ingest_room_messages(
                                db_conn,
                                room_id=room_id,
                                room_name=room_name,
                                messages=raw_msgs,
                                room_metadata=_build_room_metadata_from_live(room),
                            )
                            conversation_pk = str(res.get("conversationPk") or "")
                    if not conversation_pk:
                        conversation_pk = str(await resolve_room_conversation_pk(db_conn, room_id) or "")

                if conversation_pk:
                    seed_read = await conversation_for_distillation(db_conn, conversation_pk, since_seq=0)
                    conv_meta = seed_read["conversation"]
                    seed_rows = seed_read["messages"]
                    if message_limit > 0 and len(seed_rows) > message_limit:
                        seed_rows = seed_rows[-message_limit:]
                    messages = captured_messages_for_distillation(conv_meta, seed_rows)
                    is_eden_room = (
                        str(conv_meta.get("sourceKind") or "").strip().lower()
                        == EDEN_ROOM_SOURCE_KIND
                    )
                    if is_eden_room:
                        room_id = str(conv_meta.get("conversationId") or room_id)
                        room_name = str(conv_meta.get("title") or room_name or room_id)
                        source_type = SOURCE_TYPE_CHAT
                        source_ref = conversation_pk
                    else:
                        room_id = captured_source_id(conversation_pk)
                        room_name = str(conv_meta.get("title") or conv_meta.get("sourceHost") or "网页 AI 对话")
                        source_type = SOURCE_TYPE_CAPTURE
                        source_host = str(conv_meta.get("sourceHost") or "")
                        source_ref = conversation_pk

            if not messages and room is not None:
                raw_messages = getattr(room, "history", []) or []
                if message_limit > 0 and len(raw_messages) > message_limit:
                    raw_messages = raw_messages[-message_limit:]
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
                        })

            # 蒸馏是 Eden 的活，走它自己的 Eden 内置模型通道 —— 与自动蒸馏同一套，
            # 不读「模型设置」里那把 key。
            provider, model, billing_model = coordinator._resolve_provider()
            if not provider:
                return {
                    "success": False,
                    "error": "未取得 Eden 内置模型凭据，无法蒸馏。请确认设备已连接 Eden 账号。",
                }

            run = await create_distill_run(
                root=root,
                room_id=room_id,
                room_name=room_name,
                messages=messages,
                provider=provider,
                model=model,
                project_hint=project_hint,
                agent_name="Eden",
                source_type=source_type,
                source_host=source_host,
                source_ref=source_ref,
                bill_tokens=True,
                billing_model=billing_model,
            )
            return {"success": True, "run": run}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    @router.get("/api/tree/distill-runs")
    async def list_tree_distill_runs(limit: int = 30):
        _require_local_tree()
        from ahub.tree_distill import list_distill_runs
        try:
            runs = list_distill_runs(tree_root(), limit=limit)
            return {"success": True, "runs": runs}
        except Exception as exc:
            return {"success": False, "error": str(exc), "runs": []}

    @router.get("/api/tree/distill-runs/{run_id}")
    async def get_tree_distill_run(run_id: str):
        _require_local_tree()
        from ahub.tree_distill import get_distill_run
        try:
            run = get_distill_run(tree_root(), run_id)
            return {"success": True, "run": run}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    @router.post("/api/tree/distill-runs/{run_id}/apply")
    async def apply_tree_distill_run(run_id: str, payload: dict):
        _require_local_tree()
        from ahub.auto_distill import get_auto_distill_coordinator
        from ahub.tree_distill import SOURCE_TYPE_CAPTURE, apply_distill_run
        candidate_ids = payload.get("candidateIds") or []
        try:
            result = await asyncio.to_thread(
                apply_distill_run,
                root=tree_root(),
                run_id=run_id,
                candidate_ids=candidate_ids,
            )
            run_info = result.get("run") or {}
            if run_info.get("status") == "applied":
                coordinator = get_auto_distill_coordinator()
                if run_info.get("room_id") and run_info.get("source_type") != SOURCE_TYPE_CAPTURE:
                    await coordinator.mark_room_distilled(
                        room_id=str(run_info.get("room_id") or ""),
                        last_message_id=str(run_info.get("last_message_id") or ""),
                        run_id=run_id,
                        changed_paths=result.get("changed_paths") or [],
                    )
                elif run_info.get("source_type") == SOURCE_TYPE_CAPTURE and run_info.get("source_ref"):
                    db_conn = coordinator._get_db()
                    if db_conn is not None:
                        try:
                            from ahub.seed_intake import advance_cursor, conversation_for_distillation

                            conv_pk = str(run_info.get("source_ref"))
                            seed_read = await conversation_for_distillation(db_conn, conv_pk, since_seq=0)
                            rows = seed_read.get("messages") or []
                            if rows:
                                last_row = rows[-1]
                                await advance_cursor(
                                    db_conn,
                                    conv_pk,
                                    last_seq=int(last_row["seq"]),
                                    last_message_key=str(last_row["messageKey"]),
                                    run_id=run_id,
                                    summary=f"已手动审阅合入 {len(result.get('changed_paths') or [])} 个页面",
                                )
                        except Exception:
                            pass
            return {"success": True, **result}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    @router.post("/api/tree/distill-runs/{run_id}/reject")
    async def reject_tree_distill_candidates(run_id: str, payload: dict):
        _require_local_tree()
        from ahub.tree_distill import reject_distill_candidates
        candidate_ids = payload.get("candidateIds") or []
        try:
            result = reject_distill_candidates(root=tree_root(), run_id=run_id, candidate_ids=candidate_ids)
            return {"success": True, **result}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    @router.get("/api/tree/auto-distill/config")
    async def get_auto_distill_config():
        _require_local_tree()
        from ahub.tree_tidy import get_tidy_config
        return {"success": True, "config": get_tidy_config(tree_root())}

    @router.post("/api/tree/auto-distill/config")
    async def update_auto_distill_config(payload: dict):
        _require_local_tree()
        from ahub.tree_tidy import get_tree_tidy_status, save_tidy_config, sync_tree_tidy_schedule
        save_tidy_config(payload or {}, tree_root())
        await sync_tree_tidy_schedule(tree_root())
        status = await get_tree_tidy_status(tree_root())
        return {"success": True, "config": status}

    @router.get("/api/tree/auto-distill/history")
    async def list_auto_distill_history(limit: int = 30):
        _require_local_tree()
        from ahub.tree_tidy import list_tidy_history
        history = list_tidy_history(tree_root(), limit=limit)
        return {"success": True, "history": history}

    @router.post("/api/tree/auto-distill/session-focus")
    async def report_session_focus(payload: dict):
        _require_local_tree()
        return {"success": True}

    @router.post("/api/tree/auto-distill/trigger")
    async def trigger_auto_distill(payload: dict):
        _require_local_tree()
        body = payload if isinstance(payload, dict) else {}
        room_id = body.get("roomId") or body.get("sessionId") or ""
        conversation_pk = body.get("conversationPk") or body.get("seedConversationId") or ""

        # Default path (no roomId/conversationPk): run the first-class Tree Nightly Tidy-up
        if not room_id and not conversation_pk:
            from ahub.scheduled_tasks import get_scheduled_task_runner, scheduled_task_store
            from ahub.tree_tidy import (
                TREE_TIDY_TASK_ID,
                get_tidy_config,
                register_tree_tidy_task,
                run_tree_nightly_tidy,
            )

            if not get_tidy_config(tree_root()).get("enabled", True):
                return {
                    "success": False,
                    "error": "自动整理总开关已关闭，未触发执行。请先开启后再试。",
                }
            await register_tree_tidy_task(tree_root())
            runner = get_scheduled_task_runner()
            task = await scheduled_task_store.get_task(TREE_TIDY_TASK_ID)
            if runner and task:
                run = await runner.trigger_now(task)
                failed = isinstance(run, dict) and run.get("status") in {"failed", "timed_out"}
                if failed:
                    return {
                        "success": False,
                        "error": run.get("error") or run.get("summary") or "Tree 夜间整理执行失败",
                        "result": run,
                    }
                return {"success": True, "result": run}
            result = await run_tree_nightly_tidy(root=tree_root())
            if isinstance(result, dict) and result.get("status") in {"failed", "timed_out"}:
                return {
                    "success": False,
                    "error": result.get("error") or result.get("summary") or "Tree 夜间整理执行失败",
                    "result": result,
                }
            return {"success": True, "result": result}

        from ahub.auto_distill import get_auto_distill_coordinator
        coordinator = get_auto_distill_coordinator()
        if not coordinator.get_config().get("enabled", True):
            return {
                "success": False,
                "error": "沉淀总开关已关闭，未触发自动蒸馏。请在 Tree 的「自动沉淀」设置里重新开启。",
            }
        result = (
            await coordinator.distill_seed_conversation(conversation_pk)
            if conversation_pk
            else await coordinator.distill_room_silently(room_id)
        )
        return {"success": True, "result": result}

    @router.post("/api/tree/auto-distill/rollback")
    async def rollback_distill(payload: dict):
        _require_local_tree()
        from ahub.tree_tidy import rollback_tree_tidy_run
        run_id = payload.get("runId") or ""
        if not run_id:
            return {"success": False, "error": "缺少 runId 参数"}
        try:
            res = await asyncio.to_thread(rollback_tree_tidy_run, tree_root(), run_id)
            return {"success": True, **res}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    @router.get("/api/tree/git-sync/config")
    async def get_tree_git_sync_config():
        _require_local_tree()
        from ahub.tree_git_sync import get_git_sync_config_dto
        return {"success": True, "config": get_git_sync_config_dto(tree_root())}

    @router.post("/api/tree/git-sync/config")
    async def update_tree_git_sync_config(payload: dict):
        _require_local_tree()
        from ahub.tree_git_sync import update_git_sync_config
        config = update_git_sync_config(tree_root(), payload or {})
        return {"success": True, "config": config}

    @router.post("/api/tree/git-sync/test")
    async def test_tree_git_sync():
        _require_local_tree()
        from ahub.tree_git_sync import check_git_remote_connection
        result = await asyncio.to_thread(check_git_remote_connection, tree_root())
        return result

    @router.post("/api/tree/git-sync/sync")
    async def trigger_tree_git_sync():
        _require_local_tree()
        from ahub.tree_git_sync import sync_tree_to_remote
        result = await asyncio.to_thread(sync_tree_to_remote, tree_root(), True)
        return result

    return router

