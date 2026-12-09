"""Declarative definitions for local coding-agent CLIs.

The registry is the compatibility boundary between Eden and local runtimes.
Common lifecycle code consumes these data objects; individual Agent classes can
continue to override behavior while a runtime is being migrated.
"""

from __future__ import annotations

import subprocess
import time
import os
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Callable, Iterable, Mapping, Optional

from .cli_resolver import CliResolution, resolve_cli


class PromptMode(str, Enum):
    ARGUMENT = "argument"
    STDIN = "stdin"
    JSONL = "jsonl"


class RuntimeAvailability(str, Enum):
    AVAILABLE = "available"
    NOT_INSTALLED = "not_installed"
    PROBE_FAILED = "probe_failed"
    TIMED_OUT = "timed_out"


class ProbeStatus(str, Enum):
    NOT_CONFIGURED = "not_configured"
    OK = "ok"
    FAILED = "failed"
    TIMED_OUT = "timed_out"


@dataclass(frozen=True)
class RuntimeProbeResult:
    """A redacted, bounded result for one side-effect-free CLI probe."""

    status: ProbeStatus
    detail: Optional[str] = None
    values: tuple[str, ...] = ()


@dataclass(frozen=True)
class LaunchContext:
    binary: str
    prompt: str = ""
    session_id: Optional[str] = None
    model: Optional[str] = None
    cwd: Optional[str] = None
    extra_args: tuple[str, ...] = ()


@dataclass(frozen=True)
class LaunchDescriptor:
    argv: tuple[str, ...]
    prompt_mode: PromptMode
    stream_format: str
    session_strategy: Optional[str]
    capabilities: frozenset[str]
    cwd: Optional[str] = None
    env: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RuntimeDetection:
    runtime_id: str
    availability: RuntimeAvailability
    resolution: CliResolution
    version: Optional[str] = None
    detail: Optional[str] = None
    duration_ms: int = 0
    models: tuple[str, ...] = ()
    model_probe: RuntimeProbeResult = field(
        default_factory=lambda: RuntimeProbeResult(ProbeStatus.NOT_CONFIGURED)
    )
    auth_probe: RuntimeProbeResult = field(
        default_factory=lambda: RuntimeProbeResult(ProbeStatus.NOT_CONFIGURED)
    )
    compatibility_probe: RuntimeProbeResult = field(
        default_factory=lambda: RuntimeProbeResult(ProbeStatus.NOT_CONFIGURED)
    )

    @property
    def auth_status(self) -> str:
        if self.auth_probe.status is ProbeStatus.NOT_CONFIGURED:
            return "unknown"
        if self.auth_probe.status is ProbeStatus.OK:
            return "ok"
        return "missing" if self.auth_probe.status is ProbeStatus.FAILED else "unknown"

    def public_metadata(self) -> dict[str, object]:
        """Return diagnostics that are safe to expose through the Agent API."""
        data: dict[str, object] = {
            "availability": self.availability.value,
            "executable": self.resolution.name,
            "authStatus": self.auth_status,
        }
        if self.resolution.path:
            data["path"] = self.resolution.path
        if self.version:
            data["version"] = self.version
        if self.models:
            data["models"] = list(self.models)
        if self.detail:
            data["detail"] = self.detail
        diagnostics = {
            "model": self.model_probe,
            "auth": self.auth_probe,
            "compatibility": self.compatibility_probe,
        }
        details = {
            name: result.detail
            for name, result in diagnostics.items()
            if result.status is not ProbeStatus.NOT_CONFIGURED and result.detail
        }
        if details:
            data["diagnostics"] = details
        return data


BuildArgs = Callable[[LaunchContext], Iterable[str]]


@dataclass(frozen=True)
class SessionPolicy:
    """How a runtime carries an upstream conversation across invocations."""

    strategy: Optional[str] = None
    capture: str = "none"  # none | stream | file | acp
    resume: str = "none"   # none | cli | acp_load
    stale_session: str = "retry_fresh"  # fail | retry_fresh | clear


@dataclass(frozen=True)
class TerminalPolicy:
    """Optional native TUI/PTY invocation for a runtime."""

    build_args: Optional[BuildArgs] = None
    session_strategy: Optional[str] = None
    transcript_sync: Optional[str] = None

    @property
    def supported(self) -> bool:
        return self.build_args is not None


@dataclass(frozen=True)
class AcpPolicy:
    """Declarative lifecycle facts for an ACP-over-stdio runtime."""

    enabled: bool = False
    launch_args: tuple[str, ...] = ()
    session_strategy: str = "new"
    supports_load: bool = True
    cancellation: str = "cancel"
    auto_approve_permissions: bool = True


@dataclass(frozen=True)
class McpPolicy:
    """How Eden may project its MCP registry into a runtime."""

    mode: str = "none"  # none | provider | project
    provider: Optional[str] = None


@dataclass(frozen=True)
class SkillPolicy:
    """How room/project skills are made visible to a runtime."""

    mode: str = "none"  # none | prompt | project
    env_var: Optional[str] = None
    staging_dir: Optional[str] = None


@dataclass(frozen=True)
class CliRuntimeDef:
    id: str
    display_name: str
    bin: str
    version_args: tuple[str, ...]
    build_args: BuildArgs
    stream_format: str
    prompt_mode: PromptMode
    env_var: Optional[str] = None
    fallback_paths: tuple[str, ...] = ()
    session_strategy: Optional[str] = None
    capabilities: frozenset[str] = frozenset()
    configured_path_key: Optional[str] = None
    version_timeout_seconds: float = 3.0
    fallback_bins: tuple[str, ...] = ()
    event_parser: Optional[str] = None
    session_policy: SessionPolicy = field(default_factory=SessionPolicy)
    terminal: TerminalPolicy = field(default_factory=TerminalPolicy)
    acp: AcpPolicy = field(default_factory=AcpPolicy)
    mcp_policy: McpPolicy = field(default_factory=McpPolicy)
    skill_policy: SkillPolicy = field(default_factory=SkillPolicy)
    auth_probe_args: tuple[str, ...] = ()
    model_probe_args: tuple[str, ...] = ()
    compatibility_probe_args: tuple[str, ...] = ()
    probe_timeout_seconds: float = 5.0
    # Profiles retain the launch/parser contract of a registered base runtime.
    # They can select a locally-installed compatible binary without creating a
    # second lifecycle implementation.
    base_runtime_id: Optional[str] = None
    profile_id: Optional[str] = None
    profile_env: Mapping[str, str] = field(default_factory=dict)
    default_model: Optional[str] = None
    profile_compatible: bool = True
    resolve_fn: Optional[Callable[[Optional[str]], CliResolution]] = None
    version_probe_fn: Optional[Callable[[str, float], RuntimeProbeResult]] = None

    def resolve(self, configured_path: Optional[str] = None) -> CliResolution:
        if self.resolve_fn is not None:
            return self.resolve_fn(configured_path)
        return resolve_cli(
            self.bin,
            configured_path=configured_path,
            env_var=self.env_var,
            fallback_bins=self.fallback_bins,
            fallback_paths=self.fallback_paths,
        )

    def fallback_path(self) -> Optional[str]:
        """Return the first declared fallback without duplicating path facts."""
        if not self.fallback_paths:
            return None
        return os.path.expandvars(os.path.expanduser(self.fallback_paths[0]))

    def prepare(self, context: LaunchContext, *, env: Optional[Mapping[str, str]] = None) -> LaunchDescriptor:
        return LaunchDescriptor(
            argv=tuple(self.build_args(context)),
            prompt_mode=self.prompt_mode,
            stream_format=self.stream_format,
            session_strategy=self.session_strategy,
            capabilities=self.capabilities,
            cwd=context.cwd,
            env=dict(env or {}),
        )

    def build_terminal_command(self, context: LaunchContext) -> Optional[tuple[str, ...]]:
        if not self.terminal.build_args:
            return None
        return tuple(self.terminal.build_args(context))

    def public_metadata(self) -> dict[str, object]:
        """Stable, non-sensitive runtime data suitable for Agent discovery."""
        metadata = {
            "id": self.id,
            "streamFormat": self.stream_format,
            "eventParser": self.event_parser or self.stream_format,
            "promptMode": self.prompt_mode.value,
            "sessionStrategy": self.session_policy.strategy or self.session_strategy,
            "capabilities": sorted(self.capabilities),
            "supportsTerminal": self.terminal.supported,
            "terminalSessionStrategy": self.terminal.session_strategy,
            "transcriptSync": self.terminal.transcript_sync,
            "acp": {
                "enabled": self.acp.enabled,
                "launchArgs": list(self.acp.launch_args),
                "sessionStrategy": self.acp.session_strategy,
                "supportsLoad": self.acp.supports_load,
                "cancellation": self.acp.cancellation,
            },
            "mcpPolicy": {
                "mode": self.mcp_policy.mode,
                "provider": self.mcp_policy.provider,
            },
            "skillPolicy": {
                "mode": self.skill_policy.mode,
                "envVar": self.skill_policy.env_var,
                "stagingDir": self.skill_policy.staging_dir,
            },
            "supportsLocalProfiles": self.profile_compatible,
        }
        if self.profile_id:
            metadata["profile"] = {
                "id": self.profile_id,
                "baseRuntimeId": self.base_runtime_id,
                "defaultModel": self.default_model,
            }
        return metadata


def _build_codex(context: LaunchContext) -> tuple[str, ...]:
    command = [
        context.binary,
        "exec",
        "-s",
        "danger-full-access",
        "--json",
        "--skip-git-repo-check",
    ]
    if context.session_id:
        command.extend(("resume", context.session_id, "-"))
    else:
        command.append("-")
    command.extend(context.extra_args)
    return tuple(command)


def _build_hermes(context: LaunchContext) -> tuple[str, ...]:
    command = [context.binary, "chat", "-Q", "-q", context.prompt]
    if context.session_id:
        command.extend(("--resume", context.session_id))
    command.extend(context.extra_args)
    return tuple(command)


def _build_kimi(context: LaunchContext) -> tuple[str, ...]:
    command = [context.binary, "--output-format", "stream-json"]
    if context.session_id:
        command.extend(("-S", context.session_id))
    if context.model:
        command.extend(("-m", context.model))
    command.extend(("-p", context.prompt))
    command.extend(context.extra_args)
    return tuple(command)


def _build_claude(context: LaunchContext) -> tuple[str, ...]:
    command = [
        context.binary,
        "--print",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
        "--permission-mode",
        "bypassPermissions",
    ]
    if context.session_id:
        command.extend(("--resume", context.session_id))
    command.extend(context.extra_args)
    return tuple(command)


def _build_opencode(context: LaunchContext) -> tuple[str, ...]:
    command = [context.binary, "serve"]
    command.extend(context.extra_args)
    return tuple(command)


def _build_pi_coding(context: LaunchContext) -> tuple[str, ...]:
    """Pi uses a persistent Node RPC sidecar, not a one-shot prompt flag."""
    return (context.binary, *context.extra_args)


def _build_codex_terminal(context: LaunchContext) -> tuple[str, ...]:
    command = [context.binary]
    if context.session_id:
        command.extend(("resume", context.session_id))
    return tuple(command)


def _build_hermes_terminal(context: LaunchContext) -> tuple[str, ...]:
    command = [context.binary, "--tui"]
    if context.session_id:
        command.extend(("--resume", context.session_id))
    return tuple(command)


def _build_qwen(context: LaunchContext) -> tuple[str, ...]:
    command = [context.binary]
    command.extend(context.extra_args)
    return tuple(command)


def _build_qwen_terminal(context: LaunchContext) -> tuple[str, ...]:
    return (context.binary,)


def _build_minimax_code(context: LaunchContext) -> tuple[str, ...]:
    command = [
        context.binary,
        "exec",
        "--output-format", "stream-json",
        "--permission", "smart",
    ]
    if context.cwd:
        command.extend(("--cwd", context.cwd))
    if context.session_id:
        command.extend(("--session", context.session_id))
    if context.model:
        command.extend(("--model", context.model))
    command.extend(context.extra_args)
    if context.prompt:
        command.append(context.prompt)
    return tuple(command)


def _build_minimax_code_terminal(context: LaunchContext) -> tuple[str, ...]:
    command = [context.binary]
    if context.session_id:
        command.extend(("--session", context.session_id))
    return tuple(command)


def _build_kimi_terminal(context: LaunchContext) -> tuple[str, ...]:
    command = [context.binary]
    if context.session_id:
        command.extend(("-S", context.session_id))
    return tuple(command)


def _build_grok(context: LaunchContext) -> tuple[str, ...]:
    # Grok accepts a pre-minted UUID for a new session (`--session-id`), unlike
    # kimi which can only resume. The stream's terminal `end` record reports the
    # id back, so the codec captures whichever id was actually used.
    command = [
        context.binary,
        "--output-format", "streaming-json",
        "--permission-mode", "bypassPermissions",
    ]
    if context.session_id:
        command.extend(("--resume", context.session_id))
    else:
        command.extend(("--session-id", str(uuid.uuid4())))
    if context.model:
        command.extend(("--model", context.model))
    command.extend(("-p", context.prompt))
    command.extend(context.extra_args)
    return tuple(command)


def _build_claude_terminal(context: LaunchContext) -> tuple[str, ...]:
    command = [context.binary]
    if context.session_id:
        command.extend(("--resume", context.session_id))
    return tuple(command)


def _build_pi_coding_terminal(context: LaunchContext) -> tuple[str, ...]:
    return (context.binary, *context.extra_args)


def _build_opencode_terminal(context: LaunchContext) -> tuple[str, ...]:
    return (context.binary,)


def _build_grok_terminal(context: LaunchContext) -> tuple[str, ...]:
    command = [context.binary]
    if context.session_id:
        command.extend(("--resume", context.session_id))
    return tuple(command)


def _resolve_workbuddy_runtime(configured_path: Optional[str] = None) -> CliResolution:
    from .workbuddy_runtime import resolve_workbuddy_cli_resolution

    return resolve_workbuddy_cli_resolution(configured_path)


def _probe_workbuddy_version_result(executable: str, timeout_seconds: float) -> RuntimeProbeResult:
    from .workbuddy_runtime import probe_workbuddy_version

    ok, detail = probe_workbuddy_version(executable, timeout_seconds=timeout_seconds)
    if ok:
        return RuntimeProbeResult(ProbeStatus.OK, detail)
    if detail and "timed out" in detail.lower():
        return RuntimeProbeResult(ProbeStatus.TIMED_OUT, detail)
    return RuntimeProbeResult(ProbeStatus.FAILED, detail)


def _build_workbuddy(context: LaunchContext) -> tuple[str, ...]:
    from .workbuddy_runtime import build_workbuddy_acp_launch

    launch = build_workbuddy_acp_launch(
        configured_path=context.binary or None,
        extra_args=context.extra_args,
    )
    return launch.command


def _resolve_dsh_runtime(configured_path: Optional[str] = None) -> CliResolution:
    from .deepseek_harness_runtime import resolve_dsh_cli_resolution

    return resolve_dsh_cli_resolution(configured_path)


def _probe_dsh_version_result(executable: str, timeout_seconds: float) -> RuntimeProbeResult:
    from .deepseek_harness_runtime import probe_dsh_version

    ok, detail = probe_dsh_version(executable, timeout_seconds=timeout_seconds)
    if ok:
        return RuntimeProbeResult(ProbeStatus.OK, detail)
    if detail and "timed out" in detail.lower():
        return RuntimeProbeResult(ProbeStatus.TIMED_OUT, detail)
    return RuntimeProbeResult(ProbeStatus.FAILED, detail)


def _build_dsh(context: LaunchContext) -> tuple[str, ...]:
    from .deepseek_harness_runtime import build_dsh_acp_launch

    launch = build_dsh_acp_launch(
        configured_path=context.binary or None,
        extra_args=context.extra_args,
    )
    return launch.command


def _resolve_antigravity_runtime(configured_path: Optional[str] = None) -> CliResolution:
    from .antigravity_runtime import resolve_antigravity_cli_resolution

    return resolve_antigravity_cli_resolution(configured_path)


def _probe_antigravity_version_result(executable: str, timeout_seconds: float) -> RuntimeProbeResult:
    from .antigravity_runtime import probe_antigravity_version

    ok, detail = probe_antigravity_version(executable, timeout_seconds=timeout_seconds)
    if ok:
        return RuntimeProbeResult(ProbeStatus.OK, detail)
    if detail and "timed out" in detail.lower():
        return RuntimeProbeResult(ProbeStatus.TIMED_OUT, detail)
    return RuntimeProbeResult(ProbeStatus.FAILED, detail)


def _build_antigravity(context: LaunchContext) -> tuple[str, ...]:
    from .antigravity_runtime import build_antigravity_acp_launch

    launch = build_antigravity_acp_launch(
        configured_path=context.binary or None,
        extra_args=context.extra_args,
    )
    return launch.command


_RUNTIME_DEFS: tuple[CliRuntimeDef, ...] = (
    CliRuntimeDef(
        id="codex",
        display_name="Codex",
        bin="codex",
        env_var="AHUB_CODEX_BIN",
        fallback_paths=(
            "/Applications/ChatGPT.app/Contents/Resources/codex",
            "/Applications/Codex.app/Contents/Resources/codex",
        ),
        version_args=("--version",),
        build_args=_build_codex,
        stream_format="codex-jsonl",
        prompt_mode=PromptMode.STDIN,
        session_strategy="codex-native-thread",
        capabilities=frozenset({"native_resume", "terminal_handoff", "structured_events"}),
        event_parser="codex",
        session_policy=SessionPolicy("codex-native-thread", "stream", "cli"),
        terminal=TerminalPolicy(_build_codex_terminal, "codex-native-thread", "codex-rollout"),
        mcp_policy=McpPolicy("provider", "codex"),
        auth_probe_args=("login", "status"),
    ),
    CliRuntimeDef(
        id="hermes",
        display_name="Hermes",
        bin="hermes",
        env_var="AHUB_HERMES_BIN",
        fallback_paths=(
            "~/.local/bin/hermes",
            "~/.hermes/hermes-agent/.hermes/bin/hermes",
            "~/.hermes/bin/hermes",
        ),
        version_args=("--version",),
        build_args=_build_hermes,
        stream_format="hermes-text",
        prompt_mode=PromptMode.ARGUMENT,
        session_strategy="hermes-native-session",
        capabilities=frozenset({"native_resume", "terminal_handoff"}),
        session_policy=SessionPolicy("hermes-native-session", "stream", "cli"),
        terminal=TerminalPolicy(_build_hermes_terminal, "hermes-native-session", "hermes-session-file"),
        acp=AcpPolicy(enabled=True, launch_args=("acp",), session_strategy="new", supports_load=True),
        mcp_policy=McpPolicy("project", "acp-session"),
        event_parser="plain",
        profile_compatible=False,
    ),
    CliRuntimeDef(
        id="workbuddy",
        display_name="WorkBuddy",
        bin="workbuddy",
        env_var="AHUB_WORKBUDDY_COMMAND",
        fallback_paths=(
            "/Applications/WorkBuddy AI.app/Contents/MacOS/Electron",
            "/Applications/WorkBuddy.app/Contents/MacOS/Electron",
            "~/Applications/WorkBuddy AI.app/Contents/MacOS/Electron",
            "~/Applications/WorkBuddy.app/Contents/MacOS/Electron",
            "/opt/WorkBuddy/workbuddy",
        ),
        version_args=("--version",),
        build_args=_build_workbuddy,
        stream_format="plain",
        prompt_mode=PromptMode.ARGUMENT,
        session_strategy="workbuddy-acp-session",
        capabilities=frozenset({"native_resume", "structured_events"}),
        acp=AcpPolicy(enabled=True, launch_args=("--acp",), session_strategy="new", supports_load=True),
        mcp_policy=McpPolicy("project", "acp-session"),
        event_parser="acp",
        session_policy=SessionPolicy("workbuddy-acp-session", "acp", "acp_load"),
        profile_compatible=False,
        resolve_fn=_resolve_workbuddy_runtime,
        version_probe_fn=_probe_workbuddy_version_result,
    ),
    CliRuntimeDef(
        id="deepseek-harness",
        display_name="DeepSeek Harness",
        bin="dsh",
        env_var="AHUB_DSH_BIN",
        fallback_paths=(
            "/Applications/DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh",
            "~/Applications/DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh",
            "/opt/DeepSeek Harness/resources/runtime/cli/bin/dsh",
        ),
        version_args=("--version",),
        build_args=_build_dsh,
        stream_format="plain",
        prompt_mode=PromptMode.ARGUMENT,
        session_strategy="dsh-acp-session",
        capabilities=frozenset({"native_resume", "structured_events"}),
        acp=AcpPolicy(enabled=True, launch_args=("--profile", "acp"), session_strategy="new", supports_load=True),
        mcp_policy=McpPolicy("project", "acp-session"),
        event_parser="acp",
        session_policy=SessionPolicy("dsh-acp-session", "acp", "acp_load"),
        profile_compatible=False,
        resolve_fn=_resolve_dsh_runtime,
        version_probe_fn=_probe_dsh_version_result,
    ),
    CliRuntimeDef(
        id="qwen-code",
        display_name="Qwen Code",
        bin="qwen",
        env_var="AHUB_QWEN_BIN",
        fallback_paths=(
            "~/.eden/runtime/node/bin/qwen",
            "~/.eden/runtime/node/bin/qwen-code",
            "/opt/homebrew/bin/qwen",
            "/opt/homebrew/bin/qwen-code",
            "/usr/local/bin/qwen",
            "/usr/local/bin/qwen-code",
        ),
        version_args=("--version",),
        build_args=_build_qwen,
        stream_format="plain",
        prompt_mode=PromptMode.ARGUMENT,
        session_strategy="stateless-terminal",
        capabilities=frozenset({"terminal_handoff"}),
        session_policy=SessionPolicy("stateless-terminal", "none", "cli"),
        terminal=TerminalPolicy(_build_qwen_terminal, "stateless-terminal", "qwen-session-file"),
        acp=AcpPolicy(enabled=True, launch_args=("--acp",), session_strategy="new", supports_load=True),
        mcp_policy=McpPolicy("project", "acp-session"),
        event_parser="plain",
        profile_compatible=False,
    ),
    CliRuntimeDef(
        id="minimax-code",
        display_name="MiniMax Code",
        bin="mcode",
        env_var="AHUB_MCODE_BIN",
        fallback_paths=(
            "~/.minimax-code/bin/mcode",
            "~/.local/bin/mcode",
            "~/.eden/runtime/node/bin/mcode",
            "/opt/homebrew/bin/mcode",
            "/usr/local/bin/mcode",
        ),
        version_args=("--version",),
        build_args=_build_minimax_code,
        stream_format="plain",
        prompt_mode=PromptMode.ARGUMENT,
        session_strategy="minimax-acp-session",
        capabilities=frozenset({"native_resume", "terminal_handoff", "structured_events"}),
        session_policy=SessionPolicy("minimax-acp-session", "acp", "acp_load"),
        terminal=TerminalPolicy(_build_minimax_code_terminal, "minimax-native-session", None),
        acp=AcpPolicy(enabled=True, launch_args=("acp",), session_strategy="new", supports_load=True),
        mcp_policy=McpPolicy("project", "acp-session"),
        event_parser="acp",
        profile_compatible=False,
    ),
    CliRuntimeDef(
        id="kimi",
        display_name="Kimi Code",
        bin="kimi",
        env_var="AHUB_KIMI_BIN",
        fallback_paths=("~/.kimi-code/bin/kimi",),
        version_args=("--version",),
        build_args=_build_kimi,
        stream_format="kimi-stream-json",
        prompt_mode=PromptMode.ARGUMENT,
        session_strategy="kimi-native-session",
        capabilities=frozenset({"native_resume", "terminal_handoff", "structured_events"}),
        event_parser="kimi",
        session_policy=SessionPolicy("kimi-native-session", "file", "cli"),
        terminal=TerminalPolicy(_build_kimi_terminal, "kimi-native-session", "kimi-wire-file"),
        mcp_policy=McpPolicy("provider", "kimi"),
    ),
    CliRuntimeDef(
        id="grok",
        display_name="Grok",
        bin="grok",
        env_var="AHUB_GROK_BIN",
        fallback_paths=("/opt/homebrew/bin/grok", "~/.grok/bin/grok"),
        version_args=("--version",),
        build_args=_build_grok,
        stream_format="grok-stream-json",
        prompt_mode=PromptMode.ARGUMENT,
        session_strategy="grok-native-session",
        capabilities=frozenset({"native_resume", "terminal_handoff", "structured_events"}),
        event_parser="grok",
        session_policy=SessionPolicy("grok-native-session", "stream", "cli"),
        terminal=TerminalPolicy(_build_grok_terminal, "grok-native-session", "grok-session-file"),
        # Grok authenticates via `grok login` OAuth, not API keys; MCP lives in
        # ~/.grok/config.toml and is user-managed for now.
        mcp_policy=McpPolicy("none"),
    ),
    CliRuntimeDef(
        id="claude-code",
        display_name="Claude Code",
        bin="claude",
        env_var="AHUB_CLAUDE_BIN",
        fallback_paths=(
            "/opt/homebrew/bin/claude",
            "/usr/local/bin/claude",
            "~/.claude/local/claude",
        ),
        version_args=("--version",),
        build_args=_build_claude,
        stream_format="claude-stream-json",
        prompt_mode=PromptMode.JSONL,
        session_strategy="claude-native-session",
        capabilities=frozenset({"native_resume", "terminal_handoff", "structured_events"}),
        event_parser="claude",
        session_policy=SessionPolicy("claude-native-session", "stream", "cli"),
        terminal=TerminalPolicy(_build_claude_terminal, "claude-native-session", None),
        mcp_policy=McpPolicy("provider", "claude"),
    ),
    CliRuntimeDef(
        id="opencode",
        display_name="OpenCode",
        bin="opencode",
        fallback_bins=("opencode-cli",),
        fallback_paths=(
            "~/.opencode/bin/opencode",
            "~/.local/bin/opencode",
        ),
        version_args=("--version",),
        build_args=_build_opencode,
        stream_format="opencode-sse",
        prompt_mode=PromptMode.JSONL,
        session_strategy="opencode-native-session",
        capabilities=frozenset({"native_resume", "terminal_handoff", "structured_events"}),
        event_parser="opencode",
        session_policy=SessionPolicy("opencode-native-session", "stream", "cli"),
        terminal=TerminalPolicy(_build_opencode_terminal, "opencode-native-session", "opencode-session"),
        mcp_policy=McpPolicy("provider", "opencode"),
        profile_compatible=False,
    ),
    CliRuntimeDef(
        id="pi-coding",
        display_name="Pi Coding Agent",
        bin="node",
        env_var="AHUB_PI_NODE_PATH",
        fallback_paths=(
            "/opt/homebrew/bin/node",
            "/opt/homebrew/opt/node/bin/node",
            "/opt/homebrew/opt/node@22/bin/node",
        ),
        version_args=("--version",),
        build_args=_build_pi_coding,
        stream_format="pi-jsonl",
        prompt_mode=PromptMode.JSONL,
        session_strategy="pi-native-session",
        capabilities=frozenset({"native_resume", "terminal_handoff", "structured_events"}),
        event_parser="json-content",
        session_policy=SessionPolicy("pi-native-session", "stream", "cli"),
        terminal=TerminalPolicy(_build_pi_coding_terminal, "pi-native-session", None),
        skill_policy=SkillPolicy("project", staging_dir=".pi/eden-sessions"),
        profile_compatible=False,
    ),
    CliRuntimeDef(
        id="antigravity",
        display_name="Antigravity",
        bin="agy",
        env_var="AHUB_AGY_BIN",
        fallback_paths=(
            "~/.gemini/bin/agy",
            "~/.local/bin/agy",
            "/opt/homebrew/bin/agy",
            "/usr/local/bin/agy",
        ),
        version_args=("--version",),
        build_args=_build_antigravity,
        stream_format="plain",
        prompt_mode=PromptMode.ARGUMENT,
        session_strategy="antigravity-acp-session",
        capabilities=frozenset({"native_resume", "structured_events"}),
        acp=AcpPolicy(
            enabled=True,
            launch_args=("acp", "--dangerously-skip-permissions"),
            session_strategy="new",
            supports_load=True,
        ),
        mcp_policy=McpPolicy("project", "acp-session"),
        event_parser="acp",
        session_policy=SessionPolicy("antigravity-acp-session", "acp", "acp_load"),
        profile_compatible=False,
        resolve_fn=_resolve_antigravity_runtime,
        version_probe_fn=_probe_antigravity_version_result,
    ),
    CliRuntimeDef(
        id="kratos",
        display_name="Kratos",
        bin="python3",
        version_args=("--version",),
        build_args=_build_pi_coding,
        stream_format="json-content",
        prompt_mode=PromptMode.STDIN,
        session_strategy="room-argument",
        event_parser="json-content",
        session_policy=SessionPolicy("room-argument", "none", "none"),
        profile_compatible=False,
    ),
    CliRuntimeDef(
        id="generic_agent",
        display_name="GenericAgent",
        bin="python3",
        version_args=("--version",),
        build_args=_build_pi_coding,
        stream_format="json-content",
        prompt_mode=PromptMode.STDIN,
        session_strategy="room-argument",
        event_parser="json-content",
        session_policy=SessionPolicy("room-argument", "none", "none"),
        profile_compatible=False,
    ),
)


_BUILTIN_PARSER_IDS = frozenset({"acp", "claude", "codex", "grok", "json-content", "kimi", "opencode", "plain"})


def _validate_definitions(definitions: Iterable[CliRuntimeDef]) -> dict[str, CliRuntimeDef]:
    registry: dict[str, CliRuntimeDef] = {}
    for definition in definitions:
        if not definition.id or definition.id != definition.id.strip():
            raise ValueError("CLI runtime ids must be non-empty, trimmed strings")
        if definition.id in registry:
            raise ValueError(f"Duplicate CLI runtime id: {definition.id}")
        parser_id = definition.event_parser or definition.stream_format
        if parser_id not in _BUILTIN_PARSER_IDS:
            raise ValueError(f"Unknown CLI parser for {definition.id}: {parser_id}")
        if definition.mcp_policy.mode not in {"none", "provider", "project"}:
            raise ValueError(f"Invalid MCP policy mode for {definition.id}")
        if definition.mcp_policy.mode == "provider" and not definition.mcp_policy.provider:
            raise ValueError(f"MCP provider is required for {definition.id}")
        if definition.skill_policy.mode not in {"none", "prompt", "project"}:
            raise ValueError(f"Invalid Skill policy mode for {definition.id}")
        if definition.acp.cancellation not in {"cancel", "terminate", "none"}:
            raise ValueError(f"Invalid ACP cancellation policy for {definition.id}")
        if definition.acp.enabled and not definition.acp.launch_args:
            raise ValueError(f"ACP launch args are required for {definition.id}")
        registry[definition.id] = definition
    return registry


_REGISTRY = _validate_definitions(_RUNTIME_DEFS)
_LOCAL_PROFILE_REGISTRY: dict[str, CliRuntimeDef] = {}
_LOCAL_PROFILE_SOURCE: Optional[str] = None
_DETECTION_CACHE_TTL_SECONDS = 15.0
_DETECTION_CACHE: dict[tuple[str, Optional[str]], tuple[float, RuntimeDetection]] = {}

# Factory/config names are intentionally separate from runtime ids. This keeps
# old `kind` values stable while allowing a future CLI family to expose more
# than one launch profile.
_KIND_TO_RUNTIME_ID = {
    "codex": "codex",
    "hermes": "hermes",
    "workbuddy": "workbuddy",
    "deepseek-harness": "deepseek-harness",
    "deepseek_harness": "deepseek-harness",
    "kimi": "kimi",
    "grok": "grok",
    "claude_wrapper": "claude-code",
    "opencode": "opencode",
    "pi_coding_agent": "pi-coding",
    "antigravity": "antigravity",
    "kratos": "kratos",
    "generic_agent": "generic_agent",
    "genericagent": "generic_agent",
    "qwen": "qwen-code",
    "qwen-code": "qwen-code",
    "minimax-code": "minimax-code",
    "minimax_code": "minimax-code",
    "mcode": "minimax-code",
}


def iter_cli_runtimes(*, include_profiles: bool = True) -> tuple[CliRuntimeDef, ...]:
    """Return built-ins and, by default, configured local compatibility profiles."""
    profiles = tuple(_LOCAL_PROFILE_REGISTRY.values()) if include_profiles else ()
    return (*_RUNTIME_DEFS, *profiles)


def get_cli_runtime(runtime_id: str) -> CliRuntimeDef:
    try:
        return _REGISTRY.get(runtime_id) or _LOCAL_PROFILE_REGISTRY[runtime_id]
    except KeyError as exc:
        raise KeyError(f"Unknown CLI runtime: {runtime_id}") from exc


def runtime_for_agent_kind(kind: Optional[str]) -> Optional[CliRuntimeDef]:
    runtime_id = _KIND_TO_RUNTIME_ID.get(str(kind or "").strip().lower())
    return _REGISTRY.get(runtime_id) if runtime_id else None


class RuntimeProfileConfigurationError(ValueError):
    """Raised when a local profile cannot safely inherit a runtime contract."""


_PROFILE_ID_RE = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


def _string_tuple(value: object, field_name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) and item.strip() for item in value):
        raise RuntimeProfileConfigurationError(f"{field_name} must be a string or a list of non-empty strings")
    return tuple(item.strip() for item in value)


def _profile_env(value: object, profile_id: str) -> Mapping[str, str]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise RuntimeProfileConfigurationError(f"Profile '{profile_id}' env must be a mapping")
    env: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not _ENV_KEY_RE.fullmatch(key):
            raise RuntimeProfileConfigurationError(f"Profile '{profile_id}' has an invalid environment variable name")
        if not isinstance(item, (str, int, float, bool)):
            raise RuntimeProfileConfigurationError(f"Profile '{profile_id}' env values must be scalar strings")
        text = str(item)
        if len(text) > 8192:
            raise RuntimeProfileConfigurationError(f"Profile '{profile_id}' environment value is too long")
        env[key] = text
    return env


def configure_local_runtime_profiles(raw_profiles: object, *, source: Optional[str] = None) -> tuple[CliRuntimeDef, ...]:
    """Install profiles declared by the local Eden configuration.

    A profile never supplies argv builders, parsers, or a shell command. It must
    extend one built-in runtime and only selects a compatible executable plus
    non-sensitive launch defaults. This preserves the registry as the single
    process boundary while still supporting new local CLI distributions.
    """
    if raw_profiles is None:
        raw_profiles = []
    if not isinstance(raw_profiles, list):
        raise RuntimeProfileConfigurationError("runtime_profiles must be a list")

    configured: dict[str, CliRuntimeDef] = {}
    for raw in raw_profiles:
        if not isinstance(raw, Mapping):
            raise RuntimeProfileConfigurationError("Each runtime profile must be a mapping")
        profile_id = raw.get("id")
        extends = raw.get("extends")
        if not isinstance(profile_id, str) or not _PROFILE_ID_RE.fullmatch(profile_id):
            raise RuntimeProfileConfigurationError("Runtime profile id must be a lowercase kebab-case identifier")
        if profile_id in _REGISTRY or profile_id in configured:
            raise RuntimeProfileConfigurationError(f"Duplicate runtime profile id: {profile_id}")
        if not isinstance(extends, str) or extends not in _REGISTRY:
            raise RuntimeProfileConfigurationError(
                f"Profile '{profile_id}' must extend a built-in runtime id"
            )
        base = _REGISTRY[extends]
        if not base.profile_compatible:
            raise RuntimeProfileConfigurationError(
                f"Profile '{profile_id}' cannot extend '{extends}' because it uses a managed transport"
            )
        binary = raw.get("bin", raw.get("binary", base.bin))
        if not isinstance(binary, str) or not binary.strip():
            raise RuntimeProfileConfigurationError(f"Profile '{profile_id}' binary must be a non-empty string")
        display_name = raw.get("display_name", raw.get("displayName", profile_id))
        if not isinstance(display_name, str) or not display_name.strip() or len(display_name) > 120:
            raise RuntimeProfileConfigurationError(f"Profile '{profile_id}' display name is invalid")
        default_model = raw.get("default_model", raw.get("defaultModel"))
        if default_model is not None and (not isinstance(default_model, str) or not default_model.strip()):
            raise RuntimeProfileConfigurationError(f"Profile '{profile_id}' default model must be a non-empty string")
        env_var = raw.get("env_var", raw.get("envVar", base.env_var))
        if env_var is not None and (not isinstance(env_var, str) or not _ENV_KEY_RE.fullmatch(env_var)):
            raise RuntimeProfileConfigurationError(f"Profile '{profile_id}' env_var is invalid")
        configured[profile_id] = replace(
            base,
            id=profile_id,
            display_name=display_name.strip(),
            bin=binary.strip(),
            env_var=env_var,
            fallback_bins=_string_tuple(raw.get("fallback_bins", raw.get("fallbackBins")), "fallback_bins") or base.fallback_bins,
            fallback_paths=_string_tuple(raw.get("fallback_paths", raw.get("fallbackPaths")), "fallback_paths") or base.fallback_paths,
            base_runtime_id=base.id,
            profile_id=profile_id,
            profile_env=_profile_env(raw.get("env"), profile_id),
            default_model=default_model.strip() if isinstance(default_model, str) else None,
        )

    global _LOCAL_PROFILE_REGISTRY, _LOCAL_PROFILE_SOURCE
    _LOCAL_PROFILE_REGISTRY = _validate_definitions(configured.values())
    _LOCAL_PROFILE_SOURCE = source
    _DETECTION_CACHE.clear()
    return tuple(_LOCAL_PROFILE_REGISTRY.values())


def iter_local_runtime_profiles() -> tuple[CliRuntimeDef, ...]:
    return tuple(_LOCAL_PROFILE_REGISTRY.values())


def detect_cli_runtime(
    runtime_id: str,
    *,
    configured_path: Optional[str] = None,
) -> RuntimeDetection:
    definition = get_cli_runtime(runtime_id)
    return detect_runtime_definition(definition, configured_path=configured_path)


def _redact_probe_text(value: str, *, limit: int = 500) -> str:
    """Keep discovery diagnostics actionable without exposing credentials."""
    import re

    text = (value or "").strip()
    text = re.sub(r"(?i)(api[_ -]?key|token|password|secret)\s*[:=]\s*\S+", r"\1=***", text)
    return text[:limit]


def _run_probe(
    executable: str,
    args: tuple[str, ...],
    *,
    timeout_seconds: float,
    values: bool = False,
) -> RuntimeProbeResult:
    if not args:
        return RuntimeProbeResult(ProbeStatus.NOT_CONFIGURED)
    try:
        result = subprocess.run(
            [executable, *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return RuntimeProbeResult(ProbeStatus.TIMED_OUT, f"Probe timed out after {timeout_seconds:g}s")
    except OSError as exc:
        return RuntimeProbeResult(ProbeStatus.FAILED, _redact_probe_text(str(exc)))

    output = _redact_probe_text(result.stdout or "")
    if result.returncode != 0:
        return RuntimeProbeResult(
            ProbeStatus.FAILED,
            output or f"Probe exited with {result.returncode}",
        )
    parsed_values = tuple(line.strip() for line in output.splitlines() if line.strip()) if values else ()
    return RuntimeProbeResult(ProbeStatus.OK, output or None, parsed_values)


def detect_runtime_definition(
    definition: CliRuntimeDef,
    *,
    configured_path: Optional[str] = None,
) -> RuntimeDetection:
    """Detect one runtime and isolate its optional post-version probes.

    The version command is the availability gate. Model, auth, and compatibility
    probes run in parallel afterwards so a slow optional probe never blocks
    another result or changes the executable selected for launch.
    """
    started = time.monotonic()
    resolution = definition.resolve(configured_path)
    if not resolution.found or not resolution.path:
        return RuntimeDetection(
            runtime_id=definition.id,
            availability=RuntimeAvailability.NOT_INSTALLED,
            resolution=resolution,
            detail=f"Executable '{definition.bin}' was not found",
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    if definition.version_probe_fn is not None:
        version_probe = definition.version_probe_fn(
            resolution.path,
            definition.version_timeout_seconds,
        )
    else:
        version_probe = _run_probe(
            resolution.path,
            definition.version_args,
            timeout_seconds=definition.version_timeout_seconds,
        )
    if version_probe.status is ProbeStatus.TIMED_OUT:
        return RuntimeDetection(
            runtime_id=definition.id,
            availability=RuntimeAvailability.TIMED_OUT,
            resolution=resolution,
            detail=f"Version probe timed out after {definition.version_timeout_seconds:g}s",
            duration_ms=int((time.monotonic() - started) * 1000),
        )
    if version_probe.status is ProbeStatus.FAILED:
        return RuntimeDetection(
            runtime_id=definition.id,
            availability=RuntimeAvailability.PROBE_FAILED,
            resolution=resolution,
            detail=version_probe.detail,
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    with ThreadPoolExecutor(max_workers=3) as executor:
        model_future = executor.submit(
            _run_probe, resolution.path, definition.model_probe_args,
            timeout_seconds=definition.probe_timeout_seconds, values=True,
        )
        auth_future = executor.submit(
            _run_probe, resolution.path, definition.auth_probe_args,
            timeout_seconds=definition.probe_timeout_seconds,
        )
        compatibility_future = executor.submit(
            _run_probe, resolution.path, definition.compatibility_probe_args,
            timeout_seconds=definition.probe_timeout_seconds,
        )
        model_probe = model_future.result()
        auth_probe = auth_future.result()
        compatibility_probe = compatibility_future.result()
    return RuntimeDetection(
        runtime_id=definition.id,
        availability=RuntimeAvailability.AVAILABLE,
        resolution=resolution,
        version=version_probe.detail,
        duration_ms=int((time.monotonic() - started) * 1000),
        models=model_probe.values,
        model_probe=model_probe,
        auth_probe=auth_probe,
        compatibility_probe=compatibility_probe,
    )


def detect_cli_runtimes(
    *,
    configured_paths: Optional[Mapping[str, str]] = None,
) -> tuple[RuntimeDetection, ...]:
    """Probe every registered runtime without letting one failure hide another.

    This is intentionally opt-in: adapters keep their lightweight path-only
    status checks, while callers that need an explicit diagnostics view can ask
    for version probes.  A bad third-party executable or resolver therefore
    becomes one ``probe_failed`` record rather than aborting agent discovery.
    """
    configured_paths = configured_paths or {}
    results: list[RuntimeDetection] = []
    for definition in iter_cli_runtimes():
        started = time.monotonic()
        try:
            result = detect_cli_runtime(
                definition.id,
                configured_path=configured_paths.get(definition.id),
            )
        except Exception as exc:  # Individual CLI integrations must be isolated.
            result = RuntimeDetection(
                runtime_id=definition.id,
                availability=RuntimeAvailability.PROBE_FAILED,
                resolution=CliResolution(name=definition.bin, path=None, checked=[]),
                detail=f"Unexpected runtime probe error: {exc}",
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        results.append(result)
    return tuple(results)


def cached_runtime_detection(
    runtime_id: str,
    *,
    configured_path: Optional[str] = None,
    force: bool = False,
) -> RuntimeDetection:
    """Return a short-lived discovery result for UI/catalog consumers.

    Agent-list broadcasts intentionally remain path-only. The connect catalog
    needs richer diagnostics, but it must not run `--version` and auth probes
    once per render. Cache results briefly and always key by an explicit path
    override so a settings change cannot reuse a stale executable result.
    """
    key = (runtime_id, configured_path)
    now = time.monotonic()
    cached = _DETECTION_CACHE.get(key)
    if not force and cached and now - cached[0] < _DETECTION_CACHE_TTL_SECONDS:
        return cached[1]
    result = detect_cli_runtime(runtime_id, configured_path=configured_path)
    _DETECTION_CACHE[key] = (now, result)
    return result
