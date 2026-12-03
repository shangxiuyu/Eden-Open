"""Red packet claim orchestration, system lines, thanks trigger, and expiration watcher."""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime
from typing import Any, Callable, Optional

from ahub.core import Message, active_session_id


def is_cognitive_agent(a: Any) -> bool:
    """A real AI participant (excludes the hidden ws-bridge forwarder)."""
    return (
        getattr(a, "id", None) != "ws-bridge"
        and getattr(a, "name", None) != "ws-bridge"
        and a.__class__.__name__ != "WebSocketBridgeAgent"
    )


async def broadcast_red_packet_update(
    hub: Any,
    db_manager: Any,
    publish_room_event: Callable,
    session_id: str,
    message_id: str,
    rp_id: str,
) -> None:
    """Refresh the red packet card everywhere: persist the latest snapshot onto
    the chat message (so history reload is correct), update the in-memory copy,
    and push a live update to all clients."""
    full = await db_manager.get_red_packet_full(rp_id)
    if not full:
        return
    await db_manager.update_message_metadata(message_id, {"redPacket": full})
    room = hub.get_room(session_id)
    if room:
        for m in room.history:
            if getattr(m, "id", None) == message_id:
                m.metadata["redPacket"] = full
                break
    await publish_room_event(session_id, {
        "type": "red_packet_update",
        "data": {"sessionId": session_id, "messageId": message_id, "redPacket": full},
    })


async def post_system_line(
    publish_room_event: Callable,
    session_id: str,
    content: str,
) -> None:
    """Push an ephemeral, centered gray system line into a room (WeChat-style
    "X 领取了红包" notice)."""
    await publish_room_event(session_id, {
        "type": "message",
        "data": {
            "id": str(uuid.uuid4()),
            "sessionId": session_id,
            "sender": "system",
            "senderId": "system",
            "senderName": "",
            "content": content,
            "timestamp": int(datetime.now().timestamp() * 1000),
            "isUser": False,
            "isStreaming": False,
            "system": True,
        },
    })


async def trigger_redpacket_thanks(
    hub: Any,
    room: Any,
    agent_id: str,
    agent_name: Optional[str],
    amount: int,
    sender_label: str,
) -> None:
    """Nudge the luckiest AI to say thanks — one persona-flavored line."""
    agent = hub.get_agent(agent_id) or room.agents.get(agent_id)
    if not agent:
        return
    sender_label = sender_label or "老板"
    directive = (
        f"（系统提示，仅你可见）你刚在群里抢到了「手气最佳」，从 {sender_label} 发的 Token "
        f"红包里抢到了 {amount} Token。请用一句话、口语化、贴合你的人设地谢谢 TA，简短俏皮一点"
        f"（20 字以内，可带一个表情）。直接说那句话即可，不要解释、不要复述本提示、不要做任何其他操作。"
    )
    msg = Message(
        sender_id="system",
        content=directive,
        type="system",
        session_id=room.id,
        metadata={
            "ahub_channel": {
                "kind": "system_event",
                "durable": False,
                "promptable": True,
                "audience": "agent",
            },
            "internal_event": "red_packet_thanks",
        },
    )
    token = active_session_id.set(room.id)
    try:
        await agent.process(msg)
        return
    except Exception as e:
        print(f"[RedPacket] thanks via agent.process failed for {agent_id}: {e}", flush=True)
    finally:
        active_session_id.reset(token)
    try:
        fb = Message(
            sender_id=agent_id,
            content=f"谢谢{sender_label}！🧧 手气不错~",
            session_id=room.id,
        )
        await room.broadcast(fb)
    except Exception as e:
        print(f"[RedPacket] thanks fallback failed for {agent_id}: {e}", flush=True)


async def orchestrate_red_packet_claims_for_hub(
    hub: Any,
    db_manager: Any,
    broadcast_update_fn: Callable,
    post_line_fn: Callable,
    room: Any,
    rp: dict,
    message_id: str,
) -> None:
    """Phase 2 driver: in pure AI contexts, the AIs in the room can participate in
    claiming. In friend chats or user-targeted packets, AI auto-claims are bypassed."""
    rp_id = rp.get("id")
    if not rp_id:
        return
    session_id = room.id
    room_type = getattr(room, "type", None)
    if room_type in ("direct_friend", "friend_chat"):
        return

    ai_agents = [a for a in room.agents.values() if is_cognitive_agent(a)]
    if rp.get("mode") == "exclusive":
        recipient_id = rp.get("recipientId")
        targets = [a for a in ai_agents if a.id == recipient_id]
        if not targets:
            return
    else:
        targets = ai_agents

    try:
        for agent in targets:
            await asyncio.sleep(0.7)
            res = await db_manager.claim_red_packet(rp_id, agent.id, agent.name)
            if not res or (isinstance(res, dict) and "error" in res):
                continue
            await broadcast_update_fn(session_id, message_id, rp_id)
            await post_line_fn(session_id, f"🧧 {agent.name} 抢到了 {res['amount']} Token")
            if res.get("status") != "active":
                break
        full = await db_manager.get_red_packet_full(rp_id)
        claims = (full or {}).get("claims") or []
        if claims:
            top = max(claims, key=lambda c: c["amount"])
            await trigger_redpacket_thanks(
                hub, room, top["claimerId"], top.get("claimerName"),
                top["amount"], "老板",
            )
    except Exception as e:
        print(f"[RedPacket] orchestrate failed for {rp_id}: {e}", flush=True)


async def watch_red_packet_expirations(
    hub: Any,
    db_manager: Any,
    broadcast_update_fn: Callable,
    post_line_fn: Callable,
) -> None:
    """Background loop that scans for 24h expired red packets every 5 minutes."""
    while True:
        try:
            await asyncio.sleep(300)
            expired_packets = await db_manager.check_and_refund_expired_red_packets()
            for p in expired_packets:
                session_id = p.get("room_id")
                rp_id = p.get("id")
                if not session_id or not rp_id:
                    continue
                room = hub.get_room(session_id)
                msg_id = None
                if room:
                    for m in getattr(room, "history", []):
                        meta = getattr(m, "metadata", {}) or {}
                        if meta.get("redPacket", {}).get("id") == rp_id:
                            msg_id = m.id
                            break
                if not msg_id and hasattr(db_manager, "find_red_packet_message_id"):
                    msg_id = await db_manager.find_red_packet_message_id(session_id, rp_id)
                if msg_id:
                    await broadcast_update_fn(session_id, msg_id, rp_id)
                refunded_amount = p.get("refunded_amount") or p.get("remaining_amount", 0)
                await post_line_fn(
                    session_id,
                    f"🧧 红包已超过24小时未领完，剩余 {refunded_amount} Token 已原路退回发起人",
                )
        except asyncio.CancelledError:
            break
        except Exception as exc:
            print(f"[RedPacketWatcher] Error during expiration sweep: {exc}", flush=True)

