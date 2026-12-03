"""Shared subprocess lifecycle for streaming CLI Agent adapters."""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from typing import Any, Dict, List, Optional

from ahub.agent_runtime_helpers import RuntimeContextInjector, external_prompt_text, get_llm_env_vars
from ahub.cli_events import CliEvent, CliEventKind
from ahub.cli_runtime_engine import (
    PreparedRuntimeLaunch,
    RuntimeLaunchError,
    RuntimeLauncher,
    RuntimeRunner,
    RuntimeSessionStore,
    builtin_parser_registry,
)
from ahub.cli_resolver import gui_safe_env
from ahub.cli_runtime_registry import LaunchContext, get_cli_runtime
from ahub.cli_turn_state import CliTurnState
from ahub.core import Agent, Message, room_context_text
from ahub.line_stream import LineReader
from ahub.runtime.process_runtime import strip_ansi
from ahub.workspace import get_default_workspace_dir, get_session_mapping_file

class CLIAgentBase(Agent):
    """Shared lifecycle for CLI agents that stream a subprocess's stdout
    (S2 of AGENT_INTEGRATION_DESIGN.md — the ProxyAgent×Stdio family).

    The spawn -> read stdout/stderr -> deliver prompt -> wait -> finalize loop
    lives here once (was duplicated across Hermes/Codex/Antigravity/Gemini/
    Kratos). Subclasses customize the four varying points:
      - resolve binary / `status`
      - `build_command(content, room_id, room)`
      - `make_codec(room_id)`  -> parser-only codec from cli_codecs
      - knobs: env_scope / env_extra / pipe_stdin / writes_prompt /
               strip_ansi_stderr / require_zero_returncode / mapping_filename
    """

    # --- knobs (override per subclass) ---
    env_scope: Optional[str] = "generic"   # get_llm_env_vars scope; None = skip injection
    env_extra: Dict[str, str] = {}
    pipe_stdin: bool = True
    writes_prompt: bool = True             # write the prompt to stdin (else just close)
    strip_ansi_stderr: bool = False
    require_zero_returncode: bool = False
    mapping_filename: Optional[str] = None  # e.g. "codex_sessions.json"; None = no session file
    runtime_id: Optional[str] = None
    turn_timeout_s: Optional[float] = 3600.0
    # A one-shot CLI is expected to exit when its turn is over, and most do.
    # Some finish the answer and then sit there, which used to hold the turn —
    # and the UI cursor — open until ``turn_timeout_s``. Once no tool call is
    # outstanding, this much silence means the turn is over. Raise it for a CLI
    # that can think for a long time without printing anything.
    idle_finalize_s: Optional[float] = 120.0
    use_runtime_launcher: bool = False

    # The turn currently streaming, so a cancellation arriving from outside the
    # task can close the message it belongs to. See ``cancel_generation``.
    _live_turn: Optional[Dict[str, Any]] = None

    def __init__(self, name: str, agent_id: Optional[str] = None,
                 llm_config: Optional[str] = None, cwd: Optional[str] = None,
                 avatar: str = "", description: str = ""):
        super().__init__(name, agent_id, avatar, description)
        if self.runtime_id:
            self.metadata = {"cliRuntime": get_cli_runtime(self.runtime_id).public_metadata()}
        self.supports_moment_invites = True
        self.llm_config = llm_config
        self.working_dir = cwd or get_default_workspace_dir()
        self.session_mappings: dict = {}
        self.mapping_file: Optional[str] = None
        self.session_store: Optional[RuntimeSessionStore] = None
        if self.mapping_filename:
            self.mapping_file = get_session_mapping_file(self.mapping_filename, legacy_dir=self.working_dir)
            self.session_store = RuntimeSessionStore(
                self.mapping_file,
                runtime_id=self.runtime_id,
                legacy_flat=True,
            )
            self.session_mappings = self.session_store.room_mappings()
        # Inbound MCP projection (S3c): one-time merge of the central registry's
        # servers into this CLI's native config (codex/gemini). No-op for CLIs
        # without an MCP provider mapping. Empty registry = nothing written.
        self._mcp_projected = False
        self._last_stderr_lines: List[str] = []
        # Room context used to be prepended to every turn; it is now delivered
        # once per backing session and re-sent only when it actually changes.
        self._context_injector = RuntimeContextInjector()

    def _ensure_mcp_projected(self):
        if self._mcp_projected:
            return
        self._mcp_projected = True
        try:
            definition = self.runtime_definition
            provider = definition.mcp_policy.provider if definition else None
            if not provider:
                from .local_mcps import TYPE_TO_MCP_PROVIDER
                provider = TYPE_TO_MCP_PROVIDER.get(self.__class__.__name__)
            if not provider:
                return
            from .mcp_registry import get_mcp_registry
            get_mcp_registry().project_into_provider(provider, self.name)
        except Exception as e:
            print(f"[{self.name}] MCP projection skipped: {e}")

    @property
    def runtime_definition(self):
        """Optional declarative runtime record for this CLI agent.

        Native session persistence and stream codecs deliberately remain on the
        subclass. The registry only centralizes launch facts that can be shared
        safely across adapters.
        """
        return get_cli_runtime(self.runtime_id) if self.runtime_id else None

    # ---- hooks (subclasses implement) ----
    def build_command(self, content: str, room_id: str, room) -> Optional[list]:
        raise NotImplementedError

    def build_runtime_context(
        self,
        content: str,
        room_id: str,
        room,
        cwd: str,
    ) -> Optional[LaunchContext]:
        """Return the declarative launch context for a migrated runtime.

        Adapters opt in one at a time because some legacy CLIs still have
        specialized stdin envelopes or long-lived transports. The existing
        ``build_command`` hook remains the compatibility path until migration.
        """
        return None

    def prepare_runtime_launch(
        self,
        content: str,
        room_id: str,
        room,
        cwd: str,
        env: Dict[str, str],
    ) -> Optional[PreparedRuntimeLaunch]:
        if not self.use_runtime_launcher or not self.runtime_id:
            return None
        context = self.build_runtime_context(content, room_id, room, cwd)
        if context is None:
            return None
        return RuntimeLauncher().prepare(
            get_cli_runtime(self.runtime_id),
            context,
            # The adapter's context binary is already resolved through the
            # runtime registry. Pin detection and spawn to the same target.
            configured_path=context.binary,
            env=env,
        )

    def make_codec(self, room_id: str):
        if self.runtime_definition:
            parser_id = self.runtime_definition.event_parser or self.runtime_definition.stream_format
            registry = builtin_parser_registry()
            if registry.has(parser_id):
                return registry.get(parser_id)()
        raise NotImplementedError

    def prepare_content(self, message: Message) -> str:
        return external_prompt_text(message, prefix=self._runtime_context_prefix(message))

    def _runtime_context_prefix(self, message: Message) -> str:
        """The runtime-context block for this turn, or "" once it is known.

        The block is still rendered every turn — the room context has to be
        read to notice that it changed — but it only reaches the agent on the
        first turn of a backing session, or when that context changes.
        """
        metadata = message.metadata if isinstance(message.metadata, dict) else {}
        context = metadata.get("room_context")
        if not isinstance(context, dict) or not context:
            return ""
        block = room_context_text(context, include_capabilities=True)
        room_id = message.session_id
        if self._context_injector.stage(room_id, block, self.session_mappings.get(room_id)):
            return block
        return ""

    def _commit_runtime_context(self, room_id: Optional[str]) -> None:
        self._context_injector.commit(room_id, self.session_mappings.get(room_id))

    async def after_turn(self, room_id: str, returncode: int) -> None:
        """Hook run once the subprocess has exited. Default: nothing.

        Exists for CLIs whose session id can only be learned *after* a turn (kimi
        prints no id, so it is read back from the CLI's own session store).
        """
        return None

    @property
    def status(self) -> str:
        return "idle"

    # ---- session mapping helpers ----
    def _load_mappings(self) -> dict:
        if self.mapping_file and os.path.exists(self.mapping_file):
            try:
                with open(self.mapping_file, "r") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def _save_mappings(self):
        if self.session_store is not None:
            self.session_store.replace_room_mappings(self.session_mappings)
            return
        if not self.mapping_file:
            return
        try:
            with open(self.mapping_file, "w") as f:
                json.dump(self.session_mappings, f, indent=2)
        except Exception as e:
            print(f"[{self.name}] Error saving mappings: {e}")

    def set_session(self, room_id: str, sid: str):
        self.session_mappings[room_id] = sid
        self._save_mappings()
        print(f"[{self.name}] Captured session id for {room_id}: {sid}", flush=True)

    # ---- shared helpers ----
    def _room_cwd(self) -> str:
        d = self.working_dir
        if self.current_room and getattr(self.current_room, "working_dir", None):
            d = self.current_room.working_dir
        if not d or not os.path.isdir(d):
            return get_default_workspace_dir()
        return d

    def _build_env(self) -> dict:
        env = os.environ.copy()
        if self.env_scope is not None:
            env.update(get_llm_env_vars(self.name, self.llm_config, scope=self.env_scope))
        env["PYTHONUNBUFFERED"] = "1"
        # Match Claude Code's Eden bridge contract so every local CLI can
        # attribute an explicit publish-moment call to its AHub identity.
        env["AHUB_AGENT_ID"] = self.id
        # The desktop hands the backend a free port at launch; a hardcoded :8000
        # sent every spawned CLI's Eden bridge to an address nothing was on.
        from ahub.local_backend import local_backend_base_url

        env.setdefault("AHUB_BASE", local_backend_base_url())
        env.update(self.env_extra)
        return env

    async def _drain_stderr(self, stderr):
        self._last_stderr_lines = []
        reader = LineReader(stderr)
        try:
            while True:
                line_bytes = await reader.readline()
                if not line_bytes:
                    break
                line = line_bytes.decode(errors="replace").strip()
                if line:
                    if self.strip_ansi_stderr:
                        line = strip_ansi(line)
                    self._last_stderr_lines.append(line)
                    self._last_stderr_lines = self._last_stderr_lines[-40:]
                    print(f"[{self.name}] stderr: {line}", flush=True)
        except Exception:
            pass

    def _is_token_exhausted_error(self, stderr_lines: List[str], snapshot_content: str = "") -> bool:
        indicators = (
            "token 额度不足",
            "token 额度不足以启动本次对话",
            "token 额度不足中断",
            "eden token 额度不足",
            "token_exhausted",
            "eden_token_exhausted",
            "eden 平台提醒",
            "stream disconnected before completion",
        )
        for line in (stderr_lines or []):
            low = str(line).lower()
            if any(ind in low for ind in indicators):
                return True
        if snapshot_content:
            low = str(snapshot_content).lower()
            if any(ind in low for ind in indicators):
                return True
        return False

    def _format_cli_failure(self, cmd: list, returncode: int, stderr_lines: List[str]) -> str:
        tail = "\n".join(stderr_lines[-20:]).strip()
        command = " ".join(str(c) for c in cmd)
        msg = (
            f"❌ **{self.name} 没有返回可展示内容**\n\n"
            f"命令退出码：`{returncode}`\n"
            f"命令：`{command}`"
        )
        if tail:
            msg += f"\n\n错误输出：\n```\n{tail[-3000:]}\n```"
        else:
            msg += "\n\n后台没有捕获到 stderr，可能是 CLI 输出格式变化或在启动阶段静默退出。"
        return msg

    async def _wait_for_turn_end(self, proc, stdout_task) -> tuple:
        """Wait for the legacy spawn path's turn to end.

        Returns ``(timed_out, reader_ended)``. Same two exits as
        ``RuntimeRunner.run``: the process leaving, or its stdout reader
        stopping. Without the second one a parser that dies leaves the turn
        waiting out ``turn_timeout_s`` for a reader that no longer exists.
        """
        deadline = None if self.turn_timeout_s is None else time.monotonic() + self.turn_timeout_s
        while proc.returncode is None:
            if stdout_task.done():
                return False, True
            now = time.monotonic()
            if deadline is not None and now >= deadline:
                return True, False
            wait_s = 0.5
            if deadline is not None:
                wait_s = max(0.01, min(wait_s, deadline - now))
            try:
                await asyncio.wait_for(proc.wait(), timeout=wait_s)
            except asyncio.TimeoutError:
                pass
        return False, False

    async def _stop_child_process(self, proc, *, grace_s: float = 2.0) -> None:
        """Terminate a CLI child without leaving the turn waiting forever."""
        if getattr(proc, "returncode", None) is not None:
            return
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            await asyncio.wait_for(proc.wait(), timeout=grace_s)
            return
        except Exception:
            pass
        try:
            proc.kill()
        except Exception:
            pass
        try:
            await proc.wait()
        except Exception:
            pass

    async def deliver_prompt(self, proc, content: str):
        if proc.stdin is None:
            return
        if self.writes_prompt:
            try:
                proc.stdin.write((content + "\n").encode("utf-8"))
                await proc.stdin.drain()
            except Exception as e:
                print(f"[{self.name}] Error writing prompt: {e}", flush=True)
        try:
            proc.stdin.close()
            await proc.stdin.wait_closed()
        except Exception:
            pass

    async def start(self):
        print(f"[{self.name}] {self.__class__.__name__} initialized in {self.working_dir}", flush=True)

    async def stop(self):
        print(f"[{self.name}] {self.__class__.__name__} stopped", flush=True)

    async def cancel_generation(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Close the UI cursor for a turn the user stopped.

        The cancellation lands on the running task, which asyncio unwinds with
        no room to send anything on the way out. The terminal frame is therefore
        sent from here, the cancelling side — the same shape ``Agent`` uses.
        Whatever already streamed stays on screen, with the running flags off.
        """
        turn = self._live_turn
        if not turn or turn.get("session_id") != session_id or turn["terminated"]:
            return None
        # Mark it closed before sending: the stream behind the cancellation is
        # still unwinding, and an event accepted after this frame would put the
        # cursor back up on a turn the user already stopped.
        turn["terminated"] = True
        proc = turn.get("proc")
        if proc:
            try:
                from ahub.cli_runtime_engine import RuntimeRunner
                await RuntimeRunner.stop_process(proc)
            except Exception:
                try:
                    await self._stop_child_process(proc)
                except Exception:
                    pass
        message_id = turn.get("message_id")
        snapshot = turn["state"].snapshot(final=True)
        await self.send(
            content=snapshot.content or f"⏹️ **{self.name} 已停止本轮输出**",
            reasoning=snapshot.reasoning,
            is_streaming=False,
            message_id=message_id,
            session_id=session_id,
            metadata={"isUsingTool": False, "cancelled": True},
        )
        return {"message_id": message_id}

    async def process(self, message: Message, is_streaming: bool = False):
        if message.sender_id == self.id or is_streaming:
            return

        from ahub.security import require_capability
        require_capability("local_process")

        self._ensure_mcp_projected()
        room_id = message.session_id

        # Pre-flight check for Eden Token billing
        try:
            from ahub.eden_gateway import (
                uses_eden_token_billing,
                eden_balance_for,
                eden_min_tokens_for,
                eden_token_exhausted_notice,
                eden_credential_refused,
                eden_model_call_refused_notice,
            )
            from ahub.core import token_exhausted_metadata, eden_credential_metadata
            from ahub.billing import billing

            if billing.enabled and uses_eden_token_billing(self):
                billing_user_id = "WebUser"
                if self.hub and hasattr(self.hub, "get_user_by_session"):
                    try:
                        rec = self.hub.get_user_by_session(room_id)
                        if rec and getattr(rec, "tenant_id", None):
                            billing_user_id = rec.tenant_id
                    except Exception:
                        pass

                user_balance = await eden_balance_for(billing_user_id)
                if user_balance is None and eden_credential_refused():
                    await self.send(
                        await eden_model_call_refused_notice(),
                        is_streaming=False,
                        session_id=room_id,
                        metadata=eden_credential_metadata(),
                    )
                    return

                agent_model = getattr(self, "model", None)
                if not agent_model and hasattr(self, "metadata") and isinstance(self.metadata, dict):
                    agent_model = self.metadata.get("model")
                if not agent_model:
                    try:
                        from ahub.cli_model_probe import probe_agent_model
                        probed = probe_agent_model(self)
                        if probed:
                            agent_model = probed.get("model")
                    except Exception:
                        pass

                min_needed = eden_min_tokens_for(agent_model)
                if user_balance is not None and user_balance < min_needed:
                    await self.send(
                        eden_token_exhausted_notice(balance=user_balance, min_needed=min_needed),
                        is_streaming=False,
                        session_id=room_id,
                        metadata=token_exhausted_metadata(balance=user_balance, min_needed=min_needed),
                    )
                    return
        except Exception as e:
            print(f"[{self.name}] Pre-flight token balance check failed: {e}", flush=True)

        content = self.prepare_content(message)
        room_working_dir = self._room_cwd()
        env = self._build_env()
        prepared_launch: Optional[PreparedRuntimeLaunch] = None
        try:
            prepared_launch = self.prepare_runtime_launch(
                content, room_id, self.current_room, room_working_dir, env
            )
        except RuntimeLaunchError as exc:
            await self.send_runtime_error(
                f"❌ **{self.name} 启动失败**\n\n{exc}",
                source=self.runtime_id or self.__class__.__name__,
                is_streaming=False,
                session_id=room_id,
                metadata={"isUsingTool": False},
            )
            return
        if prepared_launch:
            cmd = list(prepared_launch.descriptor.argv)
            env = dict(prepared_launch.env)
            room_working_dir = prepared_launch.cwd or room_working_dir
        else:
            if self.runtime_id:
                # A registered runtime must never silently fall back to an
                # adapter-owned subprocess loop. That would bypass the shared
                # resolver, process-group cleanup and parser contract.
                await self.send_runtime_error(
                    (
                        f"❌ **{self.name} 运行时配置错误**\n\n"
                        f"已注册的 runtime `{self.runtime_id}` 未提供统一启动上下文。"
                    ),
                    source=self.runtime_id,
                    is_streaming=False,
                    session_id=room_id,
                    metadata={"isUsingTool": False},
                )
                return
            cmd = self.build_command(content, room_id, self.current_room)
            if not cmd:
                return
        print(f"[{self.name}] Running: {' '.join(str(c) for c in cmd)} (session {room_id})", flush=True)

        # A turn that dies before the prompt is written leaves the room's
        # context unrecorded, so the next turn still carries it.
        delivered = {"ok": False}

        async def deliver(proc) -> None:
            turn["proc"] = proc
            await self.deliver_prompt(proc, content)
            delivered["ok"] = True

        response_msg_id = str(uuid.uuid4())
        codec = self.make_codec(room_id)
        turn_state = CliTurnState()
        # One handle for the live turn, shared with ``cancel_generation`` so a
        # cancellation from outside this task can close the same message and
        # stop the stream that is still unwinding behind it.
        turn: Dict[str, Any] = {
            "session_id": room_id,
            "message_id": response_msg_id,
            "state": turn_state,
            "terminated": False,
        }
        self._live_turn = turn

        async def emit_terminal(
            *,
            content: str,
            metadata: Optional[Dict[str, Any]],
            reasoning: Optional[str],
            error: bool,
        ) -> None:
            """Close the turn exactly once.

            Every way out of this turn funnels through here: two terminal frames
            for one response_id leave the cursor in an undefined state, and none
            at all leaves it running forever.
            """
            if turn["terminated"]:
                return
            turn["terminated"] = True
            source = self.runtime_id or self.__class__.__name__
            if error:
                await self.send_runtime_error(
                    content,
                    source=source,
                    is_streaming=False,
                    message_id=response_msg_id,
                    session_id=room_id,
                    metadata=metadata or {"isUsingTool": False},
                    reasoning=reasoning,
                )
            else:
                await self.send(
                    content=content,
                    is_streaming=False,
                    message_id=response_msg_id,
                    session_id=room_id,
                    metadata=metadata,
                    reasoning=reasoning,
                )

        def can_finalize(idle_s: float) -> bool:
            """Whether a turn this quiet is over.

            A codec that saw the CLI's own end-of-turn record settles it.
            Otherwise a turn that has already produced something, has no tool
            call outstanding, and has printed nothing since for
            ``idle_finalize_s`` is done, whether or not the process that ran it
            agrees. Silence before the first output is a CLI still starting up,
            which is what ``turn_timeout_s`` is for.
            """
            if turn_state.turn_ended:
                return True
            if not self.idle_finalize_s or not turn_state.has_output:
                return False
            return idle_s >= self.idle_finalize_s and not turn_state.is_using_tool

        async def emit_event(event: CliEvent):
            if turn["terminated"]:
                return
            changed = turn_state.apply(event)
            if event.kind == CliEventKind.SESSION_ID:
                if event.session_id:
                    self.set_session(room_id, event.session_id)
                return
            if not changed:
                return
            snapshot = turn_state.snapshot()
            if snapshot.runtime_error:
                await self.send_runtime_error(
                    snapshot.content,
                    source=self.runtime_id or self.__class__.__name__,
                    is_streaming=True,
                    message_id=response_msg_id,
                    session_id=room_id,
                    metadata=snapshot.metadata,
                )
            else:
                await self.send(
                    content=snapshot.content,
                    is_streaming=True,
                    message_id=response_msg_id,
                    session_id=room_id,
                    metadata=snapshot.metadata,
                    reasoning=snapshot.reasoning,
                )

        try:
            if prepared_launch:
                self._last_stderr_lines = []

                def record_stderr(line: str) -> None:
                    if self.strip_ansi_stderr:
                        line = strip_ansi(line)
                    self._last_stderr_lines.append(line)
                    self._last_stderr_lines = self._last_stderr_lines[-40:]
                    print(f"[{self.name}] stderr: {line}", flush=True)

                try:
                    result = await RuntimeRunner().run(
                        prepared_launch,
                        parser=codec,
                        emit_event=emit_event,
                        deliver_prompt=deliver,
                        on_stderr=record_stderr,
                        stdin=self.pipe_stdin,
                        timeout_s=self.turn_timeout_s,
                        can_finalize=can_finalize,
                    )
                except RuntimeLaunchError as exc:
                    await self.send_runtime_error(
                        f"❌ **{self.name} 启动失败**\n\n{exc}",
                        source=self.runtime_id or self.__class__.__name__,
                        is_streaming=False,
                        session_id=room_id,
                        metadata={"isUsingTool": False},
                    )
                    return
                proc = result.process
                timed_out = result.timed_out
                idle_finalized = result.idle_finalized
                reader_ended = result.reader_ended
                parser_failure = result.parser_error
                for task_result in (result.parser_error, result.stderr_error):
                    if task_result is not None:
                        print(f"[{self.name}] CLI output parser failed: {task_result}", flush=True)
            else:
                spawn_kwargs = dict(
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    env=env,
                    cwd=room_working_dir,
                )
                if self.pipe_stdin:
                    spawn_kwargs["stdin"] = asyncio.subprocess.PIPE
                proc = await asyncio.create_subprocess_exec(*cmd, **spawn_kwargs)
                turn["proc"] = proc
                stdout_task = asyncio.create_task(codec.consume(proc.stdout, emit_event))
                stderr_task = asyncio.create_task(self._drain_stderr(proc.stderr))
                await deliver(proc)
                timed_out = False
                idle_finalized = False
                reader_ended = False
                parser_failure = None
                try:
                    timed_out, reader_ended = await self._wait_for_turn_end(proc, stdout_task)
                    if timed_out:
                        print(
                            f"[{self.name}] CLI turn timed out after {self.turn_timeout_s:g}s; terminating.",
                            flush=True,
                        )
                        await self._stop_child_process(proc)
                    elif reader_ended and proc.returncode is None:
                        # Same grace as the runtime path: the reader can finish a
                        # hair before the exit is recorded, and signalling a CLI
                        # that was leaving cleanly would fail a good turn.
                        try:
                            await asyncio.wait_for(proc.wait(), timeout=0.25)
                        except asyncio.TimeoutError:
                            await self._stop_child_process(proc)
                except asyncio.CancelledError:
                    await self._stop_child_process(proc)
                    stdout_task.cancel()
                    stderr_task.cancel()
                    await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
                    raise
                task_results = await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
                for task_result in task_results:
                    if isinstance(task_result, Exception):
                        print(f"[{self.name}] CLI output parser failed: {task_result}", flush=True)
                if isinstance(task_results[0], Exception):
                    parser_failure = task_results[0]

            if idle_finalized:
                print(
                    f"[{self.name}] CLI finished the turn without exiting; finalized "
                    f"after {self.idle_finalize_s:g}s of silence.",
                    flush=True,
                )

            try:
                await self.after_turn(room_id, proc.returncode)
            except Exception as e:
                print(f"[{self.name}] after_turn hook failed: {e}", flush=True)

            # Commit after after_turn: CLIs that only report their session id
            # there (kimi) would otherwise be recorded as sessionless, and the
            # next turn would look like a fresh session and re-inject.
            if delivered["ok"]:
                self._commit_runtime_context(room_id)

            final_snapshot = turn_state.snapshot(final=True)
            # 优先检查是否为 Token 不足错误（无论是来自 stderr、报错文本还是余额校验）
            token_error = self._is_token_exhausted_error(self._last_stderr_lines, final_snapshot.content)
            billing_user_id = "WebUser"
            if not token_error:
                try:
                    from ahub.eden_gateway import uses_eden_token_billing, eden_balance_for, eden_min_tokens_for
                    from ahub.billing import billing
                    if billing.enabled and uses_eden_token_billing(self):
                        if self.hub and hasattr(self.hub, "get_user_by_session"):
                            try:
                                rec = self.hub.get_user_by_session(room_id)
                                if rec and getattr(rec, "tenant_id", None):
                                    billing_user_id = rec.tenant_id
                            except Exception:
                                pass
                        ub = await eden_balance_for(billing_user_id)
                        mn = eden_min_tokens_for(getattr(self, "model", None))
                        if ub is not None and ub < mn:
                            token_error = True
                except Exception:
                    pass

            if token_error:
                from ahub.eden_gateway import eden_token_exhausted_notice, eden_balance_for, eden_min_tokens_for
                from ahub.core import token_exhausted_metadata
                ub = await eden_balance_for(billing_user_id)
                mn = eden_min_tokens_for(getattr(self, "model", None))
                meta = dict(final_snapshot.metadata or {})
                meta.update(token_exhausted_metadata(balance=ub, min_needed=mn))
                await emit_terminal(
                    content=eden_token_exhausted_notice(balance=ub, min_needed=mn),
                    metadata=meta,
                    reasoning=final_snapshot.reasoning,
                    error=True,
                )
            elif timed_out:
                await emit_terminal(
                    content=(
                        f"❌ **{self.name} 本轮执行超时**\n\n"
                        f"AHub 已等待 {self.turn_timeout_s:g} 秒并终止 CLI 子进程。\n\n"
                        f"{self._format_cli_failure(cmd, proc.returncode, self._last_stderr_lines)}"
                    ),
                    metadata=final_snapshot.metadata,
                    reasoning=final_snapshot.reasoning,
                    error=True,
                )
            elif turn_state.has_output and (
                idle_finalized
                or not self.require_zero_returncode
                or proc.returncode == 0
                or (reader_ended and turn_state.has_agent_content)
            ):
                # A turn that was cut short once it went quiet is a finished
                # turn, not a failed process: what it produced is the answer.
                # A reader that stopped is the same story -- stdout is closed,
                # so nothing further can arrive and the exit code is no longer
                # evidence about the turn -- but only when the CLI actually said
                # something. A tool-call-only turn has no answer to show, and
                # the failure frame below says more than an empty message.
                content = final_snapshot.content
                if parser_failure is not None:
                    # Only the parser dying truncates the answer; a plain EOF
                    # means everything was read. Say so, rather than closing the
                    # turn as though it had finished on its own.
                    print(f"[{self.name}] CLI output truncated: {parser_failure}", flush=True)
                    content = (
                        f"{content}\n\n---\n⚠️ 本轮 CLI 输出中断，以上是已经收到的部分"
                        f"（{parser_failure}）。"
                    )
                await emit_terminal(
                    content=content,
                    metadata=final_snapshot.metadata,
                    reasoning=final_snapshot.reasoning,
                    error=final_snapshot.runtime_error,
                )
            else:
                if reader_ended:
                    print(
                        f"[{self.name}] CLI closed stdout without exiting; terminated.",
                        flush=True,
                    )
                await emit_terminal(
                    content=self._format_cli_failure(cmd, proc.returncode, self._last_stderr_lines),
                    metadata=final_snapshot.metadata,
                    reasoning=final_snapshot.reasoning,
                    error=True,
                )
        finally:
            # Only disown the turn we started: a cancellation can have this
            # turn still unwinding while the next one is already live.
            if self._live_turn is turn:
                self._live_turn = None


class RuntimeProfileAgent(CLIAgentBase):
    """Generic Agent for a locally configured compatibility runtime profile.

    The profile only chooses a registered base contract. It does not introduce
    another spawn loop: prompt delivery, parsing, cancellation, session mapping
    and MCP projection all stay in ``CLIAgentBase``.
    """

    use_runtime_launcher = True
    mapping_filename = None

    def __init__(
        self,
        name: str,
        *,
        runtime_id: str,
        agent_id: Optional[str] = None,
        llm_config: Optional[str] = None,
        cwd: Optional[str] = None,
        avatar: str = "",
        description: str = "",
        model: Optional[str] = None,
    ) -> None:
        definition = get_cli_runtime(runtime_id)
        if not definition.profile_id:
            raise ValueError("RuntimeProfileAgent requires a configured local runtime profile")
        self.runtime_id = runtime_id
        self.mapping_filename = f"{runtime_id.replace('-', '_')}_sessions.json"
        self._profile_model = model or definition.default_model
        self._profile_env = dict(definition.profile_env)
        super().__init__(
            name,
            agent_id=agent_id,
            llm_config=llm_config,
            cwd=cwd,
            avatar=avatar,
            description=description,
        )
        self.type = "cli_runtime"
        self.metadata = {
            **(self.metadata or {}),
            "runtimeProfile": {
                "id": definition.profile_id,
                "baseRuntimeId": definition.base_runtime_id,
            },
        }

    def _build_env(self) -> dict:
        env = super()._build_env()
        env.update(self._profile_env)
        return env

    def build_runtime_context(self, content: str, room_id: str, room, cwd: str) -> LaunchContext:
        definition = self.runtime_definition
        assert definition is not None
        return LaunchContext(
            binary=definition.bin,
            prompt=content,
            session_id=self.session_mappings.get(room_id),
            model=self._profile_model,
            cwd=cwd,
        )

    def build_command(self, content: str, room_id: str, room) -> Optional[list]:
        # ``use_runtime_launcher`` makes this a compatibility hook only.
        definition = self.runtime_definition
        if definition is None:
            return None
        context = self.build_runtime_context(content, room_id, room, self._room_cwd())
        return list(definition.prepare(context).argv)

    def get_terminal_spec(self, room):
        definition = self.runtime_definition
        if definition is None or not definition.terminal.supported:
            return None
        cwd = getattr(room, "working_dir", None) or self.working_dir
        if not cwd or not os.path.isdir(cwd):
            cwd = get_default_workspace_dir()
        resolution = definition.resolve()
        if not resolution.path:
            return None
        command = definition.build_terminal_command(
            LaunchContext(
                binary=resolution.path,
                session_id=self.session_mappings.get(getattr(room, "id", "")),
                model=self._profile_model,
                cwd=cwd,
            )
        )
        if not command:
            return None
        return {
            "cmd": list(command),
            "cwd": cwd,
            "env": gui_safe_env(self._build_env()),
            "runtimeId": definition.id,
        }
