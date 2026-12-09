"""Async client for `eden-agentd` with cursor replay and auto-spawn support."""

from __future__ import annotations

import asyncio
import inspect
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Sequence

from .protocol import RelayDataChunk, RelayExitInfo, decode_frame, encode_frame


DataHandler = Callable[[RelayDataChunk], Awaitable[None] | None]
ExitHandler = Callable[[RelayExitInfo], Awaitable[None] | None]


class AgentHostClient:
    """Connects AHub to `eden-agentd`, supporting reconnect and `after_seq` replay."""

    def __init__(self, socket_path: str | Path) -> None:
        self.socket_path = Path(socket_path)
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._reader_task: Optional[asyncio.Task[None]] = None
        self._next_id = 1
        self._pending: Dict[int, asyncio.Future[Any]] = {}
        self._data_handlers: Dict[str, DataHandler] = {}
        self._exit_handlers: Dict[str, ExitHandler] = {}
        self._last_seq: Dict[str, int] = {}
        self._write_lock = asyncio.Lock()

    @property
    def connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    async def connect(self, *, auto_spawn: bool = False, spawn_timeout_s: float = 5.0) -> None:
        if self.connected:
            return
        try:
            await self._open_unix()
            return
        except OSError:
            if not auto_spawn:
                raise

        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(
            [sys.executable, "-m", "ahub.local_runtime.host.daemon", "--socket", str(self.socket_path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        deadline = asyncio.get_running_loop().time() + spawn_timeout_s
        while True:
            try:
                await self._open_unix()
                return
            except OSError:
                if asyncio.get_running_loop().time() >= deadline:
                    raise TimeoutError(f"Timed out waiting for eden-agentd at {self.socket_path}")
                await asyncio.sleep(0.05)

    async def _open_unix(self) -> None:
        reader, writer = await asyncio.open_unix_connection(
            path=str(self.socket_path),
            limit=16 * 1024 * 1024,
        )
        self._reader = reader
        self._writer = writer
        self._reader_task = asyncio.create_task(self._read_loop())

    async def close(self) -> None:
        if self._reader_task is not None:
            self._reader_task.cancel()
            self._reader_task = None
        if self._writer is not None:
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except Exception:
                pass
            self._writer = None
        self._reader = None
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_exception(ConnectionError("AgentHostClient closed"))
        self._pending.clear()

    async def call(self, method: str, params: Optional[Mapping[str, Any]] = None, *, timeout_s: float = 15.0) -> Dict[str, Any]:
        if not self.connected or self._writer is None:
            raise ConnectionError("AgentHostClient is not connected")
        req_id = self._next_id
        self._next_id += 1
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[req_id] = fut
        async with self._write_lock:
            self._writer.write(encode_frame({"id": req_id, "method": method, "params": dict(params or {})}))
            await self._writer.drain()
        try:
            return await asyncio.wait_for(fut, timeout=timeout_s)
        finally:
            self._pending.pop(req_id, None)

    async def ping(self) -> Dict[str, Any]:
        return await self.call("ping")

    async def list_relays(self) -> List[Dict[str, Any]]:
        res = await self.call("list")
        return list(res.get("relays") or [])

    async def spawn(
        self,
        command: Sequence[str],
        *,
        cwd: str,
        env: Optional[Mapping[str, str]] = None,
        relay_id: Optional[str] = None,
        metadata: Optional[Mapping[str, Any]] = None,
        on_data: Optional[DataHandler] = None,
        on_exit: Optional[ExitHandler] = None,
    ) -> Dict[str, Any]:
        # Pre-generate relay_id and register handlers BEFORE sending RPC so early
        # stdout frames arriving ahead of the RPC reply are never dropped.
        effective_relay_id = relay_id or f"rly_{uuid.uuid4().hex[:12]}"
        if on_data is not None:
            self._data_handlers[effective_relay_id] = on_data
        if on_exit is not None:
            self._exit_handlers[effective_relay_id] = on_exit
        try:
            res = await self.call(
                "spawn",
                {
                    "command": list(command),
                    "cwd": cwd,
                    "env": dict(env or {}),
                    "relayId": effective_relay_id,
                    **({"metadata": dict(metadata)} if metadata else {}),
                },
            )
            return res
        except Exception:
            self._data_handlers.pop(effective_relay_id, None)
            self._exit_handlers.pop(effective_relay_id, None)
            raise

    async def write(self, relay_id: str, data: str) -> None:
        await self.call("write", {"relayId": relay_id, "data": data})

    async def attach(
        self,
        relay_id: str,
        *,
        after_seq: Optional[int] = None,
        on_data: Optional[DataHandler] = None,
        on_exit: Optional[ExitHandler] = None,
    ) -> List[RelayDataChunk]:
        if on_data is not None:
            self._data_handlers[relay_id] = on_data
        if on_exit is not None:
            self._exit_handlers[relay_id] = on_exit
        cursor = self._last_seq.get(relay_id, 0) if after_seq is None else after_seq
        res = await self.call("attach", {"relayId": relay_id, "afterSeq": cursor})
        chunks: List[RelayDataChunk] = []
        for item in res.get("backlog") or []:
            chunk = RelayDataChunk(
                relay_id=relay_id,
                stream=str(item.get("stream") or "stdout"),
                seq=int(item.get("seq") or 0),
                data=str(item.get("data") or ""),
            )
            self._last_seq[relay_id] = max(self._last_seq.get(relay_id, 0), chunk.seq)
            chunks.append(chunk)
        return chunks

    async def ack(self, relay_id: str, seq: int) -> None:
        await self.call("ack", {"relayId": relay_id, "seq": seq})

    async def kill(self, relay_id: str) -> bool:
        self._data_handlers.pop(relay_id, None)
        self._exit_handlers.pop(relay_id, None)
        res = await self.call("kill", {"relayId": relay_id})
        return bool(res.get("killed"))

    async def _read_loop(self) -> None:
        assert self._reader is not None
        try:
            while True:
                raw = await self._reader.readline()
                if not raw:
                    break
                frame = decode_frame(raw)
                if frame is None:
                    continue
                if frame.get("type") == "event":
                    await self._handle_event(frame)
                    continue
                req_id = frame.get("id")
                fut = self._pending.get(req_id)
                if fut is not None and not fut.done():
                    if frame.get("ok"):
                        fut.set_result(frame.get("result") or {})
                    else:
                        fut.set_exception(RuntimeError(str(frame.get("error") or "eden-agentd error")))
        except asyncio.CancelledError:
            return
        finally:
            writer = self._writer
            self._writer = None
            self._reader = None
            if writer is not None:
                try:
                    writer.close()
                except Exception:
                    pass
            for fut in list(self._pending.values()):
                if not fut.done():
                    fut.set_exception(ConnectionError("Disconnected from eden-agentd"))

    async def _handle_event(self, frame: Dict[str, Any]) -> None:
        event = str(frame.get("event") or "")
        relay_id = str(frame.get("relayId") or "")
        if event == "relayData":
            chunk = RelayDataChunk(
                relay_id=relay_id,
                stream=str(frame.get("stream") or "stdout"),
                seq=int(frame.get("seq") or 0),
                data=str(frame.get("data") or ""),
            )
            self._last_seq[relay_id] = max(self._last_seq.get(relay_id, 0), chunk.seq)
            handler = self._data_handlers.get(relay_id)
            if handler is not None:
                res = handler(chunk)
                if inspect.isawaitable(res):
                    await res
        elif event == "relayExit":
            info = RelayExitInfo(
                relay_id=relay_id,
                returncode=int(frame.get("returncode") or 0),
                last_seq=int(frame.get("lastSeq") or 0),
            )
            handler = self._exit_handlers.get(relay_id)
            if handler is not None:
                res = handler(info)
                if inspect.isawaitable(res):
                    await res
