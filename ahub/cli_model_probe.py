"""
Best-effort detection of a local CLI agent's own model configuration.

CLI agents (Claude Code, Codex, Gemini CLI, OpenCode) decide their model from
their own local config files — the same files cc-switch edits to switch
providers. Reading them lets AHub show the model a CLI agent will *actually*
use, instead of pretending it doesn't know.

Read-only by design: AHub never writes these files, because they are shared
with the user's own terminal sessions.
"""

import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def probe_claude(agent=None) -> Optional[Dict[str, Any]]:
    """Claude Code: ~/.claude/settings.json (model field, or env block written
    by relay tools like cc-switch)."""
    path = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"
    settings = _read_json(path)
    if not settings:
        return None
    env = settings.get("env") or {}
    model = env.get("ANTHROPIC_MODEL") or settings.get("model")
    base_url = env.get("ANTHROPIC_BASE_URL")
    return {
        "model": model,
        "baseUrl": base_url,
        "gateway": _is_local_gateway_url(base_url),
        "probe": "~/.claude/settings.json",
    }


def _is_local_gateway_url(url: Optional[str]) -> bool:
    """True when a CLI's provider points at AHub's own model gateway.

    The model card compares Eden's record against this probe, and traffic that
    goes through the gateway *is* Eden's own path -- reporting it as a
    disagreement would flag every correctly-switched agent.

    Matched against the mount point rather than `GATEWAY_PREFIX` because the
    two are not the same string: the Anthropic-shaped clients (Claude Code,
    Hermes) are handed the mount point with the `/v1` removed, since their SDK
    appends `/v1/messages` itself. Comparing against the full prefix would
    leave every correctly-switched Claude Code looking like a stale config.
    """
    from ahub.local_backend import GATEWAY_PREFIX

    if not url:
        return False
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False
    if parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        return False
    mount = GATEWAY_PREFIX.removesuffix("/v1")
    return mount in (parsed.path or "")


def probe_codex(agent=None) -> Optional[Dict[str, Any]]:
    """Codex: ~/.codex/config.toml (top-level model/model_provider plus the
    provider's base_url and wire_api). Regex-parsed: the backend may run on
    Python < 3.11 where tomllib is unavailable, and we only need flat keys."""
    path = Path.home() / ".codex" / "config.toml"
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        return None

    # Top-level scalars live before the first [section].
    head = re.split(r"^\[", text, maxsplit=1, flags=re.M)[0]

    def top_str(key: str) -> Optional[str]:
        m = re.search(rf'^\s*{key}\s*=\s*"([^"]+)"', head, re.M)
        return m.group(1) if m else None

    model = top_str("model")
    provider = top_str("model_provider")
    base_url = None
    wire_api = None
    if provider:
        section = re.search(
            rf"^\[model_providers\.{re.escape(provider)}\](.*?)(?=^\[|\Z)",
            text,
            re.M | re.S,
        )
        if section:
            body = section.group(1)
            m = re.search(r'base_url\s*=\s*"([^"]+)"', body)
            base_url = m.group(1) if m else None
            m = re.search(r'wire_api\s*=\s*"([^"]+)"', body)
            wire_api = m.group(1) if m else None
        elif provider == "openai":
            base_url = "https://api.openai.com/v1"
            wire_api = "responses"

    if not (model or provider):
        return None
    return {
        "model": model,
        "provider": provider,
        "baseUrl": base_url,
        "wireApi": wire_api,
        "gateway": _is_local_gateway_url(base_url),
        "probe": "~/.codex/config.toml",
    }


def _kimi_config_file_model() -> Optional[Dict[str, Any]]:
    """Kimi Code's `default_model` from ~/.kimi-code/config.toml, if it has one.

    Only a fallback. Newer builds keep no default here at all -- the model comes
    from the KIMI_MODEL_* channel or from the TUI's own selection -- so this
    answers for older installs, not for the common case.
    """
    home = os.environ.get("KIMI_CODE_HOME") or Path.home() / ".kimi-code"
    try:
        text = (Path(home) / "config.toml").read_text(encoding="utf-8")
    except Exception:
        return None
    # Top-level scalars live before the first [section].
    head = re.split(r"^\[", text, maxsplit=1, flags=re.M)[0]
    match = re.search(r'^\s*default_model\s*=\s*"([^"]+)"', head, re.M)
    if not match:
        return None
    return {"model": match.group(1), "gateway": False, "probe": "~/.kimi-code/config.toml"}


def probe_kimi(agent=None) -> Optional[Dict[str, Any]]:
    """Kimi Code: the KIMI_MODEL_* channel its adapter launches the CLI with.

    This is the whole answer for a switched agent and the reason the file is
    only a fallback. An Eden switch for Kimi Code is carried by that
    environment and nothing else -- `KimiAdapter._inject_kimi_model_env` builds
    it at launch, and the CLI reads it in preference to config.toml. Reading
    the file would therefore report the model the *user* configured while Eden's
    record says `eden-flash`, and the card would call a switch that did land a
    failure.
    """
    env: Dict[str, Any] = {}
    if agent is not None:
        getter = getattr(agent, "local_model_probe_env", None)
        if callable(getter):
            try:
                env = getter() or {}
            except Exception:
                env = {}
    if not env:
        env = {key: value for key, value in os.environ.items() if key.startswith("KIMI_MODEL_")}
    model = env.get("KIMI_MODEL_NAME")
    if model:
        base_url = env.get("KIMI_MODEL_BASE_URL")
        return {
            "model": str(model),
            "baseUrl": str(base_url) if base_url else None,
            "gateway": _is_local_gateway_url(base_url),
            "probe": "Kimi Code KIMI_MODEL_* 通道",
        }
    return _kimi_config_file_model()


def probe_grok(agent=None) -> Optional[Dict[str, Any]]:
    """Grok: ~/.grok/config.toml `[models].default` and the base_url it names.

    Grok resolves a model's transport out of its own catalog, so the default id
    plus that table's base_url is the endpoint the CLI will actually call.
    Regex-parsed for the same reason as Codex: flat keys are all that is needed,
    and tomllib is not guaranteed. GROK_HOME is honoured so the probe and the
    writer agree on which file they mean.
    """
    home = os.environ.get("GROK_HOME") or Path.home() / ".grok"
    try:
        text = (Path(home) / "config.toml").read_text(encoding="utf-8")
    except Exception:
        return None

    section = re.search(r"^\[models\](.*?)(?=^\[|\Z)", text, re.M | re.S)
    if not section:
        return None
    default = re.search(r'^\s*default\s*=\s*"([^"]+)"', section.group(1), re.M)
    if not default:
        return None
    model = default.group(1)

    base_url = None
    table = re.search(
        rf"^\[model\.{re.escape(model)}\](.*?)(?=^\[|\Z)", text, re.M | re.S
    )
    if table:
        found = re.search(r'base_url\s*=\s*"([^"]+)"', table.group(1))
        base_url = found.group(1) if found else None
    return {
        "model": model,
        "baseUrl": base_url,
        "gateway": _is_local_gateway_url(base_url),
        "probe": "~/.grok/config.toml",
    }


def probe_opencode(agent=None) -> Optional[Dict[str, Any]]:
    """OpenCode: opencode.json model field ("provider/model")."""
    for path in (
        Path.home() / ".config" / "opencode" / "opencode.json",
        Path.home() / ".opencode.json",
    ):
        settings = _read_json(path)
        if settings.get("model"):
            return {"model": settings["model"], "probe": "opencode.json"}
    return None


def _mimo_db_model() -> Optional[Dict[str, Any]]:
    """Model MiMo's TUI is actually using: each assistant message in its
    sqlite store records providerID/modelID, so the newest one reflects the
    current in-TUI selection. Opened read-only — the DB belongs to MiMo."""
    db = Path.home() / ".local" / "share" / "mimocode" / "mimocode.db"
    if not db.exists():
        return None
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=1.0)
        try:
            row = conn.execute(
                "SELECT json_extract(data, '$.providerID'),"
                "       json_extract(data, '$.modelID')"
                "  FROM message"
                " WHERE json_extract(data, '$.modelID') IS NOT NULL"
                " ORDER BY time_created DESC LIMIT 1"
            ).fetchone()
        finally:
            conn.close()
    except Exception:
        return None
    if not row or not row[1]:
        return None
    provider, model = row
    label = f"{provider}/{model}" if provider else model
    return {"model": label, "probe": "mimocode.db 最近会话"}


def probe_mimo(agent=None) -> Optional[Dict[str, Any]]:
    """Xiaomi MiMo Code: an OpenCode fork with its OWN config namespace.

    Order of truth:
      1. mimocode.db — newest message's providerID/modelID, i.e. what the TUI
         last actually called. (Newer MiMo builds migrated mimocode.json to a
         theme-only tui.json, so the config file no longer carries the model.)
      2. ~/.config/mimocode/mimocode.json `model` — legacy explicit config.
      3. The free-channel marker file — present when running on the zero-config
         "MiMo Auto" anonymous channel (model id `mimo-auto`).
    """
    from_db = _mimo_db_model()
    if from_db:
        return from_db
    settings = _read_json(Path.home() / ".config" / "mimocode" / "mimocode.json")
    if settings.get("model"):
        return {"model": settings["model"], "probe": "mimocode.json"}
    free_marker = Path.home() / ".local" / "share" / "mimocode" / "mimo-free-client"
    if free_marker.exists():
        return {"model": "mimo-auto", "probe": "MiMo 免费通道"}
    return None


def probe_hermes(agent=None) -> Optional[Dict[str, Any]]:
    """Hermes: ~/.hermes/config.yaml model.provider + model.default."""
    import yaml

    path = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes") / "config.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return None
    model_cfg = data.get("model") if isinstance(data, dict) else None
    if isinstance(model_cfg, str):
        model, provider = model_cfg, None
    elif isinstance(model_cfg, dict):
        model = model_cfg.get("default") or model_cfg.get("model")
        provider = model_cfg.get("provider")
    else:
        return None
    if not model and not provider:
        return None
    return {"model": model, "provider": provider, "probe": "~/.hermes/config.yaml"}


def probe_qwen(agent=None) -> Optional[Dict[str, Any]]:
    """Qwen Code: ~/.qwen/settings.json or ~/.qwen/config.json model key, or QWEN_MODEL env."""
    for path in (
        Path.home() / ".qwen" / "settings.json",
        Path.home() / ".qwen" / "config.json",
        Path.home() / ".config" / "qwen" / "settings.json",
    ):
        settings = _read_json(path)
        env = settings.get("env") or {}
        model = settings.get("model") or env.get("QWEN_MODEL") or env.get("DASHSCOPE_MODEL")
        if model:
            base_url = env.get("OPENAI_BASE_URL") or env.get("DASHSCOPE_BASE_URL") or settings.get("baseUrl")
            return {"model": model, "baseUrl": base_url, "gateway": _is_local_gateway_url(base_url), "probe": str(path.name)}
    env_model = os.environ.get("QWEN_MODEL") or os.environ.get("DASHSCOPE_MODEL")
    if env_model:
        return {"model": env_model, "probe": "QWEN_MODEL 环境变量"}
    return None


def probe_minimax_code(agent=None) -> Optional[Dict[str, Any]]:
    """MiniMax Code: ~/.minimax/config.yaml defaultModel + custom_provider."""
    import yaml

    data_dir = (
        os.environ.get("MINIMAX_DATA_DIR")
        or os.environ.get("MAVIS_DATA_DIR")
        or str(Path.home() / ".minimax")
    )
    path = Path(os.path.expanduser(data_dir)) / "config.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    raw_model = data.get("defaultModel") or data.get("default_model") or data.get("model")
    if not isinstance(raw_model, str) or not raw_model.strip():
        return None
    raw_model = raw_model.strip()
    provider = None
    model = raw_model
    if "/" in raw_model:
        provider, model = raw_model.split("/", 1)
        if provider.startswith("custom_provider:"):
            provider = provider[len("custom_provider:"):]
    base_url = None
    custom_providers = data.get("custom_provider")
    if provider and isinstance(custom_providers, dict):
        prov_cfg = custom_providers.get(provider)
        if isinstance(prov_cfg, dict):
            opts = prov_cfg.get("options")
            if isinstance(opts, dict):
                base_url = opts.get("baseURL") or opts.get("baseUrl") or opts.get("base_url")
    result: Dict[str, Any] = {
        "model": model,
        "probe": "~/.minimax/config.yaml",
    }
    if provider:
        result["provider"] = provider
    if base_url:
        result["baseUrl"] = base_url
        result["gateway"] = _is_local_gateway_url(base_url)
    return result


# Dispatch on the agent's class name (most adapters don't set a .type attr).
_PROBES = {
    "ClaudeWrapperAgent": probe_claude,
    "CodexAdapter": probe_codex,
    "OpenCodeAdapter": probe_opencode,
    "HermesAgent": probe_hermes,
    "KimiAdapter": probe_kimi,
    "GrokAdapter": probe_grok,
    "qwen": probe_qwen,
    "qwen-code": probe_qwen,
    "QwenAdapter": probe_qwen,
    "minimax-code": probe_minimax_code,
    "mcode": probe_minimax_code,
}


def probe_cli_model(agent) -> Optional[Dict[str, Any]]:
    """Return {model, baseUrl?, probe} for a known CLI agent, else None."""
    cls = agent.__class__.__name__
    # OpenCodeAdapter backs both OpenCode and MiMo Code; the `binary` attribute
    # disambiguates which local config namespace to read.
    if cls == "OpenCodeAdapter" and getattr(agent, "binary", None) == "mimo":
        fn = probe_mimo
    else:
        key = getattr(agent, "type", None) or cls
        fn = _PROBES.get(cls) or _PROBES.get(str(key))
    channel_kind = (getattr(agent, "metadata", None) or {}).get("channelRuntime", {}).get("kind")
    if not fn and channel_kind == "hermes":
        fn = probe_hermes
    elif not fn and channel_kind == "minimax-code":
        fn = probe_minimax_code
    if not fn:
        name_lower = (getattr(agent, "name", "") or getattr(agent, "id", "")).lower()
        if "qwen" in name_lower:
            fn = probe_qwen
        elif "minimax" in name_lower or "mcode" in name_lower:
            fn = probe_minimax_code
        elif "claude" in name_lower:
            fn = probe_claude
        elif "codex" in name_lower:
            fn = probe_codex
        elif "hermes" in name_lower:
            fn = probe_hermes
        elif "kimi" in name_lower:
            fn = probe_kimi
        elif "grok" in name_lower:
            fn = probe_grok
        elif "mimo" in name_lower:
            fn = probe_mimo
        elif "opencode" in name_lower:
            fn = probe_opencode
    if not fn:
        return None
    try:
        # Every probe takes the agent even when it reads a file, so a probe can
        # ask its adapter what the runtime will actually be launched with --
        # which, for an env-carried model (Kimi Code), is the only place the
        # answer exists.
        return fn(agent)
    except Exception:
        return None
