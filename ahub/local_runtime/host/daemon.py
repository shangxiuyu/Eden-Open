"""Independent process relay daemon (`eden-agentd`, L1).

Inspired by Orca's `provider-relay`:
  - Hosts local CLI / ACP child processes outside the FastAPI backend so backend
    restarts or crashes do NOT kill running agent tasks.
  - Buffers stdout/stderr lines in a bounded ring buffer tagged with monotonic
    `seq` numbers.
  - Reconnecting clients call `attach(relay_id, after_seq=last_seq)` to replay
    every line produced while disconnected, then stream live output.
  - Uses `start_new_session=True` + `os.killpg` so process trees clean up cleanly.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import signal
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Set, Tuple

from .protocol import decode_frame, encode_frame


DEFAULT_MAX_BUFFER_BYTES = 4 * 1024 * 1024  # 4 MiB per relay


@dataclass
class _BufferedEntry:
    seq: int
    stream: str
    data: str
    size_bytes: int


@dataclass
class _ManagedRelay:
    relay_id: str
    command: Tuple[str, ...]
    cwd: str
    proc: asyncio.subprocess.Process
    max_buffer_bytes: int = DEFAULT_MAX_BUFFER_BYTES
    next_seq: int = 1
    acked_seq: int = 0
    buffer: Deque[_BufferedEntry] = field(default_factory=deque)
    buffer_bytes: int = 0
    subscribers: Set[asyncio.StreamWriter] = field(default_factory=set)
    exited: bool = False
    returncode: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def append_output(self, stream: str, data: str) -> _BufferedEntry:
        entry = _BufferedEntry(
            seq=self.next_seq,
            stream=stream,
            data=data,
            size_bytes=len(data.encode("utf-8", errors="replace")),
        )
        self.next_seq += 1
        self.buffer.append(entry)
        self.buffer_bytes += entry.size_bytes
        self._trim()
        return entry

    def ack(self, seq: int) -> None:
        if seq > self.acked_seq:
            self.acked_seq = seq
        while self.buffer and self.buffer[0].seq <= self.acked_seq:
            dropped = self.buffer.popleft()
            self.buffer_bytes = max(0, self.buffer_bytes - dropped.size_bytes)

    def entries_after(self, after_seq: int) -> List[_BufferedEntry]:
        return [e for e in self.buffer if e.seq > after_seq]

    def _trim(self) -> None:
        while self.buffer and self.buffer_bytes > self.max_buffer_bytes:
            dropped = self.buffer.popleft()
            self.buffer_bytes = max(0, self.buffer_bytes - dropped.size_bytes)

    def summary(self) -> Dict[str, Any]:
        return {
            "relayId": self.relay_id,
            "pid": self.proc.pid,
            "command": list(self.command),
            "cwd": self.cwd,
            "alive": not self.exited,
            "returncode": self.returncode,
            "lastSeq": self.next_seq - 1,
            "ackedSeq": self.acked_seq,
            "metadata": dict(self.metadata),
        }


class AgentHostDaemon:
    """Unix-domain-socket JSON-RPC server hosting resilient local agent processes."""

    def __init__(self, socket_path: str | Path, *, max_buffer_bytes: int = DEFAULT_MAX_BUFFER_BYTES) -> None:
        self.socket_path = Path(socket_path)
        self.max_buffer_bytes = max_buffer_bytes
        self._relays: Dict[str, _ManagedRelay] = {}
        self._server: Optional[asyncio.AbstractServer] = None
        self._tasks: Set[asyncio.Task[Any]] = set()
        self._writer_locks: Dict[asyncio.StreamWriter, asyncio.Lock] = {}
        self._instance_id = uuid.uuid4().hex[:12]

    def _lock_for_writer(self, writer: asyncio.StreamWriter) -> asyncio.Lock:
        lock = self._writer_locks.get(writer)
        if lock is None:
            lock = asyncio.Lock()
            self._writer_locks[writer] = lock
        return lock

    async def _write_frame(self, writer: asyncio.StreamWriter, payload: bytes) -> None:
        async with self._lock_for_writer(writer):
            writer.write(payload)
            await writer.drain()

    async def start(self) -> None:
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        if self.socket_path.exists():
            try:
                self.socket_path.unlink()
            except OSError:
                pass
        self._server = await asyncio.start_unix_server(
            self._handle_client,
            path=str(self.socket_path),
            limit=16 * 1024 * 1024,
        )
        try:
            os.chmod(self.socket_path, 0o600)
        except OSError:
            pass

    async def stop(self, *, kill_relays: bool = True) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        if kill_relays:
            for relay_id in list(self._relays.keys()):
                await self._kill_relay(relay_id)
        for task in list(self._tasks):
            task.cancel()
        self._tasks.clear()
        if self.socket_path.exists():
            try:
                self.socket_path.unlink()
            except OSError:
                pass

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                raw = await reader.readline()
                if not raw:
                    break
                frame = decode_frame(raw)
                if frame is None:
                    continue
                req_id = frame.get("id")
                method = str(frame.get("method") or "")
                params = frame.get("params") if isinstance(frame.get("params"), dict) else {}
                try:
                    result = await self._dispatch(method, params, writer)
                    if req_id is not None:
                        await self._write_frame(writer, encode_frame({"id": req_id, "ok": True, "result": result}))
                except Exception as exc:
                    if req_id is not None:
                        await self._write_frame(writer, encode_frame({"id": req_id, "ok": False, "error": str(exc)}))
        except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
            pass
        finally:
            self._writer_locks.pop(writer, None)
            for relay in self._relays.values():
                relay.subscribers.discard(writer)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def _dispatch(
        self, method: str, params: Dict[str, Any], writer: asyncio.StreamWriter
    ) -> Dict[str, Any]:
        if method == "ping":
            return {"pid": os.getpid(), "instanceId": self._instance_id, "relayCount": len(self._relays)}

        if method == "list":
            return {"relays": [r.summary() for r in self._relays.values()]}

        if method == "spawn":
            command = tuple(str(x) for x in (params.get("command") or ()))
            if not command:
                raise ValueError("spawn requires non-empty command")
            cwd = str(params.get("cwd") or os.getcwd())
            env_override = params.get("env") if isinstance(params.get("env"), dict) else {}
            relay_id = str(params.get("relayId") or f"rly_{uuid.uuid4().hex[:12]}")
            existing = self._relays.get(relay_id)
            if existing is not None and not existing.exited:
                raise ValueError(f"Relay `{relay_id}` is already running")
            metadata = params.get("metadata") if isinstance(params.get("metadata"), dict) else {}

            env = dict(os.environ)
            env.update({str(k): str(v) for k, v in env_override.items()})

            proc = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                env=env,
                start_new_session=True,
                limit=16 * 1024 * 1024,
            )
            relay = _ManagedRelay(
                relay_id=relay_id,
                command=command,
                cwd=cwd,
                proc=proc,
                max_buffer_bytes=self.max_buffer_bytes,
                metadata=dict(metadata),
            )
            relay.subscribers.add(writer)
            self._relays[relay_id] = relay
            self._spawn_relay_pumps(relay)
            return relay.summary()

        if method == "write":
            relay = self._require_relay(params.get("relayId"))
            data = str(params.get("data") or "")
            if relay.proc.stdin is None or relay.exited:
                raise RuntimeError(f"Relay `{relay.relay_id}` is not writable")
            relay.proc.stdin.write(data.encode("utf-8"))
            await relay.proc.stdin.drain()
            return {"ok": True}

        if method == "attach":
            relay = self._require_relay(params.get("relayId"))
            after_seq = int(params.get("afterSeq") or 0)
            relay.subscribers.add(writer)
            backlog = [
                {"seq": e.seq, "stream": e.stream, "data": e.data}
                for e in relay.entries_after(after_seq)
            ]
            return {
                "relay": relay.summary(),
                "backlog": backlog,
            }

        if method == "detach":
            relay = self._require_relay(params.get("relayId"))
            relay.subscribers.discard(writer)
            return {"ok": True}

        if method == "ack":
            relay = self._require_relay(params.get("relayId"))
            seq = int(params.get("seq") or 0)
            relay.ack(seq)
            return {"ackedSeq": relay.acked_seq}

        if method == "kill":
            relay_id = str(params.get("relayId") or "")
            killed = await self._kill_relay(relay_id)
            return {"killed": killed}

        raise ValueError(f"Unknown eden-agentd method: {method}")

    def _require_relay(self, relay_id: Any) -> _ManagedRelay:
        rid = str(relay_id or "")
        relay = self._relays.get(rid)
        if relay is None:
            raise KeyError(f"Relay not found: {rid}")
        return relay

    def _spawn_relay_pumps(self, relay: _ManagedRelay) -> None:
        pump_tasks: List[asyncio.Task[None]] = []
        if relay.proc.stdout is not None:
            t_out = asyncio.create_task(self._pump_stream(relay, "stdout", relay.proc.stdout))
            self._tasks.add(t_out)
            t_out.add_done_callback(self._tasks.discard)
            pump_tasks.append(t_out)
        if relay.proc.stderr is not None:
            t_err = asyncio.create_task(self._pump_stream(relay, "stderr", relay.proc.stderr))
            self._tasks.add(t_err)
            t_err.add_done_callback(self._tasks.discard)
            pump_tasks.append(t_err)
        t_wait = asyncio.create_task(self._wait_exit(relay, pump_tasks))
        self._tasks.add(t_wait)
        t_wait.add_done_callback(self._tasks.discard)

    async def _pump_stream(
        self, relay: _ManagedRelay, stream_name: str, reader: asyncio.StreamReader
    ) -> None:
        try:
            while True:
                raw = await reader.readline()
                if not raw:
                    break
                text = raw.decode("utf-8", errors="replace")
                entry = relay.append_output(stream_name, text)
                await self._broadcast(
                    relay,
                    {
                        "type": "event",
                        "event": "relayData",
                        "relayId": relay.relay_id,
                        "stream": entry.stream,
                        "seq": entry.seq,
                        "data": entry.data,
                    },
                )
        except asyncio.CancelledError:
            return

    async def _wait_exit(self, relay: _ManagedRelay, pump_tasks: List[asyncio.Task[None]]) -> None:
        try:
            code = await relay.proc.wait()
            # Ensure stdout/stderr pipes drain completely before broadcasting relayExit.
            if pump_tasks:
                await asyncio.gather(*pump_tasks, return_exceptions=True)
            relay.exited = True
            relay.returncode = code
            await self._broadcast(
                relay,
                {
                    "type": "event",
                    "event": "relayExit",
                    "relayId": relay.relay_id,
                    "returncode": code,
                    "lastSeq": relay.next_seq - 1,
                },
            )
        except asyncio.CancelledError:
            return

    async def _broadcast(self, relay: _ManagedRelay, frame: Dict[str, Any]) -> None:
        raw = encode_frame(frame)
        dead: List[asyncio.StreamWriter] = []
        for sub in list(relay.subscribers):
            try:
                await asyncio.wait_for(self._write_frame(sub, raw), timeout=2.0)
            except Exception:
                dead.append(sub)
        for sub in dead:
            relay.subscribers.discard(sub)

    async def _kill_relay(self, relay_id: str) -> bool:
        relay = self._relays.pop(relay_id, None)
        if relay is None:
            return False
        if not relay.exited and relay.proc.pid:
            try:
                os.killpg(os.getpgid(relay.proc.pid), signal.SIGTERM)
            except Exception:
                try:
                    relay.proc.terminate()
                except Exception:
                    pass
            try:
                await asyncio.wait_for(relay.proc.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                try:
                    os.killpg(os.getpgid(relay.proc.pid), signal.SIGKILL)
                except Exception:
                    try:
                        relay.proc.kill()
                    except Exception:
                        pass
        relay.exited = True
        return True


async def _run_cli(socket_path: str) -> None:
    daemon = AgentHostDaemon(socket_path)
    await daemon.start()
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass
    await stop_event.wait()
    await daemon.stop(kill_relays=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Eden resilient local agent process relay daemon")
    parser.add_argument(
        "--socket",
        default=str(Path.home() / ".eden" / "agentd.sock"),
        help="Unix domain socket path",
    )
    args = parser.parse_args()
    asyncio.run(_run_cli(args.socket))


if __name__ == "__main__":
    main()
