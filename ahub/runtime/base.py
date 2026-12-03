from abc import ABC, abstractmethod
from typing import Callable, Awaitable, Optional, Dict, Any

class BaseRuntime(ABC):
    """
    Abstract base class for all agent communication runtimes.
    Supports both Stdio (local) and WebSocket (remote) transports.
    """
    def __init__(self):
        self._output_handlers: list[Callable[[str], Awaitable[None]]] = []
        self._error_handlers: list[Callable[[str], Awaitable[None]]] = []
        self._status_handlers: list[Callable[[str], Awaitable[None]]] = []
        self._status: str = "stopped"

    @property
    def status(self) -> str:
        return self._status

    @status.setter
    def status(self, value: str):
        self._status = value

    @abstractmethod
    async def start(self):
        """Start the runtime or establish connection."""
        pass

    @abstractmethod
    def clone(self, cwd: Optional[str] = None) -> 'BaseRuntime':
        """Clone the runtime with optionally customized working directory."""
        pass

    @abstractmethod
    async def stop(self):
        """Stop the runtime or disconnect."""
        pass

    @abstractmethod
    async def send_input(self, text: str):
        """Send data to the agent."""
        pass

    def on_output(self, handler: Callable[[str], Awaitable[None]]):
        self._output_handlers.append(handler)

    def on_error(self, handler: Callable[[str], Awaitable[None]]):
        self._error_handlers.append(handler)

    def on_status(self, handler: Callable[[str], Awaitable[None]]):
        self._status_handlers.append(handler)

    async def _emit_output(self, line: str):
        for h in self._output_handlers:
            await h(line)

    async def _emit_error(self, text: str):
        for h in self._error_handlers:
            await h(text)

    async def _set_status(self, new_status: str):
        if self._status != new_status:
            self._status = new_status
            for h in self._status_handlers:
                await h(new_status)
