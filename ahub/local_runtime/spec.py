"""Declarative RuntimeSpec and registry for Eden's local agent runtime.

Adding a new local CLI agent should only require declaring a RuntimeSpec (and
an optional small Dialect) here rather than subclassing Agent or adding ad-hoc
if/elif branches in agent_factory.py.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable, Dict, Mapping, Optional, Sequence, Tuple


class TransportKind(str, Enum):
    """Canonical transport families supported by Eden's local runtime."""

    ACP = "acp"
    CLAUDE_STREAM = "claude_stream"
    CODEX_APP_SERVER = "codex_app_server"
    ONESHOT_CLI = "oneshot_cli"


class PermissionPolicyMode(str, Enum):
    """Default approval policy for a local runtime."""

    SAFE_DEFAULT = "safe_default"  # auto-allow read-only tools, gate writes/exec
    ASK_ALL = "ask_all"            # gate every tool permission request
    ALLOW_ALL = "allow_all"        # auto-approve all tool permission requests


@dataclass(frozen=True)
class AccountIsolationSpec:
    """Environment-based multi-account home isolation (Orca directoryAccountBinding)."""

    env_var: str
    default_subdir: str

    def resolve_home(self, env: Mapping[str, str], account_dir: Optional[str] = None) -> str:
        if account_dir:
            return os.path.expanduser(account_dir)
        existing = (env.get(self.env_var) or "").strip()
        if existing:
            return os.path.expanduser(existing)
        return str(Path.home() / self.default_subdir)


ArgsBuilder = Callable[[str, Mapping[str, str]], Sequence[str]]


@dataclass(frozen=True)
class RuntimeSpec:
    """Pure declarative facts describing how to connect to one local agent CLI."""

    runtime_id: str
    display_name: str
    transport: TransportKind
    binary: str
    default_args: Tuple[str, ...] = ()
    dialect_id: Optional[str] = None
    aliases: Tuple[str, ...] = ()
    poolable: bool = True
    idle_stop_s: float = 60.0
    env_defaults: Mapping[str, str] = field(default_factory=dict)
    account_isolation: Optional[AccountIsolationSpec] = None
    default_permission_mode: PermissionPolicyMode = PermissionPolicyMode.SAFE_DEFAULT
    terminal_args: Tuple[str, ...] = ()
    args_builder: Optional[ArgsBuilder] = None

    def build_command(self, binary_path: str, env: Optional[Mapping[str, str]] = None) -> Tuple[str, ...]:
        effective_env = env or {}
        if self.args_builder is not None:
            args = tuple(str(a) for a in self.args_builder(binary_path, effective_env))
        else:
            args = self.default_args
        return (binary_path, *args)

    def build_env(
        self,
        base_env: Optional[Mapping[str, str]] = None,
        *,
        account_dir: Optional[str] = None,
    ) -> Dict[str, str]:
        merged = dict(self.env_defaults)
        if base_env:
            merged.update(base_env)
        if self.account_isolation and account_dir:
            merged[self.account_isolation.env_var] = self.account_isolation.resolve_home(
                merged, account_dir=account_dir
            )
        return merged


class LocalRuntimeSpecRegistry:
    """In-memory lookup table from runtime_id / alias -> RuntimeSpec."""

    def __init__(self) -> None:
        self._specs: Dict[str, RuntimeSpec] = {}
        self._aliases: Dict[str, str] = {}

    def register(self, spec: RuntimeSpec) -> None:
        key = spec.runtime_id.strip().lower()
        self._specs[key] = spec
        self._aliases[key] = key
        for alias in spec.aliases:
            norm = alias.strip().lower()
            if norm:
                self._aliases[norm] = key

    def get(self, runtime_id: str) -> Optional[RuntimeSpec]:
        key = self._aliases.get((runtime_id or "").strip().lower())
        return self._specs.get(key) if key else None

    def require(self, runtime_id: str) -> RuntimeSpec:
        spec = self.get(runtime_id)
        if spec is None:
            raise KeyError(f"Unknown local runtime spec: {runtime_id}")
        return spec

    def list_specs(self) -> Tuple[RuntimeSpec, ...]:
        return tuple(self._specs.values())


def _default_specs() -> Tuple[RuntimeSpec, ...]:
    return (
        RuntimeSpec(
            runtime_id="antigravity",
            display_name="Antigravity",
            transport=TransportKind.ACP,
            binary="agy",
            default_args=("acp",),
            dialect_id="antigravity",
            aliases=("agy",),
            poolable=True,
        ),
        RuntimeSpec(
            runtime_id="hermes",
            display_name="Hermes",
            transport=TransportKind.ACP,
            binary="hermes",
            default_args=("acp",),
            dialect_id="hermes",
            poolable=True,
            env_defaults={"HERMES_ACCEPT_HOOKS": "1"},
            account_isolation=AccountIsolationSpec("HERMES_HOME", ".hermes"),
            terminal_args=("--tui",),
        ),
        RuntimeSpec(
            runtime_id="grok",
            display_name="Grok",
            transport=TransportKind.ACP,
            binary="grok",
            default_args=("agent", "stdio"),
            dialect_id="grok",
            poolable=True,
            account_isolation=AccountIsolationSpec("GROK_HOME", ".grok"),
        ),
        RuntimeSpec(
            runtime_id="opencode",
            display_name="OpenCode",
            transport=TransportKind.ACP,
            binary="opencode",
            default_args=("acp",),
            dialect_id="opencode",
            aliases=("opencode2",),
            poolable=True,
            env_defaults={"OPENCODE_CLIENT": "acp"},
        ),
        RuntimeSpec(
            runtime_id="qwen",
            display_name="Qwen Code",
            transport=TransportKind.ACP,
            binary="qwen",
            default_args=("--acp",),
            dialect_id="qwen",
            aliases=("qwen-code",),
            poolable=True,
        ),
        RuntimeSpec(
            runtime_id="deepseek-harness",
            display_name="DeepSeek Harness",
            transport=TransportKind.ACP,
            binary="dsh",
            default_args=("acp",),
            dialect_id="deepseek-harness",
            aliases=("deepseek_harness", "dsh"),
            poolable=True,
        ),
        RuntimeSpec(
            runtime_id="workbuddy",
            display_name="WorkBuddy",
            transport=TransportKind.ACP,
            binary="workbuddy",
            default_args=("acp",),
            dialect_id="workbuddy",
            poolable=True,
        ),
        RuntimeSpec(
            runtime_id="minimax-code",
            display_name="MiniMax Code",
            transport=TransportKind.ACP,
            binary="mcode",
            default_args=("acp",),
            dialect_id="minimax-code",
            aliases=("minimax_code", "mcode"),
            poolable=True,
            account_isolation=AccountIsolationSpec("MINIMAX_DATA_DIR", ".minimax"),
        ),
        RuntimeSpec(
            runtime_id="claude",
            display_name="Claude Code",
            transport=TransportKind.CLAUDE_STREAM,
            binary="claude",
            default_args=(
                "--input-format",
                "stream-json",
                "--output-format",
                "stream-json",
                "--verbose",
            ),
            aliases=("claude-code", "claude_code"),
            poolable=False,
            account_isolation=AccountIsolationSpec("CLAUDE_CONFIG_DIR", ".claude"),
        ),
        RuntimeSpec(
            runtime_id="codex",
            display_name="Codex",
            transport=TransportKind.CODEX_APP_SERVER,
            binary="codex",
            default_args=("app-server",),
            poolable=True,
            account_isolation=AccountIsolationSpec("CODEX_HOME", ".codex"),
        ),
    )


_DEFAULT_REGISTRY = LocalRuntimeSpecRegistry()
for _spec in _default_specs():
    _DEFAULT_REGISTRY.register(_spec)


def get_local_runtime_registry() -> LocalRuntimeSpecRegistry:
    return _DEFAULT_REGISTRY


def get_runtime_spec(runtime_id: str) -> Optional[RuntimeSpec]:
    return _DEFAULT_REGISTRY.get(runtime_id)
