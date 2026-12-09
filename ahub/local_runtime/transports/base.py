"""Transport abstraction contract (L2) for Eden's local agent runtime."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Awaitable, Callable, Optional

from ..events import NormalizedAgentEvent


EventSink = Callable[[NormalizedAgentEvent], Awaitable[None] | None]


class AgentTransportError(RuntimeError):
    """Raised when a local agent transport cannot start or execute a turn."""


class AgentTransport(ABC):
    """Minimal protocol implemented by ACP, Claude stream, Codex, and oneshot drivers."""

    @abstractmethod
    async def send_turn(
        self,
        *,
        room_id: str,
        prompt: str,
        on_event: EventSink,
        durable_session_id: Optional[str] = None,
        cwd: Optional[str] = None,
    ) -> Optional[str]:
        """Deliver one user turn and return the durable native session_id if known."""

    @abstractmethod
    async def cancel_turn(self, room_id: str) -> None:
        """Best-effort interruption of an active turn in the given room."""

    @abstractmethod
    async def close(self) -> None:
        """Release underlying connections or leases cleanly."""
