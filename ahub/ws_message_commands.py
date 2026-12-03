"""Tenant-aware message and red-packet commands for chat WebSockets."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Optional

from ahub import deepseek_harness
from ahub.core import Message, MessagePersistenceError
from ahub.persistence import InsufficientBalanceError
from ahub.services.uploads import UploadBatchError


class MessageCommandHandler:
    command_names = frozenset({"message", "red_packet", "claim_red_packet"})

    def __init__(
        self,
        *,
        hub: Any,
        repositories: Any,
        bridge: Any,
        send: Callable[[Any, dict[str, Any]], Awaitable[None]],
        owns_room: Callable[[Any, Optional[str]], bool],
        scope_for_user: Callable[[Optional[str]], str],
        audit: Callable[..., Awaitable[None]],
        send_sessions: Callable[[Any, str], Awaitable[None]],
        sync_room_agents: Callable[[Any, dict[str, Any]], None],
        favorite_setting: Callable[[Optional[str]], Awaitable[dict[str, Any]]],
        save_files: Callable[..., Awaitable[list[dict[str, Any]]]],
        save_favorite: Callable[..., Awaitable[dict[str, Any]]],
        favorite_payload: Callable[..., dict[str, Any]],
        sanitize_share: Callable[[Any], Optional[dict[str, Any]]],
        charge_room: Callable[..., Awaitable[bool]],
        broadcast_search: Callable[..., Awaitable[None]],
        create_red_packet: Callable[..., Awaitable[dict[str, Any]]],
        orchestrate_red_packet: Callable[..., Awaitable[None]],
        favorite_kind: str,
        discard_files: Optional[Callable[..., Awaitable[None]]] = None,
        refund_red_packet: Optional[Callable[[str], Awaitable[int]]] = None,
        broadcast_red_packet_update: Optional[Callable[[str, str, str], Awaitable[None]]] = None,
        post_system_line: Optional[Callable[[str, str], Awaitable[None]]] = None,
    ):
        self._hub = hub
        self._repositories = repositories
        self._bridge = bridge
        self._send = send
        self._owns_room = owns_room
        self._scope = scope_for_user
        self._audit = audit
        self._send_sessions = send_sessions
        self._sync_room_agents = sync_room_agents
        self._favorite_setting = favorite_setting
        self._save_files = save_files
        self._save_favorite = save_favorite
        self._favorite_payload = favorite_payload
        self._sanitize_share = sanitize_share
        self._charge_room = charge_room
        self._broadcast_search = broadcast_search
        self._create_red_packet = create_red_packet
        self._orchestrate_red_packet = orchestrate_red_packet
        self._favorite_kind = favorite_kind
        self._discard_files = discard_files
        self._refund_red_packet = refund_red_packet
        self._broadcast_red_packet_update = broadcast_red_packet_update
        self._post_system_line = post_system_line

    async def _save_attachments(
        self,
        websocket: Any,
        session_id: str,
        files: Any,
        tenant_id: Optional[str],
        request_id: Optional[str] = None,
    ) -> Optional[list[dict[str, Any]]]:
        if not files:
            return []
        try:
            saved = await self._save_files(
                session_id, files, tenant_id, strict=True
            )
            return saved or []
        except UploadBatchError as exc:
            await self._send(websocket, {
                "type": "upload_error",
                "data": {
                    "sessionId": session_id,
                    "requestId": request_id,
                    "error": "附件上传失败，本条消息未发送",
                    "files": [item.get("name") for item in exc.failures if item.get("name")],
                },
            })
        except Exception as exc:
            print(f"[Upload] batch save failed for {session_id}: {exc}", flush=True)
            await self._send(websocket, {
                "type": "upload_error",
                "data": {
                    "sessionId": session_id,
                    "requestId": request_id,
                    "error": "附件上传失败，本条消息未发送",
                },
            })
        return None

    async def _discard_attachments(
        self, tenant_id: Optional[str], attachments: list[dict[str, Any]]
    ) -> None:
        if not attachments or self._discard_files is None:
            return
        try:
            await self._discard_files(tenant_id, attachments)
        except Exception as exc:
            print(f"[Upload] batch cleanup failed: {exc}", flush=True)

    async def _broadcast_message(
        self,
        websocket: Any,
        room: Any,
        message: Message,
        *,
        tenant_id: Optional[str],
        attachments: Optional[list[dict[str, Any]]] = None,
        summarizer_id: Optional[str] = None,
        member_ids: Optional[list[str]] = None,
        failure_type: str = "message_error",
        on_success: Optional[Callable[[], Awaitable[None]]] = None,
        on_failure: Optional[Callable[[], Awaitable[None]]] = None,
    ) -> None:
        """Persist and route a message, reporting durable-storage failures.

        Hosted rooms persist synchronously inside ``Room.broadcast``. Keeping
        this exception boundary in the WebSocket command layer lets the client
        remove its optimistic bubble instead of displaying a message that was
        never accepted by the server.
        """
        try:
            if summarizer_id:
                await self._broadcast_search(
                    room, message, summarizer_id, member_ids or []
                )
            else:
                await room.broadcast(message)
            if on_success is not None:
                await on_success()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self._discard_attachments(tenant_id, attachments or [])
            if on_failure is not None:
                try:
                    await on_failure()
                except Exception as cleanup_exc:
                    print(
                        f"[Message] failure compensation failed for {room.id}:{message.id}: "
                        f"{cleanup_exc}",
                        flush=True,
                    )
            error_msg = (
                "消息保存失败，本条消息未发送，请重试"
                if isinstance(exc, MessagePersistenceError)
                else f"消息发送失败: {exc}"
            )
            print(
                f"[Message] broadcast/persistence failed for {room.id}:{message.id}: {exc}",
                flush=True,
            )
            await self._send(websocket, {
                "type": failure_type,
                "data": {
                    "sessionId": room.id,
                    "requestId": message.id,
                    "error": error_msg,
                },
            })

    async def handle(
        self,
        websocket: Any,
        user_id: Optional[str],
        client_addr: str,
        name: str,
        raw: dict[str, Any],
    ) -> bool:
        if name not in self.command_names:
            return False
        payload = raw.get("data") or {}
        if name == "message":
            await self._message(websocket, user_id, client_addr, payload)
        elif name == "claim_red_packet":
            await self._claim_red_packet(websocket, user_id, payload)
        else:
            await self._red_packet(websocket, user_id, payload)
        return True

    async def _reject_foreign(self, user_id: Optional[str], room_id: str, operation: str) -> None:
        await self._audit(
            "tenant.resource_access",
            "rejected",
            actor_id=user_id,
            tenant_id=self._scope(user_id),
            resource_type="room",
            resource_id=room_id,
            metadata={"operation": operation},
        )

    async def _owned_room(
        self, user_id: Optional[str], room_id: Optional[str], operation: str
    ) -> tuple[Any, Optional[dict[str, Any]]]:
        if not room_id:
            return None, None
        room = self._hub.get_room(room_id)
        if room and not self._owns_room(room, user_id):
            await self._reject_foreign(user_id, room_id, operation)
            return None, None

        tenant_id = self._scope(user_id)
        record = await self._repositories.rooms.get(tenant_id, room_id)
        if not record and (room_id.startswith("friend_dm_") or room_id.startswith("grp_")):
            any_rec = await self._repositories.rooms.get_any(room_id)
            if any_rec:
                record = any_rec

        if not record and room_id.startswith("friend_dm_"):
            parts = room_id.replace("friend_dm_", "").split("_")
            p1 = parts[0] if len(parts) > 0 else (user_id or "u1")
            p2 = parts[1] if len(parts) > 1 else "u2"
            try:
                record = await self._repositories.rooms.save(
                    tenant_id=tenant_id or p1,
                    room_id=room_id,
                    name="好友聊天",
                    metadata={
                        "type": "direct_friend",
                        "kind": "friend_chat",
                        "participants": [p1, p2],
                    }
                )
            except Exception:
                pass
            if not record:
                from ahub.persistence import db_manager
                try:
                    dm_room = await db_manager.get_or_create_friend_dm_room(p1, p2)
                    record = {
                        "id": dm_room.get("id", room_id),
                        "name": dm_room.get("name", "好友聊天"),
                        "tenantId": tenant_id or p1,
                        "metadata": dm_room.get("metadata", {}),
                    }
                except Exception:
                    pass
        elif not record and room_id.startswith("grp_"):
            try:
                record = await self._repositories.rooms.save(
                    tenant_id=tenant_id or user_id or "default",
                    room_id=room_id,
                    name="群聊",
                    metadata={
                        "type": "group",
                        "is_cloud_group": True,
                    }
                )
            except Exception:
                pass
        elif not record:
            try:
                record = await self._repositories.rooms.save(
                    tenant_id=tenant_id or user_id or "default",
                    room_id=room_id,
                    name="穿透会话",
                    metadata={
                        "type": "direct",
                    }
                )
            except Exception:
                pass

        if not room and record:
            room = self._hub.create_room(record.get("name") or "好友聊天", room_id=room_id)
            room.owner_user_id = record.get("tenantId") or tenant_id
            room.add_agent(self._bridge)
            if record.get("metadata"):
                room.metadata_json = dict(record["metadata"])
                room.metadata = room.metadata_json

        if room and not self._owns_room(room, user_id):
            await self._reject_foreign(user_id, room_id, operation)
            return None, None
        if not room or not record:
            return None, None
        return room, record

    @staticmethod
    def _metadata(payload: dict[str, Any], attachments: list[dict[str, Any]], sanitize_share) -> dict[str, Any]:
        metadata: dict[str, Any] = {"attachments": attachments} if attachments else {}
        sender_name = payload.get("senderName") or payload.get("sender_name")
        if sender_name:
            metadata["senderName"] = sender_name
        favorite = payload.get("favorite")
        if isinstance(favorite, dict) and favorite.get("items"):
            metadata["favorite"] = favorite
        quote = payload.get("quote")
        if isinstance(quote, dict) and str(quote.get("content") or "").strip():
            metadata["quote"] = {
                "senderName": quote.get("senderName") or "对方",
                "content": quote.get("content"),
            }
        share = sanitize_share(payload.get("share"))
        if share:
            metadata["share"] = share
        exec_mode = (
            payload.get("execution_mode")
            or payload.get("executionMode")
            or (payload.get("metadata") or {}).get("execution_mode")
            or (payload.get("metadata") or {}).get("executionMode")
        )
        if exec_mode:
            metadata["execution_mode"] = exec_mode
            metadata["executionMode"] = exec_mode
        explicit_targets = (
            payload.get("targetAgentIds")
            or payload.get("target_agent_ids")
            or (payload.get("metadata") or {}).get("target_agent_ids")
            or (payload.get("metadata") or {}).get("targetAgentIds")
        )
        if isinstance(explicit_targets, list) and explicit_targets:
            cleaned_targets = list(dict.fromkeys(str(item).strip() for item in explicit_targets if str(item or "").strip()))
            if cleaned_targets:
                metadata["target_agent_ids"] = cleaned_targets
        return metadata

    async def _message(
        self,
        websocket: Any,
        user_id: Optional[str],
        client_addr: str,
        payload: dict[str, Any],
    ) -> None:
        room_id = payload.get("sessionId")
        if not room_id:
            return
        room, record = await self._owned_room(user_id, room_id, "message")
        if not room:
            await self._send(websocket, {
                "type": "session_missing",
                "data": {"sessionId": room_id},
            })
            await self._send_sessions(websocket, client_addr)
            return
        if self._bridge.id not in room.agents:
            room.add_agent(self._bridge)
        metadata_record = dict(record.get("metadata", {}) if record else {})
        # 针对云端群（grp_）或者带智能体的群，动态将前端上报的智能体与人类成员绑定进该房间的 metadata 并持久化
        incoming_agent_ids = payload.get("agentIds") or payload.get("agent_ids") or []
        if not incoming_agent_ids and payload.get("agentId"):
            incoming_agent_ids = [payload.get("agentId")]
        incoming_users = payload.get("users") or payload.get("humanMembers") or []
        meta_updated = False

        if incoming_agent_ids is not None and isinstance(incoming_agent_ids, list):
            existing_agent_ids = metadata_record.get("agent_ids") or []
            combined = list(dict.fromkeys(existing_agent_ids + incoming_agent_ids))
            if set(combined) != set(existing_agent_ids):
                metadata_record["agent_ids"] = combined
                meta_updated = True
            if room_id.startswith("grp_") and incoming_agent_ids and not payload.get("targetAgentIds") and not payload.get("target_agent_ids"):
                payload = {**payload, "targetAgentIds": list(dict.fromkeys(incoming_agent_ids))}

        if incoming_users and isinstance(incoming_users, list):
            if metadata_record.get("users") != incoming_users:
                metadata_record["users"] = incoming_users
                meta_updated = True

        if meta_updated and record:
            record["metadata"] = metadata_record
            try:
                t_id = self._scope(user_id)
                await self._repositories.rooms.save(
                    tenant_id=t_id,
                    room_id=room_id,
                    name=record.get("name") or "群聊",
                    metadata=metadata_record,
                )
            except Exception as e:
                print(f"[WsMessageCommands] Failed to persist room metadata for {room_id}: {e}", flush=True)

        room.metadata = metadata_record
        room.metadata_json = metadata_record
        self._sync_room_agents(room, metadata_record)
        member_ids = [agent_id for agent_id in room.agents if agent_id != self._bridge.id]
        if deepseek_harness.has_agent(member_ids):
            room.deepseek_harness = deepseek_harness.configured(
                metadata_record.get(deepseek_harness.METADATA_KEY)
            )
        tenant_id = self._scope(user_id)
        request_id = payload.get("id") or payload.get("messageId")
        message_id = str(request_id) if request_id else None

        if metadata_record.get("kind") == self._favorite_kind:
            favorite_contact = await self._favorite_setting(user_id)
            if not favorite_contact.get("enabled"):
                await self._send(websocket, {
                    "type": "favorite_contact_disabled",
                    "data": {"sessionId": room_id, "error": "收藏联系人已关闭"},
                })
                return
            attachments = await self._save_attachments(
                websocket, room_id, payload.get("files"), tenant_id, message_id
            )
            if attachments is None:
                return
            metadata = self._metadata(payload, attachments, self._sanitize_share)
            result = await self._save_favorite(
                self._favorite_payload(payload, room_id, attachments), owner_user_id=tenant_id
            )
            if result.get("success"):
                metadata["favoriteSaved"] = {"id": result.get("id"), "title": result.get("title")}
                await self._send(websocket, {
                    "type": "favorite_saved",
                    "data": {"sessionId": room_id, "id": result.get("id"), "title": result.get("title")},
                })
            else:
                await self._discard_attachments(tenant_id, attachments)
                metadata["attachments"] = []
                error = result.get("error") or "收藏失败"
                metadata["favoriteSaveError"] = error
                await self._send(websocket, {
                    "type": "favorite_save_error",
                    "data": {"sessionId": room_id, "error": error},
                })
            message_kwargs = {"id": message_id} if message_id else {}
            message = Message(
                **message_kwargs,
                sender_id="WebUser", content=payload.get("content") or "", metadata=metadata
            )
            # A successful favorite owns its attachments independently, so a
            # later chat-bubble failure must not delete those files.
            asyncio.create_task(self._broadcast_message(
                websocket, room, message, tenant_id=tenant_id
            ))
            return

        attachments = await self._save_attachments(
            websocket, room_id, payload.get("files"), tenant_id, message_id
        )
        if attachments is None:
            return
        metadata = self._metadata(payload, attachments, self._sanitize_share)
        if "execution_mode" not in metadata and metadata_record.get("execution_mode"):
            metadata["execution_mode"] = metadata_record["execution_mode"]
            metadata["executionMode"] = metadata_record["execution_mode"]
        message_kwargs = {"id": message_id} if message_id else {}
        message = Message(
            **message_kwargs,
            sender_id="WebUser",
            content=payload.get("content") or "",
            metadata=metadata,
        )
        if not await self._charge_room(
            room,
            websocket,
            room_id,
            request_id=message.id,
            message=message,
            tenant_id=tenant_id,
        ):
            await self._discard_attachments(tenant_id, attachments)
            return
        is_first = not any(item.sender_id == "WebUser" for item in room.history)
        summarizer_id = (
            metadata_record.get("summarizer_id")
            if metadata_record.get("kind") == "search"
            else None
        )
        asyncio.create_task(self._broadcast_message(
            websocket,
            room,
            message,
            tenant_id=tenant_id,
            attachments=attachments,
            summarizer_id=(
                summarizer_id
                if is_first and summarizer_id and summarizer_id in room.agents
                else None
            ),
            member_ids=metadata_record.get("agent_ids") or [],
        ))

    async def _red_packet(
        self, websocket: Any, user_id: Optional[str], payload: dict[str, Any]
    ) -> None:
        room_id = payload.get("sessionId")
        if not room_id:
            return
        room, _record = await self._owned_room(user_id, room_id, "red_packet")
        if not room:
            await self._send(websocket, {
                "type": "red_packet_error",
                "data": {"sessionId": room_id, "error": "会话不存在，无法发送红包"},
            })
            return
        if self._bridge.id not in room.agents:
            room.add_agent(self._bridge)
        try:
            total = int(payload.get("amount") or 0)
            count = int(payload.get("count") or 1)
        except (TypeError, ValueError):
            total, count = 0, 0
        try:
            result = await self._create_red_packet(
                room_id=room_id,
                sender_id=user_id,
                sender_name="User",
                total_amount=total,
                count=count,
                mode=payload.get("mode") or "lucky",
                greeting=str(payload.get("greeting") or "").strip(),
                recipient_id=payload.get("recipientId"),
                recipient_name=payload.get("recipientName"),
            )
        except InsufficientBalanceError as exc:
            await self._send(websocket, {
                "type": "red_packet_error",
                "data": {
                    "sessionId": room_id,
                    "error": f"余额不足，当前 {exc.balance} Token，需 {exc.needed} Token",
                },
            })
            return
        except ValueError as exc:
            await self._send(websocket, {
                "type": "red_packet_error",
                "data": {"sessionId": room_id, "error": str(exc)},
            })
            return
        packet = result["redPacket"]
        message = Message(
            sender_id="WebUser",
            content=str(payload.get("greeting") or "").strip() or "[红包]",
            type="red_packet",
            metadata={"redPacket": packet},
        )
        await self._send(websocket, {
            "type": "wallet_update",
            "data": {"balance": result["senderBalance"]},
        })

        async def orchestrate() -> None:
            await self._orchestrate_red_packet(room, packet, message.id)

        async def refund() -> None:
            if self._refund_red_packet is not None:
                await self._refund_red_packet(packet["id"])

        asyncio.create_task(self._broadcast_message(
            websocket,
            room,
            message,
            tenant_id=self._scope(user_id),
            failure_type="red_packet_error",
            on_success=orchestrate,
            on_failure=refund,
        ))

    async def _claim_red_packet(
        self, websocket: Any, user_id: Optional[str], payload: dict[str, Any]
    ) -> None:
        room_id = payload.get("sessionId")
        rp_id = payload.get("redPacketId")
        message_id = payload.get("messageId")
        if not room_id or not rp_id:
            await self._send(websocket, {
                "type": "claim_red_packet_error",
                "data": {"error": "缺少红包参数", "redPacketId": rp_id},
            })
            return

        room, record = await self._owned_room(user_id, room_id, "claim_red_packet")
        if not room:
            await self._send(websocket, {
                "type": "claim_red_packet_error",
                "data": {"error": "会话不存在或无权访问", "redPacketId": rp_id},
            })
            return

        from ahub.persistence import db_manager
        rp = await db_manager.get_red_packet_full(rp_id)
        if not rp:
            await self._send(websocket, {
                "type": "claim_red_packet_error",
                "data": {"error": "红包不存在", "redPacketId": rp_id},
            })
            return

        effective_user_id = user_id or "WebUser"
        # 单聊防自领：好友单聊中不能领取自己发出的红包
        room_type = getattr(room, "type", None) or (record and record.get("type"))
        is_direct = room_type in ("direct", "direct_friend")
        if is_direct and rp.get("senderId") == effective_user_id:
            await self._send(websocket, {
                "type": "claim_red_packet_error",
                "data": {"error": "不能领取自己发送的单聊红包哦", "redPacketId": rp_id},
            })
            return

        # 获取用户展示名称
        user_name = "用户"
        if user_id:
            try:
                u = await db_manager.get_user_by_id(user_id)
                if u:
                    user_name = u.get("display_name") or u.get("email") or user_id
            except Exception:
                pass

        res = await db_manager.claim_red_packet(rp_id, effective_user_id, user_name, is_user=True)
        if not res:
            await self._send(websocket, {
                "type": "claim_red_packet_error",
                "data": {"error": "手慢了，红包已被领完", "redPacketId": rp_id},
            })
            return
        if isinstance(res, dict) and "error" in res:
            await self._send(websocket, {
                "type": "claim_red_packet_error",
                "data": {"error": res.get("message") or res["error"], "redPacketId": rp_id},
            })
            return

        # 领取成功：
        # 1. 向当前客户端发送领取回执与钱包更新
        await self._send(websocket, {
            "type": "red_packet_claimed",
            "data": {
                "sessionId": room_id,
                "redPacketId": rp_id,
                "messageId": message_id,
                "amount": res["amount"],
                "balance": res.get("claimerBalance"),
            },
        })
        if res.get("claimerBalance") is not None:
            await self._send(websocket, {
                "type": "wallet_update",
                "data": {"balance": res["claimerBalance"]},
            })

        # 2. 如果没有 message_id，尝试在 room.history 查找
        if not message_id:
            for m in getattr(room, "history", []):
                meta = getattr(m, "metadata", {}) or {}
                if meta.get("redPacket", {}).get("id") == rp_id:
                    message_id = m.id
                    break

        if message_id and self._broadcast_red_packet_update:
            await self._broadcast_red_packet_update(room_id, message_id, rp_id)

        # 3. 广播居中系统提示行
        if self._post_system_line:
            await self._post_system_line(room_id, f"🧧 {user_name} 抢到了 {res['amount']} Token")
