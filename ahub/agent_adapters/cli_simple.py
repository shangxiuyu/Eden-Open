"""Antigravity and Kratos CLI Agent adapters."""

from __future__ import annotations

import os
import sys
from typing import Optional

from ahub.cli_agent_base import CLIAgentBase
from ahub.cli_codecs import JsonContentCodec
from ahub.cli_runtime_registry import LaunchContext

class AntigravityAdapter(CLIAgentBase):
    """Antigravity Agent: a local python CLI bridge emitting `{content,
    is_streaming}` JSONL; session keyed by room id via `--session-id`."""

    require_zero_returncode = True
    runtime_id = "antigravity"
    use_runtime_launcher = True

    def __init__(self, name: str, agent_id: Optional[str] = None,
                 llm_config: Optional[str] = None, cwd: Optional[str] = None,
                 avatar: str = "", description: str = ""):
        super().__init__(name, agent_id, llm_config=llm_config, cwd=cwd,
                         avatar=avatar, description=description)
        # Anchor to this module's directory so the script resolves regardless of
        # cwd (the room working_dir is the subprocess cwd, not where we live).
        self.cli_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "utils", "antigravity_cli.py")

    def build_command(self, content: str, room_id: str, room) -> Optional[list]:
        return [sys.executable, self.cli_path, "--session-id", room_id]

    def build_runtime_context(self, content: str, room_id: str, room, cwd: str) -> LaunchContext:
        return LaunchContext(
            binary=sys.executable,
            cwd=cwd,
            extra_args=(self.cli_path, "--session-id", room_id),
        )

    def make_codec(self, room_id: str):
        return JsonContentCodec()


class KratosAdapter(CLIAgentBase):
    """Kratos data-analysis CLI bridge using room IDs as sessions."""

    require_zero_returncode = True
    runtime_id = "kratos"
    use_runtime_launcher = True

    def __init__(self, name: str, agent_id: Optional[str] = None,
                 llm_config: Optional[str] = None, cwd: Optional[str] = None,
                 avatar: str = "", description: str = ""):
        super().__init__(name, agent_id, llm_config=llm_config, cwd=cwd,
                         avatar=avatar, description=description)
        package_dir = os.path.dirname(os.path.dirname(__file__))
        self.cli_path = os.path.join(package_dir, "utils", "kratos_cli.py")
        self._kratos_venv = os.path.expanduser(
            "~/Downloads/kratos-main/.venv/bin/python"
        )
        self.python_path = (
            self._kratos_venv
            if os.path.exists(self._kratos_venv)
            else sys.executable
        )

    @property
    def status(self) -> str:
        return "idle" if os.path.exists(self._kratos_venv) else "not_installed"

    def build_command(self, content: str, room_id: str, room) -> Optional[list]:
        return [self.python_path, self.cli_path, "--session-id", room_id]

    def build_runtime_context(self, content: str, room_id: str, room, cwd: str) -> LaunchContext:
        return LaunchContext(
            binary=self.python_path,
            cwd=cwd,
            extra_args=(self.cli_path, "--session-id", room_id),
        )

    def make_codec(self, room_id: str):
        return JsonContentCodec()
