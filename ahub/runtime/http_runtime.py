import asyncio
import os
import aiohttp
import json
import time
from typing import Optional, Dict, Any, Callable, Awaitable
from .base import BaseRuntime
from ahub.line_stream import LineReader

class HttpRuntime(BaseRuntime):
    """
    Runtime for agents communicating via HTTP REST APIs.
    Supports optional subprocess management and SSE (Server-Sent Events) streaming.
    """
    def __init__(self, api_base_url: str, command: Optional[str] = None, 
                 cwd: Optional[str] = None, env: Optional[Dict[str, str]] = None):
        super().__init__()
        self.api_base_url = api_base_url.rstrip("/")
        self.command = command
        self.cwd = cwd
        self.env = env
        self._process: Optional[asyncio.subprocess.Process] = None
        self._session: Optional[aiohttp.ClientSession] = None
        self._is_sse = False

    def clone(self, cwd: Optional[str] = None) -> 'HttpRuntime':
        return HttpRuntime(
            api_base_url=self.api_base_url,
            command=self.command,
            cwd=cwd if cwd is not None else self.cwd,
            env=self.env.copy() if self.env else None
        )

    async def start(self):
        if self._status != "stopped":
            return

        # HTTP runtimes can invoke an arbitrary remote endpoint and optionally
        # spawn a companion local service. Both are local-only capabilities.
        from ahub.security import require_capability
        require_capability("server_url_adapter")
        if self.command:
            require_capability("local_process")

        await self._set_status("starting")
        
        # 1. Start subprocess if command provided
        if self.command:
            try:
                self._process = await asyncio.create_subprocess_shell(
                    self.command,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=self.cwd,
                    env={**os.environ, **(self.env or {})}
                )
                asyncio.create_task(self._read_stderr())
                print(f"[HttpRuntime] Subprocess started: {self.command}")
                # Wait for server to boot (basic strategy)
                await asyncio.sleep(3)
            except Exception as e:
                await self._emit_error(f"Failed to start subprocess: {e}")
                await self._set_status("stopped")
                return

        # 2. Initialize HTTP session
        if not self._session:
            self._session = aiohttp.ClientSession()

        await self._set_status("idle")

    async def stop(self):
        await self._set_status("stopping")
        
        if self._session:
            await self._session.close()
            self._session = None

        if self._process:
            try:
                self._process.terminate()
                await asyncio.wait_for(self._process.wait(), timeout=2.0)
            except Exception:
                try:
                    self._process.kill()
                except Exception:
                    pass
            self._process = None

        await self._set_status("stopped")

    async def _read_stderr(self):
        if not self._process or not self._process.stderr:
            return
        reader = LineReader(self._process.stderr)
        while True:
            line = await reader.readline()
            if not line:
                break
            await self._emit_error(line.decode().strip())

    async def send_input(self, text: str):
        """
        Sends message to the agent's /chat or equivalent endpoint.
        Handles both classic REST and SSE patterns.
        """
        if self.status == "stopped":
            await self.start()

        if not self._session:
            return

        try:
            # We assume a standard /chat endpoint for the unified protocol
            url = f"{self.api_base_url}/chat"
            payload = {"message": text}
            
            async with self._session.post(url, json=payload) as response:
                if response.status not in (200, 201):
                    await self._emit_error(f"HTTP Error {response.status}: {await response.text()}")
                    return

                # Detect if it's SSE
                content_type = response.headers.get("Content-Type", "")
                if "text/event-stream" in content_type:
                    await self._handle_sse(response)
                else:
                    # Simple response
                    reply = await response.text()
                    # Standardize to JSON line if it's not already
                    try:
                        json_reply = json.loads(reply)
                        await self._emit_output(json.dumps(json_reply))
                    except:
                        # Fallback for raw text
                        await self._emit_output(json.dumps({"type": "response", "content": reply}))
        except Exception as e:
            await self._emit_error(f"HTTP Request failed: {e}")

    async def _handle_sse(self, response: aiohttp.ClientResponse):
        """Parse SSE events and emit as output lines."""
        async for line in response.content:
            decoded = line.decode().strip()
            if not decoded.startswith("data:"):
                continue
            
            payload = decoded[5:].strip()
            if not payload:
                continue
            
            # Forward the raw data payload - UniversalAgent will handle the JSON logic
            await self._emit_output(payload)
