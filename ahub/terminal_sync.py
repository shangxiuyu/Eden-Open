"""Shared lifecycle and projection state for CLI terminal transcripts."""

import asyncio
import inspect
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Optional, Set


def start_terminal_sync_task(
    tasks: Dict[str, asyncio.Task],
    room_id: str,
    runner: Callable[[], Awaitable[None]],
) -> bool:
    """Start a room synchronizer unless one is already active.

    ``runner`` is deliberately lazy so a rejected duplicate start never creates
    an unawaited coroutine.
    """
    existing = tasks.get(room_id)
    if existing and not existing.done():
        return False
    tasks[room_id] = asyncio.create_task(runner())
    return True


async def stop_terminal_sync_task(
    tasks: Dict[str, asyncio.Task],
    room_id: str,
    drain: Optional[Callable[[], Awaitable[None]]] = None,
    log: Optional[Callable[[str], None]] = None,
) -> None:
    """Cancel a synchronizer and flush its final transcript records."""
    task = tasks.pop(room_id, None)
    if task and not task.done():
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if log:
                log(f"Terminal sync task ended with an error: {exc}")

    if not drain:
        return
    try:
        await drain()
    except Exception as exc:
        if log:
            log(f"Failed to drain terminal sync: {exc}")


@dataclass
class TranscriptProjectionState:
    """Per-room state owned by the common transcript projection lifecycle."""

    source: Any = None
    cursor: Any = None
    seen: Set[str] = field(default_factory=set)


class TerminalTranscriptProjector:
    """Project a native terminal transcript into an Eden room exactly once.

    Runtime adapters provide only three protocol-specific callbacks:
    ``resolve_source`` finds the native transcript/session, ``prime`` records
    historical entries when a terminal is attached to an existing transcript,
    and ``drain`` parses and mirrors new records. The projector centralizes
    room ownership, cursor persistence, dedupe state, polling and final drain.
    """

    def __init__(self) -> None:
        self._tasks: Dict[str, asyncio.Task] = {}
        self._states: Dict[str, TranscriptProjectionState] = {}

    def state(self, room_id: str) -> TranscriptProjectionState:
        return self._states.setdefault(room_id, TranscriptProjectionState())

    def source(self, room_id: str) -> Any:
        return self._states.get(room_id, TranscriptProjectionState()).source

    def bind_source(self, room_id: str, source: Any) -> None:
        state = self.state(room_id)
        if state.source != source:
            state.source = source
            state.cursor = None

    def clear_source(self, room_id: str, source: Any = None) -> None:
        state = self._states.get(room_id)
        if state is not None and (source is None or state.source == source):
            state.source = None
            state.cursor = None

    async def start(
        self,
        room_id: str,
        *,
        resolve_source: Callable[[TranscriptProjectionState], Any],
        prime: Callable[[Any, Set[str]], Any],
        drain: Callable[[Any, Any, Set[str]], Any],
        poll_interval_s: float = 0.8,
        source_retry_s: float = 0.25,
        log: Optional[Callable[[str], None]] = None,
    ) -> bool:
        """Start one projector for a room, priming only pre-existing sources."""
        existing = self._tasks.get(room_id)
        if existing and not existing.done():
            return False

        state = self.state(room_id)
        if state.source is None:
            state.source = await _await_value(resolve_source(state))
        if state.source is not None and state.cursor is None:
            state.cursor = await _await_value(prime(state.source, state.seen))

        async def run() -> None:
            try:
                while True:
                    if state.source is None:
                        # A newly-created terminal has no transcript at attach
                        # time. Preserve the initial cursor so its first turn
                        # is projected rather than treated as old history.
                        state.source = await _await_value(resolve_source(state))
                        if state.source is None:
                            await asyncio.sleep(source_retry_s)
                            continue
                    await asyncio.sleep(poll_interval_s)
                    state.cursor = await _await_value(
                        drain(state.source, state.cursor, state.seen)
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if log:
                    log(f"Terminal transcript sync stopped: {exc}")

        self._tasks[room_id] = asyncio.create_task(run())
        return True

    async def stop(
        self,
        room_id: str,
        *,
        resolve_source: Callable[[TranscriptProjectionState], Any],
        drain: Callable[[Any, Any, Set[str]], Any],
        log: Optional[Callable[[str], None]] = None,
    ) -> None:
        """Stop a projector and synchronously flush records produced at exit."""
        task = self._tasks.pop(room_id, None)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                if log:
                    log(f"Terminal sync task ended with an error: {exc}")

        state = self._states.get(room_id)
        if state is None:
            return
        if state.source is None:
            state.source = await _await_value(resolve_source(state))
        if state.source is not None:
            try:
                state.cursor = await _await_value(
                    drain(state.source, state.cursor, state.seen)
                )
            except Exception as exc:
                if log:
                    log(f"Failed to drain terminal sync: {exc}")
        self._states.pop(room_id, None)


async def _await_value(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value
