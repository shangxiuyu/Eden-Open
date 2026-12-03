"""GenericAgent Adapter for Eden / AHub.

Connects Eden to the self-evolving GenericAgent deployed on the desktop (/path/to/user/Desktop/GenericAgent).
Uses JSON content streaming over subprocess stdin/stdout.
"""

from __future__ import annotations

import os
import sys
from typing import Optional

from ahub.agent_runtime_helpers import get_llm_env_vars
from ahub.cli_agent_base import CLIAgentBase
from ahub.cli_codecs import JsonContentCodec
from ahub.cli_runtime_registry import LaunchContext, get_cli_runtime

class GenericAgentAdapter(CLIAgentBase):
    """GenericAgent: a self-evolving autonomous agent running via local CLI bridge."""

    require_zero_returncode = False
    runtime_id = "generic_agent"
    use_runtime_launcher = True

    def __init__(
        self,
        name: str = "GenericAgent",
        agent_id: Optional[str] = None,
        llm_config: Optional[str] = None,
        cwd: Optional[str] = None,
        avatar: str = "",
        description: str = "",
        ga_path: Optional[str] = None,
    ):
        super().__init__(
            name,
            agent_id,
            llm_config=llm_config,
            cwd=cwd,
            avatar=avatar,
            description=description,
        )
        package_dir = os.path.dirname(os.path.dirname(__file__))
        from pathlib import Path
        default_ga = str(Path.home() / "Desktop" / "GenericAgent")
        self.ga_path = os.path.expanduser(ga_path or os.environ.get("GENERIC_AGENT_PATH") or default_ga)
        self.python_path = sys.executable

    @property
    def status(self) -> str:
        return "idle" if os.path.exists(self.ga_path) else "not_installed"

    def build_command(self, content: str, room_id: str, room) -> Optional[list]:
        return [self.python_path, self.cli_path, "--session-id", room_id, "--ga-path", self.ga_path]

    def build_runtime_context(self, content: str, room_id: str, room, cwd: str) -> LaunchContext:
        return LaunchContext(
            binary=self.python_path,
            cwd=cwd,
            extra_args=(self.cli_path, "--session-id", room_id, "--ga-path", self.ga_path),
        )

    def make_codec(self, room_id: str):
        return JsonContentCodec()
