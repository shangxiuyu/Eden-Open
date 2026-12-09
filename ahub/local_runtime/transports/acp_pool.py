"""Shared ACP server pool with single-flight startup, leases, and idle eviction.

Modeled directly on Orca's `AcpSharedServerPool`:
  - Concurrent rooms targeting the same `(runtime_id, command, cwd, account_key)`
    multiplex onto ONE underlying ACP process instead of racing or wasting RAM.
  - Single-flight startup guarantees N simultaneous first-turn calls spawn only
    1 process; failures propagate cleanly and never poison the cache.
  - Reference-counted leases cancel idle timers on reuse and evict idle servers
    after `idle_stop_s`.
  - `retire_runtime()` cleanly evicts stale servers on account/config change.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Mapping, Optional, Tuple


@dataclass(frozen=True)
class AcpPoolKey:
    runtime_id: str
    command: Tuple[str, ...]
    cwd: str
    account_key: str = "default"
    env_hash: str = ""

    @classmethod
    def build(
        cls,
        *,
        runtime_id: str,
        command: Tuple[str, ...],
        cwd: str,
        account_key: str = "default",
        env: Optional[Mapping[str, str]] = None,
    ) -> "AcpPoolKey":
        env_hash = ""
        if env:
            encoded = json.dumps(sorted(env.items()), separators=(",", ":")).encode("utf-8")
            env_hash = hashlib.sha256(encoded).hexdigest()[:16]
        return cls(
            runtime_id=runtime_id,
            command=tuple(command),
            cwd=cwd,
            account_key=account_key or "default",
            env_hash=env_hash,
        )


@dataclass
class PooledAcpServer:
    key: AcpPoolKey
    connection: Any
    close_fn: Callable[[], Awaitable[None]]
    idle_stop_s: float
    lease_count: int = 0
    retired: bool = False
    closed: bool = False
    idle_handle: Optional[asyncio.TimerHandle] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def cancel_idle_timer(self) -> None:
        if self.idle_handle is not None:
            self.idle_handle.cancel()
            self.idle_handle = None


ServerFactory = Callable[[AcpPoolKey], Awaitable[Tuple[Any, Callable[[], Awaitable[None]]]]]


class AcpServerLease:
    """Active handle to a pooled ACP server; must be released when a turn/session ends."""

    def __init__(self, pool: "SharedAcpPool", server: PooledAcpServer) -> None:
        self._pool = pool
        self._server = server
        self._released = False

    @property
    def server(self) -> PooledAcpServer:
        return self._server

    @property
    def connection(self) -> Any:
        return self._server.connection

    @property
    def key(self) -> AcpPoolKey:
        return self._server.key

    async def release(self) -> None:
        if self._released:
            return
        self._released = True
        await self._pool._release_server(self._server)

    async def __aenter__(self) -> "AcpServerLease":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.release()


class SharedAcpPool:
    """Manages pooled ACP server instances across all rooms and agents."""

    def __init__(self, *, default_idle_stop_s: float = 60.0) -> None:
        self._default_idle_stop_s = default_idle_stop_s
        self._servers: Dict[AcpPoolKey, PooledAcpServer] = {}
        self._starting: Dict[AcpPoolKey, asyncio.Future[PooledAcpServer]] = {}
        self._closed = False

    @property
    def active_count(self) -> int:
        return len(self._servers)

    async def acquire(
        self,
        key: AcpPoolKey,
        factory: ServerFactory,
        *,
        idle_stop_s: Optional[float] = None,
    ) -> AcpServerLease:
        if self._closed:
            raise RuntimeError("SharedAcpPool is closed")

        while True:
            existing = self._servers.get(key)
            if existing is not None and not existing.retired:
                existing.cancel_idle_timer()
                existing.lease_count += 1
                return AcpServerLease(self, existing)

            pending = self._starting.get(key)
            if pending is not None:
                server = await asyncio.shield(pending)
                if not server.retired and self._servers.get(key) is server:
                    server.cancel_idle_timer()
                    server.lease_count += 1
                    return AcpServerLease(self, server)
                continue

            loop = asyncio.get_running_loop()
            start_fut: asyncio.Future[PooledAcpServer] = loop.create_future()
            self._starting[key] = start_fut
            try:
                conn, close_fn = await factory(key)
                server = PooledAcpServer(
                    key=key,
                    connection=conn,
                    close_fn=close_fn,
                    idle_stop_s=self._default_idle_stop_s if idle_stop_s is None else idle_stop_s,
                    lease_count=1,
                )
                if self._closed:
                    await self._safe_close(server)
                    raise RuntimeError("SharedAcpPool closed during startup")
                self._servers[key] = server
                if not start_fut.done():
                    start_fut.set_result(server)
                return AcpServerLease(self, server)
            except BaseException as exc:
                if not start_fut.done():
                    start_fut.set_exception(exc)
                    # Prevent "Future exception was never retrieved" when no other waiter exists.
                    start_fut.exception()
                raise
            finally:
                if self._starting.get(key) is start_fut:
                    self._starting.pop(key, None)

    async def _release_server(self, server: PooledAcpServer) -> None:
        server.lease_count = max(0, server.lease_count - 1)
        if server.lease_count > 0:
            return
        if server.retired or self._closed:
            await self._evict_and_close(server)
            return
        if server.idle_stop_s <= 0:
            await self._evict_and_close(server)
            return
        loop = asyncio.get_running_loop()
        server.cancel_idle_timer()
        server.idle_handle = loop.call_later(
            server.idle_stop_s,
            lambda s=server: asyncio.create_task(self._on_idle_timeout(s)),
        )

    async def _on_idle_timeout(self, server: PooledAcpServer) -> None:
        server.idle_handle = None
        if server.lease_count == 0 and self._servers.get(server.key) is server:
            await self._evict_and_close(server)

    async def retire_key(self, key: AcpPoolKey) -> None:
        server = self._servers.pop(key, None)
        if server is None:
            return
        server.retired = True
        server.cancel_idle_timer()
        if server.lease_count == 0:
            await self._safe_close(server)

    async def retire_runtime(self, runtime_id: str) -> int:
        targets = [k for k in list(self._servers.keys()) if k.runtime_id == runtime_id]
        for key in targets:
            await self.retire_key(key)
        return len(targets)

    async def close_all(self) -> None:
        self._closed = True
        servers = list(self._servers.values())
        self._servers.clear()
        for server in servers:
            server.retired = True
            server.cancel_idle_timer()
            await self._safe_close(server)

    async def _evict_and_close(self, server: PooledAcpServer) -> None:
        if self._servers.get(server.key) is server:
            self._servers.pop(server.key, None)
        server.retired = True
        server.cancel_idle_timer()
        await self._safe_close(server)

    @staticmethod
    async def _safe_close(server: PooledAcpServer) -> None:
        if server.closed:
            return
        server.closed = True
        try:
            await server.close_fn()
        except Exception:
            pass


_GLOBAL_ACP_POOL = SharedAcpPool()


def get_shared_acp_pool() -> SharedAcpPool:
    return _GLOBAL_ACP_POOL
