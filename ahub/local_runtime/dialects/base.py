"""Lightweight ACP dialect hooks (inspired by Orca's `acp-dialects/`).

Keep each provider dialect tiny (< 40 lines): only override environment
scrubbing, CLI argument tweaks, or provider-specific status/error translation.
Never duplicate ACP lifecycle or session routing here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Mapping, Optional, Sequence, Tuple


@dataclass(frozen=True)
class AcpDialect:
    """Declarative per-provider behavioral tweaks over standard ACP."""

    dialect_id: str
    strip_env_keys: Tuple[str, ...] = ()
    extra_env: Tuple[Tuple[str, str], ...] = ()
    supports_session_load: bool = True

    def prepare_env(self, env: Mapping[str, str]) -> Dict[str, str]:
        cleaned = {k: v for k, v in env.items() if k not in self.strip_env_keys}
        for key, value in self.extra_env:
            cleaned.setdefault(key, value)
        return cleaned

    def prepare_args(self, base_args: Sequence[str]) -> Tuple[str, ...]:
        return tuple(base_args)

    def classify_error(self, message: str) -> Optional[str]:
        low = (message or "").lower()
        if "quota" in low or "rate limit" in low or "429" in low:
            return "rate_limit"
        if "unauthorized" in low or "not logged in" in low or "auth" in low and "required" in low:
            return "auth_required"
        return None


_DEFAULT_DIALECT = AcpDialect(dialect_id="default")

_DIALECTS: Dict[str, AcpDialect] = {
    "default": _DEFAULT_DIALECT,
    "antigravity": AcpDialect(
        dialect_id="antigravity",
        supports_session_load=True,
    ),
    "hermes": AcpDialect(
        dialect_id="hermes",
        extra_env=(("HERMES_ACCEPT_HOOKS", "1"),),
        supports_session_load=True,
    ),
    "grok": AcpDialect(
        dialect_id="grok",
        supports_session_load=True,
    ),
    "opencode": AcpDialect(
        dialect_id="opencode",
        extra_env=(
            ("OPENCODE_CLIENT", "acp"),
            ("OPENCODE_ENABLE_QUESTION_TOOL", "false"),
        ),
        supports_session_load=True,
    ),
    "qwen": AcpDialect(
        dialect_id="qwen",
        supports_session_load=True,
    ),
    "deepseek-harness": AcpDialect(
        dialect_id="deepseek-harness",
        supports_session_load=True,
    ),
    "workbuddy": AcpDialect(
        dialect_id="workbuddy",
        supports_session_load=True,
    ),
    "minimax-code": AcpDialect(
        dialect_id="minimax-code",
        supports_session_load=True,
    ),
}


def get_acp_dialect(dialect_id: Optional[str]) -> AcpDialect:
    if not dialect_id:
        return _DEFAULT_DIALECT
    return _DIALECTS.get(dialect_id.strip().lower(), _DEFAULT_DIALECT)


def register_acp_dialect(dialect: AcpDialect) -> None:
    _DIALECTS[dialect.dialect_id.strip().lower()] = dialect
