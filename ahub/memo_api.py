"""
Eden Universal Session Memo REST API
统一会话插件 REST 接口
"""

import logging
import inspect
from collections.abc import Awaitable, Callable
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ahub.memo_manager import memo_manager

logger = logging.getLogger(__name__)

TenantForRequest = Callable[[Request], str]
RoomLookup = Callable[[str, str], Awaitable[Optional[Dict[str, Any]]]]


class SaveMemoRequest(BaseModel):
    content: str
    name: Optional[str] = ""
    contentType: Optional[str] = "text/markdown"
    mode: Optional[str] = "overwrite"  # "overwrite" | "append" | "patch"
    updatedBy: Optional[str] = "user"
    metadata: Optional[Dict[str, Any]] = None


def create_memo_router(
    get_hub=None,
    tenant_for_request: Optional[TenantForRequest] = None,
    room_lookup: Optional[RoomLookup] = None,
):
    api_router = APIRouter()

    async def authorize(request: Request, session_id: str) -> Optional[str]:
        # Standalone local tests and legacy local embeddings have no HTTP
        # principal. Hosted composition must always inject both dependencies.
        if tenant_for_request is None or room_lookup is None:
            from ahub.security import is_local_dev_mode
            if is_local_dev_mode():
                return None
            raise HTTPException(status_code=500, detail="Memo authorization is not configured")
        tenant_id = tenant_for_request(request)
        if inspect.isawaitable(tenant_id):
            tenant_id = await tenant_id
        tenant_id = str(tenant_id or "").strip()
        if not tenant_id:
            raise HTTPException(status_code=401, detail="Authentication required")
        room = await room_lookup(tenant_id, session_id)
        if room is None:
            # Deliberately hide whether a foreign room exists.
            raise HTTPException(status_code=404, detail="Session not found")
        return tenant_id

    @api_router.get("/api/sessions/{session_id}/memos")
    async def list_session_memos(
        session_id: str, request: Request, include_catalog: bool = False
    ):
        """列出指定会话的所有插件状态"""
        tenant_id = await authorize(request, session_id)
        memos = await memo_manager.list_memos(
            session_id, tenant_id=tenant_id, include_catalog=include_catalog
        )
        return {
            "success": True,
            "sessionId": session_id,
            "memos": memos,
        }

    @api_router.get("/api/sessions/{session_id}/memos/{memo_id}")
    async def get_session_memo(session_id: str, memo_id: str, request: Request):
        """获取指定会话中某个插件的具体状态"""
        tenant_id = await authorize(request, session_id)
        memo = await memo_manager.get_memo(session_id, memo_id, tenant_id=tenant_id)
        if not memo:
            return {
                "success": False,
                "error": "Memo not found",
                "memo": None,
            }
        return {
            "success": True,
            "sessionId": session_id,
            "memoId": memo_id,
            "memo": memo,
        }

    @api_router.post("/api/sessions/{session_id}/memos/{memo_id}")
    async def save_session_memo(
        session_id: str, memo_id: str, payload: SaveMemoRequest, request: Request
    ):
        """保存或修改插件内容"""
        tenant_id = await authorize(request, session_id)
        try:
            saved = await memo_manager.save_memo(
                session_id=session_id,
                memo_id=memo_id,
                content=payload.content,
                name=payload.name or memo_id,
                content_type=payload.contentType or "text/markdown",
                mode=payload.mode or "overwrite",
                updated_by=payload.updatedBy or "user",
                metadata=payload.metadata,
                tenant_id=tenant_id,
            )
            return {
                "success": True,
                "memo": saved,
            }
        except PermissionError:
            raise HTTPException(status_code=404, detail="Session not found")
        except Exception as e:
            logger.error(f"[MemoAPI] Save memo failed: {e}")
            raise HTTPException(status_code=500, detail=str(e))

    @api_router.delete("/api/sessions/{session_id}/memos/{memo_id}")
    async def delete_session_memo(session_id: str, memo_id: str, request: Request):
        """删除指定插件"""
        tenant_id = await authorize(request, session_id)
        try:
            success = await memo_manager.delete_memo(
                session_id, memo_id, tenant_id=tenant_id
            )
        except PermissionError:
            raise HTTPException(status_code=404, detail="Session not found")
        return {
            "success": success,
            "sessionId": session_id,
            "memoId": memo_id,
        }

    @api_router.get("/api/sessions/{session_id}/mounted_extensions")
    async def get_mounted_extensions(session_id: str, request: Request):
        """获取当前会话挂载启用的插件列表"""
        tenant_id = await authorize(request, session_id)
        exts = await memo_manager.get_mounted_extensions(
            session_id, tenant_id=tenant_id
        )
        return {
            "success": True,
            "sessionId": session_id,
            "mountedExtensions": exts,
        }

    class SetMountedExtensionsRequest(BaseModel):
        mountedExtensions: List[str]

    @api_router.post("/api/sessions/{session_id}/mounted_extensions")
    async def set_mounted_extensions(
        session_id: str, payload: SetMountedExtensionsRequest, request: Request
    ):
        """设置当前会话挂载启用的插件列表"""
        tenant_id = await authorize(request, session_id)
        try:
            saved = await memo_manager.set_mounted_extensions(
                session_id, payload.mountedExtensions, tenant_id=tenant_id
            )
        except PermissionError:
            raise HTTPException(status_code=404, detail="Session not found")
        return {
            "success": True,
            "sessionId": session_id,
            "mountedExtensions": saved,
        }

    return api_router


create_router = create_memo_router
