"""Write a CLI agent's model back into its native config file (cc-switch style).

The mirror of cli_model_probe.py (which *reads* each CLI's model): switching the
model in AHub calls apply_model_for_agent() so the choice lands in the CLI's own
config file. That makes the switch take effect for BOTH the AHub-spawned process
and the user's own terminal CLI (which hot-reloads / re-reads on next run).

Each writer keeps a one-time `<file>.ahub.bak` backup before its first edit and
is best-effort: failures are logged, never raised.
"""

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml


def _backup_once(path: Path) -> None:
    bak = path.with_name(path.name + ".ahub.bak")
    if path.exists() and not bak.exists():
        try:
            bak.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        except Exception:
            pass


def _host(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    return url.lower().split("//", 1)[-1].split("/", 1)[0]


# Providers that serve the OpenAI *Responses* API natively. Modern Codex speaks
# only that protocol (it removed `wire_api = "chat"`, see openai/codex#7782), so
# everyone else has to be translated -- which is what Eden's own local gateway
# does (ahub/local_model_gateway.py). Only these two keep a direct provider
# block: routing them through Eden would make a working call depend on this
# backend for no benefit.
_CODEX_NATIVE_RESPONSES = {
    "openai": ("https://api.openai.com/v1", "OpenAI"),
    "openrouter": ("https://openrouter.ai/api/v1", "OpenRouter"),
}

# The provider block Eden writes when it owns Codex's config. Named for Eden
# rather than the vendor because it is the same local endpoint for all of them.
_CODEX_GATEWAY_PROVIDER = "eden"


def _toml_str(value: Any) -> str:
    """A TOML basic string. JSON escaping is a subset of what TOML accepts."""
    return json.dumps(str(value), ensure_ascii=False)


def _codex_gateway_fields() -> List[tuple]:
    """The `[model_providers.eden]` body, as (key, TOML literal) pairs.

    `env_key` is deliberately absent: it names an *environment variable*, and a
    missing one is a hard error in Codex -- which would break the user's own
    terminal `codex` for a setting that buys nothing here. The gateway is
    loopback-only and refuses hosted mode instead (see local_model_gateway_api).
    """
    from ahub.local_backend import gateway_base_url

    return [
        ("name", _toml_str("Eden")),
        ("base_url", _toml_str(gateway_base_url())),
        ("wire_api", _toml_str("responses")),
        # Without this Codex asks for a ChatGPT login before using the provider.
        ("requires_openai_auth", "false"),
        # Codex probes a websocket transport first by default; this gateway is
        # HTTP only, and turning it off is a first-class setting (not an error).
        ("supports_websockets", "false"),
        ("request_max_retries", "2"),
        ("stream_max_retries", "2"),
        ("stream_idle_timeout_ms", "300000"),
        ("http_headers", '{ "X-Eden-Gateway" = "1" }'),
        # Carries the agent id so the gateway can bill the right wallet. A
        # terminal `codex` has no AHUB_AGENT_ID and simply sends no header.
        ("env_http_headers", '{ "X-Eden-Agent-Id" = "AHUB_AGENT_ID" }'),
    ]


def _set_top_scalar(text: str, key: str, value: str) -> str:
    """Set/replace a top-level `key = "value"` (TOML top-level scalars must live
    before the first [table]). Regex-based; no tomllib dependency."""
    parts = re.split(r"(?m)^\[", text, maxsplit=1)
    head = parts[0]
    rest = ("[" + parts[1]) if len(parts) > 1 else ""
    line = f'{key} = "{value}"'
    pat = re.compile(rf'(?m)^\s*{re.escape(key)}\s*=\s*"[^"]*"')
    if pat.search(head):
        head = pat.sub(line, head, count=1)
    else:
        head = line + "\n" + head
    return head + rest


def _upsert_codex_provider(text: str, prov: str, fields: List[tuple]) -> str:
    """Insert or replace a [model_providers.<prov>] block from (key, literal) pairs."""
    # Strip any existing sub-tables (e.g. [model_providers.eden.http_headers]) so they don't conflict with inline tables
    text = re.sub(rf"(?ms)^\[model_providers\.{re.escape(prov)}\.[^\]]+\].*?(?=^\[|\Z)", "", text)
    block = f"[model_providers.{prov}]\n" + "".join(
        f"{key} = {value}\n" for key, value in fields
    )
    sec_pat = re.compile(
        rf'(?ms)^\[model_providers\.{re.escape(prov)}\].*?(?=^\[|\Z)')
    if sec_pat.search(text):
        return sec_pat.sub(block, text, count=1)
    if text and not text.endswith("\n"):
        text += "\n"
    return text + "\n" + block


def _toml_section_span(text: str, name: str) -> Optional[tuple]:
    """(header_start, body_end) of the `[name]` table, or None.

    The header is matched exactly, so `[models]` never picks up `[models.x]`.
    Text-surgery rather than a TOML writer: the user's own tables, comments and
    ordering have to survive a write, and serializing the parsed document would
    lose all three.
    """
    header = re.search(rf"(?m)^\[{re.escape(name)}\][ \t]*$", text)
    if not header:
        return None
    body_start = header.end()
    following = re.search(r"(?m)^\[", text[body_start:])
    body_end = body_start + following.start() if following else len(text)
    return header.start(), body_end


def _upsert_toml_table(text: str, name: str, body: str) -> str:
    """Insert or replace a `[name]` table whose inner text is `body`."""
    block = f"[{name}]\n{body}"
    span = _toml_section_span(text, name)
    if span is None:
        if text and not text.endswith("\n"):
            text += "\n"
        return text + "\n" + block
    start, end = span
    return text[:start] + block + text[end:]


def _upsert_table_key(text: str, section: str, key: str, literal: str) -> str:
    """Set `key` inside an existing `[section]`, adding the table if absent.

    Only that one key is rewritten; the rest of the table -- and any comment
    sitting on its own line -- is left as the user had it.
    """
    span = _toml_section_span(text, section)
    if span is None:
        if text and not text.endswith("\n"):
            text += "\n"
        return text + f"\n[{section}]\n{key} = {literal}\n"
    start, end = span
    body = text[start:end]
    line = f"{key} = {literal}"
    pat = re.compile(rf"(?m)^[ \t]*{re.escape(key)}[ \t]*=[^\n]*")
    if pat.search(body):
        body = pat.sub(line, body, count=1)
    else:
        body = line + "\n" + body.lstrip("\n")
    return text[:start] + body + text[end:]



def apply_codex(model: str, base_url: Optional[str] = None,
                provider: Optional[str] = None,
                notes: Optional[List[str]] = None) -> Optional[str]:
    """Point Codex at a model, through Eden's local gateway.

    Codex reads its provider from ~/.codex/config.toml and speaks only the
    Responses API, so the only way to drive it from a Chat-Completions vendor is
    to route it through something that translates. Eden runs that something, and
    the model name carries the route (`eden-flash`, `deepseek/deepseek-v4-flash`)
    -- which also keeps every vendor key out of this file.

    Anthropic-protocol endpoints are still refused (`ahub/providers/` has no
    Anthropic client). The refusal is reported through `notes` rather than only
    logged, so the model card can say the switch did not happen.
    """
    def note(message: str) -> None:
        if notes is not None and message not in notes:
            notes.append(message)

    if not model:
        return None
    path = Path.home() / ".codex" / "config.toml"
    try:
        text = path.read_text(encoding="utf-8") if path.exists() else ""
    except Exception as e:
        print(f"[cli_model_apply] codex read failed: {e}", flush=True)
        note(f"读取 Codex 配置失败：{e}")
        return None

    prov = (provider or "").lower().strip() or None
    if prov in ("claude", "anthropic") or (base_url and "anthropic" in base_url.lower()):
        message = (
            f"Codex 不支持 Anthropic 协议的端点（{prov or base_url}），"
            "本地配置未改动，这次切换不会生效。"
        )
        print(f"[cli_model_apply] codex skip: {message}", flush=True)
        note(message)
        return None

    def write(new: str, detail: str) -> Optional[str]:
        _backup_once(path)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(new, encoding="utf-8")
            print(f"[cli_model_apply] codex -> {detail}", flush=True)
            return str(path)
        except Exception as e:
            print(f"[cli_model_apply] codex write failed: {e}", flush=True)
            note(f"写入 Codex 配置失败：{e}")
            return None

    if prov in _CODEX_NATIVE_RESPONSES:
        block_base, name = _CODEX_NATIVE_RESPONSES[prov]
        env_key = f"{prov.upper()}_API_KEY"
        # Strip any stale [model_providers.openai] block: modern Codex reserves
        # `openai` as a built-in provider ID and refuses to load config.toml if
        # `[model_providers.openai]` is present.
        cleaned = re.sub(r"(?ms)^\[model_providers\.openai\].*?(?=^\[|\Z)", "", text)
        is_official_openai = prov == "openai" and _host(base_url) in (None, "api.openai.com")
        if is_official_openai:
            new = _set_top_scalar(cleaned, "model", model)
            new = _set_top_scalar(new, "model_provider", "openai")
            return write(new, f"provider=openai (built-in) model={model}")

        prov_id = "openai-custom" if prov == "openai" else prov
        new = _set_top_scalar(cleaned, "model", model)
        new = _set_top_scalar(new, "model_provider", prov_id)
        new = _upsert_codex_provider(new, prov_id, [
            ("name", _toml_str(name)),
            ("base_url", _toml_str(base_url or block_base)),
            ("env_key", _toml_str(env_key)),
            ("wire_api", _toml_str("responses")),
        ])
        return write(new, f"provider={prov_id} model={model} base={base_url or block_base}")

    if prov:
        # Everything else goes through the gateway, Eden's tiers included: the
        # tier name is itself the route, so it is written bare.
        target = model if (prov == "eden" or model.lower().startswith("eden-")) else f"{prov}/{model}"
        new = _set_top_scalar(text, "model", target)
        new = _set_top_scalar(new, "model_provider", _CODEX_GATEWAY_PROVIDER)
        new = _upsert_codex_provider(new, _CODEX_GATEWAY_PROVIDER, _codex_gateway_fields())
        return write(new, f"gateway provider={prov} model={target}")

    # No provider context: a same-provider model rename (top-level `model`).
    return write(_set_top_scalar(text, "model", model), f"model={model}")


def refresh_codex_gateway_base_url() -> Optional[str]:
    """Re-point an Eden-owned Codex gateway block at this backend's current port.

    The desktop reserves a free port on every launch, so a block written last
    session points at an address nothing is listening on. Only Eden's own block
    is touched, and only its `base_url`: a config Eden never wrote is left
    exactly as the user had it, and hand-edits inside the block survive.
    """
    from ahub.local_backend import gateway_base_url

    path = Path.home() / ".codex" / "config.toml"
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        return None

    section = re.search(
        rf"(?ms)^\[model_providers\.{re.escape(_CODEX_GATEWAY_PROVIDER)}\].*?(?=^\[|\Z)",
        text,
    )
    if not section:
        return None

    block = section.group(0)
    wanted = gateway_base_url()
    updated = re.sub(r'base_url\s*=\s*"[^"]*"', f"base_url = {_toml_str(wanted)}", block, count=1)
    if updated == block:
        return None

    try:
        path.write_text(text.replace(block, updated), encoding="utf-8")
    except Exception as e:
        print(f"[cli_model_apply] codex gateway refresh failed: {e}", flush=True)
        return None
    print(f"[cli_model_apply] codex gateway base_url -> {wanted}", flush=True)
    return str(path)


def refresh_claude_gateway_base_url() -> Optional[str]:
    """Re-point an Eden-owned Claude Code endpoint at this backend's current port.

    The desktop reserves a free port on every launch, so a settings.json written
    last session points at an address nothing is listening on. Only the endpoint
    is touched, and only when it is already Eden's: a Claude Code bound to a real
    vendor, or one the user configured by hand, is left exactly as it was.
    """
    from ahub.local_backend import GATEWAY_PREFIX, gateway_anthropic_base_url

    path = Path.home() / ".claude" / "settings.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    env = data.get("env")
    if not isinstance(env, dict):
        return None

    wanted = gateway_anthropic_base_url()
    current = str(env.get("ANTHROPIC_BASE_URL") or "").rstrip("/")
    if current == wanted:
        return None
    # Owned-ness is read off the mount point rather than a provider name, because
    # settings.json has no name to key off. A host that merely resembles ours --
    # or a vendor endpoint -- is not ours to rewrite. Nor is an endpoint that is
    # not driving a model: Eden never finished a switch there.
    gateway_path = GATEWAY_PREFIX.removesuffix("/v1")
    if not current.endswith(gateway_path) or not env.get("ANTHROPIC_MODEL"):
        return None

    env["ANTHROPIC_BASE_URL"] = wanted
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"[cli_model_apply] claude gateway refresh failed: {e}", flush=True)
        return None
    print(f"[cli_model_apply] claude gateway base_url -> {wanted}", flush=True)
    return str(path)


def _opencode_config_path() -> Path:
    candidates = (
        Path.home() / ".config" / "opencode" / "opencode.json",
        Path.home() / ".opencode.json",
    )
    return next((p for p in candidates if p.exists()), candidates[0])


def apply_opencode(model_path: str) -> Optional[str]:
    """opencode.json `model` field, expected as "provider/model"."""
    if not model_path:
        return None

    path = _opencode_config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    _backup_once(path)
    data["model"] = str(model_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(path)
    except Exception as e:
        print(f"[cli_model_apply] opencode write failed: {e}", flush=True)
        return None


_OPENCODE_EDEN_PROVIDER = "eden"


def apply_opencode_eden(tier: str) -> Optional[str]:
    """Point opencode at the local gateway through a provider block Eden owns.

    Verified against the installed binary (1.18.30): it takes this block as given
    (`llm.runtime=ai-sdk llm.provider=eden`), posts the model name to
    `<baseURL>/chat/completions` with `Authorization: Bearer eden-token`, and
    accepts a plaintext loopback baseURL. The tier is what goes upstream because
    the gateway is what resolves it.

    The previous mapping sent opencode to a local free model instead, so the card
    said Eden while Eden was never called and nothing was billed. Only the
    provider key below is written; the user's own providers are left untouched.
    """
    if not tier:
        return None
    from ahub.eden_gateway import EDEN_TIER_META
    from ahub.local_backend import gateway_base_url

    path = _opencode_config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}

    models = {
        name: {"name": str(meta.get("displayName") or name)}
        for name, meta in EDEN_TIER_META.items()
    }
    # Whatever tier Eden recorded has to be selectable here, or the file would
    # name a model it does not define.
    models.setdefault(str(tier), {"name": str(tier)})

    providers = data.get("provider")
    if not isinstance(providers, dict):
        providers = {}
    providers[_OPENCODE_EDEN_PROVIDER] = {
        "name": "Eden",
        "npm": "@ai-sdk/openai-compatible",
        "options": {"apiKey": "eden-token", "baseURL": gateway_base_url()},
        "models": models,
    }
    data["provider"] = providers
    data["model"] = f"{_OPENCODE_EDEN_PROVIDER}/{tier}"

    _backup_once(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(path)
    except Exception as e:
        print(f"[cli_model_apply] opencode write failed: {e}", flush=True)
        return None


def refresh_opencode_gateway_base_url() -> Optional[str]:
    """Re-point Eden's opencode provider at this backend's current port.

    Same reason as Codex and Claude Code: the desktop reserves a free port on
    every launch, so a block written last session dials an address nothing is
    listening on. Only Eden's own block is touched, and only while it is the one
    driving the selected model -- a user back on their own provider is left alone.
    """
    from ahub.local_backend import GATEWAY_PREFIX, gateway_base_url

    path = _opencode_config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None

    block = (data.get("provider") or {}).get(_OPENCODE_EDEN_PROVIDER)
    if not isinstance(block, dict):
        return None
    options = block.get("options")
    if not isinstance(options, dict):
        return None
    current = str(options.get("baseURL") or "").rstrip("/")
    # Owned-ness is the mount point, not the provider key: a block that merely
    # borrows the name is not ours to rewrite.
    if not current.endswith(GATEWAY_PREFIX):
        return None
    if not str(data.get("model") or "").startswith(f"{_OPENCODE_EDEN_PROVIDER}/"):
        return None

    wanted = gateway_base_url()
    if current == wanted:
        return None
    options["baseURL"] = wanted
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"[cli_model_apply] opencode gateway refresh failed: {e}", flush=True)
        return None
    print(f"[cli_model_apply] opencode gateway baseURL -> {wanted}", flush=True)
    return str(path)


def _grok_config_path() -> Path:
    return Path(os.environ.get("GROK_HOME") or Path.home() / ".grok") / "config.toml"


def apply_grok(tier: str) -> Optional[str]:
    """Give Grok's own model catalog the Eden tiers, and select one.

    Verified against the installed binary (1.0.40): it reads `[model.<id>]` with
    `base_url` + `api_key` and no login at all, posts the id to
    `<base_url>/chat/completions` with `Authorization: Bearer eden-token`, and
    accepts a plaintext loopback base_url. Grok resolves a model's transport from
    its catalog entry, so the tier has to be declared here -- and because the
    gateway is what resolves a tier, the tier is what gets sent.

    Everything the user already had is left as it was: only `[models].default`
    is rewritten, and the `[model.eden-*]` tables are Eden's own. Worth knowing
    that Grok's session-title call sends its built-in `grok-4.6` through the
    selected model's endpoint; that id has no Eden route, so the call is refused
    and the turn carries on untitled.
    """
    if not tier:
        return None
    from ahub.eden_gateway import EDEN_TIER_META
    from ahub.local_backend import gateway_base_url

    path = _grok_config_path()
    try:
        text = path.read_text(encoding="utf-8") if path.exists() else ""
    except Exception as e:
        print(f"[cli_model_apply] grok read failed: {e}", flush=True)
        return None

    base = gateway_base_url()
    tiers: Dict[str, Dict[str, Any]] = dict(EDEN_TIER_META)
    # A tier name Eden does not recognise still has to be selectable, or the
    # default below would name a model this file never defines.
    tiers.setdefault(str(tier), {})
    for name, meta in tiers.items():
        text = _upsert_toml_table(text, f"model.{name}", "".join(
            f"{key} = {value}\n" for key, value in (
                ("model", _toml_str(name)),
                ("base_url", _toml_str(base)),
                ("name", _toml_str(str(meta.get("displayName") or name))),
                ("api_backend", _toml_str("chat_completions")),
                ("api_key", _toml_str("eden-token")),
            )
        ))
    text = _upsert_table_key(text, "models", "default", _toml_str(tier))

    _backup_once(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return str(path)
    except Exception as e:
        print(f"[cli_model_apply] grok write failed: {e}", flush=True)
        return None


def refresh_grok_gateway_base_url() -> Optional[str]:
    """Re-point Eden's Grok model tables at this backend's current port.

    The port is part of every `[model.eden-*]` base_url and changes on each
    launch. Only those tables are touched, and only while one of them is the
    default -- a user back on their own model is left alone.
    """
    from ahub.local_backend import GATEWAY_PREFIX, gateway_base_url

    path = _grok_config_path()
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        return None

    span = _toml_section_span(text, "models")
    if span is None:
        return None
    if not re.search(r'(?m)^[ \t]*default[ \t]*=[ \t]*"eden-', text[span[0]:span[1]]):
        return None

    wanted = gateway_base_url()
    changed = False
    for name in re.findall(r"(?m)^\[(model\.eden-[A-Za-z0-9_.-]+)\][ \t]*$", text):
        table = _toml_section_span(text, name)
        if table is None:
            continue
        start, end = table
        segment = text[start:end]
        updated = re.sub(
            r'(?m)^([ \t]*base_url[ \t]*=[ \t]*)"([^"]*)"',
            lambda mo: (
                f"{mo.group(1)}{_toml_str(wanted)}"
                if mo.group(2).endswith(GATEWAY_PREFIX) else mo.group(0)
            ),
            segment,
            count=1,
        )
        if updated != segment:
            text = text[:start] + updated + text[end:]
            changed = True
    if not changed:
        return None

    try:
        path.write_text(text, encoding="utf-8")
    except Exception as e:
        print(f"[cli_model_apply] grok gateway refresh failed: {e}", flush=True)
        return None
    print(f"[cli_model_apply] grok gateway base_url -> {wanted}", flush=True)
    return str(path)


_HERMES_CANONICAL_PROVIDERS: Dict[str, str] = {
    "deepseek": "deepseek",
    "zhipu": "zai",
    "zhipuai": "zai",
    "glm": "zai",
    "bigmodel": "zai",
    "zai": "zai",
    "qwen": "alibaba",
    "dashscope": "alibaba",
    "aliyun": "alibaba",
    "alibaba": "alibaba",
    "alibaba-coding-plan": "alibaba-coding-plan",
    "moonshot": "kimi-coding",
    "kimi": "kimi-coding",
    "kimi-coding": "kimi-coding",
    "kimi-coding-cn": "kimi-coding-cn",
    "minimax": "minimax",
    "minimax-cn": "minimax-cn",
    "minimax_china": "minimax-cn",
    "claude": "anthropic",
    "anthropic": "anthropic",
    "openai": "openai",
    "chatgpt": "openai",
    "google": "gemini",
    "gemini": "gemini",
    "stepfun": "stepfun",
    "step": "stepfun",
    "xai": "xai",
    "grok": "xai",
    "openrouter": "openrouter",
    "ollama": "custom",
    "lmstudio": "lmstudio",
    "custom": "custom",
}

_HERMES_KNOWN_ENV_SPECS: Dict[str, Dict[str, Any]] = {
    "deepseek": {
        "key_vars": ["DEEPSEEK_API_KEY"],
        "base_url_var": "DEEPSEEK_BASE_URL",
    },
    "zai": {
        "key_vars": ["GLM_API_KEY", "ZAI_API_KEY", "Z_AI_API_KEY"],
        "base_url_var": "GLM_BASE_URL",
    },
    "alibaba": {
        "key_vars": ["DASHSCOPE_API_KEY"],
        "base_url_var": "DASHSCOPE_BASE_URL",
    },
    "alibaba-coding-plan": {
        "key_vars": ["ALIBABA_CODING_PLAN_API_KEY", "DASHSCOPE_API_KEY"],
        "base_url_var": "ALIBABA_CODING_PLAN_BASE_URL",
    },
    "kimi-coding": {
        "key_vars": ["KIMI_API_KEY", "KIMI_CODING_API_KEY"],
        "base_url_var": "KIMI_BASE_URL",
    },
    "kimi-coding-cn": {
        "key_vars": ["KIMI_CN_API_KEY"],
        "base_url_var": None,
    },
    "minimax": {
        "key_vars": ["MINIMAX_API_KEY"],
        "base_url_var": "MINIMAX_BASE_URL",
    },
    "minimax-cn": {
        "key_vars": ["MINIMAX_CN_API_KEY"],
        "base_url_var": "MINIMAX_CN_BASE_URL",
    },
    "anthropic": {
        "key_vars": ["ANTHROPIC_API_KEY", "ANTHROPIC_TOKEN"],
        "base_url_var": "ANTHROPIC_BASE_URL",
    },
    "openai": {
        "key_vars": ["OPENAI_API_KEY"],
        "base_url_var": "OPENAI_BASE_URL",
    },
    "gemini": {
        "key_vars": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
        "base_url_var": "GEMINI_BASE_URL",
    },
    "stepfun": {
        "key_vars": ["STEPFUN_API_KEY"],
        "base_url_var": "STEPFUN_BASE_URL",
    },
    "xai": {
        "key_vars": ["XAI_API_KEY"],
        "base_url_var": "XAI_BASE_URL",
    },
    "openrouter": {
        "key_vars": ["OPENROUTER_API_KEY", "OPENAI_API_KEY"],
        "base_url_var": "OPENROUTER_BASE_URL",
    },
    "lmstudio": {
        "key_vars": ["LM_API_KEY"],
        "base_url_var": "LM_BASE_URL",
    },
    "custom": {
        "key_vars": ["CUSTOM_API_KEY", "OPENAI_API_KEY"],
        "base_url_var": "OPENAI_BASE_URL",
    },
}


def _hermes_provider(provider: Optional[str], base_url: Optional[str]) -> Optional[str]:
    """Map AHub provider names to Hermes' canonical provider ids."""
    name = (provider or "").strip().lower()
    url = (base_url or "").lower()
    if name in {"moonshot", "kimi", "kimi-coding"}:
        return "kimi-coding-cn" if "moonshot.cn" in url else "kimi-coding"
    if name in {"minimax", "minimax-cn", "minimax_china"}:
        return "minimax-cn" if "minimaxi.com" in url or name != "minimax" else "minimax"
    return _HERMES_CANONICAL_PROVIDERS.get(name, name or None)


def _resolve_hermes_env_updates(
    hermes_provider: Optional[str],
    raw_provider: Optional[str],
    base_url: Optional[str],
    api_key: Optional[str],
) -> Dict[str, str]:
    """Dynamically determine all environment variables to set for Hermes.

    Handles known providers via canonical specs, plus adaptive fallback for any
    arbitrary unknown / custom provider.
    """
    updates: Dict[str, str] = {}
    if not api_key:
        return updates

    clean_key = str(api_key).strip()
    clean_base = str(base_url or "").strip().rstrip("/")

    spec = _HERMES_KNOWN_ENV_SPECS.get(hermes_provider or "")
    if not spec and raw_provider:
        spec = _HERMES_KNOWN_ENV_SPECS.get(raw_provider.strip().lower())

    if spec:
        for var in spec.get("key_vars", []):
            updates[var] = clean_key
        base_var = spec.get("base_url_var")
        if base_var and clean_base:
            updates[base_var] = clean_base
    else:
        # Dynamic fallback for future or custom providers (e.g. siliconflow, baichuan, etc.)
        name_root = re.sub(r"[^A-Za-z0-9_]", "_", (raw_provider or hermes_provider or "custom").upper())
        updates[f"{name_root}_API_KEY"] = clean_key
        if clean_base:
            updates[f"{name_root}_BASE_URL"] = clean_base

        # Standard OpenAI-compatible format fallback
        updates["OPENAI_API_KEY"] = clean_key
        if clean_base:
            updates["OPENAI_BASE_URL"] = clean_base

    if hermes_provider == "kimi-coding" and clean_base:
        kimi_base = clean_base
        if clean_key.startswith("sk-kimi-"):
            kimi_base = kimi_base.removesuffix("/v1")
        updates["KIMI_BASE_URL"] = kimi_base

    return updates


def _set_env_value(text: str, key: str, value: str) -> str:
    line = f"{key}={value}"
    pattern = re.compile(rf"(?m)^{re.escape(key)}=.*$")
    if pattern.search(text):
        return pattern.sub(line, text, count=1)
    return text.rstrip("\n") + "\n" + line + "\n"


def apply_hermes(model: str, provider: Optional[str] = None,
                 base_url: Optional[str] = None,
                 api_key: Optional[str] = None,
                 clear_base_url: bool = False) -> Optional[str]:
    """Write Hermes' native model selection and API credentials before process start.

    `clear_base_url` is for a switch that reaches Hermes through its environment
    rather than through this file: an endpoint left in `model.base_url` outranks
    that channel, so it has to go."""
    if not model:
        return None
    home = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")
    path = home / "config.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
        data = data if isinstance(data, dict) else {}
        model_cfg = data.get("model")
        if isinstance(model_cfg, str):
            model_cfg = {"default": model_cfg}
        elif not isinstance(model_cfg, dict):
            model_cfg = {}
        model_cfg["default"] = str(model)
        hermes_provider = _hermes_provider(provider, base_url)
        if hermes_provider:
            model_cfg["provider"] = hermes_provider
        if clear_base_url:
            # Probed against the installed binary: `model.base_url` wins over
            # `ANTHROPIC_BASE_URL` in .env, so an endpoint written here by an
            # earlier custom-provider switch would shadow the new one and the
            # agent would dial a host that belongs to the previous provider.
            model_cfg.pop("base_url", None)
        elif base_url and (not hermes_provider or hermes_provider == "custom"):
            model_cfg["base_url"] = str(base_url).strip().rstrip("/")
        if api_key and (not hermes_provider or hermes_provider == "custom"):
            model_cfg["api_key"] = str(api_key).strip()

        data["model"] = model_cfg
        _backup_once(path)
        home.mkdir(parents=True, exist_ok=True)
        path.write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

        if api_key:
            env_path = home / ".env"
            env_text = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
            env_updates = _resolve_hermes_env_updates(
                hermes_provider=hermes_provider,
                raw_provider=provider,
                base_url=base_url,
                api_key=api_key,
            )
            if env_updates:
                _backup_once(env_path)
                for ek, ev in env_updates.items():
                    env_text = _set_env_value(env_text, ek, ev)
                env_path.write_text(env_text, encoding="utf-8")

        print(f"[cli_model_apply] hermes -> provider={hermes_provider} model={model}", flush=True)
        return str(path)
    except Exception as e:
        print(f"[cli_model_apply] hermes write failed: {e}", flush=True)
        return None


def apply_qwen(model: str, api_key: Optional[str] = None,
               base_url: Optional[str] = None,
               provider: Optional[str] = None) -> Optional[str]:
    """Write Qwen Code CLI native configuration to ~/.qwen/settings.json and ~/.qwen/config.json.
    Supports DashScope official models, third-party OpenAI-compatible providers,
    and Eden-managed gateway fallback."""
    if not model:
        return None

    norm_p = (provider or "").lower()
    is_dashscope = norm_p in ("dashscope", "qwen", "aliyun", "alibaba") or (not norm_p and "qwen" in str(model).lower())

    # 1. Update official Qwen Code CLI settings: ~/.qwen/settings.json
    settings_path = Path.home() / ".qwen" / "settings.json"
    try:
        sdata = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
        if not isinstance(sdata, dict):
            sdata = {}
    except Exception:
        sdata = {}

    _backup_once(settings_path)
    if isinstance(sdata.get("model"), dict):
        sdata["model"]["name"] = str(model)
    else:
        sdata["model"] = {"name": str(model)}
    security = sdata.setdefault("security", {})
    if not isinstance(security, dict):
        security = {}
        sdata["security"] = security
    auth = security.setdefault("auth", {})
    if not isinstance(auth, dict):
        auth = {}
        security["auth"] = auth

    auth["selectedType"] = "openai"
    if api_key:
        auth["apiKey"] = str(api_key)
    if is_dashscope:
        auth["baseUrl"] = str(base_url or "https://dashscope.aliyuncs.com/compatible-mode/v1")
    elif base_url:
        auth["baseUrl"] = str(base_url)

    try:
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(json.dumps(sdata, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"[cli_model_apply] qwen settings.json write failed: {e}", flush=True)

    # 2. Update legacy ~/.qwen/config.json
    path = Path.home() / ".qwen" / "config.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}

    _backup_once(path)
    data["model"] = str(model)
    if is_dashscope:
        data["provider"] = "dashscope"
        if api_key:
            data["DASHSCOPE_API_KEY"] = str(api_key)
            data["api_key"] = str(api_key)
        if base_url:
            data["base_url"] = str(base_url)
    else:
        # Third-party / OpenAI-compatible endpoint (DeepSeek, Zhipu GLM, etc.)
        data["provider"] = provider or "custom"
        if api_key:
            data["api_key"] = str(api_key)
            data["OPENAI_API_KEY"] = str(api_key)
            data.pop("DASHSCOPE_API_KEY", None)
        if base_url:
            data["base_url"] = str(base_url)
            data["OPENAI_BASE_URL"] = str(base_url)

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[cli_model_apply] qwen -> model={model} provider={data.get('provider')}", flush=True)
        return str(settings_path)
    except Exception as e:
        print(f"[cli_model_apply] qwen write failed: {e}", flush=True)
        return str(settings_path) if settings_path.exists() else None


def apply_kimi(model: str, api_key: Optional[str] = None,
               base_url: Optional[str] = None,
               provider: Optional[str] = None) -> Optional[str]:
    """Write Kimi CLI configuration to ~/.kimi/config.json."""
    if not model:
        return None
    path = Path.home() / ".kimi" / "config.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}

    _backup_once(path)
    data["model"] = str(model)
    norm_p = (provider or "").lower()
    is_moonshot = norm_p in ("moonshot", "kimi", "kimi-coding") or (not norm_p and "kimi" in str(model).lower())

    if is_moonshot:
        data["provider"] = "moonshot"
        if api_key:
            data["KIMI_API_KEY"] = str(api_key)
            data["api_key"] = str(api_key)
        if base_url:
            data["base_url"] = str(base_url)
    else:
        data["provider"] = provider or "custom"
        if api_key:
            data["api_key"] = str(api_key)
            data["OPENAI_API_KEY"] = str(api_key)
            data.pop("KIMI_API_KEY", None)
        if base_url:
            data["base_url"] = str(base_url)
            data["OPENAI_BASE_URL"] = str(base_url)

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[cli_model_apply] kimi -> model={model} provider={data.get('provider')}", flush=True)
        return str(path)
    except Exception as e:
        print(f"[cli_model_apply] kimi write failed: {e}", flush=True)
        return None


def _read_local_cli_key(provider: Optional[str]) -> Optional[str]:
    """Fallback: look for active keys stored in local CLI tools (~/.hermes/.env, ~/.claude/settings.json, ~/.qwen/config.json)."""
    prov = (provider or "").lower()
    # 1. ~/.hermes/.env
    try:
        hermes_env = Path.home() / ".hermes" / ".env"
        if hermes_env.exists():
            for line in hermes_env.read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.strip().startswith("#"):
                    k, v = line.strip().split("=", 1)
                    k_upper = k.upper()
                    if prov and f"{prov.upper()}_API_KEY" in k_upper and v.strip():
                        return v.strip()
                    if "deepseek" in prov and "DEEPSEEK_API_KEY" in k_upper and v.strip():
                        return v.strip()
                    if ("zhipu" in prov or "glm" in prov or "zai" in prov) and ("GLM_API_KEY" in k_upper or "ZAI_API_KEY" in k_upper) and v.strip():
                        return v.strip()
                    if ("qwen" in prov or "dashscope" in prov or "alibaba" in prov) and "DASHSCOPE_API_KEY" in k_upper and v.strip():
                        return v.strip()
    except Exception:
        pass

    # 2. ~/.claude/settings.json
    try:
        claude_path = Path.home() / ".claude" / "settings.json"
        if claude_path.exists():
            data = json.loads(claude_path.read_text(encoding="utf-8"))
            env = data.get("env") or {}
            c_base = (env.get("ANTHROPIC_BASE_URL") or "").lower()
            c_key = env.get("ANTHROPIC_API_KEY") or env.get("ANTHROPIC_AUTH_TOKEN")
            if c_key:
                if prov == "deepseek" and "deepseek" in c_base:
                    return str(c_key).strip()
                if (prov in ("zhipu", "glm", "zai")) and ("bigmodel" in c_base or "zhipu" in c_base):
                    return str(c_key).strip()
                if prov in ("claude", "anthropic") and "anthropic" in c_base:
                    return str(c_key).strip()
                if prov == "minimax" and "minimax" in c_base:
                    return str(c_key).strip()
    except Exception:
        pass

    # 3. ~/.qwen/config.json
    try:
        qwen_path = Path.home() / ".qwen" / "config.json"
        if qwen_path.exists():
            data = json.loads(qwen_path.read_text(encoding="utf-8"))
            q_prov = (data.get("provider") or "").lower()
            q_key = data.get("api_key") or data.get("OPENAI_API_KEY") or data.get("DASHSCOPE_API_KEY")
            if q_key:
                if prov and (prov in q_prov or q_prov in prov):
                    return str(q_key).strip()
                if prov in ("qwen", "dashscope") and data.get("DASHSCOPE_API_KEY"):
                    return str(data["DASHSCOPE_API_KEY"]).strip()
    except Exception:
        pass

    return None


def _resolve_agent_credentials(
    agent,
    model: str,
    provider: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Smartly resolve provider, base_url, and api_key for an agent model switch.

    Avoids stale binding mismatches (e.g. agent configured with 'qwen' but
    switched to DeepSeek/Zhipu in the UI) and scans enabled configs.
    """
    prov, b_url, key = provider, base_url, api_key
    meta = getattr(agent, "metadata", None) or {}
    bound_name = meta.get("llm_config") or getattr(agent, "llm_config", None)

    try:
        from ahub.llm_config import get_llm_config_manager
        mgr = get_llm_config_manager()
        cfg = mgr.get_config(bound_name) if bound_name else None

        m_lower = (model or "").lower()
        cfg_prov = (getattr(cfg, "provider", None) or "").lower()
        mismatch = False
        if cfg and prov and cfg_prov and cfg_prov != prov.lower():
            mismatch = True
        elif cfg and not prov and cfg_prov:
            for kw in ("deepseek", "qwen", "glm", "zhipu", "kimi", "moonshot", "minimax", "claude"):
                if kw in m_lower and kw not in cfg_prov:
                    mismatch = True
                    break

        if mismatch:
            cfg = None

        if not cfg or not getattr(cfg, "api_key", None):
            candidate = None
            if hasattr(mgr, "configs"):
                for c in mgr.configs.values():
                    if not (getattr(c, "enabled", True) and getattr(c, "api_key", None)):
                        continue
                    c_p = (getattr(c, "provider", None) or "").lower()
                    c_m = (getattr(c, "model", None) or "").lower()
                    if prov and (c_p == prov.lower() or getattr(c, "name", "").lower() == prov.lower()):
                        candidate = c
                        break
                    if c_m and (c_m == m_lower or m_lower.startswith(c_m)):
                        candidate = c
                        break
                if not candidate:
                    for kw, family_provs in [
                        ("deepseek", {"deepseek"}),
                        ("qwen", {"qwen", "dashscope", "aliyun"}),
                        ("glm", {"zhipu", "glm", "zai"}),
                        ("zhipu", {"zhipu", "glm", "zai"}),
                        ("kimi", {"moonshot", "kimi"}),
                        ("moonshot", {"moonshot", "kimi"}),
                        ("minimax", {"minimax", "minimax-cn"}),
                        ("claude", {"claude", "anthropic"}),
                    ]:
                        if kw in m_lower:
                            for c in mgr.configs.values():
                                if getattr(c, "enabled", True) and getattr(c, "api_key", None):
                                    c_p = (getattr(c, "provider", None) or "").lower()
                                    if c_p in family_provs:
                                        candidate = c
                                        break
                            if candidate:
                                break
            if candidate:
                cfg = candidate

        if cfg:
            prov = prov or getattr(cfg, "provider", None)
            b_url = b_url or getattr(cfg, "base_url", None)
            key = key or getattr(cfg, "api_key", None)
    except Exception as e:
        print(f"[cli_model_apply] credential resolution error: {e}", flush=True)

    if not prov and model:
        m_lower = model.lower()
        if "deepseek" in m_lower:
            prov = "deepseek"
            b_url = b_url or "https://api.deepseek.com/v1"
        elif "qwen" in m_lower:
            prov = "qwen"
            b_url = b_url or "https://dashscope.aliyuncs.com/compatible-mode/v1"
        elif "glm" in m_lower or "zhipu" in m_lower:
            prov = "zhipu"
            b_url = b_url or "https://open.bigmodel.cn/api/paas/v4"
        elif "kimi" in m_lower or "moonshot" in m_lower:
            prov = "moonshot"
            b_url = b_url or "https://api.moonshot.cn/v1"
        elif "minimax" in m_lower:
            prov = "minimax"
            b_url = b_url or "https://api.minimax.chat/v1"
        elif "claude" in m_lower:
            prov = "claude"
            b_url = b_url or "https://api.anthropic.com/v1"

    if not key:
        key = _read_local_cli_key(prov)

    return prov, b_url, key


def apply_minimax_code(
    model: str,
    *,
    provider: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    api_format: Optional[str] = None,
) -> str:
    """Write model/provider config into MiniMax Code's ~/.minimax/config.yaml (mode 0600)."""
    import re
    import yaml

    data_dir = (
        os.environ.get("MINIMAX_DATA_DIR")
        or os.environ.get("MAVIS_DATA_DIR")
        or str(Path.home() / ".minimax")
    )
    config_dir = Path(os.path.expanduser(data_dir))
    config_dir.mkdir(parents=True, exist_ok=True)
    path = config_dir / "config.yaml"

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}

    if "/" in model and not base_url and not api_key:
        data["defaultModel"] = model
    else:
        raw_prov = (provider or "eden").strip().lower()
        prov_id = re.sub(r"[^a-z0-9_-]+", "-", raw_prov).strip("-") or "eden"
        if prov_id in ("minimax_api", "minimax-api"):
            prov_id = "eden-minimax"

        custom_providers = data.get("custom_provider")
        if not isinstance(custom_providers, dict):
            custom_providers = {}
        entry = custom_providers.get(prov_id)
        if not isinstance(entry, dict):
            entry = {}

        effective_api = api_format
        if not effective_api:
            effective_api = (
                "anthropic-messages"
                if "anthropic" in raw_prov or "claude" in raw_prov
                else "openai-completions"
            )
        entry.setdefault("name", prov_id)
        entry["kind"] = "custom"
        entry["enabled"] = True
        entry["api"] = effective_api

        options = entry.get("options")
        if not isinstance(options, dict):
            options = {}
        options.setdefault("authMode", "api-key")
        if base_url:
            options["baseURL"] = base_url.rstrip("/")
        if api_key:
            options["apiKey"] = api_key
        entry["options"] = options

        models_map = entry.get("models")
        if not isinstance(models_map, dict):
            models_map = {}
        models_map.setdefault(model, {})
        entry["models"] = models_map

        custom_providers[prov_id] = entry
        data["custom_provider"] = custom_providers
        data["defaultModel"] = f"custom_provider:{prov_id}/{model}"

    rendered = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    path.write_text(rendered, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return str(path)


def apply_model_for_agent(agent, model: str, provider: Optional[str] = None,
                          base_url: Optional[str] = None,
                          api_key: Optional[str] = None,
                          notes: Optional[List[str]] = None) -> Optional[str]:
    """Dispatch a model write to the agent's native CLI config. Returns the path
    written, or None when the agent type carries its model another way (LLM agents
    hot-swap in-process; MiMo is driven by AHub's per-prompt model + its own DB)
    or when the write is guarded as unsafe (see apply_codex). Callers that pass
    `notes` get the reason for a refusal appended to it, so the UI can say the
    switch did not happen instead of showing the new model as active."""
    from ahub.eden_gateway import is_eden_model
    from ahub.local_backend import (
        gateway_anthropic_base_url,
        gateway_base_url,
        local_backend_base_url,
    )

    if not model:
        return None
    cls = agent.__class__.__name__
    agent_name = (getattr(agent, "name", "") or "").lower()
    agent_id = (getattr(agent, "id", "") or "").lower()
    meta = getattr(agent, "metadata", None) or {}
    runtime = meta.get("channelRuntime") if isinstance(meta.get("channelRuntime"), dict) else {}
    is_hermes = cls == "HermesAgent" or runtime.get("kind") == "hermes" or "hermes" in agent_name
    is_minimax_code = (
        runtime.get("kind") == "minimax-code"
        or "minimax-code" in agent_name
        or "minimax-code" in agent_id
        or agent_name == "mcode"
    )
    is_eden = is_eden_model(model) or provider in ("eden", "Eden 官方内置大模型")

    # Smart universal resolution for any non-Eden provider credentials
    if not is_eden:
        provider, base_url, api_key = _resolve_agent_credentials(
            agent, model, provider=provider, base_url=base_url, api_key=api_key
        )

    # 0. MiniMax Code CLI dispatch
    if is_minimax_code:
        if is_eden:
            return apply_minimax_code(
                model,
                provider="eden",
                base_url=gateway_base_url(),
                api_key="eden-token",
                api_format="openai-completions",
            )
        return apply_minimax_code(
            model,
            provider=provider,
            base_url=base_url,
            api_key=api_key,
        )

    # 1. Qwen Code CLI dispatch
    if "qwen" in agent_name or "qwen" in agent_id:
        if is_eden:
            # Qwen Code speaks Chat Completions, so it reaches Eden's tiers
            # through the same gateway Codex does -- and for the same reason it
            # is handed the tier name: the gateway resolves the tier itself,
            # while a backend name like `deepseek-v4-flash` carries no route.
            eden_base = base_url or f"{local_backend_base_url()}/api/local-model-gateway/v1"
            return apply_qwen(model, api_key=api_key or "eden-token", base_url=eden_base, provider="eden")
        return apply_qwen(model, api_key=api_key, base_url=base_url, provider=provider)

    # 2. Kimi Code CLI dispatch
    if "kimi" in agent_name or "kimi" in agent_id:
        if is_eden:
            # Kimi Code's home is ~/.kimi-code and it does not read the file
            # written here: the switch is carried by the KIMI_MODEL_* environment
            # KimiAdapter injects at launch. The write is kept because it is what
            # tells the switcher the switch landed, and it is made truthful --
            # the tier, and the gateway that knows how to route it -- so an older
            # Kimi CLI that does read ~/.kimi/config.json is not misled either.
            return apply_kimi(
                model,
                api_key="eden-token",
                base_url=gateway_base_url(),
                provider="custom",
            )
        return apply_kimi(model, api_key=api_key, base_url=base_url, provider=provider)

    if is_hermes:
        if is_eden:
            # Hermes speaks Anthropic Messages, so it rides the same gateway
            # endpoint Claude Code uses; the tier name goes through untouched
            # because the gateway is what resolves it. The provider name matters:
            # left to infer the mode from the URL, Hermes would call a loopback
            # address an OpenAI-compatible one and speak the wrong protocol.
            # Verified against the installed binary -- it posts to
            # `<base>/v1/messages` and carries the key in `x-api-key`, so the
            # base must stop short of `/v1`, and the endpoint reaches it through
            # `.env` (the credential channel `apply_hermes` writes for a known
            # provider).
            return apply_hermes(
                model,
                provider="anthropic",
                base_url=gateway_anthropic_base_url(),
                api_key="eden-token",
                clear_base_url=True,
            )
        return apply_hermes(model, provider=provider, base_url=base_url, api_key=api_key)

    if cls == "ClaudeWrapperAgent" or "claude" in agent_name:
        from ahub.claude_wrapper import apply_model_to_settings
        return apply_model_to_settings(model, provider=provider, base_url=base_url, api_key=api_key)

    if cls == "CodexAdapter" or "codex" in agent_name:
        # The gateway resolves the tier itself (its think-ness decides the
        # upstream model), so Codex is handed the tier name, not the backend one.
        return apply_codex(model, base_url=base_url, provider=provider, notes=notes)

    if (cls == "GrokAdapter" or "grok" in agent_name) and is_eden:
        # Grok speaks Chat Completions and picks a model's endpoint out of its own
        # catalog, so an Eden switch is a `[model.eden-*]` table plus the default
        # that points at it. The tier is what that table sends, because the
        # gateway is what resolves it -- and before this branch existed, an Eden
        # switch for Grok wrote nothing at all.
        return apply_grok(model)

    if cls == "OpenCodeAdapter" or "opencode" in agent_name:
        if is_eden:
            # opencode reads its provider from a config block, so the Eden switch
            # is a provider block Eden owns pointing at the gateway -- verified
            # against the installed binary, which posts the tier name to
            # `<baseURL>/chat/completions`. The tier, again, is what the gateway
            # resolves; a local free model was what it used to be sent instead.
            return apply_opencode_eden(model)
        model_path = model if "/" in model else (f"{provider}/{model}" if provider else model)
        return apply_opencode(model_path)
    return None

