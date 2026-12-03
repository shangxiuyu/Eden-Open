"""Open Design-inspired runtime services.

This module deliberately has no dependency on Agent, Room, or FastAPI. It is a
small compatibility boundary that can be adopted by existing adapters first and
become the common execution engine as they migrate.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Optional

from .cli_resolver import CliResolution, gui_safe_env
from .cli_runtime_registry import CliRuntimeDef, LaunchContext, LaunchDescriptor
from .line_stream import LineReader


ParserFactory = Callable[..., Any]


class ParserRegistry:
    """Maps declarative parser IDs to codec factories."""

    def __init__(self) -> None:
        self._factories: dict[str, ParserFactory] = {}

    def register(self, parser_id: str, factory: ParserFactory) -> None:
        key = str(parser_id or "").strip()
        if not key:
            raise ValueError("parser id must be non-empty")
        if key in self._factories:
            raise ValueError(f"Duplicate CLI parser id: {key}")
        self._factories[key] = factory

    def get(self, parser_id: str) -> ParserFactory:
        try:
            return self._factories[parser_id]
        except KeyError as exc:
            raise KeyError(f"Unknown CLI parser: {parser_id}") from exc

    def has(self, parser_id: str) -> bool:
        return parser_id in self._factories


def builtin_parser_registry() -> ParserRegistry:
    """Expose existing parser-only codecs through runtime parser IDs.

    Runtime-specific adapters may register richer parsers during their migration;
    these registrations cover the codecs already shared by the CLI family.
    Imports remain lazy so registry discovery has no codec/Agent side effects.
    """
    from .cli_codecs import CodexEventCodec, GrokStreamCodec, JsonContentCodec, KimiStreamCodec, RawStreamCodec
    from .runtime_parsers import AcpEventParser, ClaudeJsonlParser, OpenCodeSseParser

    registry = ParserRegistry()
    registry.register("codex", CodexEventCodec)
    registry.register("kimi", KimiStreamCodec)
    registry.register("grok", GrokStreamCodec)
    registry.register("json-content", JsonContentCodec)
    registry.register("plain", RawStreamCodec)
    registry.register("claude", ClaudeJsonlParser)
    registry.register("opencode", OpenCodeSseParser)
    registry.register("acp", AcpEventParser)
    return registry


@dataclass(frozen=True)
class PreparedRuntimeLaunch:
    definition: CliRuntimeDef
    resolution: CliResolution
    descriptor: LaunchDescriptor
    env: Mapping[str, str]
    cwd: Optional[str]

    @property
    def parser_id(self) -> str:
        return self.definition.event_parser or self.definition.stream_format


class RuntimeLaunchError(RuntimeError):
    """Raised when a runtime cannot be prepared or spawned."""


@dataclass(frozen=True)
class RuntimeRunResult:
    """Outcome from the shared one-shot CLI process boundary."""

    process: asyncio.subprocess.Process
    returncode: int
    timed_out: bool = False
    cancelled: bool = False
    idle_finalized: bool = False
    # The stdout reader finished before the process did. The turn is over either
    # way: there is nothing left to read, and whatever the parser hit (if
    # anything) is in ``parser_error``.
    reader_ended: bool = False
    parser_error: Optional[BaseException] = None
    stderr_error: Optional[BaseException] = None


class RuntimeLauncher:
    """Prepare and spawn a runtime using the same resolver as detection."""

    def prepare(
        self,
        definition: CliRuntimeDef,
        context: LaunchContext,
        *,
        configured_path: Optional[str] = None,
        env: Optional[Mapping[str, str]] = None,
    ) -> PreparedRuntimeLaunch:
        resolution = definition.resolve(configured_path)
        if not resolution.path:
            checked = ", ".join(resolution.checked[-5:]) or "no candidates"
            raise RuntimeLaunchError(
                f"{definition.display_name} is not installed; checked {checked}"
            )
        safe_cwd = context.cwd
        if not safe_cwd or not os.path.isdir(safe_cwd):
            from ahub.workspace import get_default_workspace_dir
            safe_cwd = get_default_workspace_dir()
        launch_context = LaunchContext(
            binary=resolution.path,
            prompt=context.prompt,
            session_id=context.session_id,
            model=context.model,
            cwd=safe_cwd,
            extra_args=context.extra_args,
        )
        launch_env = gui_safe_env(dict(env or os.environ))
        descriptor = definition.prepare(launch_context, env=launch_env)
        return PreparedRuntimeLaunch(
            definition=definition,
            resolution=resolution,
            descriptor=descriptor,
            env=launch_env,
            cwd=safe_cwd,
        )

    async def spawn(
        self,
        prepared: PreparedRuntimeLaunch,
        *,
        stdin: bool = True,
    ) -> asyncio.subprocess.Process:
        safe_cwd = prepared.cwd
        if not safe_cwd or not os.path.isdir(safe_cwd):
            from ahub.workspace import get_default_workspace_dir
            safe_cwd = get_default_workspace_dir()
        kwargs: dict[str, Any] = {
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
            "cwd": safe_cwd,
            "env": dict(prepared.env),
        }
        if os.name != "nt":
            # One command invocation may start helpers. Keep it in a dedicated
            # process group so cancellation cannot leak children into the next
            # room turn.
            kwargs["start_new_session"] = True
        if stdin:
            kwargs["stdin"] = asyncio.subprocess.PIPE
        try:
            return await asyncio.create_subprocess_exec(*prepared.descriptor.argv, **kwargs)
        except OSError as exc:
            raise RuntimeLaunchError(
                f"Failed to launch {prepared.definition.display_name} at "
                f"{prepared.resolution.path}: {exc}"
            ) from exc

    def prepare_acp_transport(
        self,
        definition: CliRuntimeDef,
        context: LaunchContext,
        *,
        configured_path: Optional[str] = None,
        env: Optional[Mapping[str, str]] = None,
        agent_name: Optional[str] = None,
    ):
        """Build the ACP transport from the same runtime resolution policy."""
        if not definition.acp.enabled:
            raise RuntimeLaunchError(f"{definition.display_name} does not declare ACP support")
        prepared = self.prepare(
            definition,
            context,
            configured_path=configured_path,
            env=env,
        )
        from .acp_runtime import AcpRuntimeTransport

        mcp_server_specs = ()
        if definition.mcp_policy.mode == "project":
            from .mcp_registry import get_mcp_registry
            mcp_server_specs = get_mcp_registry().acp_session_specs(agent_name)

        extra_args = list(context.extra_args)
        if "--accept-hooks" in extra_args:
            extra_args = [arg for arg in extra_args if arg != "--accept-hooks"]
            if prepared.env is not None:
                prepared.env["HERMES_ACCEPT_HOOKS"] = "1"

        if definition.id == "workbuddy":
            from .workbuddy_runtime import build_workbuddy_acp_launch

            launch = build_workbuddy_acp_launch(
                configured_path=prepared.resolution.path,
                env=prepared.env,
                extra_args=extra_args,
            )
            return AcpRuntimeTransport(
                launch.command,
                cwd=prepared.cwd,
                env=launch.env,
                auto_approve_permissions=definition.acp.auto_approve_permissions,
                mcp_server_specs=mcp_server_specs,
            )

        if definition.id == "deepseek-harness":
            from .deepseek_harness_runtime import build_dsh_acp_launch

            launch = build_dsh_acp_launch(
                configured_path=prepared.resolution.path,
                env=prepared.env,
                extra_args=extra_args,
            )
            return AcpRuntimeTransport(
                launch.command,
                cwd=prepared.cwd,
                env=launch.env,
                auto_approve_permissions=definition.acp.auto_approve_permissions,
                mcp_server_specs=mcp_server_specs,
            )

        if definition.id == "antigravity":
            from .antigravity_runtime import build_antigravity_acp_launch

            launch = build_antigravity_acp_launch(
                configured_path=prepared.resolution.path,
                env=prepared.env,
                extra_args=extra_args,
            )
            return AcpRuntimeTransport(
                launch.command,
                cwd=prepared.cwd,
                env=launch.env,
                auto_approve_permissions=definition.acp.auto_approve_permissions,
                mcp_server_specs=mcp_server_specs,
            )

        acp_bin = None
        if definition.id == "hermes":
            hermes_path = Path(prepared.resolution.path) if prepared.resolution.path else None
            is_canonical_hermes = hermes_path and hermes_path.name.lower() in ("hermes", "hermes.exe")
            if not is_canonical_hermes:
                if hermes_path:
                    candidate = hermes_path.parent / ("hermes-acp.exe" if sys.platform.startswith("win") else "hermes-acp")
                    if candidate.is_file():
                        acp_bin = str(candidate)
                if not acp_bin and shutil.which("hermes-acp"):
                    acp_bin = shutil.which("hermes-acp")

        if acp_bin:
            command = (
                acp_bin,
                *extra_args,
            )
        else:
            command = (
                prepared.resolution.path,
                *definition.acp.launch_args,
                *extra_args,
            )
        return AcpRuntimeTransport(
            command,
            cwd=prepared.cwd,
            env=prepared.env,
            auto_approve_permissions=definition.acp.auto_approve_permissions,
            mcp_server_specs=mcp_server_specs,
        )

    @staticmethod
    async def deliver_prompt(
        process: asyncio.subprocess.Process,
        prompt: str,
        mode: str,
        *,
        encode: Optional[Callable[[str], str]] = None,
    ) -> None:
        if process.stdin is None:
            return
        if mode in {"stdin", "jsonl"}:
            # Runtime CLIs do not share a universal JSONL envelope. Claude,
            # ACP shims, and bridge CLIs each define their own payload shape,
            # so callers must supply an encoder when structured stdin is
            # required. The legacy Eden JSONL mode currently writes raw text.
            payload = encode(prompt) if encode else prompt
            process.stdin.write((payload + "\n").encode("utf-8"))
            await process.stdin.drain()
        try:
            process.stdin.close()
            await process.stdin.wait_closed()
        except (BrokenPipeError, ConnectionError):
            pass


class RuntimeRunner:
    """Own the generic launch/read/drain/timeout/cancel lifecycle once.

    Parser and product callbacks remain injected so this module stays independent
    of Agent, Room and WebSocket code. Protocol adapters therefore contribute a
    parser/transport, not another subprocess loop.
    """

    def __init__(self, launcher: Optional[RuntimeLauncher] = None) -> None:
        self.launcher = launcher or RuntimeLauncher()

    @staticmethod
    async def stop_process(process: asyncio.subprocess.Process, *, grace_s: float = 2.0) -> None:
        if process.returncode is not None:
            return
        try:
            if os.name != "nt" and getattr(process, "pid", None):
                os.killpg(process.pid, signal.SIGTERM)
            else:
                process.terminate()
        except (ProcessLookupError, PermissionError, OSError):
            try:
                process.terminate()
            except (ProcessLookupError, OSError):
                pass
        try:
            await asyncio.wait_for(process.wait(), timeout=grace_s)
            return
        except (asyncio.TimeoutError, OSError):
            pass
        try:
            if os.name != "nt" and getattr(process, "pid", None):
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
        except (ProcessLookupError, PermissionError, OSError):
            try:
                process.kill()
            except (ProcessLookupError, OSError):
                pass
        try:
            await process.wait()
        except OSError:
            pass

    async def run(
        self,
        prepared: PreparedRuntimeLaunch,
        *,
        parser: Any,
        emit_event: Callable[[Any], Awaitable[None]],
        deliver_prompt: Callable[[asyncio.subprocess.Process], Awaitable[None]],
        on_stderr: Optional[Callable[[str], None]] = None,
        stdin: bool = True,
        timeout_s: Optional[float] = None,
        can_finalize: Optional[Callable[[float], bool]] = None,
        poll_interval_s: float = 0.5,
    ) -> RuntimeRunResult:
        """Run one turn up to its end.

        Process exit is one way a turn ends, not the only one: a CLI is free to
        finish its answer and keep running. ``can_finalize`` is therefore asked
        on every poll tick, with the seconds elapsed since the parser last
        produced an event, and a True answer ends the turn and stops the
        process. ``timeout_s`` remains the backstop for a turn that never
        resolves either way.
        """
        process = await self.launcher.spawn(prepared, stdin=stdin)

        async def drain_stderr() -> None:
            if process.stderr is None:
                return
            reader = LineReader(process.stderr)
            while True:
                line = await reader.readline()
                if not line:
                    return
                text = line.decode(errors="replace").strip()
                if text and on_stderr:
                    on_stderr(text)

        last_activity = time.monotonic()

        async def tracked_emit(event: Any) -> None:
            nonlocal last_activity
            last_activity = time.monotonic()
            await emit_event(event)

        stdout_task = asyncio.create_task(parser.consume(process.stdout, tracked_emit))
        stderr_task = asyncio.create_task(drain_stderr())
        timed_out = False
        idle_finalized = False
        reader_ended = False
        try:
            await deliver_prompt(process)
            last_activity = time.monotonic()
            deadline = None if timeout_s is None else time.monotonic() + timeout_s
            while process.returncode is None:
                if stdout_task.done():
                    # The reader stopped -- either stdout reached EOF, or the
                    # parser died on something it could not parse. Nothing will
                    # drain stdout again, so a child still writing blocks
                    # forever on a full pipe. End the turn here rather than
                    # waiting out ``timeout_s`` for output that cannot arrive.
                    reader_ended = True
                    break
                now = time.monotonic()
                if deadline is not None and now >= deadline:
                    timed_out = True
                    break
                if can_finalize is not None and can_finalize(now - last_activity):
                    idle_finalized = True
                    break
                wait_s = poll_interval_s
                if deadline is not None:
                    wait_s = max(0.01, min(wait_s, deadline - now))
                try:
                    await asyncio.wait_for(process.wait(), timeout=wait_s)
                except asyncio.TimeoutError:
                    pass
        except asyncio.TimeoutError:
            timed_out = True
            await self.stop_process(process)
        except asyncio.CancelledError:
            await self.stop_process(process)
            stdout_task.cancel()
            stderr_task.cancel()
            await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
            raise

        if timed_out or idle_finalized:
            await self.stop_process(process)
        elif reader_ended and process.returncode is None:
            # End of stdout and the child-watcher have no ordering guarantee: the
            # reader can finish a hair before the exit is recorded. Give the
            # process its chance to leave on its own terms first -- signalling a
            # CLI that was exiting cleanly would turn exit 0 into SIGTERM and, for
            # a runtime that requires a zero return code, fail a turn that
            # actually succeeded.
            try:
                await asyncio.wait_for(process.wait(), timeout=0.25)
            except asyncio.TimeoutError:
                await self.stop_process(process)

        parser_result, stderr_result = await asyncio.gather(
            stdout_task, stderr_task, return_exceptions=True
        )
        return RuntimeRunResult(
            process=process,
            returncode=process.returncode if process.returncode is not None else -1,
            timed_out=timed_out,
            idle_finalized=idle_finalized,
            reader_ended=reader_ended,
            parser_error=parser_result if isinstance(parser_result, BaseException) else None,
            stderr_error=stderr_result if isinstance(stderr_result, BaseException) else None,
        )


@dataclass(frozen=True)
class ManagedRuntimeStartResult:
    """Result of starting a long-lived runtime transport."""

    process: asyncio.subprocess.Process
    command: str
    early_exit_stderr: str = ""

    @property
    def exited_early(self) -> bool:
        return self.process.returncode is not None


class ManagedRuntimeTransport:
    """Own the process lifecycle for a long-lived local CLI server.

    OpenCode-compatible runtimes communicate over HTTP/SSE after the server is
    running, so they cannot use :class:`RuntimeRunner`'s one-shot turn loop.
    They still share the same resolution, process-group and shutdown boundary.
    The adapter supplies HTTP protocol behavior and, when needed, a listener
    cleanup callback for CLIs which detach their own server process.
    """

    def __init__(
        self,
        launcher: Optional[RuntimeLauncher] = None,
        *,
        stop_listener: Optional[Callable[[], Awaitable[None]]] = None,
    ) -> None:
        self.launcher = launcher or RuntimeLauncher()
        self.stop_listener = stop_listener
        self.process: Optional[asyncio.subprocess.Process] = None

    async def start(
        self,
        *,
        prepared: Optional[PreparedRuntimeLaunch] = None,
        legacy_shell_command: Optional[str] = None,
        env: Optional[Mapping[str, str]] = None,
        cwd: Optional[str] = None,
        startup_delay_s: float = 0.0,
    ) -> ManagedRuntimeStartResult:
        """Start exactly one managed server and report an immediate failure.

        ``legacy_shell_command`` exists only for pre-existing user-configured
        commands. Registered runtimes must use ``prepared`` so executable
        resolution and argv construction remain declarative.
        """
        if bool(prepared) == bool(legacy_shell_command):
            raise ValueError("provide exactly one managed runtime launch mode")
        if prepared is not None:
            process = await self.launcher.spawn(prepared, stdin=False)
            command = " ".join(prepared.descriptor.argv)
        else:
            kwargs: dict[str, Any] = {
                "stdout": asyncio.subprocess.PIPE,
                "stderr": asyncio.subprocess.PIPE,
                "cwd": cwd,
                "env": dict(env or os.environ),
            }
            if os.name != "nt":
                kwargs["start_new_session"] = True
            process = await asyncio.create_subprocess_shell(legacy_shell_command or "", **kwargs)
            command = legacy_shell_command or ""

        self.process = process
        if startup_delay_s > 0:
            await asyncio.sleep(startup_delay_s)

        stderr = ""
        if process.returncode is not None and process.stderr is not None:
            try:
                raw = await asyncio.wait_for(process.stderr.read(), timeout=0.5)
                stderr = raw.decode(errors="replace").strip()
            except (asyncio.TimeoutError, OSError):
                pass
        return ManagedRuntimeStartResult(process, command, stderr)

    async def stop(self) -> None:
        process, self.process = self.process, None
        if process is not None:
            await RuntimeRunner.stop_process(process)
        if self.stop_listener is not None:
            await self.stop_listener()


@dataclass(frozen=True)
class RuntimeSessionRecord:
    """Durable native-session handle owned by one tenant/room/runtime tuple."""

    native_session_id: str
    source: str = "legacy"
    updated_at_ms: int = 0
    metadata: Mapping[str, str] = field(default_factory=dict)

    def public_data(self) -> dict[str, object]:
        return {
            "sessionId": self.native_session_id,
            "source": self.source,
            "updatedAtMs": self.updated_at_ms,
            "metadata": dict(self.metadata),
        }


class RuntimeSessionStore:
    """JSON-backed durable room/runtime session records with flat-file migration."""

    def __init__(
        self,
        path: str | Path,
        *,
        runtime_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
        legacy_flat: bool = False,
    ) -> None:
        self.path = Path(path)
        self.runtime_id = runtime_id
        self.tenant_id = tenant_id
        self.legacy_flat = legacy_flat
        self._records: dict[str, RuntimeSessionRecord] = {}
        self._load()

    @staticmethod
    def key(tenant_id: Optional[str], room_id: str, runtime_id: str) -> str:
        return "|".join((tenant_id or "desktop", room_id, runtime_id))

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, ValueError):
            return
        if isinstance(raw, dict):
            records: dict[str, RuntimeSessionRecord] = {}
            for key, value in raw.items():
                if not isinstance(key, str):
                    continue
                if isinstance(value, str) and value:
                    records[key] = RuntimeSessionRecord(value)
                    continue
                if not isinstance(value, Mapping):
                    continue
                session_id = value.get("sessionId")
                if not isinstance(session_id, str) or not session_id:
                    continue
                source = value.get("source") if isinstance(value.get("source"), str) else "unknown"
                updated_at = value.get("updatedAtMs")
                metadata = value.get("metadata")
                records[key] = RuntimeSessionRecord(
                    native_session_id=session_id,
                    source=source,
                    updated_at_ms=int(updated_at) if isinstance(updated_at, (int, float)) else 0,
                    metadata={str(k): str(v) for k, v in metadata.items()} if isinstance(metadata, Mapping) else {},
                )
            if self.legacy_flat and self.runtime_id:
                self._records = {
                    self.key(self.tenant_id, room_id, self.runtime_id): record
                    for room_id, record in records.items()
                    if "|" not in room_id
                }
                self._records.update({
                    key: record for key, record in records.items() if "|" in key
                })
            else:
                self._records = records

    def get(self, tenant_id: Optional[str], room_id: str, runtime_id: str) -> Optional[str]:
        record = self.get_record(tenant_id, room_id, runtime_id)
        return record.native_session_id if record else None

    def get_record(
        self, tenant_id: Optional[str], room_id: str, runtime_id: str
    ) -> Optional[RuntimeSessionRecord]:
        return self._records.get(self.key(tenant_id, room_id, runtime_id))

    def set(
        self,
        tenant_id: Optional[str],
        room_id: str,
        runtime_id: str,
        session_id: str,
        *,
        source: str = "captured",
        metadata: Optional[Mapping[str, str]] = None,
    ) -> None:
        if not session_id:
            raise ValueError("session id must be non-empty")
        self._records[self.key(tenant_id, room_id, runtime_id)] = RuntimeSessionRecord(
            native_session_id=session_id,
            source=source,
            updated_at_ms=int(time.time() * 1000),
            metadata={str(key): str(value) for key, value in (metadata or {}).items()},
        )
        self._save()

    def clear(self, tenant_id: Optional[str], room_id: str, runtime_id: str) -> None:
        self._records.pop(self.key(tenant_id, room_id, runtime_id), None)
        self._save()

    def room_mappings(self) -> dict[str, str]:
        """Return the configured runtime's legacy ``room -> session`` view."""
        if not self.runtime_id:
            return {}
        prefix = f"{self.tenant_id or 'desktop'}|"
        suffix = f"|{self.runtime_id}"
        return {
            key[len(prefix):-len(suffix)]: record.native_session_id
            for key, record in self._records.items()
            if key.startswith(prefix) and key.endswith(suffix)
        }

    def replace_room_mappings(self, mappings: Mapping[str, str]) -> None:
        """Replace one runtime's room mappings while preserving other records."""
        if not self.runtime_id:
            raise ValueError("runtime_id is required for room mappings")
        prefix = f"{self.tenant_id or 'desktop'}|"
        suffix = f"|{self.runtime_id}"
        for key in list(self._records):
            if key.startswith(prefix) and key.endswith(suffix):
                self._records.pop(key, None)
        for room_id, session_id in mappings.items():
            if room_id and session_id:
                self._records[self.key(self.tenant_id, str(room_id), self.runtime_id)] = RuntimeSessionRecord(
                    native_session_id=str(session_id),
                    source="legacy_mapping",
                    updated_at_ms=int(time.time() * 1000),
                )
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{self.path.name}.", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                records = self._records
                if self.legacy_flat and self.runtime_id:
                    prefix = f"{self.tenant_id or 'desktop'}|"
                    suffix = f"|{self.runtime_id}"
                    records = {
                        (key[len(prefix):-len(suffix)] if key.startswith(prefix) and key.endswith(suffix) else key): record.native_session_id
                        for key, record in self._records.items()
                    }
                else:
                    records = {key: record.public_data() for key, record in self._records.items()}
                json.dump(records, handle, ensure_ascii=False, indent=2, sort_keys=True)
                handle.write("\n")
            os.replace(tmp_name, self.path)
        finally:
            try:
                os.unlink(tmp_name)
            except FileNotFoundError:
                pass
