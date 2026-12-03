"""Antigravity and Gemini CLI Agent adapters."""

from __future__ import annotations

import os
import sys
from typing import Optional

from ahub.agent_runtime_helpers import get_llm_env_vars
from ahub.cli_agent_base import CLIAgentBase
from ahub.cli_codecs import JsonContentCodec, RawStreamCodec
from ahub.cli_runtime_registry import LaunchContext, get_cli_runtime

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


from pathlib import Path

# ==============================================================================
# Google Gemini CLI Agent Adapter
# ==============================================================================

class GeminiCLIAdapter(CLIAgentBase):
    """Google Gemini CLI: non-interactive YOLO (-y) mode, prompt via `-p` arg,
    raw console output streamed with ANSI stripped. No cross-process resume."""

    env_scope = "cli"
    env_extra = {"TERM": "dumb", "CI": "1", "NO_BROWSER": "1"}
    writes_prompt = False         # prompt is a `-p` arg; stdin is just closed
    strip_ansi_stderr = True
    runtime_id = "gemini-cli"
    use_runtime_launcher = True

    @property
    def gemini_bin(self) -> str:
        runtime = get_cli_runtime("gemini-cli")
        resolution = runtime.resolve()
        return resolution.path or runtime.fallback_path() or runtime.bin

    @property
    def has_auth(self) -> bool:
        """Check if Gemini credentials or API Key exist without interactive popups."""
        if any(os.environ.get(k) for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENAI_API_KEY", "AHUB_GEMINI_API_KEY")):
            return True
        if self.llm_config:
            try:
                from ahub.llm_config import get_llm_config
                cfg = get_llm_config(self.llm_config)
                if cfg and getattr(cfg, "api_key", None):
                    return True
            except Exception:
                pass
        home = Path.home()
        gemini_creds = home / ".gemini" / "oauth_creds.json"
        if gemini_creds.exists() and gemini_creds.stat().st_size > 0:
            return True
        return False

    def get_terminal_spec(self, room=None):
        """Terminal mode: native gemini TUI in the room working dir. Gemini CLI
        has no stable cross-process resume id, so the terminal starts fresh."""
        room_working_dir = self.working_dir
        if room is not None and getattr(room, "working_dir", None):
            room_working_dir = room.working_dir
        env = os.environ.copy()
        env.update(get_llm_env_vars(self.name, self.llm_config, scope="cli"))
        return {"cmd": [self.gemini_bin], "cwd": room_working_dir, "env": env}

    @property
    def status(self) -> str:
        if not os.path.exists(self.gemini_bin):
            return "not_installed"
        if not self.has_auth:
            return "unconfigured"
        return "idle"

    def build_command(self, content: str, room_id: str, room) -> Optional[list]:
        descriptor = get_cli_runtime("gemini-cli").prepare(
            self.build_runtime_context(content, room_id, room, self._room_cwd())
        )
        return list(descriptor.argv)

    def build_runtime_context(self, content: str, room_id: str, room, cwd: str) -> LaunchContext:
        """Provide the same resolved binary/env context to the shared runner."""
        if not self.has_auth:
            from ahub.cli_runtime_engine import RuntimeLaunchError
            raise RuntimeLaunchError(
                "Gemini CLI 尚未登录且未配置 GEMINI_API_KEY。\n\n"
                "为防止意外拉起浏览器弹窗，AHub 已安全拦截此调用。\n"
                "如需使用，请在系统环境变量中设置 `GEMINI_API_KEY`，或在终端手动运行一次 `gemini` 完成授权。"
            )
        model = "gemini-2.5-flash"
        if self.llm_config:
            try:
                from ahub.llm_config import get_llm_config
                cfg = get_llm_config(self.llm_config)
                if cfg and cfg.model:
                    model = "gemini-2.5-flash" if cfg.model == "deepseek-chat" else cfg.model
            except Exception:
                pass
        return LaunchContext(
            binary=self.gemini_bin,
            prompt=content,
            model=model,
            cwd=cwd,
        )

    def make_codec(self, room_id: str):
        return RawStreamCodec(strip_ansi_output=True)


# ==============================================================================
# Kimi Code CLI Agent Adapter
# ==============================================================================
