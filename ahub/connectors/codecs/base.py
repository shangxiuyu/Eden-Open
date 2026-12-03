"""Codec abstraction: how the universal connector talks to one agent.

The connector core only ever speaks to an ``AgentCodec``. Each codec hides the
specifics of one agent protocol (stdio line streaming, ACP JSON-RPC, ...).
Per-session lifecycle (spawning a subprocess / opening an ACP session) is the
codec's responsibility, keyed by the AHub ``session_id``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional


@dataclass
class AgentChunk:
    """One piece of agent output flowing back toward AHub.

    ``text`` is the running/accumulated answer body for this turn (the codec
    decides whether to emit deltas or the full accumulation; the connector
    forwards it as-is). ``reasoning`` carries thinking/thought streams.
    ``final=True`` marks the last chunk of a turn (closes the streaming
    cursor in the AHub UI).
    """

    session_id: str
    text: str = ""
    reasoning: str = ""
    final: bool = False


# Callback the codec invokes for every chunk it produces.
EmitFn = Callable[[AgentChunk], Awaitable[None]]


class AgentCodec(ABC):
    """Translate between the connector and a concrete agent protocol."""

    #: Human-readable codec name (for logs).
    name: str = "base"

    def __init__(self, command: str, cwd: Optional[str] = None,
                 env: Optional[dict] = None):
        self.command = command
        self.cwd = cwd
        self.env = env

    @abstractmethod
    async def start(self) -> None:
        """One-time global init (e.g. ACP initialize). May be a no-op."""

    @abstractmethod
    async def send(
        self,
        session_id: str,
        content: str,
        emit: EmitFn,
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        """Deliver a user message for ``session_id`` and stream the agent's
        reply back via ``emit``. Should return once the turn is finalized
        (after emitting a chunk with ``final=True``)."""

    async def cancel(self, session_id: str) -> None:
        """Cancel an in-flight turn for this session if supported by codec."""
        pass

    def set_proactive_emit(self, emit: Optional[EmitFn]) -> None:
        """Register a fallback emitter for unsolicited agent-initiated pushes
        (e.g. scheduled cron/timer callbacks arriving outside an active turn)."""
        pass

    @abstractmethod
    async def stop(self) -> None:
        """Tear down all sessions / subprocesses / connections."""

