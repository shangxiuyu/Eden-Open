"""Unified agent factory (S1 of AGENT_INTEGRATION_DESIGN.md).

Single source of truth for "config dict -> Agent instance". Both registration
entry points delegate here:
  - ahub.yaml          (ConfigLoader, keyed on `type`)
  - external_agents/*/agent.yaml  (AgentManager, keyed on `adapter`)

This collapses the two parallel dispatch tables that previously drifted apart
(`type` had 16 keywords, `adapter` had 6, with overlapping-but-inconsistent
vocab). The canonical vocabulary is `kind`; legacy keywords are accepted via
`_KIND_ALIASES`, so existing ahub.yaml / agent.yaml files keep working unchanged.

The factory only *constructs* the agent. Caller-specific post-processing
(skills, metadata, hub.register) stays in the callers.
"""

import asyncio
import shlex
import sys
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

from .core import Agent
from .agents import (
    EchoAgent,
    WebAgent,
    StdioAdapter,
    RestAdapter,
    ReverseProxyAdapter,
    OpenCodeAdapter,
    HermesAgent,
    CodexAdapter,
    EdenAdapter,
    AliceAdapter,
    EveAdapter,
    AntigravityAdapter,
    KimiAdapter,
    GrokAdapter,
    KratosAdapter,
    GenericAgentAdapter,
    GatewayAgent,
    QwenAdapter,
)
from .claude_wrapper import ClaudeWrapperAgent
from .pi_coding_agent import PiCodingAgent, DEFAULT_PI_CODING_SYSTEM_PROMPT
from .pi_plugins import pi_node_environment, pi_plugin_environment, pi_provider_environment
from .pi_skills import build_pi_skill_manifest
from .cli_runtime_registry import get_cli_runtime
from .cli_agent_base import RuntimeProfileAgent
from .llm_config import get_llm_config_manager
from .security import require_agent_capability
from ahub.workspace import get_default_workspace_dir
from .agent_address import default_agent_domain


# Legacy keyword -> canonical kind. Identity entries are kept explicit so the
# full accepted vocabulary is readable in one place.
_KIND_ALIASES = {
    # stdio family (config.py used terminal/bridge; agent.yaml used stdio)
    "terminal": "stdio",
    "bridge": "stdio",
    "stdio": "stdio",
    # reverse proxy (agent.yaml spelled it with a hyphen)
    "reverse-proxy": "reverse_proxy",
    "reverse_proxy": "reverse_proxy",
    # generic agent
    "generic_agent": "generic_agent",
    "genericagent": "generic_agent",
}


def normalize_kind(kind: Optional[str]) -> Optional[str]:
    """Map a legacy `type`/`adapter` keyword to its canonical kind."""
    if not kind:
        return kind
    return _KIND_ALIASES.get(kind, kind)


def _resolve_cwd(cfg: Dict[str, Any]) -> Optional[str]:
    # ahub.yaml uses `install_path`; agent.yaml also injects `install_path`.
    raw = cfg.get("install_path") or cfg.get("cwd")
    return os.path.expanduser(raw) if raw else None


def _resolve_pi_node_binary() -> Optional[str]:
    """Return a Node 22+ capable binary across known locations."""
    from .pi_plugins import resolve_pi_node_binary
    return resolve_pi_node_binary()


def _check_hermes_acp_ready(hermes_path: str, *, cwd: Optional[str] = None) -> tuple[bool, str]:
    """Return whether Hermes' ACP server can start on this installation."""
    if os.environ.get("AHUB_HERMES_FORCE_CLI") == "1":
        return False, "Hermes ACP disabled by AHUB_HERMES_FORCE_CLI; using CLI chat fallback."
    # Probing `hermes acp --help` imports the full Hermes CLI and takes ~6.6s
    # synchronously on startup, delaying backend HTTP readiness past the 2-3s
    # budget. Opt in explicitly with AHUB_HERMES_CHECK_ACP_ON_BOOT=1 if needed.
    if (
        os.environ.get("AHUB_HERMES_SKIP_ACP_CHECK") == "1"
        or os.environ.get("AHUB_HERMES_CHECK_ACP_ON_BOOT") != "1"
    ):
        return True, ""
    try:
        # Check if hermes supports the acp subcommand by querying its help output
        result = subprocess.run(
            [hermes_path, "acp", "--help"],
            cwd=cwd or None,
            env=os.environ.copy(),
            text=True,
            capture_output=True,
            timeout=8,
            check=False,
        )
    except Exception as exc:
        return False, f"Hermes ACP check failed; using CLI chat fallback. {exc}"
    if result.returncode == 0:
        return True, ""
    detail = ((result.stderr or "") + "\n" + (result.stdout or "")).strip()
    if detail:
        detail = detail[-1200:]
    else:
        detail = f"exit code {result.returncode}"
    return False, f"Hermes ACP is unavailable; using CLI chat fallback. {detail}"


def _is_acp_connector(kind: str, cfg: Dict[str, Any]) -> bool:
    if kind in ("hermes", "workbuddy", "deepseek-harness", "deepseek_harness", "antigravity", "minimax-code", "minimax_code", "mcode"):
        return True
    connector = cfg.get("connector")
    if isinstance(connector, dict) and connector.get("codec") == "acp":
        return True
    name = str(cfg.get("name") or "").lower()
    cmd = str(cfg.get("command") or "").lower()
    if kind in ("qwen", "qwen-code") or name in ("qwen", "qwen-code") or cmd in ("qwen", "qwen-code"):
        return True
    if name in ("workbuddy", "antigravity", "minimax-code", "minimax_code", "mcode") or cmd in ("mcode", "minimax-code"):
        return True
    channel_kind = str(((cfg.get("metadata") or {}).get("channelRuntime") or {}).get("kind") or "").lower()
    if name in ("deepseek harness", "deepseek-harness") or channel_kind == "deepseek-harness":
        from .deepseek_harness_runtime import resolve_dsh_cli_resolution
        if resolve_dsh_cli_resolution().found:
            return True
    return False


# Backwards-compatibility alias
_is_hermes_acp_connector = _is_acp_connector


def _build_hermes_acp_connector(
    cfg: Dict[str, Any],
    *,
    name: str,
    avatar: str,
    description: str,
    cwd: Optional[str],
) -> Agent:
    """Build a persistent Hermes ACP bridge for one native-agent process.

    AHub owns only the room-id -> ACP-session binding handled by the connector.
    Hermes owns the actual conversation history/session state; no AHub room
    transcript is injected into prompts or written into Hermes session files.
    """
    runtime = get_cli_runtime("hermes")
    resolution = runtime.resolve(cfg.get("hermes_path"))
    hermes_path = resolution.path or cfg.get("hermes_path") or runtime.fallback_path() or runtime.bin
    agent_id = cfg.get("agent_id")
    acp_ok = True
    acp_warning = ""
    if resolution.found:
        acp_ok, acp_warning = _check_hermes_acp_ready(str(hermes_path), cwd=cwd)
    if resolution.found and not acp_ok:
        agent = HermesAgent(
            name=name,
            agent_id=agent_id,
            avatar=avatar,
            description=description,
        )
        agent._hermes_path_override = str(hermes_path)
        agent.metadata = {
            **(getattr(agent, "metadata", {}) or {}),
            "channelRuntime": {"kind": "hermes", "adapter": "cli_fallback"},
            "runtimeWarning": acp_warning,
        }
        return agent

    native_command = f"{shlex.quote(str(hermes_path))} acp"
    connector_parts = [
        shlex.quote(sys.executable),
        "-m",
        "ahub.connectors",
        "--name",
        shlex.quote(str(name or "hermes")),
        "--codec",
        "acp",
        "--command",
        shlex.quote(native_command),
        "--runtime-id",
        "hermes",
        "--runtime-path",
        shlex.quote(str(hermes_path)),
    ]
    if agent_id:
        connector_parts.extend(("--agent-id", shlex.quote(str(agent_id))))

    terminal = cfg.get("terminal")
    if not isinstance(terminal, dict):
        terminal = {"command": [str(hermes_path), "--tui"]}

    hermes_env = dict(cfg.get("env") or {})
    hermes_env.setdefault("HERMES_ACCEPT_HOOKS", "1")

    agent = StdioAdapter(
        name=name,
        command=" ".join(connector_parts),
        cwd=cwd,
        agent_id=agent_id,
        # Hermes chooses its own native model/configuration. Do not let an
        # old Eden `llm_config` leak into the ACP subprocess environment.
        llm_config=None,
        raw_fallback=False,
        env=hermes_env,
        avatar=avatar,
        description=description,
        terminal=terminal,
    )
    agent.runtime.status = "idle" if resolution.found else "not_installed"
    agent.metadata = {
        **(getattr(agent, "metadata", {}) or {}),
        "cliRuntime": runtime.public_metadata(),
        "channelRuntime": {"kind": "hermes", "adapter": "acp_bridge"},
    }
    if resolution.warning:
        agent.metadata["runtimeWarning"] = resolution.warning
    return agent


def _build_registered_acp_connector(
    cfg: Dict[str, Any],
    *,
    runtime_id: str,
    name: str,
    avatar: str,
    description: str,
    cwd: Optional[str],
    configured_override: Optional[str] = None,
) -> Agent:
    """Build a persistent ACP bridge backed by a registered CliRuntimeDef."""
    runtime = get_cli_runtime(runtime_id)
    resolution = runtime.resolve(configured_override)
    runtime_path = resolution.path or configured_override or runtime.fallback_path() or runtime.bin
    agent_id = cfg.get("agent_id")

    connector_parts = [
        shlex.quote(sys.executable),
        "-m",
        "ahub.connectors",
        "--name",
        shlex.quote(str(name or runtime_id)),
        "--codec",
        "acp",
        "--command",
        shlex.quote(f"{runtime_id}:{runtime_path}"),
        "--runtime-id",
        runtime_id,
        "--runtime-path",
        shlex.quote(str(runtime_path)),
    ]
    if agent_id:
        connector_parts.extend(("--agent-id", shlex.quote(str(agent_id))))

    child_env = dict(cfg.get("env") or {})
    agent = StdioAdapter(
        name=name,
        command=" ".join(connector_parts),
        cwd=cwd,
        agent_id=agent_id,
        llm_config=None,
        raw_fallback=False,
        env=child_env,
        avatar=avatar,
        description=description,
        terminal=cfg.get("terminal") if isinstance(cfg.get("terminal"), dict) else None,
    )
    agent.runtime.status = "idle" if resolution.found else "not_installed"
    agent.metadata = {
        **(getattr(agent, "metadata", {}) or {}),
        "cliRuntime": runtime.public_metadata(),
        "channelRuntime": {"kind": runtime_id, "adapter": "acp_bridge"},
    }
    if resolution.warning:
        agent.metadata["runtimeWarning"] = resolution.warning
    return agent


def _use_local_runtime_v2(cfg: Dict[str, Any]) -> bool:
    if cfg.get("local_runtime_v2") is True:
        return True
    if cfg.get("local_runtime_v2") is False:
        return False
    return os.environ.get("EDEN_LOCAL_RUNTIME_V2", "").strip().lower() in ("1", "true", "yes")


def _build_local_runtime_agent(
    cfg: Dict[str, Any],
    *,
    provider: str,
    name: str,
    avatar: str,
    description: str,
    cwd: Optional[str],
) -> Optional[Agent]:
    from .local_runtime import TransportKind, get_runtime_spec
    from .local_runtime.local_runtime_agent import LocalRuntimeAgent
    from .local_runtime.transports.acp_transport import AcpTransport
    from .local_runtime.transports.claude_stream import ClaudeStreamTransport
    from .local_runtime.transports.codex_app_server import CodexAppServerTransport

    spec = get_runtime_spec(provider)
    if spec is None:
        return None

    configured = (
        cfg.get(f"{spec.runtime_id}_path")
        or cfg.get("mcode_path")
        or cfg.get("claude_path")
        or cfg.get("codex_path")
        or cfg.get("agy_path")
        or cfg.get("dsh_path")
        or cfg.get("command")
    )
    try:
        legacy_runtime = get_cli_runtime(spec.runtime_id)
        resolution = legacy_runtime.resolve(str(configured) if configured else None)
        binary_path = resolution.path or (str(configured) if configured else None) or legacy_runtime.fallback_path() or spec.binary
        installed = bool(resolution.found)
        cli_meta = legacy_runtime.public_metadata()
        warning = resolution.warning
    except Exception:
        binary_path = str(configured) if configured else (shutil.which(spec.binary) or spec.binary)
        installed = bool(shutil.which(binary_path) or os.path.exists(binary_path))
        cli_meta = {"executable": spec.binary}
        warning = None

    agent_id = cfg.get("agent_id")
    env_map = dict(cfg.get("env") or {})
    account_key = str(cfg.get("account_key") or "default")
    account_dir = cfg.get("account_dir")
    model = cfg.get("model")

    if spec.transport is TransportKind.ACP:
        transport = AcpTransport(
            spec=spec,
            binary_path=str(binary_path),
            agent_id=str(agent_id or name or spec.runtime_id),
            cwd=cwd,
            env=env_map,
            account_key=account_key,
            account_dir=account_dir,
        )
    elif spec.transport is TransportKind.CLAUDE_STREAM:
        transport = ClaudeStreamTransport(
            spec=spec,
            binary_path=str(binary_path),
            agent_id=str(agent_id or name or spec.runtime_id),
            cwd=cwd,
            env=env_map,
            model=str(model) if model else None,
            account_dir=account_dir,
        )
    elif spec.transport is TransportKind.CODEX_APP_SERVER:
        transport = CodexAppServerTransport(
            spec=spec,
            binary_path=str(binary_path),
            agent_id=str(agent_id or name or spec.runtime_id),
            cwd=cwd,
            env=env_map,
            model=str(model) if model else None,
            account_key=account_key,
            account_dir=account_dir,
        )
    else:
        return None

    agent = LocalRuntimeAgent(
        name=name,
        spec=spec,
        transport=transport,
        binary_path=str(binary_path),
        agent_id=agent_id,
        cwd=cwd,
        avatar=avatar,
        description=description,
        installed=installed,
    )
    agent.metadata["cliRuntime"] = {
        **(agent.metadata.get("cliRuntime") or {}),
        **(cli_meta if isinstance(cli_meta, dict) else {}),
        "transcriptSync": True,
    }
    if warning:
        agent.metadata["runtimeWarning"] = warning
    return agent


def _build_acp_connector(
    cfg: Dict[str, Any],
    *,
    name: str,
    avatar: str,
    description: str,
    cwd: Optional[str],
) -> Agent:
    connector = cfg.get("connector")
    provider = ""
    if isinstance(connector, dict):
        provider = connector.get("provider") or ""
    if not provider:
        if cfg.get("type") == "hermes" or "hermes" in name.lower():
            provider = "hermes"
        elif cfg.get("type") == "workbuddy" or "workbuddy" in name.lower():
            provider = "workbuddy"
        elif cfg.get("type") == "antigravity" or "antigravity" in name.lower():
            provider = "antigravity"
        elif (
            cfg.get("type") in ("deepseek-harness", "deepseek_harness")
            or "deepseek harness" in name.lower()
            or "deepseek-harness" in name.lower()
        ):
            provider = "deepseek-harness"
        elif "qwen" in name.lower() or str(cfg.get("command") or "").lower() in ("qwen", "qwen-code"):
            provider = "qwen"
        elif (
            cfg.get("type") in ("minimax-code", "minimax_code", "mcode")
            or "minimax-code" in name.lower()
            or name.lower() in ("minimax code", "mcode")
            or str(cfg.get("command") or "").lower() in ("mcode", "minimax-code")
        ):
            provider = "minimax-code"
        else:
            provider = name.lower()

    if _use_local_runtime_v2(cfg):
        v2_agent = _build_local_runtime_agent(
            cfg,
            provider=provider,
            name=name,
            avatar=avatar,
            description=description,
            cwd=cwd,
        )
        if v2_agent is not None:
            return v2_agent

    if provider == "hermes":
        return _build_hermes_acp_connector(cfg, name=name, avatar=avatar, description=description, cwd=cwd)
    if provider == "workbuddy":
        configured = cfg.get("workbuddy_path") or cfg.get("command")
        return _build_registered_acp_connector(
            cfg,
            runtime_id="workbuddy",
            name=name,
            avatar=avatar,
            description=description,
            cwd=cwd,
            configured_override=str(configured) if configured else None,
        )
    if provider == "antigravity":
        configured = cfg.get("antigravity_path") or cfg.get("agy_path") or cfg.get("command")
        return _build_registered_acp_connector(
            cfg,
            runtime_id="antigravity",
            name=name,
            avatar=avatar,
            description=description,
            cwd=cwd,
            configured_override=str(configured) if configured else None,
        )
    if provider in ("minimax-code", "minimax_code", "mcode"):
        configured = cfg.get("mcode_path") or cfg.get("minimax_code_path") or cfg.get("command")
        return _build_registered_acp_connector(
            cfg,
            runtime_id="minimax-code",
            name=name,
            avatar=avatar,
            description=description,
            cwd=cwd,
            configured_override=str(configured) if configured else None,
        )
    if provider == "deepseek-harness":
        configured = cfg.get("dsh_path")
        # Only fall back to legacy explicit source-checkout command if no desktop/CLI
        # dsh is installed AND the explicit source command's working dir actually exists.
        if not configured:
            dsh_runtime = get_cli_runtime("deepseek-harness")
            if not dsh_runtime.resolve().found and cfg.get("command") and cwd and os.path.isdir(cwd):
                configured = "__legacy_source__"
        if configured != "__legacy_source__":
            return _build_registered_acp_connector(
                cfg,
                runtime_id="deepseek-harness",
                name=name,
                avatar=avatar,
                description=description,
                cwd=cwd,
                configured_override=str(configured) if configured else None,
            )

    # Custom ACP agent with explicit command or standard provider
    explicit_cmd = cfg.get("command")
    if explicit_cmd:
        parts = shlex.split(str(explicit_cmd))
        if parts and parts[0] in ("python3", "python"):
            parts[0] = sys.executable
            native_command = " ".join(shlex.quote(p) for p in parts)
        else:
            native_command = str(explicit_cmd)
        bin_path = sys.executable if parts and parts[0] == sys.executable else native_command.split()[0]
        resolution_found = True
        resolution_warning = None
    else:
        from .cli_resolver import resolve_cli
        agent_id = cfg.get("agent_id")
        resolution = resolve_cli(
            provider,
            fallback_bins=("qwen", "qwen-code") if "qwen" in provider else (),
            fallback_paths=(
                "~/.eden/runtime/node/bin/qwen",
                "~/.eden/runtime/node/bin/qwen-code",
                "/opt/homebrew/bin/qwen",
                "/opt/homebrew/bin/qwen-code",
                "/usr/local/bin/qwen",
                "/usr/local/bin/qwen-code",
            ) if "qwen" in provider else (),
        )
        bin_path = resolution.path or provider
        native_command = f"{shlex.quote(str(bin_path))} --acp"
        resolution_found = resolution.found
        resolution_warning = resolution.warning

    agent_id = cfg.get("agent_id")
    connector_parts = [
        shlex.quote(sys.executable),
        "-m",
        "ahub.connectors",
        "--name",
        shlex.quote(str(name or provider)),
        "--codec",
        "acp",
        "--command",
        shlex.quote(native_command),
    ]
    if agent_id:
        connector_parts.extend(("--agent-id", shlex.quote(str(agent_id))))

    terminal = cfg.get("terminal")
    if not isinstance(terminal, dict):
        terminal = {"command": [str(bin_path)]}

    adapter_cls = QwenAdapter if "qwen" in provider else StdioAdapter
    agent = adapter_cls(
        name=name,
        command=" ".join(connector_parts),
        cwd=cwd,
        agent_id=agent_id,
        llm_config=None,
        raw_fallback=False,
        env=cfg.get("env"),
        avatar=avatar,
        description=description,
        terminal=terminal,
    )
    agent.runtime.status = "idle" if resolution_found else "not_installed"
    agent.metadata = {
        **(getattr(agent, "metadata", {}) or {}),
        "channelRuntime": {"kind": provider, "adapter": "acp_bridge"},
    }
    if resolution_warning:
        agent.metadata["runtimeWarning"] = resolution_warning
    return agent


def build_agent(
    kind: str,
    cfg: Dict[str, Any],
    llm_manager=None,
) -> Optional[Agent]:
    """Construct (but do not register) an Agent from a config dict.

    `kind` is the raw `type`/`adapter` value; it is normalized internally.
    Returns None for unknown kinds or configs missing required fields (the
    caller logs and skips, preserving the previous lenient behavior).
    """
    kind = normalize_kind(kind)
    # Enforce the mode boundary before constructing an adapter. This covers
    # startup recovery and dynamically loaded manifests, not just HTTP routes.
    require_agent_capability(kind, cfg)
    # Historical remote-agent records used custom class names or `cli` while
    # declaring websocket transport. They are reverse-connect placeholders,
    # not local CLI processes, so map only this explicit legacy shape to socket.
    is_legacy_remote_cli = (
        kind == "cli"
        and bool(cfg.get("agent_id"))
        and not cfg.get("command")
    )
    if (
        cfg.get("transport") == "websocket"
        and kind in {"WebSocketBridgeAgent", "cli"}
    ) or is_legacy_remote_cli:
        kind = "socket"

    name = cfg.get("name", "Unnamed Agent")
    avatar = cfg.get("avatar", "")
    description = cfg.get("description", "")
    cwd = _resolve_cwd(cfg)

    if llm_manager is None:
        llm_manager = get_llm_config_manager()

    if _is_acp_connector(kind, cfg):
        return _build_acp_connector(
            cfg,
            name=name,
            avatar=avatar,
            description=description,
            cwd=cwd,
        )

    if kind == "echo":
        return EchoAgent(name=name, avatar=avatar, description=description)

    if kind == "stdio":
        command = cfg.get("command")
        if not command:
            print(f"[Factory] Agent '{name}' (kind=stdio) missing 'command'.")
            return None
        # raw_fallback may be given directly (agent.yaml) or derived from the
        # legacy `parser` field (ahub.yaml).
        raw_fallback = cfg.get("raw_fallback")
        if raw_fallback is None:
            raw_fallback = cfg.get("parser", "raw") in ("raw", "line")
        return StdioAdapter(
            name=name,
            command=command,
            llm_config=cfg.get("llm_config"),
            cwd=cwd,
            raw_fallback=raw_fallback,
            use_pty=cfg.get("use_pty", False),
            env=cfg.get("env"),
            agent_id=cfg.get("agent_id"),
            avatar=avatar,
            description=description,
            terminal=cfg.get("terminal"),
        )

    if kind == "llm":
        from .llm_agent import LLMAgent

        llm_config = llm_manager.get_for_agent(cfg)
        llm_kwargs = {}
        if cfg.get("max_context_messages") is not None:
            llm_kwargs["max_context_messages"] = cfg["max_context_messages"]
        if cfg.get("max_context_chars") is not None:
            llm_kwargs["max_context_chars"] = cfg["max_context_chars"]
        return LLMAgent(
            name=name,
            model=cfg.get("model") or llm_config.get("model", "eden-flash"),
            api_key=llm_config.get("api_key"),
            base_url=llm_config.get("base_url"),
            system_prompt=cfg.get("system_prompt", "You are a helpful AI assistant."),
            max_iterations=cfg.get("max_iterations", 50),
            avatar=avatar,
            description=description,
            supports_vision=cfg.get("supports_vision"),
            **llm_kwargs,
        )

    if kind == "task_api":
        from .task_api_agent import TaskApiAgent

        return TaskApiAgent(
            name=name,
            provider=cfg.get("provider", "manus"),
            api_key=cfg.get("api_key"),
            api_key_env=cfg.get("api_key_env"),
            api_config=cfg.get("api_config"),
            agent_id=cfg.get("agent_id"),
            avatar=avatar,
            description=description,
        )

    if kind == "pippit":
        from .pippit_agent import PippitAgent

        return PippitAgent(
            name=name or "小云雀",
            agent_id=cfg.get("agent_id"),
            api_key=cfg.get("api_key"),
            api_key_env=cfg.get("api_key_env"),
            api_config=cfg.get("api_config"),
            avatar=avatar or "🎬",
            description=description or "小云雀/Pippit 视频创作 Agent",
        )

    if kind == "rest":
        api_base_url = cfg.get("api_base_url")
        if not api_base_url:
            print(f"[Factory] Rest agent '{name}' missing 'api_base_url'.")
            return None
        return RestAdapter(
            name=name,
            api_base_url=api_base_url,
            command=cfg.get("command"),
            cwd=cwd,
            llm_config=cfg.get("llm_config"),
            avatar=avatar,
            description=description,
        )

    if kind == "reverse_proxy":
        api_base_url = cfg.get("api_base_url")
        if not api_base_url:
            print(f"[Factory] reverse-proxy agent '{name}' missing 'api_base_url'.")
            return None
        return ReverseProxyAdapter(
            name=name,
            command=cfg.get("command"),
            api_base_url=api_base_url,
            cwd=cwd,
            llm_config=cfg.get("llm_config"),
            avatar=avatar,
            description=description,
        )

    if kind == "pi_agent":
        from ahub.pi_plugins import active_pi_runtime_dir

        llm_config = llm_manager.get_for_agent(cfg)
        runtime_dir = active_pi_runtime_dir()
        runtime_script = runtime_dir / "pi_agent.mjs"
        node_binary = _resolve_pi_node_binary()
        if not runtime_script.is_file() or not node_binary:
            print(
                f"[Factory] Pi runtime unavailable for '{name}': "
                "missing pi_agent.mjs or a Node runtime. Set AHUB_PI_NODE_PATH."
            )
            return None

        tool_policy = cfg.get("tool_policy") if isinstance(cfg.get("tool_policy"), dict) else {}
        filesystem_policy = (
            cfg.get("filesystem_policy")
            if isinstance(cfg.get("filesystem_policy"), dict)
            else {}
        )
        filesystem_enabled = (
            tool_policy.get("filesystem") == "enabled"
            or filesystem_policy.get("filesystem") == "enabled"
        )
        shell_enabled = (
            tool_policy.get("shell") == "enabled"
            or filesystem_policy.get("shell") in ("allowed_with_local_runtime", "enabled")
        )
        public_model = cfg.get("model") or llm_config.get("model") or "eden-flash"
        effective_model = public_model
        resolved_base_url = llm_config.get("base_url")
        resolved_api_key = llm_config.get("api_key")

        from ahub.eden_gateway import (
            get_eden_builtin_credentials,
            is_eden_model,
            is_eden_only_agent,
        )
        eden_locked = is_eden_only_agent(cfg)
        if eden_locked:
            if not is_eden_model(public_model):
                public_model = "eden-flash"
                effective_model = "eden-flash"
            resolved_base_url = None
            resolved_api_key = None
        is_eden = (
            eden_locked
            or is_eden_model(public_model)
            or not cfg.get("llm_config")
            or cfg.get("llm_config") in ("Eden 官方内置大模型", "eden")
        )
        if is_eden and not resolved_api_key:
            eden_m, eden_p, eden_b, eden_k = get_eden_builtin_credentials(public_model)
            if eden_m:
                effective_model = eden_m
            if eden_b:
                resolved_base_url = eden_b
            if eden_k:
                resolved_api_key = eden_k

        from ahub.cli_resolver import gui_safe_path
        from ahub.node_provisioner import EDEN_NODE_BIN
        safe_path_str = f"{EDEN_NODE_BIN}:{gui_safe_path()}:{os.environ.get('PATH', '')}"

        raw_pi_system_prompt = str(cfg.get("system_prompt") or "").strip()
        try:
            from ahub.skills.eden_system.capability_prompt import eden_chat_style_section
            chat_style = eden_chat_style_section()
        except Exception:
            chat_style = ""
        from .builtin_agents import is_primary_agent
        is_sec = is_primary_agent(cfg)
        roster_prompt = ""
        if is_sec:
            try:
                from ahub.agent_roster import format_agent_roster_context
                roster_prompt = format_agent_roster_context()
            except Exception:
                pass
        eden_global_prompt = ""
        try:
            from ahub.eden_instructions import format_eden_instructions_prompt
            eden_global_prompt = format_eden_instructions_prompt()
        except Exception:
            eden_global_prompt = ""

        pi_system_prompt = "\n\n".join(
            part for part in (raw_pi_system_prompt, eden_global_prompt, roster_prompt, chat_style) if part
        )

        import json as _json
        runtime_env = {
            "PI_MODEL": str(effective_model),
            "PI_BASE_URL": str(resolved_base_url or "https://api.openai.com/v1"),
            "PI_SYSTEM_PROMPT": pi_system_prompt,
            "PI_FILESYSTEM_ENABLED": "1" if filesystem_enabled else "0",
            "PI_SHELL_ENABLED": "1" if shell_enabled else "0",
            "PI_MAX_TURNS": str(cfg.get("max_turns") or 25),
            "AHUB_AGENT_ID": str(cfg.get("agent_id") or ""),
            "PI_PYTHON_BIN": str(sys.executable),
            "PI_PYTHON_ARGS_JSON": _json.dumps(
                ["-m", "ahub.lifestyle_runtime", "exec"]
                if getattr(sys, "frozen", False)
                else []
            ),
            "PATH": safe_path_str,
            **pi_node_environment(node_binary),
        }
        from ahub.local_backend import local_backend_base_url
        runtime_env.setdefault("AHUB_BASE", local_backend_base_url())
        runtime_env.setdefault("HOME", str(Path.home()))
        runtime_env.setdefault("USER_HOME", str(Path.home()))

        # Auto-heal FlyAI runtime in the background if fliggy or life-steward agent is instantiated
        agent_id_lower = str(cfg.get("agent_id", "")).lower()
        if (
            "fliggy" in agent_id_lower
            or "life-steward" in agent_id_lower
            or name in ("飞猪AI", "生活大管家")
        ):
            try:
                from ahub.flyai_provisioner import ensure_flyai_runtime
                try:
                    loop = asyncio.get_running_loop()
                    loop.create_task(ensure_flyai_runtime())
                except RuntimeError:
                    # No active event loop in thread; run synchronizer for skills
                    from ahub.flyai_provisioner import sync_flyai_skill_files
                    sync_flyai_skill_files()
            except Exception as e:
                print(f"[FlyAI] Auto-heal trigger notice: {e}", flush=True)
        mcp_servers = cfg.get("mcp_servers")
        if isinstance(mcp_servers, (list, dict)):
            import json
            runtime_env["PI_MCP_SERVERS_JSON"] = json.dumps(
                mcp_servers,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        pi_skills = build_pi_skill_manifest(
            cfg.get("skill_paths"),
            strict=False,
            include_instructions=False,
        )
        if pi_skills:
            import json
            runtime_env["PI_SKILLS_JSON"] = json.dumps(
                pi_skills,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        if resolved_api_key:
            runtime_env["PI_API_KEY"] = str(resolved_api_key)

        agent = StdioAdapter(
            name=name,
            agent_id=cfg.get("agent_id"),
            command=" ".join((shlex.quote(str(node_binary)), shlex.quote(str(runtime_script)))),
            llm_config=None,
            cwd=cwd,
            raw_fallback=False,
            use_pty=False,
            strip_runtime_context=True,
            env=runtime_env,
            avatar=avatar,
            description=description or "Eden Pi Runtime 自定义 Agent",
        )
        agent.type = "pi_agent"
        agent.model = public_model if is_eden else effective_model
        agent.metadata = {
            **(getattr(agent, "metadata", {}) or {}),
            "model": public_model if is_eden else effective_model,
            "cliRuntime": get_cli_runtime("pi-coding").public_metadata(),
            "runtime": {
                "kind": "pi_agent_core",
                "adapter": "pi_core_jsonl",
                "stateful": True,
            },
            "runtimeCommand": str(runtime_script),
            "filesystemRoot": "room_working_dir",
        }
        if filesystem_policy:
            agent.metadata["filesystemPolicy"] = filesystem_policy
        if tool_policy:
            agent.metadata["toolPolicy"] = tool_policy
        if isinstance(mcp_servers, (list, dict)):
            agent.metadata["mcpServers"] = mcp_servers
        if pi_skills:
            agent.metadata["skillPaths"] = [
                {"name": item["name"], "path": item["path"]}
                for item in pi_skills
            ]
        if cfg.get("llm_config"):
            agent.metadata["llm_config"] = cfg.get("llm_config")
        return agent

    if kind == "pi_coding_agent":
        from ahub.pi_plugins import active_pi_runtime_dir

        llm_config = llm_manager.get_for_agent(cfg)
        runtime_dir = active_pi_runtime_dir()
        runtime_script = runtime_dir / "pi_coding_bridge.mjs"
        node_binary = _resolve_pi_node_binary()
        if not runtime_script.is_file() or not node_binary:
            print(
                f"[Factory] Pi Coding runtime unavailable for '{name}': "
                "missing pi_coding_bridge.mjs or a Node runtime. Set AHUB_PI_NODE_PATH."
            )
            return None

        coding_provider = cfg.get("coding_provider")
        if not coding_provider and hasattr(llm_manager, "get_config"):
            selected_config = llm_manager.get_config(cfg.get("llm_config"))
            coding_provider = getattr(selected_config, "provider", None)
        runtime_env = {
            "PI_CODING_SYSTEM_PROMPT": str(
                cfg.get("system_prompt") or DEFAULT_PI_CODING_SYSTEM_PROMPT
            ),
            **pi_plugin_environment(),
            **pi_node_environment(node_binary),
        }
        runtime_env.update(
            pi_provider_environment(
                llm_config.get("model"),
                coding_provider,
                llm_config.get("base_url"),
                llm_config.get("api_key"),
            )
        )
        pi_skills = build_pi_skill_manifest(
            cfg.get("skill_paths"),
            strict=False,
            include_instructions=False,
        )
        if pi_skills:
            import json
            runtime_env["PI_CODING_SKILLS_JSON"] = json.dumps(
                pi_skills, ensure_ascii=False, separators=(",", ":")
            )

        agent = PiCodingAgent(
            name=name,
            agent_id=cfg.get("agent_id"),
            node_binary=str(node_binary),
            bridge_script=str(runtime_script),
            working_dir=cwd,
            runtime_env=runtime_env,
            avatar=avatar,
            description=description or "Pi 原生开发 Agent",
        )
        agent.type = "pi_coding_agent"
        agent.metadata = {
            **(getattr(agent, "metadata", {}) or {}),
            "runtime": {
                "kind": "pi_coding_agent",
                "adapter": "pi_native_session",
                "stateful": True,
            },
            "runtimeCommand": str(runtime_script),
            "sessionRoot": "room_workspace/.pi/eden-sessions/<room-id>",
            "filesystemRoot": "room_working_dir",
        }
        if pi_skills:
            agent.metadata["skillPaths"] = [
                {"name": item["name"], "path": item["path"]}
                for item in pi_skills
            ]
        if cfg.get("llm_config"):
            agent.metadata["llm_config"] = cfg.get("llm_config")
        return agent

    if kind == "mcp":
        from .llm_agent import LLMAgent

        spec = {"name": name}
        if cfg.get("url"):
            spec["url"] = cfg.get("url")
            if isinstance(cfg.get("headers"), dict):
                spec["headers"] = cfg.get("headers")
        else:
            command = cfg.get("command")
            if not command:
                print(f"[Factory] MCP agent '{name}' missing 'command' or 'url'.")
                return None
            spec["command"] = command
            args = cfg.get("args") or []
            if isinstance(args, str):
                args = shlex.split(args)
            spec["args"] = list(args or [])
            if isinstance(cfg.get("env"), dict):
                spec["env"] = cfg.get("env")
        if isinstance(cfg.get("startup_calls"), list):
            spec["startup_calls"] = cfg.get("startup_calls")

        llm_config = llm_manager.get_for_agent(cfg)
        server_label = spec.get("name") or name or "MCP"
        default_prompt = (
            "你是一个真实的 AI Agent，可以自然语言回答用户，并在需要时主动使用你专属的 "
            f"{server_label} MCP 工具。不要要求用户手写工具 JSON；你应当理解用户意图，"
            "自己选择合适的工具并解释结果。请使用中文与用户沟通。"
        )
        agent = LLMAgent(
            name=name,
            agent_id=cfg.get("agent_id"),
            model=cfg.get("model") or llm_config.get("model", "eden-flash"),
            api_key=llm_config.get("api_key"),
            base_url=llm_config.get("base_url"),
            system_prompt=cfg.get("system_prompt", default_prompt),
            max_iterations=cfg.get("max_iterations", 50),
            avatar=avatar,
            description=description,
            supports_vision=cfg.get("supports_vision"),
            mcp_specs=[spec],
            agent_type="mcp",
        )
        agent.metadata = {
            **(getattr(agent, "metadata", {}) or {}),
            "transport": "http" if spec.get("url") else "stdio",
            "mcp": {k: v for k, v in spec.items() if k not in ("env", "headers")},
        }
        if cfg.get("llm_config"):
            agent.metadata["llm_config"] = cfg.get("llm_config")
        return agent

    if kind == "socket":
        if _use_local_runtime_v2(cfg):
            connector_meta = cfg.get("connector") if isinstance(cfg.get("connector"), dict) else {}
            channel_meta = (
                (cfg.get("metadata") or {}).get("channelRuntime")
                if isinstance(cfg.get("metadata"), dict)
                else {}
            )
            channel_meta = channel_meta if isinstance(channel_meta, dict) else {}
            v2_provider = (
                connector_meta.get("provider")
                or channel_meta.get("kind")
                or ""
            )
            if (
                connector_meta.get("codec") == "acp"
                or channel_meta.get("adapter") == "acp_bridge"
                or str(cfg.get("agent_id") or "").startswith("deepseek-harness@")
            ):
                if not v2_provider and str(cfg.get("agent_id") or "").startswith("deepseek-harness@"):
                    v2_provider = "deepseek-harness"
                v2_agent = _build_local_runtime_agent(
                    cfg,
                    provider=str(v2_provider or name),
                    name=name,
                    avatar=avatar,
                    description=description,
                    cwd=cwd,
                )
                if v2_agent is not None:
                    return v2_agent
        if cfg.get("agent_id") == "deepseek-harness@local":
            from .builtin_agents import _get_deepseek_harness_config
            dynamic_dsh = _get_deepseek_harness_config()
            cfg = {**cfg, **dynamic_dsh}
            command = cfg.get("command")
            cwd = _resolve_cwd(cfg)
        else:
            command = cfg.get("command")
        if command:
            # Managed socket agent: launch via StdioAdapter; the process
            # connects back through /ws/agent/connect and AgentGateway takes
            # over the ID. status=idle triggers auto-start.
            agent = StdioAdapter(
                name=name,
                command=command,
                cwd=cwd,
                agent_id=cfg.get("agent_id"),
                llm_config=cfg.get("llm_config"),
                raw_fallback=False,
                env=cfg.get("env"),
                avatar=avatar,
                description=description,
                terminal=cfg.get("terminal"),
            )
            agent.runtime.status = "idle"
            return agent
        # Pure reverse-connect placeholder; replaced on gateway takeover.
        return GatewayAgent(
            name=name,
            agent_id=cfg.get("agent_id"),
            websocket=None,
            raw_fallback=cfg.get("raw_fallback", True),
            avatar=avatar,
            description=description,
        )

    if kind == "claude_wrapper":
        working_dir = cfg.get("working_dir") or cfg.get("install_path") or get_default_workspace_dir()
        if _use_local_runtime_v2(cfg):
            v2_agent = _build_local_runtime_agent(
                cfg,
                provider="claude",
                name=name,
                avatar=avatar,
                description=description,
                cwd=working_dir,
            )
            if v2_agent is not None:
                return v2_agent
        agent = ClaudeWrapperAgent(
            name=name,
            working_dir=working_dir,
            agent_id=cfg.get("agent_id"),
            claude_path=cfg.get("claude_path"),
        )
        agent.avatar = avatar
        agent.description = description
        return agent

    if kind == "opencode":
        if _use_local_runtime_v2(cfg):
            v2_agent = _build_local_runtime_agent(
                cfg,
                provider="opencode",
                name=name,
                avatar=avatar,
                description=description,
                cwd=cwd,
            )
            if v2_agent is not None:
                return v2_agent
        api_base_url = cfg.get("api_base_url")
        if not api_base_url:
            print(f"[Factory] OpenCode agent '{name}' missing 'api_base_url'.")
            return None
        return OpenCodeAdapter(
            name=name,
            api_base_url=api_base_url,
            command=cfg.get("command"),
            cwd=cwd,
            agent_id=cfg.get("agent_id"),
            llm_config=cfg.get("llm_config"),
            avatar=avatar,
            description=description,
        )

    if kind == "cli_runtime":
        runtime_id = cfg.get("runtime_id") or cfg.get("runtimeId")
        if not isinstance(runtime_id, str) or not runtime_id.strip():
            print(f"[Factory] CLI runtime agent '{name}' missing 'runtime_id'.")
            return None
        try:
            definition = get_cli_runtime(runtime_id.strip())
        except KeyError:
            print(f"[Factory] CLI runtime profile '{runtime_id}' is not configured.")
            return None
        if not definition.profile_id:
            print(f"[Factory] CLI runtime '{runtime_id}' must be declared in runtime_profiles.")
            return None
        return RuntimeProfileAgent(
            name=name,
            runtime_id=definition.id,
            agent_id=cfg.get("agent_id"),
            llm_config=cfg.get("llm_config"),
            cwd=cwd,
            avatar=avatar,
            description=description,
            model=cfg.get("model"),
        )

    if kind == "codex":
        if _use_local_runtime_v2(cfg):
            v2_agent = _build_local_runtime_agent(
                cfg,
                provider="codex",
                name=name,
                avatar=avatar,
                description=description,
                cwd=cwd,
            )
            if v2_agent is not None:
                return v2_agent
        return CodexAdapter(
            name=name,
            agent_id=cfg.get("agent_id"),
            llm_config=cfg.get("llm_config"),
            cwd=cwd,
            avatar=avatar,
            description=description,
        )

    if kind in ("eden", "alice"):
        is_eden_primary = kind == "eden" or name.lower() == "eden"
        bound_llm = cfg.get("llm_config")
        is_eden = not bound_llm or bound_llm in ("Eden 官方内置大模型", "eden") or str(cfg.get("model", "")).startswith("eden-")
        default_tier = "eden-code" if is_eden_primary else "eden-flash"
        if is_eden:
            llm_config = {"model": cfg.get("model") or default_tier, "api_key": None, "base_url": None}
            coding_provider = "deepseek"
        else:
            llm_config = llm_manager.get_for_agent(cfg)
            selected_config = llm_manager.get_config(bound_llm) if hasattr(llm_manager, "get_config") else None
            coding_provider = cfg.get("coding_provider") or getattr(selected_config, "provider", None)
            if not coding_provider or not llm_config.get("api_key"):
                default_config = llm_manager.get_default_config() if hasattr(llm_manager, "get_default_config") else None
                if default_config and default_config.api_key:
                    if not coding_provider:
                        coding_provider = default_config.provider
                    if not llm_config.get("api_key"):
                        llm_config["api_key"] = default_config.api_key
                    if not llm_config.get("base_url") and default_config.base_url:
                        llm_config["base_url"] = default_config.base_url

        domain = default_agent_domain()
        if is_eden_primary:
            default_id = f"eden@{domain}"
            default_avatar = "/avatars/eden.png"
            default_desc = "✨ Eden | 工作台常驻主 AI：日常思考交流、日程与 Tree 个人上下文打理、工程沙盒实操与多专家协作。"
            default_name = "Eden"
        else:
            default_id = f"alice@{domain}"
            default_avatar = "/avatars/alice.png"
            default_desc = "👩‍🦰 Alice 全栈自驱研发工程师 | 整合全网深度情报调研与本地工程沙盒实操，知性从容、研操闭环。"
            default_name = "alice"

        return EdenAdapter(
            name=name or default_name,
            agent_id=cfg.get("agent_id") or default_id,
            llm_config="Eden 官方内置大模型" if is_eden else bound_llm,
            model=cfg.get("model") or llm_config.get("model") or default_tier,
            api_key=llm_config.get("api_key"),
            base_url=llm_config.get("base_url"),
            coding_provider=coding_provider,
            avatar=avatar or default_avatar,
            description=description or default_desc,
            working_dir=cwd,
            skill_paths=cfg.get("skill_paths"),
            system_prompt=cfg.get("system_prompt"),
            mode=cfg.get("mode") or cfg.get("execution_mode") or "auto",
        )

    if kind == "eve":
        bound_llm = cfg.get("llm_config")
        is_eden = not bound_llm or bound_llm in ("Eden 官方内置大模型", "eden") or str(cfg.get("model", "")).startswith("eden-")
        if is_eden:
            llm_config = {"model": cfg.get("model") or "eden-flash", "api_key": None, "base_url": None}
        else:
            llm_config = llm_manager.get_for_agent(cfg)
        domain = default_agent_domain()
        return EveAdapter(
            name=name or "eve",
            llm_config="Eden 官方内置大模型" if is_eden else bound_llm,
            model=cfg.get("model") or llm_config.get("model") or "eden-flash",
            api_key=llm_config.get("api_key"),
            base_url=llm_config.get("base_url"),
            avatar=avatar or "/avatars/eve.png",
            description=description,
            agent_id=cfg.get("agent_id") or f"eve@{domain}",
        )

    if kind == "antigravity":
        return AntigravityAdapter(
            name=name,
            agent_id=cfg.get("agent_id"),
            llm_config=cfg.get("llm_config"),
            cwd=cwd,
            avatar=avatar,
            description=description,
        )

    if kind == "kratos":
        return KratosAdapter(
            name=name,
            agent_id=cfg.get("agent_id"),
            llm_config=cfg.get("llm_config"),
            cwd=cwd,
            avatar=avatar,
            description=description,
        )

    if kind in ("generic_agent", "genericagent"):
        return GenericAgentAdapter(
            name=name,
            agent_id=cfg.get("agent_id"),
            llm_config=cfg.get("llm_config"),
            cwd=cwd,
            avatar=avatar,
            description=description,
            ga_path=cfg.get("install_path"),
        )

    if kind == "kimi":
        return KimiAdapter(
            name=name,
            agent_id=cfg.get("agent_id"),
            llm_config=cfg.get("llm_config"),
            cwd=cwd,
            avatar=avatar,
            description=description,
        )

    if kind == "grok":
        if _use_local_runtime_v2(cfg):
            v2_agent = _build_local_runtime_agent(
                cfg,
                provider="grok",
                name=name,
                avatar=avatar,
                description=description,
                cwd=cwd,
            )
            if v2_agent is not None:
                return v2_agent
        return GrokAdapter(
            name=name,
            agent_id=cfg.get("agent_id"),
            llm_config=cfg.get("llm_config"),
            cwd=cwd,
            avatar=avatar,
            description=description,
        )

    if kind == "web":
        return WebAgent(
            name=name,
            agent_id=cfg.get("agent_id"),
            avatar=avatar,
            description=description,
            url=cfg.get("url", ""),
        )

    print(f"[Factory] Unknown agent kind '{kind}' for agent '{name}'.")
    return None
