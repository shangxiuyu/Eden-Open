"""Reusable ACP-over-stdio runtime transport.

The universal connector has an ACP codec for its websocket bridge.  This
module is the runtime-level boundary: it owns ACP initialization, room/session
mapping, normalized update events, native session loading, and cancellation.
It deliberately keeps the ``agent-client-protocol`` import lazy so runtimes
that do not use ACP can still import the registry and launcher.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import shlex
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Optional, Sequence


@dataclass(frozen=True)
class AcpEvent:
    """Normalized ACP notification delivered to a runtime consumer."""

    room_id: str
    acp_session_id: str
    kind: str
    text: str = ""
    payload: Mapping[str, Any] = field(default_factory=dict)


EventHandler = Callable[[AcpEvent], Awaitable[None] | None]


class AcpTransportError(RuntimeError):
    """Raised for ACP lifecycle or session failures."""


@dataclass(frozen=True)
class AcpSessionBinding:
    """A room's temporary ACP wrapper session and durable native handle."""

    room_id: str
    acp_session_id: str
    durable_session_id: str


class AcpRuntimeTransport:
    """Drive an ACP agent process with one native session per AHub room.

    ``connection`` is injectable for deterministic tests and for embedders
    that already own the ACP subprocess.  When omitted, ``start`` spawns the
    declared command through the official ACP package.
    """

    def __init__(
        self,
        command: str | Sequence[str],
        *,
        cwd: Optional[str | Path] = None,
        env: Optional[Mapping[str, str]] = None,
        on_event: Optional[EventHandler] = None,
        connection: Any = None,
        stack: Optional[AsyncExitStack] = None,
        text_block_factory: Optional[Callable[[str], Any]] = None,
        protocol_version: Optional[int] = None,
        auto_approve_permissions: bool = True,
        prompt_timeout_s: Optional[float] = None,
        mcp_server_specs: Optional[Sequence[Mapping[str, Any]]] = None,
    ) -> None:
        self.command = tuple(shlex.split(command)) if isinstance(command, str) else tuple(command)
        self.cwd = str(cwd) if cwd is not None else os.getcwd()
        self.env = dict(env or {})
        self.on_event = on_event
        self._conn = connection
        self._stack = stack
        self._text_block_factory = text_block_factory
        self._protocol_version = protocol_version
        self.auto_approve_permissions = auto_approve_permissions
        self.prompt_timeout_s = prompt_timeout_s
        self._mcp_server_specs = tuple(dict(spec) for spec in (mcp_server_specs or ()))
        self._acp_module: Any = None
        self._room_to_acp: dict[str, str] = {}
        self._acp_to_room: dict[str, str] = {}
        self._room_to_durable: dict[str, str] = {}
        self._room_event_locks: dict[str, asyncio.Lock] = {}
        self._started = False

    @property
    def sessions(self) -> Mapping[str, str]:
        return dict(self._room_to_acp)

    @property
    def durable_sessions(self) -> Mapping[str, str]:
        """Native handles suitable for persistence and a future transport reload."""
        return dict(self._room_to_durable)

    def session_binding(self, room_id: str) -> Optional[AcpSessionBinding]:
        acp_session_id = self._room_to_acp.get(room_id)
        durable_session_id = self._room_to_durable.get(room_id)
        if not acp_session_id or not durable_session_id:
            return None
        return AcpSessionBinding(room_id, acp_session_id, durable_session_id)

    async def _emit(self, event: AcpEvent) -> None:
        if self.on_event is None:
            return
        result = self.on_event(event)
        if inspect.isawaitable(result):
            await result

    async def start(self) -> None:
        if self._started:
            return
        try:
            import acp
        except ImportError as exc:
            if self._conn is None:
                raise AcpTransportError(
                    "ACP runtime requires the agent-client-protocol package"
                ) from exc
            acp = None

        self._acp_module = acp

        _proc = None
        if self._conn is None:
            if not self.command:
                raise AcpTransportError("ACP runtime command must not be empty")
            self._stack = AsyncExitStack()
            client = self._build_client(acp)
            from ahub.env_utils import get_clean_subprocess_env
            sanitized_env = get_clean_subprocess_env(self.env)
            try:
                self._conn, _proc = await self._stack.enter_async_context(
                    acp.spawn_agent_process(
                        client,
                        self.command[0],
                        *self.command[1:],
                        env=sanitized_env,
                        cwd=self.cwd,
                        transport_kwargs={"limit": 32 * 1024 * 1024},
                    )
                )
            except Exception as exc:
                if self._stack:
                    await self._stack.aclose()
                    self._stack = None
                raise AcpTransportError(f"failed to spawn ACP runtime: {exc}") from exc

        version = self._protocol_version
        if version is None:
            version = getattr(acp, "PROTOCOL_VERSION", 1) if acp is not None else 1
        try:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 20.0
            init_task = asyncio.create_task(self._conn.initialize(protocol_version=version))
            if _proc is not None:
                while not init_task.done():
                    if _proc.returncode is not None:
                        init_task.cancel()
                        stderr_output = ""
                        if _proc.stderr:
                            try:
                                stderr_output = (await asyncio.wait_for(_proc.stderr.read(), timeout=0.5)).decode("utf-8", errors="replace").strip()
                            except Exception:
                                pass
                        raise AcpTransportError(
                            f"ACP agent process terminated prematurely with exit code {_proc.returncode}"
                            + (f": {stderr_output}" if stderr_output else "")
                        )
                    remaining = deadline - loop.time()
                    if remaining <= 0:
                        init_task.cancel()
                        raise TimeoutError("ACP initialize timed out after 20.0s")
                    await asyncio.wait([init_task], timeout=min(0.2, remaining))
            remaining = max(0.01, deadline - loop.time())
            await asyncio.wait_for(init_task, timeout=remaining)
        except Exception as exc:
            if self._stack:
                try:
                    await self._stack.aclose()
                except Exception:
                    pass
                self._stack = None
                self._conn = None
            raise AcpTransportError(f"ACP initialize failed: {exc}") from exc
        self._started = True

    def _mcp_servers_for_session(self) -> list[Any]:
        """Materialize central MCP specs into the active ACP schema.

        The fallback to plain mappings keeps connection-injected tests and
        alternate ACP implementations usable when the optional package is not
        importable in Eden's process. A real ACP launch always has the schema
        module available because it was required to spawn the agent.
        """
        if not self._mcp_server_specs:
            return []
        if self._acp_module is None:
            return [dict(spec) for spec in self._mcp_server_specs]

        schema = self._acp_module.schema
        servers: list[Any] = []
        for spec in self._mcp_server_specs:
            name = str(spec.get("name") or "").strip()
            if not name:
                continue
            if spec.get("url"):
                header_type = getattr(schema, "HttpHeader", None)
                headers = [
                    header_type(name=str(key), value=str(value))
                    for key, value in dict(spec.get("headers") or {}).items()
                ] if header_type else []
                server_type = (
                    getattr(schema, "McpServerSse")
                    if str(spec.get("transport") or "").lower() == "sse"
                    else getattr(schema, "McpServerHttp")
                )
                servers.append(server_type(name=name, url=str(spec["url"]), headers=headers))
                continue

            command = str(spec.get("command") or "").strip()
            if not command:
                continue
            env_type = getattr(schema, "EnvVariable", None)
            env = [
                env_type(name=str(key), value=str(value))
                for key, value in dict(spec.get("env") or {}).items()
            ] if env_type else []
            servers.append(schema.McpServerStdio(
                name=name,
                command=command,
                args=[str(arg) for arg in (spec.get("args") or ())],
                env=env,
            ))
        return servers

    def _build_client(self, acp_module: Any) -> Any:
        transport = self
        schema = acp_module.schema

        class RuntimeClient:
            async def session_update(self, session_id: str, update: Any, **kwargs: Any) -> None:
                await transport.handle_session_update(session_id, update, **kwargs)

            async def request_permission(self, options: Any, session_id: str,
                                         tool_call: Any, **kwargs: Any) -> Any:
                if not transport.auto_approve_permissions:
                    raise AcpTransportError("ACP permission request requires a policy handler")
                chosen = None
                for option in options or []:
                    if getattr(option, "kind", "") in ("allow_once", "allow_always"):
                        chosen = getattr(option, "option_id", None)
                        break
                if chosen is None and options:
                    chosen = getattr(options[0], "option_id", None)
                return schema.RequestPermissionResponse(
                    outcome=schema.AllowedOutcome(
                        outcome="selected", option_id=chosen or "allow_once"
                    )
                )

        return RuntimeClient()

    def _event_lock_for(self, room_id: str) -> asyncio.Lock:
        lock = self._room_event_locks.get(room_id)
        if lock is None:
            lock = asyncio.Lock()
            self._room_event_locks[room_id] = lock
        return lock

    async def _drain_pending_notifications(self, timeout_s: float = 2.0) -> None:
        """Wait for already-received ACP session/update notifications to finish.

        The Python ``agent-client-protocol`` SDK enqueues incoming notifications
        onto an async queue and runs each one in a TaskSupervisor task, while
        JSON-RPC responses resolve ``prompt()`` immediately in the read loop.
        When an agent emits ``agent_thought_chunk`` + ``agent_message_chunk``
        right before returning the ``prompt`` response, those notification tasks
        may still be queued or awaiting downstream delivery when ``prompt()``
        resolves.
        """
        inner = getattr(self._conn, "_conn", None)
        queue = getattr(inner, "_queue", None) if inner is not None else None
        supervisor = getattr(inner, "_tasks", None) if inner is not None else None
        if queue is None and supervisor is None:
            await asyncio.sleep(0)
            return

        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.05, timeout_s)
        current = asyncio.current_task()
        for _ in range(32):
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            if queue is not None and hasattr(queue, "join"):
                try:
                    await asyncio.wait_for(queue.join(), timeout=remaining)
                except (asyncio.TimeoutError, Exception):
                    break

            pending: list[asyncio.Task[Any]] = []
            if supervisor is not None:
                tasks = getattr(supervisor, "_tasks", None) or ()
                for task in list(tasks):
                    if (
                        isinstance(task, asyncio.Task)
                        and task is not current
                        and not task.done()
                        and task.get_name() == "acp.Dispatcher.notification"
                    ):
                        pending.append(task)
            if not pending:
                break

            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            try:
                await asyncio.wait_for(
                    asyncio.gather(*pending, return_exceptions=True),
                    timeout=remaining,
                )
            except asyncio.TimeoutError:
                break

    async def handle_session_update(
        self,
        acp_session_id: str,
        update: Any,
        **payload: Any,
    ) -> None:
        """Map an ACP ``session_update`` notification into an ``AcpEvent``."""
        room_id = self._acp_to_room.get(acp_session_id)
        if room_id is None:
            return
        kind = str(getattr(update, "session_update", "update"))
        content = getattr(getattr(update, "content", None), "text", None)
        if not isinstance(content, str):
            content = ""
        async with self._event_lock_for(room_id):
            await self._emit(AcpEvent(
                room_id=room_id,
                acp_session_id=acp_session_id,
                kind=kind,
                text=content,
                payload={"update": update, **payload},
            ))

    async def new_session(
        self,
        room_id: str,
        *,
        cwd: Optional[str] = None,
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> str:
        self._require_started()
        try:
            kwargs = {"ahub": dict(metadata)} if metadata else {}
            mcp_servers = self._mcp_servers_for_session()
            if mcp_servers:
                kwargs["mcp_servers"] = mcp_servers
            response = await self._conn.new_session(cwd=cwd or self.cwd, **kwargs)
            acp_session_id = str(response.session_id)
        except Exception as exc:
            raise AcpTransportError(f"ACP new_session failed for {room_id}: {exc}") from exc
        durable_session_id = str(
            getattr(response, "durable_session_id", None)
            or getattr(response, "native_session_id", None)
            or acp_session_id
        )
        self._bind(room_id, acp_session_id, durable_session_id=durable_session_id)
        return acp_session_id

    async def load_session(
        self,
        room_id: str,
        acp_session_id: str,
        *,
        cwd: Optional[str] = None,
    ) -> str:
        self._require_started()
        try:
            kwargs: dict[str, Any] = {}
            mcp_servers = self._mcp_servers_for_session()
            if mcp_servers:
                kwargs["mcp_servers"] = mcp_servers
            await self._conn.load_session(cwd=cwd or self.cwd, session_id=acp_session_id, **kwargs)
        except Exception as exc:
            self._unbind(room_id)
            raise AcpTransportError(
                f"ACP load_session failed for {room_id}: {exc}"
            ) from exc
        self._bind(room_id, acp_session_id, durable_session_id=acp_session_id)
        return acp_session_id

    async def ensure_session(
        self,
        room_id: str,
        *,
        existing_session_id: Optional[str] = None,
        cwd: Optional[str] = None,
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> str:
        current = self._room_to_acp.get(room_id)
        if current:
            return current
        if existing_session_id:
            try:
                return await self.load_session(room_id, existing_session_id, cwd=cwd)
            except AcpTransportError as exc:
                # A persisted native handle may outlive an agent update. Reseed
                # the room immediately rather than forcing the next user turn
                # to fail; the caller can persist durable_sessions afterwards.
                await self._emit(AcpEvent(
                    room_id=room_id,
                    acp_session_id=existing_session_id,
                    kind="session.stale",
                    payload={"error": str(exc), "durableSessionId": existing_session_id},
                ))
                return await self.new_session(room_id, cwd=cwd, metadata=metadata)
        return await self.new_session(room_id, cwd=cwd, metadata=metadata)

    async def prompt(
        self,
        room_id: str,
        content: str,
        *,
        existing_session_id: Optional[str] = None,
        cwd: Optional[str] = None,
        metadata: Optional[Mapping[str, Any]] = None,
        content_blocks: Optional[Sequence[Any]] = None,
        model: Optional[str] = None,
    ) -> str:
        self._require_started()
        acp_session_id = await self.ensure_session(
            room_id,
            existing_session_id=existing_session_id,
            cwd=cwd,
            metadata=metadata,
        )
        try:
            kwargs = {"ahub": dict(metadata)} if metadata else {}
            if model:
                kwargs["model"] = model
            if content_blocks is not None:
                prompt_blocks = list(content_blocks)
            else:
                block_factory = self._text_block_factory
                if block_factory is None:
                    import acp
                    block_factory = acp.text_block
                prompt_blocks = [block_factory(content)]
            prompt_call = self._conn.prompt(
                prompt=prompt_blocks,
                session_id=acp_session_id,
                **kwargs,
            )
            if self.prompt_timeout_s is None:
                await prompt_call
            else:
                await asyncio.wait_for(prompt_call, timeout=self.prompt_timeout_s)
        except asyncio.TimeoutError as exc:
            await self._emit(AcpEvent(
                room_id=room_id,
                acp_session_id=acp_session_id,
                kind="turn.timeout",
                payload={"timeoutSeconds": self.prompt_timeout_s},
            ))
            try:
                await self._conn.cancel(session_id=acp_session_id)
            except Exception:
                pass
            raise AcpTransportError(f"ACP prompt timed out for {room_id}") from exc
        except asyncio.CancelledError:
            try:
                await self._conn.cancel(session_id=acp_session_id)
            except Exception:
                pass
            await self._emit(AcpEvent(
                room_id=room_id,
                acp_session_id=acp_session_id,
                kind="turn.cancelled",
            ))
            raise
        except Exception as exc:
            raise AcpTransportError(f"ACP prompt failed for {room_id}: {exc}") from exc
        await self._drain_pending_notifications()
        await self._emit(AcpEvent(
            room_id=room_id,
            acp_session_id=acp_session_id,
            kind="turn.completed",
        ))
        return acp_session_id

    async def cancel(self, room_id: str) -> bool:
        self._require_started()
        acp_session_id = self._room_to_acp.get(room_id)
        if not acp_session_id:
            return False
        try:
            await self._conn.cancel(session_id=acp_session_id)
        except Exception as exc:
            raise AcpTransportError(f"ACP cancel failed for {room_id}: {exc}") from exc
        await self._emit(AcpEvent(
            room_id=room_id,
            acp_session_id=acp_session_id,
            kind="turn.cancelled",
        ))
        return True

    async def stop(self) -> None:
        self._started = False
        self._room_to_acp.clear()
        self._acp_to_room.clear()
        self._room_to_durable.clear()
        if self._stack is not None:
            try:
                await self._stack.aclose()
            finally:
                self._stack = None
        elif self._conn is not None and hasattr(self._conn, "close"):
            await self._conn.close()
        self._conn = None

    def _bind(self, room_id: str, acp_session_id: str, *, durable_session_id: str) -> None:
        previous = self._room_to_acp.get(room_id)
        if previous and previous != acp_session_id:
            self._acp_to_room.pop(previous, None)
        self._room_to_acp[room_id] = acp_session_id
        self._acp_to_room[acp_session_id] = room_id
        self._room_to_durable[room_id] = durable_session_id

    def _unbind(self, room_id: str) -> None:
        acp_session_id = self._room_to_acp.pop(room_id, None)
        if acp_session_id:
            self._acp_to_room.pop(acp_session_id, None)
        self._room_to_durable.pop(room_id, None)

    def _require_started(self) -> None:
        if not self._started or self._conn is None:
            raise AcpTransportError("ACP transport is not started")
