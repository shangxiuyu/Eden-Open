"""stdio line codec — for agents that are line-oriented stdio REPLs.

Ports the proven nanobot bridging logic from the legacy bridge_client.py:
per-session subprocess sandbox, JSON ``progress``/``assistant`` + raw-text
dual-mode parsing, 1.5s-silence turn finalization, dead-process rebuild.

Each AHub session_id gets its own long-lived subprocess (the agent keeps its
own history per ``--session``); one turn = write a line to stdin, then read
stdout until the reply goes quiet.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from typing import Any, Dict, Optional

from ahub.connectors.codecs.base import AgentChunk, AgentCodec, EmitFn
from ahub.line_stream import LineReader


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


_TAG_RE = re.compile(r"<[^>]+>")
_LOG_PATTERNS = [
    re.compile(p, re.IGNORECASE) for p in (
        r"^\d+\s+chars$",
        r"^LLM Running.*$",
        r"^Full prompt length:.*$",
        r"^\*\*LLM Running.*$",
        r"^> Full prompt length:.*$",
        r"^Complete response received\.$",
        r"^Response complete\.$",
        r"Complete response received\.$",
    )
]


def _clean(raw: str) -> str:
    """Strip XML-ish tags and internal log noise from a stdout line."""
    cleaned = _TAG_RE.sub("", raw)
    for pat in _LOG_PATTERNS:
        cleaned = pat.sub("", cleaned)
    return cleaned.strip()


class _Sandbox:
    def __init__(self, proc: asyncio.subprocess.Process):
        self.proc = proc
        self.stderr_task: Optional[asyncio.Task] = None
        self.primed = False  # have we sent the first prompt yet?


class StdioLineCodec(AgentCodec):
    name = "stdio_line"

    #: seconds of stdout silence (once output is flowing) that end a turn
    SILENCE_TIMEOUT = 1.5
    #: how long to wait for the agent's FIRST output before giving up. Slow
    #: agents (LLM cold start) may take many seconds, so this must be generous
    #: — finalizing on the first 1.5s of silence would cut them off (regression
    #: vs the legacy bridge_client, which never finalized an empty turn).
    FIRST_TOKEN_TIMEOUT = 180.0

    def __init__(self, command: str, cwd: Optional[str] = None,
                 env: Optional[dict] = None):
        super().__init__(command, cwd, env)
        self._sandboxes: Dict[str, _Sandbox] = {}
        self._locks: Dict[str, asyncio.Lock] = {}

    async def start(self) -> None:
        return  # subprocesses are created lazily per session

    def _lock(self, session_id: str) -> asyncio.Lock:
        if session_id not in self._locks:
            self._locks[session_id] = asyncio.Lock()
        return self._locks[session_id]

    async def _spawn(self, session_id: str) -> Optional[_Sandbox]:
        # Deterministic per-session flag isolates the agent's own history.
        from ahub.security import require_capability
        require_capability("local_process")
        cmd = f"{self.command} --session ahub_room_{session_id}"
        log(f"[stdio_line] spawning sandbox for {session_id}: {cmd}")
        env = os.environ.copy()
        if self.env:
            env.update(self.env)
        try:
            proc = await asyncio.create_subprocess_shell(
                cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.cwd,
                env=env,
            )
        except Exception as e:
            log(f"[stdio_line] spawn failed for {session_id}: {e}")
            return None
        sb = _Sandbox(proc)
        sb.stderr_task = asyncio.create_task(self._drain_stderr(session_id, proc))
        self._sandboxes[session_id] = sb
        return sb

    async def _get_sandbox(self, session_id: str) -> Optional[_Sandbox]:
        sb = self._sandboxes.get(session_id)
        if sb and sb.proc.returncode is None:
            return sb
        if sb:
            log(f"[stdio_line] sandbox {session_id} dead "
                f"(exit={sb.proc.returncode}), rebuilding")
            self._cleanup(session_id)
        return await self._spawn(session_id)

    def _cleanup(self, session_id: str) -> None:
        sb = self._sandboxes.pop(session_id, None)
        if not sb:
            return
        if sb.proc and sb.proc.returncode is None:
            try:
                sb.proc.terminate()
            except Exception:
                pass
        if sb.stderr_task and not sb.stderr_task.done():
            sb.stderr_task.cancel()

    async def _drain_stderr(self, session_id: str, proc) -> None:
        try:
            reader = LineReader(proc.stderr)
            while True:
                line = await reader.readline()
                if not line:
                    break
                log(f"[stdio_line][{session_id} stderr] "
                    f"{line.decode(errors='replace').strip()}")
        except Exception:
            pass

    @staticmethod
    async def _write_stdin(proc, content: str) -> None:
        # Escape newlines so the line-based agent reads a multiline prompt as
        # one turn.
        escaped = content.replace("\n", "\\n")
        proc.stdin.write((escaped + "\n").encode())
        await proc.stdin.drain()

    async def send(
        self,
        session_id: str,
        content: str,
        emit: EmitFn,
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        async with self._lock(session_id):
            sb = await self._get_sandbox(session_id)
            if not sb:
                raise RuntimeError(f"could not start sandbox for {session_id}")
            try:
                await self._write_stdin(sb.proc, content)
            except Exception as e:
                # Broken pipe: rebuild once and retry.
                log(f"[stdio_line] stdin write failed ({e}); rebuilding")
                self._cleanup(session_id)
                sb = await self._get_sandbox(session_id)
                if not sb:
                    raise RuntimeError(f"sandbox rebuild failed for {session_id}")
                await self._write_stdin(sb.proc, content)
            sb.primed = True
            await self._read_turn(session_id, sb, emit)

    async def _read_turn(self, session_id: str, sb: _Sandbox, emit: EmitFn) -> None:
        proc = sb.proc
        accumulated = ""
        got_explicit_final = False
        got_content = False

        # One reader across the loop: a timed-out read leaves whatever it had
        # already pulled off the pipe in the reader's buffer, and the next turn
        # picks it up there rather than losing it.
        reader = LineReader(proc.stdout)
        while True:
            # Before any output, wait generously (LLM cold start). Once output
            # is flowing, a short inter-token silence ends the turn.
            timeout = self.SILENCE_TIMEOUT if got_content else self.FIRST_TOKEN_TIMEOUT
            try:
                line = await asyncio.wait_for(
                    reader.readline(), timeout=timeout)
            except asyncio.TimeoutError:
                break  # silence after content (or agent never responded)
            if not line:  # EOF
                if proc.returncode is not None:
                    self._cleanup(session_id)
                break

            raw = line.decode(errors="replace").strip()
            if not raw:
                continue

            # Try structured JSON first, raw text otherwise. ``got_content`` is
            # flipped only on *real* content/reasoning (not mere liveness), so a
            # cleaned-away startup banner can't trick us into finalizing before
            # a slow LLM produces its first real token.
            try:
                data = json.loads(raw)
                mtype = data.get("type")
                if mtype == "progress":
                    if data.get("subtype") == "reasoning":
                        got_content = True
                        await emit(AgentChunk(session_id=session_id,
                                              reasoning=data.get("content", "")))
                        continue
                    cleaned = _clean(data.get("content", ""))
                    if cleaned:
                        got_content = True
                        accumulated += cleaned + "\n"
                        await emit(AgentChunk(session_id=session_id,
                                              text=accumulated))
                    continue
                if mtype == "assistant":
                    cleaned = _clean(data.get("content", ""))
                    if cleaned:
                        accumulated += cleaned + "\n"
                    await emit(AgentChunk(session_id=session_id,
                                          text=accumulated, final=True))
                    got_explicit_final = True
                    break
                # Unknown JSON → treat as text
                cleaned = _clean(raw)
                if cleaned:
                    got_content = True
                    accumulated += cleaned + "\n"
                    await emit(AgentChunk(session_id=session_id, text=accumulated))
            except json.JSONDecodeError:
                cleaned = _clean(raw)
                if cleaned:
                    got_content = True
                    accumulated += cleaned + "\n"
                    await emit(AgentChunk(session_id=session_id, text=accumulated))

        if not got_explicit_final:
            await emit(AgentChunk(session_id=session_id,
                                  text=accumulated, final=True))

    async def cancel(self, session_id: str) -> None:
        log(f"[stdio_line] cancelling turn for session {session_id}")
        self._cleanup(session_id)

    async def stop(self) -> None:
        for sid in list(self._sandboxes.keys()):
            self._cleanup(sid)

