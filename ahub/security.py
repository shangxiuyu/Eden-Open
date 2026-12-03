"""Runtime-mode and browser-boundary policy shared by every entry point."""
from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass
from enum import Enum
from typing import Mapping
from urllib.parse import urlsplit


_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}


class RuntimeMode(str, Enum):
    HOSTED = "hosted"
    LOCAL = "local"


class RuntimeConfigurationError(ValueError):
    """Raised when deployment settings cannot produce a safe runtime mode."""


class CapabilityDenied(PermissionError):
    """Raised when code reaches a capability disabled by the runtime mode."""


@dataclass(frozen=True)
class RuntimeConfig:
    mode: RuntimeMode
    bind_host: str
    source: str
    auth_required: bool
    warnings: tuple[str, ...] = ()

    @property
    def capabilities(self) -> dict[str, bool]:
        local = self.mode is RuntimeMode.LOCAL
        return {
            "localProcess": local,
            "localTerminal": local,
            "localFilesystem": local,
            "miniProgramBackend": local,
            "remoteAgentGateway": True,
            "platformLlm": True,
            "tenantByok": False,
        }

    def public_payload(self) -> dict[str, object]:
        return {
            "mode": self.mode.value,
            "authRequired": self.auth_required,
            "capabilities": self.capabilities,
        }


def _environment(environ: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if environ is None else environ


def is_loopback_host(host: str) -> bool:
    value = (host or "").strip().lower()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    if value == "localhost":
        return True
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


def resolve_runtime_config(
    bind_host: str = "127.0.0.1",
    environ: Mapping[str, str] | None = None,
) -> RuntimeConfig:
    """Parse mode selection and network exposure without checking dependencies."""
    env = _environment(environ)
    raw_mode = env.get("AHUB_RUNTIME_MODE", "").strip().lower()
    legacy_raw = env.get("AHUB_LOCAL_DEV_MODE", "").strip().lower()
    legacy_local = legacy_raw in _TRUE_VALUES
    warnings: list[str] = []

    if raw_mode:
        try:
            mode = RuntimeMode(raw_mode)
        except ValueError as exc:
            raise RuntimeConfigurationError(
                "AHUB_RUNTIME_MODE must be either 'hosted' or 'local'"
            ) from exc
        source = "explicit"
        if legacy_local and mode is RuntimeMode.HOSTED:
            raise RuntimeConfigurationError(
                "AHUB_RUNTIME_MODE=hosted conflicts with AHUB_LOCAL_DEV_MODE=true"
            )
        if legacy_raw:
            warnings.append(
                "AHUB_LOCAL_DEV_MODE is deprecated; use AHUB_RUNTIME_MODE instead"
            )
    elif legacy_local:
        mode = RuntimeMode.LOCAL
        source = "legacy"
        warnings.append(
            "AHUB_LOCAL_DEV_MODE is deprecated; use AHUB_RUNTIME_MODE=local"
        )
    elif is_loopback_host(bind_host):
        mode = RuntimeMode.LOCAL
        source = "loopback-default"
        warnings.append(
            "AHUB_RUNTIME_MODE is unset; inferring local only because the bind host is loopback"
        )
    else:
        raise RuntimeConfigurationError(
            "AHUB_RUNTIME_MODE is required when binding a non-loopback address"
        )

    if (
        mode is RuntimeMode.LOCAL
        and not is_loopback_host(bind_host)
        and env.get("AHUB_ALLOW_UNSAFE_LOCAL_NETWORK", "").strip().lower() not in _TRUE_VALUES
    ):
        raise RuntimeConfigurationError(
            "local mode may bind only to loopback; set AHUB_ALLOW_UNSAFE_LOCAL_NETWORK=true "
            "to acknowledge the risk"
        )

    auth_required = mode is RuntimeMode.HOSTED or (
        env.get("AHUB_AUTH_REQUIRED", "").strip().lower() in _TRUE_VALUES
    )
    return RuntimeConfig(
        mode=mode,
        bind_host=bind_host,
        source=source,
        auth_required=auth_required,
        warnings=tuple(warnings),
    )


def validate_runtime_config(
    config: RuntimeConfig,
    environ: Mapping[str, str] | None = None,
) -> RuntimeConfig:
    """Fail closed when a selected deployment lacks mandatory infrastructure."""
    if config.mode is not RuntimeMode.HOSTED:
        return config
    env = _environment(environ)
    errors: list[str] = []
    secret = env.get("AHUB_AUTH_SECRET", "")
    if len(secret) < 32:
        errors.append("AHUB_AUTH_SECRET must contain at least 32 characters")
    if not configured_browser_origins(env):
        errors.append("AHUB_CORS_ORIGINS must contain at least one valid HTTP(S) origin")
    database_url = env.get("DATABASE_URL", "").strip().lower()
    if not database_url.startswith(("postgres://", "postgresql://", "postgresql+asyncpg://")):
        errors.append("DATABASE_URL must select PostgreSQL in hosted mode")
    if env.get("AHUB_AUTH_REQUIRED", "").strip().lower() in _FALSE_VALUES:
        errors.append("AHUB_AUTH_REQUIRED cannot be disabled in hosted mode")
    if not env.get("AHUB_OBJECT_STORAGE_BUCKET", "").strip():
        errors.append("AHUB_OBJECT_STORAGE_BUCKET is required in hosted mode")
    if not env.get("AHUB_RATE_LIMIT_REDIS_URL", "").strip():
        errors.append("AHUB_RATE_LIMIT_REDIS_URL is required in hosted mode")
    if errors:
        raise RuntimeConfigurationError("; ".join(errors))
    return config


def load_startup_runtime_config(
    environ: Mapping[str, str] | None = None,
) -> RuntimeConfig:
    """Load the process contract after its launcher has declared the bind host."""
    env = _environment(environ)
    bind_host = env.get("AHUB_BIND_HOST", "").strip()
    if not bind_host:
        raise RuntimeConfigurationError(
            "AHUB_BIND_HOST is required for direct ASGI startup; use `ahub web --host ...` "
            "or set it explicitly"
        )
    return validate_runtime_config(resolve_runtime_config(bind_host, env), env)


def is_local_dev_mode() -> bool:
    """Compatibility predicate backed by the centralized runtime parser."""
    host = os.environ.get("AHUB_BIND_HOST", "127.0.0.1")
    return resolve_runtime_config(host).mode is RuntimeMode.LOCAL


_LOCAL_CAPABILITIES = frozenset({
    "local_process",
    "local_terminal",
    "local_filesystem",
    "server_url_adapter",
    "mini_program_backend",
})


def require_capability(capability: str) -> None:
    """Enforce the deployment boundary at the operation, not only its API."""
    if capability in _LOCAL_CAPABILITIES and not is_local_dev_mode():
        raise CapabilityDenied(f"{capability} is disabled in hosted mode")


def local_agent_capability(kind: str | None, cfg: Mapping[str, object]) -> str | None:
    """Return the hosted-forbidden capability required by an agent definition."""
    normalized = str(kind or "").strip().lower().replace("-", "_")
    local_kinds = {
        "stdio", "terminal", "bridge", "hermes", "claude_wrapper", "opencode",
        "codex", "alice", "antigravity", "kratos", "kimi", "grok", "workbuddy",
        "deepseek_harness",
        "gemini_cli", "pi_agent", "pi_coding_agent", "cli_runtime",
        "generic_agent", "genericagent",
    }
    if normalized in local_kinds or cfg.get("command"):
        return "local_process"
    if (
        cfg.get("terminal")
        or cfg.get("cwd")
        or cfg.get("install_path")
        or cfg.get("working_dir")
        or cfg.get("skill_dirs")
        or cfg.get("skillDirs")
    ):
        return "local_filesystem"
    if normalized in {"web", "rest", "reverse_proxy", "mcp"}:
        return "server_url_adapter"
    return None


def require_agent_capability(kind: str | None, cfg: Mapping[str, object]) -> None:
    capability = local_agent_capability(kind, cfg)
    if capability:
        require_capability(capability)


def is_truthy_env(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in _TRUE_VALUES


_SECRET_FIELD_NAMES = frozenset({
    "apikey", "api_key", "authorization", "credential", "password", "secret",
    "token", "refreshtoken", "access_token", "client_secret",
})


def redact_sensitive(value):
    """Recursively remove credentials before emitting a log or public DTO."""
    if isinstance(value, Mapping):
        return {
            str(key): "[REDACTED]" if str(key).replace("-", "_").lower() in _SECRET_FIELD_NAMES
            else redact_sensitive(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_sensitive(item) for item in value)
    return value


def configured_browser_origins(
    environ: Mapping[str, str] | None = None,
) -> tuple[str, ...]:
    """Return exact, valid browser origins configured by the operator.

    CORS and WebSocket Origin checks must use the same allowlist.  Wildcards,
    paths, and non-HTTP schemes are deliberately ignored in public mode.
    """
    origins: list[str] = []
    env = _environment(environ)
    for raw in env.get("AHUB_CORS_ORIGINS", "").split(","):
        value = raw.strip().rstrip("/")
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.path
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
        ):
            continue
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in origins:
            origins.append(origin)
    return tuple(origins)


def is_allowed_browser_origin(origin: str | None) -> bool:
    """Whether a browser Origin header exactly matches the configured allowlist."""
    if not origin:
        return False
    return origin.rstrip("/") in configured_browser_origins()
