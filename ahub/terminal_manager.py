"""
Terminal Manager for AHub

Gives CLI agents a real interactive terminal mode in direct chats: spawns the
agent's native TUI (e.g. `claude --resume <id>`, `codex resume <tid>`) inside a
PTY and bridges raw bytes to the frontend xterm.js over the existing WebSocket.

One terminal per chat session (room). The terminal outlives any single
WebSocket connection — the frontend can detach (switch chats) and reattach,
replaying the scrollback buffer. It dies on explicit terminal_close, process
exit, or server shutdown.

NOTE (SaaS): this hands an interactive shell-capable process to the frontend.
Fine for the single-user desktop form factor; must go behind auth + per-tenant
sandboxing in the multi-tenant track (执行安全, roadmap stage 3).
"""

import asyncio
import base64
import fcntl
import os
import pty
import shlex
import signal
import struct
from ahub.workspace import get_default_workspace_dir
import termios
from typing import Awaitable, Callable, Dict, List, Optional, Union
from ahub.security import require_capability

# Scrollback replayed to a reattaching client. Raw PTY bytes, ANSI included —
# xterm.js re-renders it faithfully.
MAX_BUFFER_BYTES = 512 * 1024

OutputCallback = Callable[[str, bytes], Awaitable[None]]
ExitCallback = Callable[[str, Optional[int]], Awaitable[None]]


class TerminalSession:
    """A single PTY-backed interactive process bound to a chat session."""

    def __init__(self, session_id: str, cmd: Union[str, List[str]], cwd: str,
                 env: Optional[dict], on_output: OutputCallback, on_exit: ExitCallback):
        self.session_id = session_id
        self.cmd = cmd
        self.cwd = cwd or get_default_workspace_dir()
        self.env = env
        self.on_output = on_output
        self.on_exit = on_exit
        self.buffer = bytearray()
        self.master_fd: Optional[int] = None
        self.pid: Optional[int] = None
        self.exit_code: Optional[int] = None
        self._closed = False
        self._wait_task: Optional[asyncio.Task] = None

    @property
    def alive(self) -> bool:
        return self.pid is not None and self.exit_code is None and not self._closed

    async def start(self, cols: int = 120, rows: int = 32):
        require_capability("local_terminal")
        if isinstance(self.cmd, str):
            argv = shlex.split(self.cmd)
        else:
            argv = list(self.cmd)

        master_fd, slave_fd = pty.openpty()
        self._set_winsize(slave_fd, cols, rows)

        env = dict(self.env) if self.env else os.environ.copy()
        env.setdefault("TERM", "xterm-256color")
        env.setdefault("LANG", "en_US.UTF-8")

        loop = asyncio.get_running_loop()
        pid = os.fork()
        if pid == 0:
            # Child: become session leader so the TUI owns the controlling tty
            # and signals (Ctrl-C) propagate to its whole process group.
            try:
                os.setsid()
                os.close(master_fd)
                fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)
                os.dup2(slave_fd, 0)
                os.dup2(slave_fd, 1)
                os.dup2(slave_fd, 2)
                if slave_fd > 2:
                    os.close(slave_fd)
                os.chdir(self.cwd)
                os.execvpe(argv[0], argv, env)
            except Exception:
                os._exit(127)
        os.close(slave_fd)
        os.set_blocking(master_fd, False)
        self.master_fd = master_fd
        self.pid = pid
        loop.add_reader(master_fd, self._on_readable)
        self._wait_task = asyncio.create_task(self._wait_exit())
        print(f"[Terminal] Started pid={pid} for session {self.session_id}: {argv} (cwd={self.cwd})", flush=True)

    def _on_readable(self):
        try:
            data = os.read(self.master_fd, 65536)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            data = b""
        if not data:
            # EOF: process side of the pty closed. _wait_exit reaps and notifies.
            self._remove_reader()
            return
        self._append_output(data)
        asyncio.ensure_future(self.on_output(self.session_id, data))

    def _append_output(self, data: bytes) -> None:
        self.buffer.extend(data)
        if len(self.buffer) > MAX_BUFFER_BYTES:
            self._trim_buffer()

    def _trim_buffer(self) -> None:
        """Drop the oldest output, but only on a line boundary.

        A byte-exact cut lands wherever it lands, which can be inside a CSI
        sequence or a multi-byte character. The replay then begins with an
        orphaned tail — ``1;51;51;48;2;20;20;20m`` — that xterm has no choice but
        to print as literal text, filling the top of a reattached terminal with
        garbage. Escape sequences do not span lines, so resuming at the first
        newline past the target leaves the head re-parseable. Newline is ASCII,
        so that boundary is also always a character boundary. A stream with no
        newline in the whole window offers nothing to align to; it falls back to
        the byte-exact cut, keeping the cap a hard bound on memory.
        """
        target = len(self.buffer) - MAX_BUFFER_BYTES
        newline = self.buffer.find(b"\n", target)
        del self.buffer[: newline + 1 if newline != -1 else target]

    def _remove_reader(self):
        if self.master_fd is not None:
            try:
                asyncio.get_event_loop().remove_reader(self.master_fd)
            except Exception:
                pass

    async def _wait_exit(self):
        loop = asyncio.get_running_loop()
        while True:
            try:
                pid, status = await loop.run_in_executor(None, os.waitpid, self.pid, 0)
                break
            except ChildProcessError:
                status = 0
                break
            except InterruptedError:
                continue
        self.exit_code = os.waitstatus_to_exitcode(status) if status is not None else None
        self._remove_reader()
        if self.master_fd is not None:
            try:
                os.close(self.master_fd)
            except OSError:
                pass
            self.master_fd = None
        if not self._closed:
            await self.on_exit(self.session_id, self.exit_code)
        print(f"[Terminal] Session {self.session_id} exited with code {self.exit_code}", flush=True)

    def write(self, data: bytes):
        if self.master_fd is None:
            return
        try:
            os.write(self.master_fd, data)
        except OSError as e:
            print(f"[Terminal] Write failed for session {self.session_id}: {e}", flush=True)

    def resize(self, cols: int, rows: int):
        if self.master_fd is None:
            return
        try:
            self._set_winsize(self.master_fd, cols, rows)
            if self.pid:
                os.killpg(self.pid, signal.SIGWINCH)
        except OSError:
            pass

    def refresh(self):
        """Notify the process of window state so it can handle resize/redraw."""
        if self.master_fd is None or not self.alive:
            return
        try:
            if self.pid:
                os.killpg(self.pid, signal.SIGWINCH)
        except OSError:
            pass

    @staticmethod
    def _set_winsize(fd: int, cols: int, rows: int):
        cols = max(2, min(int(cols or 120), 1000))
        rows = max(2, min(int(rows or 32), 1000))
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    async def stop(self):
        """Terminate the process group: SIGTERM, then SIGKILL after a grace period."""
        self._closed = True
        self._remove_reader()
        if self.pid and self.exit_code is None:
            try:
                os.killpg(self.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass
            if self._wait_task:
                try:
                    await asyncio.wait_for(asyncio.shield(self._wait_task), timeout=3.0)
                except asyncio.TimeoutError:
                    try:
                        os.killpg(self.pid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass
        if self.master_fd is not None:
            try:
                os.close(self.master_fd)
            except OSError:
                pass
            self.master_fd = None


class TerminalManager:
    """Keyed by chat session_id; at most one live terminal per session."""

    def __init__(self, on_output: OutputCallback, on_exit: ExitCallback):
        self.sessions: Dict[str, TerminalSession] = {}
        self._on_output = on_output
        self._on_exit = on_exit
        self._locks: Dict[str, asyncio.Lock] = {}

    def get(self, session_id: str) -> Optional[TerminalSession]:
        return self.sessions.get(session_id)

    async def start_or_attach(self, session_id: str, spec: dict,
                              cols: int, rows: int) -> tuple:
        """Returns (session, attached_existing). spec = {cmd, cwd, env}."""
        require_capability("local_terminal")
        lock = self._locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            existing = self.sessions.get(session_id)
            if existing and existing.alive:
                if spec.get("forceRestart"):
                    self.sessions.pop(session_id, None)
                    await existing.stop()
                else:
                    existing.resize(cols, rows)
                    existing.refresh()
                    return existing, True
            existing = self.sessions.get(session_id)
            if existing and existing.alive:
                existing.resize(cols, rows)
                existing.refresh()
                return existing, True
            term = TerminalSession(
                session_id=session_id,
                cmd=spec["cmd"],
                cwd=spec.get("cwd") or get_default_workspace_dir(),
                env=spec.get("env"),
                on_output=self._on_output,
                on_exit=self._handle_exit,
            )
            await term.start(cols, rows)
            self.sessions[session_id] = term
            return term, False

    async def _handle_exit(self, session_id: str, exit_code: Optional[int]):
        await self._on_exit(session_id, exit_code)
        self.sessions.pop(session_id, None)

    async def close(self, session_id: str):
        term = self.sessions.pop(session_id, None)
        if term:
            await term.stop()

    async def shutdown(self):
        for sid in list(self.sessions.keys()):
            await self.close(sid)


def b64encode(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def b64decode(data: str) -> bytes:
    try:
        return base64.b64decode(data)
    except Exception:
        return b""
