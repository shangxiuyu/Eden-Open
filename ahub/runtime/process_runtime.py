import asyncio
import os
import signal
import time
import uuid
import re
from typing import Optional, Dict, List, Any, Callable, Awaitable
from .base import BaseRuntime
from ahub.line_stream import LineReader
from ahub.security import require_capability

# ANSI escape code stripper
_ANSI_RE = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')

def strip_ansi(text: str) -> str:
    """Remove ANSI escape codes from text."""
    return _ANSI_RE.sub('', text)

class ProcessRuntime(BaseRuntime):
    """
    Standardizes local subprocess execution for Ahub agents.
    Handles environment variables, PTY, and stream redirection.
    """

    def __init__(
        self,
        command: str,
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        use_pty: bool = False,
    ):
        super().__init__()
        self.command = command
        self.cwd = cwd
        self.env = env or {}
        self.use_pty = use_pty

        self._process: Optional[asyncio.subprocess.Process] = None
        
        self._reader_task: Optional[asyncio.Task] = None
        self._stderr_task: Optional[asyncio.Task] = None
        self._master_fd: Optional[int] = None

    def clone(self, cwd: Optional[str] = None) -> 'ProcessRuntime':
        return ProcessRuntime(
            command=self.command,
            cwd=cwd if cwd is not None else self.cwd,
            env=self.env.copy() if self.env else {},
            use_pty=self.use_pty
        )

    async def start(self) -> None:
        """Start the subprocess."""
        require_capability("local_process")
        if self._process and self._process.returncode is None:
            return

        if "pi_agent.mjs" in str(self.command or "") or "pi_coding_bridge.mjs" in str(self.command or ""):
            from ahub.pi_plugins import ensure_pi_runtime_ready
            await ensure_pi_runtime_ready()

        env = os.environ.copy()
        env["TERM"] = "dumb"
        env["PYTHONUNBUFFERED"] = "1"
        env.update(self.env)

        if self.use_pty:
            import pty
            import termios
            
            master_fd, slave_fd = pty.openpty()
            
            try:
                attrs = termios.tcgetattr(slave_fd)
                attrs[3] = attrs[3] & ~termios.ECHO # Disable ECHO
                termios.tcsetattr(slave_fd, termios.TCSANOW, attrs)
            except Exception as e:
                print(f"[ProcessRuntime] Warning: Failed to set TTY attributes: {e}")

            try:
                self._process = await asyncio.create_subprocess_shell(
                    self.command,
                    stdin=slave_fd,
                    stdout=slave_fd,
                    stderr=slave_fd,
                    env=env,
                    cwd=self.cwd,
                    start_new_session=True,
                )
            except Exception:
                os.close(master_fd)
                raise
            finally:
                # The child inherited this descriptor. Keeping the parent's copy
                # open prevents PTY EOF and leaks one fd for every restart.
                os.close(slave_fd)
            self._master_fd = master_fd
            self._reader_task = asyncio.create_task(self._read_pty_stdout(master_fd))
        else:
            self._process = await asyncio.create_subprocess_shell(
                self.command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                cwd=self.cwd,
                start_new_session=True,
            )
            self._reader_task = asyncio.create_task(self._read_stdout())
            self._stderr_task = asyncio.create_task(self._read_stderr())

        await self._set_status("idle")

    async def stop(self) -> None:
        """Gracefully stop the subprocess."""
        await self._set_status("stopped")
        process = self._process
        if self._reader_task:
            self._reader_task.cancel()
        if self._stderr_task:
            self._stderr_task.cancel()
        if process and process.returncode is None:
            try:
                # Commands run through a shell. Signal the session/process group
                # so grandchildren (CLI servers, helpers) do not survive AHub.
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    await asyncio.wait_for(process.wait(), timeout=3.0)
                except asyncio.TimeoutError:
                    os.killpg(process.pid, signal.SIGKILL)
                    await process.wait()
            except ProcessLookupError:
                pass
        if process and process.stdin:
            process.stdin.close()
        self._close_master_fd()
        tasks = [task for task in (self._reader_task, self._stderr_task) if task]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._reader_task = None
        self._stderr_task = None

    def _close_master_fd(self) -> None:
        if self._master_fd is None:
            return
        try:
            os.close(self._master_fd)
        except OSError:
            pass
        self._master_fd = None

    async def send_cancel(self, session_id: Optional[str] = None) -> None:
        """Send cancel signal to the subprocess without killing it."""
        if not self._process or self._process.returncode is not None:
            return
        cancel_data = b'{"type":"cancel"}\n'
        try:
            if self.use_pty and self._master_fd is not None:
                os.write(self._master_fd, cancel_data)
            elif self._process.stdin:
                self._process.stdin.write(cancel_data)
                await self._process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError, OSError) as e:
            print(f"[ProcessRuntime] Cancel write failed: {e}")

    async def send_input(self, text: str) -> None:
        """Forward text to the subprocess stdin."""
        if not self._process or self._process.returncode is not None:
            return

        input_data = (text + "\n").encode()
        try:
            if self.use_pty and self._master_fd is not None:
                os.write(self._master_fd, input_data)
            elif self._process.stdin:
                self._process.stdin.write(input_data)
                await self._process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError, OSError) as e:
            print(f"[ProcessRuntime] Input write failed: {e}")
            await self._set_status("stopped")

    # on_output and on_error are already in BaseRuntime

    async def _read_stdout(self):
        """Read standard output from the pipe."""
        if not self._process or not self._process.stdout:
            return
        try:
            reader = LineReader(self._process.stdout)
            while True:
                line_bytes = await reader.readline()
                if not line_bytes:
                    break
                line = line_bytes.decode(errors='replace').rstrip('\n\r')
                await self._emit_output(line)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print(f"[ProcessRuntime] Stdout reader error: {e}")

    async def _read_stderr(self):
        """Read error output from the pipe."""
        if not self._process or not self._process.stderr:
            return
        try:
            reader = LineReader(self._process.stderr)
            while True:
                line_bytes = await reader.readline()
                if not line_bytes:
                    break
                line = line_bytes.decode(errors='replace').rstrip('\n\r')
                await self._emit_error(line)
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    async def _read_pty_stdout(self, master_fd: int):
        """Read output from the PTY master."""
        import os
        line_buffer = ""
        try:
            loop = asyncio.get_event_loop()
            while True:
                data = await loop.run_in_executor(None, os.read, master_fd, 4096)
                if not data:
                    break
                text = data.decode(errors='replace')
                line_buffer += text
                while "\n" in line_buffer or "\r\n" in line_buffer:
                    if "\r\n" in line_buffer:
                        line, line_buffer = line_buffer.split("\r\n", 1)
                    else:
                        line, line_buffer = line_buffer.split("\n", 1)
                    
                    await self._emit_output(line)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print(f"[ProcessRuntime] PTY reader error: {e}")
        finally:
            if line_buffer.strip():
                await self._emit_output(line_buffer)
