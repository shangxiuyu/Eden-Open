"""Shared ephemeral private-room probe helper for background agent execution.

Used by both `ProactiveHeartbeatScheduler` and `ScheduledTaskRunner` so
background turns can ask an agent privately, capture its reply without
polluting the user's primary chat room, and cleanly cancel/tear down on
timeout or cancellation.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Callable, Dict, Optional
import uuid

from .core import Message, active_session_id, message_is_runtime_error


_AGENT_PROBE_LOCKS: Dict[str, asyncio.Lock] = {}


def _agent_probe_lock(agent_id: str) -> asyncio.Lock:
    lock = _AGENT_PROBE_LOCKS.get(agent_id)
    if lock is None:
        lock = asyncio.Lock()
        _AGENT_PROBE_LOCKS[agent_id] = lock
    return lock


async def abort_agent_probe(agent, room_id: str, *, log_prefix: str = "[AgentProbe]") -> None:
    """Cancel any ongoing work for an aborted or timed-out probe."""
    try:
        if hasattr(agent, "cancel_generation"):
            await agent.cancel_generation(room_id)
        elif hasattr(agent, "cancel"):
            res = agent.cancel(room_id)
            if asyncio.iscoroutine(res):
                await res
    except Exception as exc:
        print(
            f"{log_prefix} probe cancellation failed for {getattr(agent, 'name', agent)}: {exc}",
            flush=True,
        )


def agent_turn_finished(room, agent_id: str, since_dt: datetime) -> bool:
    """Whether the agent has posted *anything* at/after the cutoff."""
    for msg in reversed(getattr(room, "history", []) or []):
        ts = getattr(msg, "timestamp", None)
        if ts is not None and ts < since_dt:
            break
        if getattr(msg, "sender_id", None) == agent_id:
            if (getattr(msg, "content", "") or "").strip():
                return True
    return False


def reply_since(room, agent_id: str, since_dt: datetime) -> Optional[str]:
    """Return the latest non-error text posted by `agent_id` at/after `since_dt`."""
    for msg in reversed(getattr(room, "history", []) or []):
        ts = getattr(msg, "timestamp", None)
        if ts is not None and ts < since_dt:
            break
        if getattr(msg, "sender_id", None) == agent_id:
            if message_is_runtime_error(msg):
                continue
            content = (getattr(msg, "content", "") or "").strip()
            if content:
                return content
    return None


def runtime_error_since(room, agent_id: str, since_dt: datetime) -> Optional[str]:
    """Return the latest runtime-error text posted by `agent_id` at/after `since_dt`, if any."""
    for msg in reversed(getattr(room, "history", []) or []):
        ts = getattr(msg, "timestamp", None)
        if ts is not None and ts < since_dt:
            break
        if getattr(msg, "sender_id", None) == agent_id and message_is_runtime_error(msg):
            content = (getattr(msg, "content", "") or "").strip()
            if content:
                return content
    return None


async def wait_for_agent_reply(
    room,
    agent_id: str,
    since_dt: datetime,
    timeout: float,
    *,
    settle_seconds: float = 3.0,
    patience_seconds: float = 30.0,
    terminal: Optional[Callable[[str], bool]] = None,
) -> Optional[str]:
    """Wait for an early-returning adapter to finish its turn in an ephemeral room."""
    deadline = asyncio.get_running_loop().time() + max(0.0, float(timeout))
    last_len = None
    settled_at = None
    first_unusable_at = None

    def usable(text: Optional[str]) -> bool:
        return text is not None and (terminal is None or terminal(text))

    while True:
        now_mono = asyncio.get_running_loop().time()
        reply = reply_since(room, agent_id, since_dt)

        if usable(reply):
            current_len = len(room.history)
            if current_len != last_len:
                last_len = current_len
                settled_at = now_mono
            elif now_mono - settled_at >= settle_seconds:
                return reply_since(room, agent_id, since_dt)
        elif reply is None and agent_turn_finished(room, agent_id, since_dt):
            return None
        elif reply is not None:
            if first_unusable_at is None:
                first_unusable_at = now_mono
            elif now_mono - first_unusable_at >= patience_seconds:
                return reply

        remaining = deadline - now_mono
        if remaining <= 0:
            final = reply_since(room, agent_id, since_dt)
            return final if usable(final) else None
        await asyncio.sleep(min(0.1, remaining))


async def probe_agent_privately(
    hub,
    agent,
    prompt: str,
    *,
    room_prefix: str = "__probe__",
    sender_id: str = "system-probe",
    metadata: Optional[Dict[str, Any]] = None,
    timeout_seconds: float = 180.0,
    settle_seconds: float = 3.0,
    patience_seconds: float = 30.0,
    terminal: Optional[Callable[[str], bool]] = None,
    log_prefix: str = "[AgentProbe]",
    wait_for_reply: bool = True,
    raise_on_error: bool = False,
) -> Optional[str]:
    """Invoke `agent` inside an ephemeral private room and capture its reply.

    Serialized per `agent.id` so concurrent background probes cannot clobber
    `agent.current_room`. When `raise_on_error=True`, timeouts, exceptions, and
    adapter runtime errors are propagated instead of returning `None`.
    """
    async with _agent_probe_lock(str(getattr(agent, "id", id(agent)))):
        probe_room_id = f"{room_prefix}{agent.id}__{uuid.uuid4().hex[:8]}"
        room = hub.create_room(probe_room_id, room_id=probe_room_id)
        room.ephemeral = True
        prior_room = getattr(agent, "current_room", None)
        try:
            room.add_agent(agent, sync_context=False, emit_log=False)
        except TypeError:
            # Test fakes / custom Room implementations may not accept keyword flags
            room.add_agent(agent)

        msg_meta = dict(metadata or {})
        msg_meta.setdefault("silent", True)
        msg_meta.setdefault(
            "ahub_channel",
            {"kind": "system_event", "durable": False, "promptable": True},
        )
        msg = Message(
            id=str(uuid.uuid4()),
            sender_id=sender_id,
            session_id=room.id,
            type="chat",
            content=prompt,
            metadata=msg_meta,
        )

        started_at = datetime.now()
        token = active_session_id.set(room.id)
        try:
            await asyncio.wait_for(agent.process(msg), timeout=timeout_seconds)
            reply = reply_since(room, agent.id, started_at)
            if not wait_for_reply:
                if raise_on_error and reply is None:
                    err_text = runtime_error_since(room, agent.id, started_at)
                    if err_text:
                        raise RuntimeError(err_text)
                return reply

            if reply is None or (terminal is not None and not terminal(reply)) or settle_seconds < 2.0:
                remaining = timeout_seconds - (datetime.now() - started_at).total_seconds()
                if remaining > 0:
                    reply = await wait_for_agent_reply(
                        room,
                        agent.id,
                        started_at,
                        remaining,
                        settle_seconds=settle_seconds,
                        patience_seconds=patience_seconds,
                        terminal=terminal,
                    )
                    if reply is not None and terminal is not None and not terminal(reply):
                        await abort_agent_probe(agent, room.id, log_prefix=log_prefix)

            if raise_on_error and reply is None:
                err_text = runtime_error_since(room, agent.id, started_at)
                if err_text:
                    raise RuntimeError(err_text)
            return reply
        except asyncio.CancelledError:
            await abort_agent_probe(agent, room.id, log_prefix=log_prefix)
            raise
        except asyncio.TimeoutError:
            print(f"{log_prefix} external probe timed out for {getattr(agent, 'name', agent.id)}", flush=True)
            await abort_agent_probe(agent, room.id, log_prefix=log_prefix)
            if raise_on_error:
                raise
            return None
        except Exception as exc:
            print(f"{log_prefix} external probe failed for {getattr(agent, 'name', agent.id)}: {exc}", flush=True)
            await abort_agent_probe(agent, room.id, log_prefix=log_prefix)
            if raise_on_error:
                raise
            return None
        finally:
            active_session_id.reset(token)
            room.remove_agent(agent.id)
            if getattr(agent, "current_room", None) is room and prior_room is not None:
                agent.current_room = prior_room
            hub.rooms.pop(room.id, None)
