"""Room paid-agent billing and atomic acceptance service."""

from __future__ import annotations

import hashlib
from typing import Any, Awaitable, Callable, Optional

from ahub.core import Message
from ahub.persistence import (
    IdempotencyConflictError,
    InsufficientBalanceError,
    PLATFORM_ACCOUNT,
)
from ahub.security import is_local_dev_mode


async def charge_room_agents_for_hub(
    room: Any,
    websocket: Any,
    session_id: str,
    *,
    request_id: Optional[str] = None,
    message: Optional[Message] = None,
    tenant_id: Optional[str] = None,
    bridge: Any = None,
    socket_manager: Any,
    db_manager: Any,
    post_system_notice_fn: Callable[[Any, str, str], Awaitable[None]],
    audit_security_event_fn: Callable[..., Awaitable[None]],
    scope_fn: Callable[[Optional[str]], Optional[str]],
    is_local_dev_mode_fn: Optional[Callable[[], bool]] = None,
) -> bool:
    """Charge the user for every paid agent in `room` before their message is routed."""
    try:
        from ahub.billing import billing

        if not billing.enabled:
            return True
        services = []
        for aid, ag in room.agents.items():
            if bridge and aid == bridge.id:
                continue
            meta = getattr(ag, "metadata", None) or {}
            price = meta.get("price")
            if price and int(price) > 0:
                services.append(
                    {
                        "service_type": "agent",
                        "service_id": ag.id,
                        "owner": meta.get("owner"),
                        "price": int(price),
                        "description": f"使用付费 agent {ag.name}",
                    }
                )
        if not services:
            return True
        payer = socket_manager.user_id_of(websocket)
        idempotency_key = f"room-message:{session_id}:{request_id}" if request_id else None
        local_dev_mode = (is_local_dev_mode_fn or is_local_dev_mode)()
        if not local_dev_mode and message is not None:
            owner = str(tenant_id or getattr(room, "owner_user_id", None) or "").strip()
            payments = (
                [
                    {
                        "payee": service.get("owner") or PLATFORM_ACCOUNT,
                        "amount": int(service.get("price") or 0),
                        "ref_type": service.get("service_type"),
                        "ref_id": service.get("service_id"),
                        "description": service.get("description") or "",
                    }
                    for service in services
                ]
                if billing.enabled
                else []
            )
            await db_manager.accept_room_message(
                tenant_id=owner,
                payer=payer,
                message_id=message.id,
                room_id=session_id,
                sender_id=message.sender_id,
                sender_name="User" if message.sender_id == "WebUser" else None,
                content=message.content,
                message_type=message.type,
                stream=message.stream,
                reasoning=message.reasoning,
                metadata=message.metadata,
                timestamp=message.timestamp,
                payments=payments,
                idempotency_key=idempotency_key,
            )
            message.accepted_durably = True
        else:
            await billing.charge_services(payer, services, idempotency_key=idempotency_key)
        return True
    except InsufficientBalanceError:
        await post_system_notice_fn(
            websocket, session_id, "Token 余额不足，本次消息未执行。请先到「我的 → 钱包」充值。"
        )
        return False
    except IdempotencyConflictError as exc:
        await audit_security_event_fn(
            "billing.idempotency_conflict",
            "rejected",
            actor_id=socket_manager.user_id_of(websocket),
            tenant_id=scope_fn(socket_manager.user_id_of(websocket)),
            resource_type="room",
            resource_id=session_id,
            metadata={"keyHash": hashlib.sha256(str(exc.idempotency_key).encode()).hexdigest()},
        )
        await post_system_notice_fn(websocket, session_id, "本次扣费请求冲突，请重试。")
        return False
    except Exception as e:
        print(f"[Billing] _charge_room_agents error: {e}")
        await post_system_notice_fn(websocket, session_id, "扣费服务暂不可用，本次消息未执行。")
        return False

