"""Tenant-aware Friend and Friendship Request HTTP API (WeChat Style).

Connects to Eden Cloud Hub (VPS) as authoritative source with local graceful fallback.
"""

from __future__ import annotations

import hashlib
import logging
import os
from typing import Any, Callable, Dict, List, Optional, Set
import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ahub.persistence import db_manager

logger = logging.getLogger(__name__)

# Credentials that recently got 401 Unauthorized from the cloud gateway.
# Keyed by sha256(authorization_header) so we don't spam the cloud on every 2s poll
# until the user re-authenticates with a fresh token.
_CLOUD_REJECTED_AUTH_HASHES: Set[str] = set()


def _resolve_cloud_auth_header(request: Optional[Request]) -> str:
    """Resolve the Eden Cloud Gateway bearer token.

    IMPORTANT: Never fall back to the local backend's `Authorization` header
    (which carries the local Ahub JWT signed with a different secret). Forwarding
    a local JWT to the VPS always fails with 401 and causes false "token_expired"
    alerts for local-only users.
    """
    cloud_token = ""
    try:
        from ahub.eden_gateway import load_cloud_account
        cloud_token = str((load_cloud_account() or {}).get("token") or "").strip()
    except Exception:
        cloud_token = ""

    if cloud_token:
        return f"Bearer {cloud_token}"
    return ""


def _auth_fingerprint(auth_header: str) -> str:
    return hashlib.sha256(auth_header.encode("utf-8")).hexdigest()


def clear_cloud_auth_rejection() -> None:
    _CLOUD_REJECTED_AUTH_HASHES.clear()


class FriendRequestIn(BaseModel):
    targetUserId: str = Field(..., description="目标用户ID")
    message: Optional[str] = Field(default="", max_length=200, description="验证留言")


from ahub.cloud_config import get_cloud_gateway_url


class SetAliasIn(BaseModel):
    alias: str = Field(..., max_length=64, description="好友备注")


def get_cloud_base_url() -> str:
    return get_cloud_gateway_url()


async def forward_to_cloud(
    method: str,
    path: str,
    request: Request,
    current_user_id: str,
    json_data: Any = None,
    params: Any = None,
) -> Optional[Dict[str, Any]]:
    cloud_base = get_cloud_base_url()
    url = f"{cloud_base}{path}"

    headers = {}
    auth_header = _resolve_cloud_auth_header(request)
    if auth_header:
        headers["authorization"] = auth_header

    internal_secret = os.environ.get("EDEN_INTERNAL_AUTH_SECRET", "").strip()
    if internal_secret:
        headers["x-eden-internal-secret"] = internal_secret
    headers["x-user-id"] = current_user_id

    try:
        u = await db_manager.get_user_by_id(current_user_id)
        if u and u.get("email"):
            headers["x-user-email"] = u["email"]
    except Exception:
        pass

    async with httpx.AsyncClient(timeout=8.0) as client:
        resp = await client.request(method, url, headers=headers, json=json_data, params=params)
        if resp.status_code == 401 and auth_header:
            _CLOUD_REJECTED_AUTH_HASHES.add(_auth_fingerprint(auth_header))
        elif resp.status_code < 400 and auth_header:
            _CLOUD_REJECTED_AUTH_HASHES.discard(_auth_fingerprint(auth_header))
        if resp.status_code >= 400:
            try:
                err_detail = resp.json().get("detail", resp.text)
            except Exception:
                err_detail = resp.text
            raise HTTPException(status_code=resp.status_code, detail=err_detail)
        return resp.json()


def create_friends_router(
    current_user_fn: Callable[[Request], str],
    notify_user_fn: Optional[Callable[[str, Dict[str, Any]], Any]] = None,
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/friends/search")
    async def search_friends(q: str = "", request: Request = None):
        """搜索用户（优先查云端，优雅降级本地）"""
        user_id = current_user_fn(request)
        try:
            cloud_res = await forward_to_cloud(
                "GET", "/api/friends/search", request, user_id, params={"q": q}
            )
            if cloud_res is not None and "users" in cloud_res:
                return cloud_res
        except HTTPException as e:
            if e.status_code != 401:
                raise
            logger.info("[friends_api] cloud unauthenticated (401), falling back to local DB")
        except Exception as e:
            logger.warning(f"[friends_api] cloud search failed, falling back to local: {e}")

        results = await db_manager.search_users(q, current_user_id=user_id)
        return {"users": results}

    @router.get("/api/friends/list")
    async def get_friends_list(request: Request):
        """获取当前用户的所有好友（优先云端，优雅降级本地）"""
        user_id = current_user_fn(request)
        try:
            cloud_res = await forward_to_cloud("GET", "/api/friends/list", request, user_id)
            if cloud_res is not None and "friends" in cloud_res:
                return cloud_res
        except HTTPException as e:
            if e.status_code != 401:
                raise
            logger.info("[friends_api] cloud unauthenticated (401), falling back to local DB")
        except Exception as e:
            logger.warning(f"[friends_api] cloud list failed, falling back to local: {e}")

        friends = await db_manager.get_friends(user_id)
        return {"friends": friends}

    @router.post("/api/friends/request")
    async def send_friend_request(payload: FriendRequestIn, request: Request):
        """发送好友申请（优先云端）"""
        user_id = current_user_fn(request)
        try:
            cloud_res = await forward_to_cloud(
                "POST",
                "/api/friends/request",
                request,
                user_id,
                json_data={"targetUserId": payload.targetUserId, "message": payload.message or ""},
            )
            if cloud_res is not None:
                return cloud_res
        except HTTPException as e:
            if e.status_code != 401:
                raise
            logger.info("[friends_api] cloud unauthenticated (401), falling back to local DB")
        except Exception as e:
            logger.warning(f"[friends_api] cloud request failed, falling back to local: {e}")

        try:
            result = await db_manager.send_friend_request(
                from_user_id=user_id,
                to_user_id=payload.targetUserId,
                message=payload.message or "",
            )
            if notify_user_fn:
                try:
                    await notify_user_fn(
                        payload.targetUserId,
                        {
                            "type": "friend_request_received",
                            "data": {"fromUserId": user_id, "message": payload.message},
                        },
                    )
                except Exception as notify_err:
                    logger.warning(f"[friends_api] notify user failed: {notify_err}")
            return result
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.get("/api/friends/requests")
    async def get_friend_requests(request: Request):
        """获取好友申请列表及待处理计数（优先云端）"""
        user_id = current_user_fn(request)
        try:
            cloud_res = await forward_to_cloud("GET", "/api/friends/requests", request, user_id)
            if cloud_res is not None and "requests" in cloud_res:
                reqs = cloud_res["requests"]
                pending_count = sum(1 for r in reqs if r.get("is_incoming") and r.get("status") == "pending")
                return {
                    "requests": reqs,
                    "pendingCount": pending_count,
                }
        except HTTPException as e:
            if e.status_code != 401:
                raise
            logger.info("[friends_api] cloud unauthenticated (401), falling back to local DB")
        except Exception as e:
            logger.warning(f"[friends_api] cloud requests failed, falling back to local: {e}")

        requests = await db_manager.get_friend_requests(user_id)
        pending_count = await db_manager.get_pending_requests_count(user_id)
        return {
            "requests": requests,
            "pendingCount": pending_count,
        }

    @router.get("/api/friends/pending-count")
    async def get_pending_count(request: Request):
        """获取未处理的好友申请数（用于红点显示）"""
        user_id = current_user_fn(request)
        try:
            cloud_res = await forward_to_cloud("GET", "/api/friends/pending-count", request, user_id)
            if cloud_res is not None and "count" in cloud_res:
                return cloud_res
        except HTTPException as e:
            if e.status_code != 401:
                raise
            logger.info("[friends_api] cloud unauthenticated (401), falling back to local DB")
        except Exception as e:
            logger.warning(f"[friends_api] cloud pending-count failed, falling back to local: {e}")

        count = await db_manager.get_pending_requests_count(user_id)
        return {"count": count}

    @router.post("/api/friends/requests/{request_id}/accept")
    async def accept_request(request_id: str, request: Request):
        """接受好友申请（优先云端）"""
        user_id = current_user_fn(request)
        cloud_ok = False
        from_user_id = None
        cloud_res: Optional[Dict[str, Any]] = None
        try:
            cloud_res = await forward_to_cloud(
                "POST", f"/api/friends/requests/{request_id}/accept", request, user_id
            )
            if cloud_res and cloud_res.get("success"):
                cloud_ok = True
                from_user_id = cloud_res.get("fromUserId")
        except HTTPException as e:
            if e.status_code != 401:
                raise
            logger.info("[friends_api] cloud unauthenticated (401), falling back to local DB")
        except Exception as e:
            logger.warning(f"[friends_api] cloud accept failed, falling back to local: {e}")

        if cloud_ok:
            session_id = None
            if from_user_id:
                try:
                    chat_res = await forward_to_cloud(
                        "POST", f"/api/friends/{from_user_id}/chat", request, user_id
                    )
                    if chat_res:
                        session_id = chat_res.get("sessionId")
                except Exception as chat_err:
                    logger.warning(f"[friends_api] cloud chat init after accept failed: {chat_err}")

            if notify_user_fn and from_user_id:
                try:
                    await notify_user_fn(
                        from_user_id,
                        {
                            "type": "friend_request_accepted",
                            "data": {"byUserId": user_id, "sessionId": session_id},
                        },
                    )
                except Exception as notify_err:
                    logger.warning(f"[friends_api] notify user failed: {notify_err}")

            return {"success": True, "sessionId": session_id, "fromUserId": from_user_id}

        try:
            res = await db_manager.accept_friend_request(request_id, current_user_id=user_id)
            from_user_id = res.get("fromUserId")
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        if not from_user_id:
            return {"success": True, "sessionId": None}

        room = await db_manager.get_or_create_friend_dm_room(user_id, from_user_id)
        if notify_user_fn:
            try:
                await notify_user_fn(
                    from_user_id,
                    {
                        "type": "friend_request_accepted",
                        "data": {"byUserId": user_id, "sessionId": room["id"]},
                    },
                )
            except Exception as notify_err:
                logger.warning(f"[friends_api] notify user failed: {notify_err}")

        return {"success": True, "sessionId": room["id"], "fromUserId": from_user_id}

    @router.post("/api/friends/requests/{request_id}/reject")
    async def reject_request(request_id: str, request: Request):
        """拒绝好友申请（优先云端）"""
        user_id = current_user_fn(request)
        try:
            cloud_res = await forward_to_cloud(
                "POST", f"/api/friends/requests/{request_id}/reject", request, user_id
            )
            if cloud_res is not None:
                return cloud_res
        except HTTPException as e:
            if e.status_code != 401:
                raise
            logger.info("[friends_api] cloud unauthenticated (401), falling back to local DB")
        except Exception as e:
            logger.warning(f"[friends_api] cloud reject failed, falling back to local: {e}")

        try:
            await db_manager.reject_friend_request(request_id, current_user_id=user_id)
            return {"success": True}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/api/friends/{friend_id}/alias")
    async def set_friend_alias(friend_id: str, payload: SetAliasIn, request: Request):
        """设置好友备注名（优先云端）"""
        user_id = current_user_fn(request)
        try:
            cloud_res = await forward_to_cloud(
                "POST",
                f"/api/friends/{friend_id}/alias",
                request,
                user_id,
                json_data={"alias": payload.alias},
            )
            if cloud_res is not None:
                return cloud_res
        except HTTPException as e:
            if e.status_code != 401:
                raise
            logger.info("[friends_api] cloud unauthenticated (401), falling back to local DB")
        except Exception as e:
            logger.warning(f"[friends_api] cloud set alias failed, falling back to local: {e}")

        ok = await db_manager.set_friend_alias(user_id, friend_id, payload.alias)
        if not ok:
            raise HTTPException(status_code=404, detail="好友关系不存在")
        return {"success": True}

    @router.delete("/api/friends/{friend_id}")
    async def delete_friend(friend_id: str, request: Request):
        """删除好友（优先云端）"""
        user_id = current_user_fn(request)
        try:
            cloud_res = await forward_to_cloud(
                "DELETE", f"/api/friends/{friend_id}", request, user_id
            )
            if cloud_res is not None:
                return cloud_res
        except HTTPException as e:
            if e.status_code != 401:
                raise
            logger.info("[friends_api] cloud unauthenticated (401), falling back to local DB")
        except Exception as e:
            logger.warning(f"[friends_api] cloud delete friend failed, falling back to local: {e}")

        await db_manager.delete_friend(user_id, friend_id)
        return {"success": True}

    @router.post("/api/friends/{friend_id}/chat")
    async def get_or_create_chat(friend_id: str, request: Request):
        """进入与好友的单聊（优先云端，优雅降级本地）"""
        user_id = current_user_fn(request)
        try:
            cloud_res = await forward_to_cloud(
                "POST", f"/api/friends/{friend_id}/chat", request, user_id
            )
            if cloud_res is not None and cloud_res.get("sessionId"):
                return cloud_res
        except HTTPException as e:
            if e.status_code != 401:
                raise
            logger.info("[friends_api] cloud unauthenticated (401), falling back to local DB")
        except Exception as e:
            logger.warning(f"[friends_api] cloud start chat failed, falling back to local: {e}")

        target_partner = friend_id
        friends = []
        try:
            friends = await db_manager.get_friends(user_id)
            for f in friends:
                if f.get("id") == friend_id or f.get("friend_id") == friend_id:
                    target_partner = f.get("friend_id") or f.get("id") or friend_id
                    break
        except Exception:
            friends = []

        if not any((f.get("id") == target_partner or f.get("friend_id") == target_partner) for f in friends):
            raise HTTPException(status_code=403, detail="对方还不是您的好友，无法发起单聊")

        room = await db_manager.get_or_create_friend_dm_room(user_id, target_partner)
        return {
            "success": True,
            "sessionId": room["id"],
            "name": room["name"],
            "friendUserId": target_partner,
        }

    return router


def create_groups_router(current_user_fn: Callable[[Request], str]) -> APIRouter:
    """Proxy cloud group & friend-DM routes through the local backend using device cloud credentials."""
    router = APIRouter()

    async def _forward_json(method: str, path: str, request: Request, params: Any = None) -> Dict[str, Any]:
        user_id = current_user_fn(request)
        body = None
        if method in ("POST", "PUT", "PATCH"):
            try:
                raw = await request.body()
                if raw:
                    body = await request.json()
            except Exception:
                body = None
        return await forward_to_cloud(method, path, request, user_id, json_data=body, params=params) or {}

    @router.post("/api/groups/create")
    async def proxy_create_group(request: Request):
        return await _forward_json("POST", "/api/groups/create", request)

    @router.get("/api/groups/list")
    async def proxy_list_groups(request: Request):
        auth_header = _resolve_cloud_auth_header(request)
        if not auth_header:
            # 无云端登录凭证时直接本地短路，避免向线上发出必败的 401 请求
            return {
                "groups": [],
                "cloud_connected": False,
                "auth_required": True,
                "reason": "unauthenticated",
            }
        fp = _auth_fingerprint(auth_header)
        if fp in _CLOUD_REJECTED_AUTH_HASHES:
            # 当前凭证已被云端拒绝 (401)，熔断直至用户重新登录更换凭证
            return {
                "groups": [],
                "cloud_connected": False,
                "auth_required": True,
                "reason": "token_expired",
            }
        try:
            res = await _forward_json("GET", "/api/groups/list", request)
            if isinstance(res, dict):
                try:
                    from ahub.cloud_social_stream import is_social_stream_connected
                    res.setdefault("push_active", is_social_stream_connected())
                except Exception:
                    pass
            return res
        except HTTPException as e:
            if e.status_code == 401:
                logger.warning(
                    "[friends_api] cloud /api/groups/list returned 401; "
                    "pausing forwarding for current credentials until re-login"
                )
                return {
                    "groups": [],
                    "cloud_connected": False,
                    "auth_required": True,
                    "reason": "token_expired",
                }
            if e.status_code in (403, 404):
                return {"groups": [], "cloud_connected": False, "reason": f"http_{e.status_code}"}
            raise
        except Exception as e:
            logger.warning(f"[friends_api] proxy_list_groups fallback: {e}")
            return {"groups": [], "cloud_connected": False, "reason": "network_error"}

    @router.get("/api/groups/{group_id}")
    async def proxy_get_group(group_id: str, request: Request):
        return await _forward_json("GET", f"/api/groups/{group_id}", request)

    @router.post("/api/groups/{group_id}/invite")
    async def proxy_invite_group(group_id: str, request: Request):
        return await _forward_json("POST", f"/api/groups/{group_id}/invite", request)

    @router.post("/api/groups/{group_id}/update")
    async def proxy_update_group(group_id: str, request: Request):
        return await _forward_json("POST", f"/api/groups/{group_id}/update", request)

    @router.post("/api/groups/{group_id}/leave")
    async def proxy_leave_group(group_id: str, request: Request):
        return await _forward_json("POST", f"/api/groups/{group_id}/leave", request)

    @router.delete("/api/groups/{group_id}/members/{member_id}")
    async def proxy_remove_group_member(
        group_id: str,
        member_id: str,
        request: Request,
        member_type: Optional[str] = None,
        owner_user_id: Optional[str] = None,
    ):
        params: Dict[str, Any] = {}
        if member_type:
            params["member_type"] = member_type
        if owner_user_id:
            params["owner_user_id"] = owner_user_id
        return await _forward_json("DELETE", f"/api/groups/{group_id}/members/{member_id}", request, params=params or None)

    @router.delete("/api/groups/{group_id}")
    async def proxy_delete_group(group_id: str, request: Request):
        return await _forward_json("DELETE", f"/api/groups/{group_id}", request)

    @router.post("/api/groups/{group_id}/tool-approval")
    async def proxy_tool_approval(group_id: str, request: Request):
        return await _forward_json("POST", f"/api/groups/{group_id}/tool-approval", request)

    @router.get("/api/groups/{group_id}/tool-approvals")
    async def proxy_tool_approvals(group_id: str, request: Request):
        return await _forward_json("GET", f"/api/groups/{group_id}/tool-approvals", request)

    @router.get("/api/groups/{group_id}/threads")
    async def proxy_list_group_threads(group_id: str, request: Request):
        return await _forward_json("GET", f"/api/groups/{group_id}/threads", request)

    @router.post("/api/groups/{group_id}/threads")
    async def proxy_create_group_thread(group_id: str, request: Request):
        return await _forward_json("POST", f"/api/groups/{group_id}/threads", request)

    @router.patch("/api/groups/{group_id}/threads/{thread_id}")
    async def proxy_rename_group_thread(group_id: str, thread_id: str, request: Request):
        return await _forward_json("PATCH", f"/api/groups/{group_id}/threads/{thread_id}", request)

    @router.delete("/api/groups/{group_id}/threads/{thread_id}")
    async def proxy_delete_group_thread(group_id: str, thread_id: str, request: Request):
        return await _forward_json("DELETE", f"/api/groups/{group_id}/threads/{thread_id}", request)

    @router.get("/api/groups/{group_id}/messages")
    async def proxy_get_group_messages(
        group_id: str,
        request: Request,
        limit: int = 50,
        before: Optional[int] = None,
        thread_id: Optional[str] = None,
    ):
        params: Dict[str, Any] = {"limit": limit}
        if before is not None:
            params["before"] = before
        if thread_id is not None:
            params["thread_id"] = thread_id
        return await _forward_json("GET", f"/api/groups/{group_id}/messages", request, params=params)

    @router.post("/api/groups/{group_id}/messages")
    async def proxy_send_group_message(group_id: str, request: Request):
        return await _forward_json("POST", f"/api/groups/{group_id}/messages", request)

    @router.post("/api/groups/{group_id}/read")
    async def proxy_mark_group_read(group_id: str, request: Request):
        return await _forward_json("POST", f"/api/groups/{group_id}/read", request)

    @router.post("/api/groups/{group_id}/red-packets/claim")
    async def proxy_claim_red_packet(group_id: str, request: Request):
        return await _forward_json("POST", f"/api/groups/{group_id}/red-packets/claim", request)

    return router
