"""Local LLM discovery + connectivity health checks.

Two capabilities for the model-management page:

1. scan_local() — discover providers the user has ALREADY configured on this
   machine, so AHub can import them automatically:
     - environment variables (the per-vendor *_API_KEY), which carry a usable
       key; and
     - local CLI tool configs (Claude Code / Codex / Gemini CLI / OpenCode /
       MiMo) via the existing read-only probes in cli_model_probe. These mostly
       expose model/baseURL but NOT a plaintext key, so they import as
       "configured but missing key" for the user to fill in; and
     - other Eden/AHub config files already on this machine (llm_config.yaml),
       so a provider the user set up in a different checkout or in the installed
       desktop app is adopted instead of being entered a second time.

2. probe_config()/probe_all() — health-check a configured provider by sending a
   minimal (max_tokens=1) request, so the card can show 🟢 reachable+authorized,
   🔴 key invalid/expired or unreachable, 🟠 out of balance/quota.

NOTE (security): scanned keys are written into llm_config.yaml in plaintext,
same as a manually-added key. That includes a key copied out of another
checkout's config — the alternative is asking the user to paste it by hand.
Acceptable for the single-user desktop form; per-user encrypted storage is part
of the SaaS roadmap.
"""

import asyncio
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

import yaml

from ahub.network_policy import trust_environment_proxy

# Provider metadata, kept aligned with the frontend MODEL_PROVIDERS
# (frontend/src/client/constants/models.js). `provider` here is the frontend id
# (openai/deepseek/claude/...), which is what the model cards group by. `api`
# selects the wire protocol used by the health probe.
PROVIDER_META: Dict[str, Dict[str, Any]] = {
    "openai": {
        "env": ["OPENAI_API_KEY"],
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o",
        "api": "openai",
    },
    "claude": {
        "env": ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"],
        "base_url": "https://api.anthropic.com/v1",
        "default_model": "claude-sonnet-4-6",
        "api": "anthropic",
    },
    "deepseek": {
        "env": ["DEEPSEEK_API_KEY"],
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-v4-flash",
        "api": "openai",
    },
    "google": {
        "env": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-2.5-flash",
        "api": "openai",
    },
    "moonshot": {
        # base_url is the open-platform default; a Kimi Code key re-points it to
        # the coding endpoint at request time (see resolve_base_url).
        "env": ["MOONSHOT_API_KEY", "KIMI_API_KEY"],
        "base_url": "https://api.moonshot.cn/v1",
        "default_model": "kimi-k2.5",
        "api": "openai",
    },
    "qwen": {
        "env": ["DASHSCOPE_API_KEY", "QWEN_API_KEY"],
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen3-max",
        "api": "openai",
    },
    "minimax": {
        "env": ["MINIMAX_API_KEY"],
        "base_url": "https://api.minimax.chat/v1",
        "default_model": "MiniMax-M2.5",
        "api": "openai",
    },
    "openrouter": {
        "env": ["OPENROUTER_API_KEY"],
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "anthropic/claude-sonnet-4-6",
        "api": "openai",
    },
}


# Kimi is sold through two endpoints with *disjoint* account systems: the
# Moonshot open platform (api.moonshot.cn/.ai, general kimi-k2.x models) and
# Kimi Code (api.kimi.com/coding, coding models only). A key issued by one is
# rejected with 401 by the other, and only the key's prefix tells them apart —
# `sk-kimi-…` is Kimi Code, a bare `sk-…` is the open platform. Users shouldn't
# have to know that, so a single "Moonshot Kimi" card accepts either key and we
# route to the matching endpoint here.
KIMI_CODE_BASE = "https://api.kimi.com/coding/v1"
MOONSHOT_OPEN_BASE = "https://api.moonshot.cn/v1"
_KIMI_CODE_KEY_PREFIX = "sk-kimi-"
# Endpoints this routing owns. A base URL outside this set is a hand-entered
# proxy/relay, which we must never second-guess.
_MOONSHOT_ROUTED_BASES = {
    "https://api.moonshot.cn/v1",
    "https://api.moonshot.ai/v1",
    "https://api.kimi.com/coding",
    KIMI_CODE_BASE,
}


def resolve_base_url(provider: Optional[str], api_key: Optional[str],
                     base_url: Optional[str] = None) -> Optional[str]:
    """The endpoint a provider's key can actually authenticate against.

    Only Moonshot needs this today (see above): the key prefix, not the stored
    base URL, decides which of Kimi's two account systems the key belongs to.
    Returns base_url unchanged for every other provider, and for a custom
    endpoint the user typed themselves.
    """
    if (provider or "").lower() != "moonshot":
        return base_url

    base = (base_url or "").rstrip("/")
    is_coding_base = bool(base and base.lower() in (KIMI_CODE_BASE.lower(), "https://api.kimi.com/coding"))

    if base and not is_coding_base and base.lower() not in _MOONSHOT_ROUTED_BASES:
        return base_url  # custom proxy — respect it verbatim

    if (api_key or "").startswith(_KIMI_CODE_KEY_PREFIX):
        return KIMI_CODE_BASE

    # Open-platform key (or explicit open platform base):
    if api_key and not (api_key or "").startswith(_KIMI_CODE_KEY_PREFIX):
        if is_coding_base:
            return MOONSHOT_OPEN_BASE
        return base or MOONSHOT_OPEN_BASE

    # No key: keep coding endpoint if pointed there, else open platform
    if is_coding_base:
        return KIMI_CODE_BASE
    return base or MOONSHOT_OPEN_BASE


# The real vendor behind an API host, keyed by a host substring → (provider_id,
# display_name). Broader than PROVIDER_META because a CLI agent often talks to a
# vendor's *proxy* endpoint (e.g. MiniMax's Anthropic-compatible api.minimaxi.com)
# that isn't the vendor's registered base_url. provider_id is None for vendors we
# don't have a dedicated model card for (they fall back to "custom").
_VENDOR_HOSTS = [
    ("minimaxi.com", ("minimax", "MiniMax")), ("minimax.chat", ("minimax", "MiniMax")),
    ("minimax.io", ("minimax", "MiniMax")),
    ("deepseek.com", ("deepseek", "DeepSeek")),
    ("moonshot.cn", ("moonshot", "Kimi")), ("moonshot.ai", ("moonshot", "Kimi")),
    ("kimi.com", ("moonshot", "Kimi")),
    ("dashscope.aliyuncs.com", ("qwen", "通义千问")),
    ("openrouter.ai", ("openrouter", "OpenRouter")),
    ("anthropic.com", ("claude", "Anthropic")),
    ("openai.com", ("openai", "OpenAI")),
    ("generativelanguage.googleapis.com", ("google", "Gemini")),
    ("bigmodel.cn", (None, "智谱")), ("zhipu", (None, "智谱")),
    ("siliconflow", (None, "硅基流动")),
]


def _vendor_from_url(base_url: Optional[str]) -> tuple:
    """(provider_id, display_name) of the vendor actually serving this URL.

    Returns (None, None) when unknown. provider_id may be None for a recognized
    vendor that has no dedicated model card.
    """
    if not base_url:
        return (None, None)
    host = base_url.lower()
    for needle, pair in _VENDOR_HOSTS:
        if needle in host:
            return pair
    return (None, None)


# A model id often reveals its vendor even when the endpoint is a generic proxy
# (e.g. ANTHROPIC_MODEL=MiniMax-M2.7 ⇒ the token is really a MiniMax token).
_MODEL_VENDOR_HINTS = [
    ("minimax", ("minimax", "MiniMax")),
    ("kimi", ("moonshot", "Kimi")), ("moonshot", ("moonshot", "Kimi")),
    ("deepseek", ("deepseek", "DeepSeek")),
    ("qwen", ("qwen", "通义千问")),
    ("gemini", ("google", "Gemini")),
    ("claude", ("claude", "Anthropic")),
    ("gpt", ("openai", "OpenAI")), ("o1", ("openai", "OpenAI")),
    ("o3", ("openai", "OpenAI")), ("o4", ("openai", "OpenAI")),
    ("glm", (None, "智谱")), ("zhipu", (None, "智谱")),
]


def _vendor_from_model(model: Optional[str]) -> tuple:
    """(provider_id, display_name) inferred from a model id, or (None, None)."""
    if not model:
        return (None, None)
    m = model.lower()
    for needle, pair in _MODEL_VENDOR_HINTS:
        if needle in m:
            return pair
    return (None, None)


def _provider_from_base_url(base_url: Optional[str]) -> Optional[str]:
    """Best-effort: map a base URL back to a known provider card.

    The base URL reflects the *real* vendor an agent talks to, so it wins over
    the agent's nominal brand (e.g. Claude Code pointed at MiniMax → minimax).
    """
    if not base_url:
        return None
    # Known vendor proxy hosts first (covers minimaxi.com etc.).
    vid, _ = _vendor_from_url(base_url)
    if vid:
        return vid
    host = base_url.lower()
    for pid, meta in PROVIDER_META.items():
        # Compare on the registered host (deepseek.com, moonshot.cn, ...).
        known = meta["base_url"].split("//", 1)[-1].split("/", 1)[0].lower()
        root = ".".join(known.split(".")[-2:])  # api.deepseek.com -> deepseek.com
        if root and root in host:
            return pid
    return None


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

def _scan_env() -> List[Dict[str, Any]]:
    """Providers whose API key is present in this process's environment."""
    found: List[Dict[str, Any]] = []
    for pid, meta in PROVIDER_META.items():
        for env_name in meta["env"]:
            key = os.environ.get(env_name)
            if key and key.strip():
                base = os.environ.get(f"{pid.upper()}_API_BASE") or meta["base_url"]
                model = meta["default_model"]
                rpid = pid
                # Claude Code style: ANTHROPIC_AUTH_TOKEN/BASE_URL may actually point
                # at a vendor's Anthropic-compatible proxy (e.g. MiniMax). Reclassify
                # to the real vendor so the model card reflects what's really driving
                # the agent, not a bogus "Anthropic Claude" entry the token can't use.
                if pid == "claude":
                    # ~/.claude/settings.json is authoritative for what actually
                    # drives Claude Code; raw shell env can be stale/conflicting.
                    settings_env = _claude_settings_env()
                    real_base = settings_env.get("ANTHROPIC_BASE_URL") or os.environ.get("ANTHROPIC_BASE_URL")
                    real_model = settings_env.get("ANTHROPIC_MODEL") or os.environ.get("ANTHROPIC_MODEL")
                    # Detect the real vendor from the endpoint, then the model id.
                    vid, _ = _vendor_from_url(real_base)
                    if not vid or vid == "claude":
                        vid, _ = _vendor_from_model(real_model)
                    if vid and vid != "claude":
                        rpid = vid
                        model = real_model or PROVIDER_META.get(vid, {}).get("default_model") or model
                        # Keep the proxy base only if it belongs to that vendor;
                        # otherwise fall back to the vendor's native endpoint.
                        base = real_base if _vendor_from_url(real_base)[0] == vid \
                            else (PROVIDER_META.get(vid, {}).get("base_url") or base)
                found.append({
                    "provider": rpid,
                    "model": model,
                    "baseUrl": base,
                    "apiKey": key.strip(),
                    "source": f"环境变量 {env_name}",
                    # Lets the importer reference the variable instead of copying
                    # the secret into llm_config.yaml. See import_scan_candidates.
                    "envVar": env_name,
                })
                break  # one env hit per provider is enough
    return found


def _claude_settings_env() -> Dict[str, Any]:
    """The `env` block of ~/.claude/settings.json (authoritative for Claude Code)."""
    try:
        import json
        path = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"
        with open(path, "r", encoding="utf-8") as f:
            settings = json.load(f) or {}
        return settings.get("env") or {}
    except Exception:
        return {}


def _claude_key() -> Optional[str]:
    """Pull a plaintext key/token out of ~/.claude/settings.json if present."""
    env = _claude_settings_env()
    return env.get("ANTHROPIC_API_KEY") or env.get("ANTHROPIC_AUTH_TOKEN")


def _scan_cli_configs() -> List[Dict[str, Any]]:
    """Discover model/baseURL from local CLI tool configs (read-only).

    These rarely carry a plaintext key, so most import as "missing key".
    """
    from ahub import cli_model_probe as probe
    out: List[Dict[str, Any]] = []

    def add(provider: Optional[str], model: Optional[str], base_url: Optional[str],
            api_key: Optional[str], source: str, env_var: Optional[str] = None):
        if not model and not provider:
            return
        # The real vendor (from base_url) wins over the agent's nominal brand, so a
        # Claude Code talking to MiniMax imports under the MiniMax card — not a
        # bogus "Anthropic Claude" entry. Falls back to the passed provider.
        pid = _provider_from_base_url(base_url) or provider or "custom"
        meta = PROVIDER_META.get(pid, {})
        out.append({
            "provider": pid,
            "model": model or meta.get("default_model") or "",
            "baseUrl": base_url or meta.get("base_url"),
            "apiKey": api_key,
            "source": source,
            "envVar": env_var,
        })

    # Claude Code — can occasionally carry a key/token in settings.json env.
    r = _safe(probe.probe_claude)
    if r:
        add("claude", r.get("model"), r.get("baseUrl"), _claude_key(),
            f"CLI 配置 {r.get('probe', 'claude')}")

    # Codex — model + provider base_url, key lives in env (not read here).
    r = _safe(probe.probe_codex)
    if r:
        add(None, r.get("model"), r.get("baseUrl"), None,
            f"CLI 配置 {r.get('probe', 'codex')}")

    # Gemini CLI — key may be in GEMINI_API_KEY (also caught by env scan).
    r = _safe(probe.probe_gemini)
    if r:
        gemini_env = next(
            (name for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY") if os.environ.get(name)),
            None,
        )
        add("google", r.get("model"), None,
            os.environ.get(gemini_env) if gemini_env else None,
            f"CLI 配置 {r.get('probe', 'gemini')}", env_var=gemini_env)

    # OpenCode / MiMo — model is "provider/model". When the provider prefix is a
    # known vendor, strip it so the bare model id matches the openai-compatible
    # endpoint (and de-dupes against an existing same-model config).
    for fn in (probe.probe_opencode, probe.probe_mimo):
        r = _safe(fn)
        if r and r.get("model"):
            model = r["model"]
            pid = None
            if "/" in model:
                prov_hint, model_part = model.split("/", 1)
                if prov_hint in PROVIDER_META:
                    pid, model = prov_hint, model_part
            add(pid, model, r.get("baseUrl"), None, f"CLI 配置 {r.get('probe', 'opencode')}")

    return out


def _safe(fn):
    try:
        return fn()
    except Exception:
        return None


# --- Other Eden/AHub config files on this machine ---------------------------
# A user who set a provider up in one checkout, or in the installed desktop app,
# should not have to enter it again in another. These files are the same format
# we write ourselves, so they carry the real key, not just a model name.

_CONFIG_FILENAMES = ("llm_config.yaml", "llm_config.yml")
# Some hand-edited configs have a key pasted into the model field. Scanning
# arbitrary files means meeting those, and they would import as junk cards.
_SECRETISH_MODEL = re.compile(r"^(sk-|tp-|ck_|eyJ)")
_CONFIG_SCAN_DEPTH = 3
_CONFIG_MAX_DIRS = 20000
_CONFIG_MAX_BYTES = 1_000_000
_CONFIG_SKIP_DIRS = {
    "node_modules", "__pycache__", ".git", ".hg", ".svn", ".venv", "venv",
    "site-packages", "dist", "build", ".next", ".nuxt", ".output", "target",
    ".cache", ".npm", ".pnpm-store", ".cargo", ".rustup", ".Trash", "Library",
    "Applications", "Music", "Pictures", "Movies", "Pods",
}


def _config_scan_roots() -> List[Path]:
    """Directories worth looking in for another Eden/AHub config file."""
    home = Path.home()
    roots: List[Path] = []

    explicit = os.environ.get("AHUB_USER_DATA_DIR") or os.environ.get("EDEN_USER_DATA_DIR")
    if explicit:
        roots.append(Path(explicit))
    if os.name == "nt":
        for var in ("APPDATA", "LOCALAPPDATA"):
            base = os.environ.get(var)
            if base:
                roots.append(Path(base) / "ahub-desktop")
    elif sys.platform == "darwin":
        roots.append(home / "Library" / "Application Support" / "ahub-desktop")
    else:
        roots.append(home / ".config" / "ahub-desktop")

    roots += [home / name for name in (".ahub", ".eden", ".eden-dev")]
    # Where a second checkout most plausibly lives.
    roots += [home / name for name in (
        "Desktop", "Documents", "Downloads", "Projects", "projects", "code",
        "Code", "dev", "src", "workspace", "repos", "git", "Ahub", "eden",
    )]
    return roots


def _iter_config_files(root: Path, budget: List[int]) -> Iterator[Path]:
    """Walk `root` yielding this project's own config files."""
    for path in _iter_files(root, budget, _CONFIG_SKIP_DIRS, _CONFIG_SCAN_DEPTH):
        if path.name in _CONFIG_FILENAMES:
            yield path


def _display_path(path: Path) -> str:
    try:
        return f"~/{path.relative_to(Path.home())}"
    except ValueError:
        return str(path)


def _scan_config_files(roots: Optional[List[Path]] = None) -> List[Dict[str, Any]]:
    """Adopt providers from other llm_config.yaml files on this machine."""
    out: List[Dict[str, Any]] = []
    budget = [_CONFIG_MAX_DIRS]
    seen: set = set()

    for root in roots if roots is not None else _config_scan_roots():
        try:
            resolved = root.resolve()
        except OSError:
            continue
        for path in _iter_config_files(resolved, budget):
            try:
                real = str(path.resolve())
                if real in seen or path.stat().st_size > _CONFIG_MAX_BYTES:
                    continue
                seen.add(real)
                data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            except Exception:
                continue
            providers = data.get("llm_providers") if isinstance(data, dict) else None
            if not isinstance(providers, dict):
                continue
            for entry in providers.values():
                if not isinstance(entry, dict):
                    continue
                model, provider = entry.get("model"), entry.get("provider")
                if not model and not provider:
                    continue
                if model and (_SECRETISH_MODEL.match(str(model)) or str(model).lower().startswith("env.") or "api_key" in str(model).lower()):
                    continue
                base_url = entry.get("base_url") or None
                env_var = entry.get("api_key_env") or None
                api_key = entry.get("api_key") or None
                if api_key:
                    if not _plausible_key(str(api_key)):
                        api_key = None
                    else:
                        env_var = None
                elif env_var:
                    api_key = os.environ.get(env_var) or None

                pid = _provider_from_base_url(base_url) or provider or "custom"
                if not api_key and not (env_var and os.environ.get(env_var)) and pid != "ollama":
                    continue

                meta = PROVIDER_META.get(pid, {})
                out.append({
                    "provider": pid,
                    "model": model or meta.get("default_model") or "",
                    "baseUrl": base_url or meta.get("base_url"),
                    "apiKey": api_key,
                    "source": f"本地配置 {_display_path(path)}",
                    "envVar": env_var,
                })
    return out


# --- Keys sitting in the user's OTHER projects ------------------------------
# The case that matters most: the user is not running AHub-aware software, they
# just have a project of their own with a key in it — a `.env`, an
# `application.yml`, a `settings.py`. Adopting those is the difference between
# "re-enter all your keys" and "it already knows".
#
# The variable NAME is the gate: only assignments whose name maps to a known LLM
# vendor are read, so an unrelated secret in the same file (a database password,
# a cloud credential) is never turned into a model card.

_PROJECT_SCAN_DEPTH = 4
_PROJECT_MAX_DIRS = 60000
_PROJECT_MAX_FILES = 4000
_PROJECT_MAX_FILE_BYTES = 262_144

_PROJECT_SKIP_DIRS = {
    "node_modules", "__pycache__", ".git", ".hg", ".svn", ".venv", "venv",
    "site-packages", "dist", "build", ".next", ".nuxt", ".output", "target",
    "vendor", "Pods", "DerivedData", ".terraform", ".tox", ".mypy_cache",
    ".pytest_cache", ".ruff_cache", ".cache", ".npm", ".pnpm-store", ".yarn",
    ".cargo", ".rustup", ".gradle", ".m2", ".gem", ".pub-cache", ".conda",
    ".pyenv", ".nvm", ".local", ".docker", "Library", "Applications",
    "Music", "Pictures", "Movies", ".Trash", "snap", "tests", "test",
    "examples", "example", "samples", "sample", "docs", "doc",
}

# Files worth opening. `.env` variants and config/settings/secret files; a
# source file only when its name says it holds configuration.
_PROJECT_ENV_NAME = re.compile(r"^\.?env(\.[\w.-]+)?$|^\.envrc$|^\.flaskenv$", re.I)
_PROJECT_NAME_HINT = re.compile(
    r"config|setting|secret|credential|constant|\.env|keys?\b|\.mcp\b", re.I)
_PROJECT_TEXT_EXTS = {
    ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java",
    ".json", ".jsonc", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".conf", ".properties", ".tfvars", ".env",
}
_PROJECT_ALWAYS_EXTS = {
    ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".properties",
    ".tfvars", ".env",
}
_PROJECT_SKIP_FILES = re.compile(
    r"^(package(-lock)?\.json|.*\.lock|go\.sum|poetry\.lock|.*\.min\.(js|css)|.*\.example.*|.*\.sample.*|.*\.template.*|.*\.test\..*|.*\.spec\..*|.*\.md|.*\.txt)$", re.I)

# `NAME = value`, `NAME: value`, `"NAME": "value"` — quoted or bare. The value
# class carries `:` and `/` so a base URL survives intact.
_PROJECT_ASSIGN = re.compile(
    r"""\b(?P<name>[A-Za-z_][A-Za-z0-9_]{2,60})\b\s*["']?\s*[:=]\s*"""
    r"""(?P<quote>["']?)(?P<value>[A-Za-z0-9_\-.:/+]{12,300})(?P=quote)"""
)

# A key-shaped string that is obviously documentation, not a credential.
_PROJECT_FAKE_KEY = re.compile(
    r"your|xxx|example|placeholder|changeme|redact|dummy|sample|foobar|"
    r"^\*+$|^x+$|^0+$|^\.+$|^<|>|undefined|null|api_key|auth_token|secret_key",
    re.I,
)

_PROJECT_VAR_SUFFIXES = ("API_KEY", "APIKEY", "AUTH_TOKEN", "ACCESS_TOKEN", "KEY", "TOKEN")


def _provider_key_vars() -> Dict[str, str]:
    """Variable stem -> provider id, derived from PROVIDER_META's env names.

    "OPENAI_API_KEY" contributes the stem "OPENAI", so MINIMAX_KEY,
    DEEPSEEK_API_TOKEN and MY_OPENAI_API_KEY all resolve too, while
    AWS_SECRET_ACCESS_KEY resolves to nothing and is never touched.
    """
    mapping: Dict[str, str] = {}
    for pid, meta in PROVIDER_META.items():
        mapping[pid.upper()] = pid
        for env_name in meta.get("env") or []:
            stem = re.sub(r"_(API_KEY|APIKEY|AUTH_TOKEN|KEY|TOKEN)$", "", env_name.upper())
            mapping[stem] = pid
    return mapping


def _provider_for_key_var(name: str) -> tuple:
    """(provider_id, stem) for an assignment name, or (None, None)."""
    upper = name.upper()
    stems = _provider_key_vars()
    if upper in stems:
        return stems[upper], upper
    for suffix in _PROJECT_VAR_SUFFIXES:
        if upper.endswith(f"_{suffix}"):
            stem = upper[: -(len(suffix) + 1)]
            # Trailing qualifier ("OPENAI_API_KEY_PROD"), or a vendor prefix
            # ("MY_MINIMAX_API_KEY") — accept the vendor when it sits at the end.
            if stem in stems:
                return stems[stem], stem
            for known, pid in stems.items():
                if stem.endswith(f"_{known}"):
                    return pid, known
    return None, None


def _plausible_key(value: str) -> bool:
    if len(value) < 16 or len(set(value)) < 6:
        return False
    if value.startswith(("http://", "https://")):
        return False
    if _PROJECT_FAKE_KEY.search(value):
        return False
    # Reject code references, expressions or placeholders
    lower = value.lower()
    if any(lower.startswith(p) for p in ("env.", "process.env", "os.environ", "llm_config.", "config.", "settings.")):
        return False
    if any(kw in lower for kw in ("api_key", "model", "base_url", "auth_token")):
        return False
    # A placeholder or interpolation, not a value.
    return not any(ch in value for ch in "{}$()<>*,'\"` \t\n\r")


def _is_project_config_file(name: str) -> bool:
    lower = name.lower()
    if _PROJECT_SKIP_FILES.match(lower):
        return False
    if _PROJECT_ENV_NAME.match(lower):
        return True
    suffix = Path(lower).suffix
    if suffix not in _PROJECT_TEXT_EXTS:
        return False
    if suffix in _PROJECT_ALWAYS_EXTS:
        return True
    return bool(_PROJECT_NAME_HINT.search(lower))


def _project_scan_roots() -> List[Path]:
    home = Path.home()
    roots = [home]
    roots += [home / name for name in (
        "Desktop", "Documents", "Downloads", "Projects", "projects", "code",
        "Code", "dev", "src", "workspace", "repos", "git", "work",
    )]
    return [r for r in roots if r.is_dir()]


def _scan_project_configs(roots: Optional[List[Path]] = None) -> List[Dict[str, Any]]:
    """Adopt LLM keys found in the user's own project configuration files."""
    out: List[Dict[str, Any]] = []
    budget = [_PROJECT_MAX_DIRS]
    visited: set = set()
    files_read = 0

    for root in roots if roots is not None else _project_scan_roots():
        try:
            resolved = root.resolve()
        except OSError:
            continue
        for path in _iter_files(resolved, budget, _PROJECT_SKIP_DIRS, _PROJECT_SCAN_DEPTH):
            if files_read >= _PROJECT_MAX_FILES:
                break
            if not _is_project_config_file(path.name):
                continue
            try:
                real = str(path.resolve())
                if real in visited or path.stat().st_size > _PROJECT_MAX_FILE_BYTES:
                    continue
                visited.add(real)
                raw = path.read_bytes()
            except OSError:
                continue
            if b"\x00" in raw[:1024]:
                continue
            files_read += 1
            out.extend(_key_candidates_in_text(
                raw.decode("utf-8", errors="ignore"),
                f"项目配置 {_display_path(path)}",
            ))
    return out


def _key_candidates_in_text(text: str, source: str) -> List[Dict[str, Any]]:
    """One candidate per vendor-named key assignment found in `text`."""
    assignments: Dict[str, str] = {}
    for match in _PROJECT_ASSIGN.finditer(text):
        assignments.setdefault(match.group("name").upper(), match.group("value"))

    out: List[Dict[str, Any]] = []
    seen: set = set()
    for name, value in assignments.items():
        pid, stem = _provider_for_key_var(name)
        if not pid or pid in seen or not _plausible_key(value):
            continue
        seen.add(pid)
        meta = PROVIDER_META.get(pid, {})
        base_url = assignments.get(f"{stem}_BASE_URL") or assignments.get(f"{stem}_API_BASE")
        model = assignments.get(f"{stem}_MODEL") or meta.get("default_model") or ""
        # A base URL in the project file identifies the real vendor, which may
        # differ from the variable's nominal one (an OPENAI_BASE_URL pointed at a
        # relay, say). Only trust it when it resolves to a provider we know.
        real_pid = _provider_from_base_url(base_url) if base_url else None
        if real_pid and real_pid != pid:
            pid = real_pid
            meta = PROVIDER_META.get(pid, {})
            model = assignments.get(f"{stem}_MODEL") or meta.get("default_model") or ""
        out.append({
            "provider": pid,
            "model": model,
            "baseUrl": base_url or meta.get("base_url"),
            "apiKey": value,
            "source": source,
            "envVar": None,
        })
    return out


def _iter_files(root: Path, budget: List[int], skip_dirs: set, depth: int) -> Iterator[Path]:
    """Walk `root` (depth-limited, symlink-free, budgeted) yielding files.

    `budget` is a shared countdown of directories left to visit, so a home
    directory full of checkouts cannot make startup scan indefinitely.
    """
    stack: List[tuple] = [(root, 0)]
    while stack:
        current, level = stack.pop()
        budget[0] -= 1
        if budget[0] < 0:
            return
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_file(follow_symlinks=False):
                    yield Path(entry.path)
                elif entry.is_dir(follow_symlinks=False) and level < depth:
                    if entry.name not in skip_dirs:
                        stack.append((Path(entry.path), level + 1))
            except OSError:
                continue


def scan_local(sources: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """Return discovered provider candidates.

    `sources`: subset of {"env", "cli", "files"}; defaults to all three.
    Candidates carrying a key take precedence over keyless ones for the same
    (provider, model).
    """
    sources = sources or ["env", "cli", "files"]
    candidates: List[Dict[str, Any]] = []
    if "env" in sources:
        candidates.extend(_scan_env())
    if "cli" in sources:
        candidates.extend(_scan_cli_configs())
    if "files" in sources:
        candidates.extend(_scan_config_files())
        candidates.extend(_scan_project_configs())

    # De-dupe by (provider, model); prefer the one that actually has a key.
    best: Dict[tuple, Dict[str, Any]] = {}
    for c in candidates:
        key = (c["provider"], c["model"])
        prev = best.get(key)
        if prev is None or (not prev.get("apiKey") and c.get("apiKey")):
            best[key] = c
    return list(best.values())


# ---------------------------------------------------------------------------
# Health probe
# ---------------------------------------------------------------------------

def _wire_api(provider: Optional[str], base_url: Optional[str]) -> str:
    """Pick the wire protocol ("openai" | "anthropic").

    A base URL whose path is an Anthropic-compatible endpoint (e.g. MiniMax's
    api.minimaxi.com/anthropic, used by Claude Code) must be spoken to in the
    Anthropic protocol regardless of the provider's native default — otherwise
    OpenAI-style /chat/completions 404s on it.
    """
    if base_url and "anthropic" in base_url.lower():
        return "anthropic"
    return PROVIDER_META.get(provider or "", {}).get("api", "openai")


def _anthropic_url(base: str, suffix: str) -> str:
    """Anthropic endpoint URL, tolerating bases with or without a trailing /v1.

    api.anthropic.com/v1 → …/v1/{suffix}; a vendor proxy like
    api.minimaxi.com/anthropic (no /v1) → …/anthropic/v1/{suffix}.
    """
    base = base.rstrip("/")
    return f"{base}/{suffix}" if base.endswith("/v1") else f"{base}/v1/{suffix}"


_QUOTA_HINTS = re.compile(
    r"insufficient|balance|quota|欠费|余额|账户|exceeded|payment|billing",
    re.I,
)


def _request_failure(exc: Exception) -> Dict[str, Any]:
    """Turn local proxy/runtime failures into actionable health results."""
    message = str(exc)
    if "socksio" in message.lower() and "not installed" in message.lower():
        return {
            "status": "proxy_error",
            "detail": "SOCKS5 代理不可用：桌面运行环境缺少 SOCKS 支持",
        }
    return {"status": "unreachable", "detail": f"请求失败：{message}"}


async def probe_config(cfg: Dict[str, Any], timeout: float = 10.0) -> Dict[str, Any]:
    """Send a minimal request to determine real usability.

    Returns {"status": one of ok|auth_failed|no_balance|error|unreachable|skipped,
             "detail": str}.
    """
    import httpx

    provider = cfg.get("provider") or "openai"
    model = cfg.get("model")
    api_key = cfg.get("apiKey") or cfg.get("api_key")
    base_url = (cfg.get("baseUrl") or cfg.get("base_url")
                or PROVIDER_META.get(provider, {}).get("base_url"))
    base_url = resolve_base_url(provider, api_key, base_url)

    if not base_url or not model:
        return {"status": "skipped", "detail": "缺少 Base URL 或模型"}
    if not api_key and provider != "ollama":
        return {"status": "skipped", "detail": "未配置密钥"}

    base = base_url.rstrip("/")
    api = _wire_api(provider, base_url)

    try:
        # Keep health checks on the same proxy policy as real chat requests.
        # Foreign providers still inherit HTTP(S)/SOCKS proxy settings; known
        # domestic and loopback endpoints avoid stale VPN proxy variables.
        async with httpx.AsyncClient(
            trust_env=trust_environment_proxy(base_url), timeout=timeout
        ) as client:
            if api == "anthropic":
                resp = await client.post(
                    _anthropic_url(base, "messages"),
                    headers={
                        "x-api-key": api_key or "",
                        "anthropic-version": "2023-06-01",
                        "content-type": "application/json",
                    },
                    json={"model": model, "max_tokens": 1,
                          "messages": [{"role": "user", "content": "hi"}]},
                )
            else:  # openai-compatible
                resp = await client.post(
                    f"{base}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key or ''}",
                             "content-type": "application/json"},
                    json={"model": model, "max_tokens": 1,
                          "messages": [{"role": "user", "content": "hi"}]},
                )
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout) as e:
        return {"status": "unreachable", "detail": f"无法连接：{type(e).__name__}"}
    except Exception as e:
        return _request_failure(e)

    code = resp.status_code
    body = ""
    try:
        body = resp.text[:500]
    except Exception:
        pass

    if 200 <= code < 300:
        return {"status": "ok", "detail": "连接正常"}
    if code in (401, 403):
        return {"status": "auth_failed", "detail": "密钥无效或已过期"}
    if code == 402 or (code == 429 and _QUOTA_HINTS.search(body)) or _QUOTA_HINTS.search(body):
        return {"status": "no_balance", "detail": "余额不足或配额超限"}
    if code == 429:
        return {"status": "error", "detail": "请求过于频繁（限流）"}
    return {"status": "error", "detail": f"HTTP {code}"}


async def probe_all(configs: List[Dict[str, Any]], timeout: float = 10.0) -> Dict[str, Dict[str, Any]]:
    """Concurrently probe many configs. Keyed by each config's id/name."""
    async def one(cfg):
        cid = cfg.get("id") or cfg.get("name")
        return cid, await probe_config(cfg, timeout=timeout)

    results = await asyncio.gather(*(one(c) for c in configs), return_exceptions=True)
    health: Dict[str, Dict[str, Any]] = {}
    for r in results:
        if isinstance(r, Exception) or not r:
            continue
        cid, status = r
        if cid:
            health[cid] = status
    return health


# ---------------------------------------------------------------------------
# Live model catalog
# ---------------------------------------------------------------------------

# Model ids that the vendor /models endpoint returns but that aren't usable as
# a chat model (embeddings / audio / image / moderation / rerank). Filtered out
# so the picker only offers chat-capable models.
_NON_CHAT_MODEL = re.compile(
    r"(embedding|embed|whisper|tts|audio|moderation|rerank|dall-?e|stable-diffusion|image|vision-ocr)",
    re.IGNORECASE,
)

_PROVIDER_MODEL_HINTS = {
    "qwen": ("qwen", "dashscope"),
    "minimax": ("minimax", "abab"),
    "deepseek": ("deepseek",),
    "moonshot": ("moonshot", "kimi"),
    "google": ("gemini",),
    "claude": ("claude",),
    "openai": ("gpt", "o1", "o3", "o4", "chatgpt"),
}


def _matches_provider_model(provider: str, model_id: str) -> bool:
    provider = (provider or "").lower()
    mid = (model_id or "").lower()
    if provider == "qwen":
        # DashScope /models can include Qwen-family derivatives and third-party
        # distill/code models. The UI's "Qwen versions" should mean ordinary
        # Tongyi/Qwen chat models, not every model whose id merely contains qwen.
        if mid.startswith(("codeqwen", "deepseek-", "qwq-", "qvq-")):
            return False
        return bool(re.match(r"^(dashscope/)?qwen(3(\.5)?|2(\.5)?|-)?[-a-z0-9.]*$", mid))
    if provider == "moonshot" and re.match(r"^k\d+(\.\d+)?(-|$)", mid):
        # Kimi Code lists bare generation ids ("k3") that carry no brand token.
        return True
    hints = _PROVIDER_MODEL_HINTS.get(provider)
    if not hints:
        return True
    return any(hint in mid for hint in hints)


def _model_sort_key(provider: str, model_id: str):
    mid = (model_id or "").lower()
    provider = (provider or "").lower()

    if provider == "claude":
        # Newer Anthropic IDs use claude-{tier}-{major}-{minor}, while older
        # releases used claude-{major}-{minor}-{tier}. Keep both formats in
        # newest-first order instead of the previous alphabetical order.
        tier_rank = {"opus": 3, "sonnet": 2, "haiku": 1}
        modern = re.search(r"claude-(opus|sonnet|haiku)-(\d+)-(\d+)(?:-(\d+))?", mid)
        legacy = re.search(r"claude-(\d+)-(\d+)-(opus|sonnet|haiku)(?:-(\d+))?", mid)
        match = modern or legacy
        if match:
            if modern:
                tier, major, minor, revision = match.groups()
            else:
                major, minor, tier, revision = match.groups()
            return (-int(major), -int(minor), -tier_rank[tier], -(int(revision or 0)), mid)

    if provider == "qwen":
        bare = mid.split("/", 1)[-1]
        # qwen3.5-plus / qwen3-max / qwen2.5-72b-instruct:
        # newest generation first, then flagship aliases.
        generation = 0.0
        m = re.match(r"qwen(\d+(?:\.\d+)?)", bare)
        if m:
            try:
                generation = float(m.group(1))
            except ValueError:
                generation = 0.0
        elif bare.startswith("qwen-"):
            generation = 1.0

        if "max" in bare:
            tier = 90
        elif "plus" in bare:
            tier = 80
        elif "turbo" in bare:
            tier = 70
        elif "flash" in bare:
            tier = 60
        elif "instruct" in bare:
            tier = 50
        elif "chat" in bare:
            tier = 20
        else:
            tier = 40
        return (-generation, -tier, bare)

    return (0, 0, mid)


async def fetch_models(cfg: Dict[str, Any], timeout: float = 12.0) -> Dict[str, Any]:
    """Fetch the live model list from a provider's `/models` endpoint.

    Lets the picker stay current without hand-maintaining a static version list.
    Returns {"status": ok|auth_failed|unreachable|error|skipped,
             "models": [{"id": str, "name": str}], "detail": str}.
    The caller is expected to fall back to the static catalog when status != ok.
    """
    import httpx

    provider = cfg.get("provider") or "openai"
    api_key = cfg.get("apiKey") or cfg.get("api_key")
    base_url = (cfg.get("baseUrl") or cfg.get("base_url")
                or PROVIDER_META.get(provider, {}).get("base_url"))
    base_url = resolve_base_url(provider, api_key, base_url)

    if not base_url:
        return {"status": "skipped", "models": [], "detail": "缺少 Base URL"}
    if not api_key and provider != "ollama":
        return {"status": "skipped", "models": [], "detail": "未配置密钥"}

    base = base_url.rstrip("/")
    api = _wire_api(provider, base_url)

    try:
        # Model discovery must agree with both health checks and chat requests.
        async with httpx.AsyncClient(
            trust_env=trust_environment_proxy(base_url), timeout=timeout
        ) as client:
            if api == "anthropic":
                headers = {"x-api-key": api_key or "", "anthropic-version": "2023-06-01"}
                raw = []
                after_id = None
                for _ in range(20):
                    params = {"limit": 100}
                    if after_id:
                        params["after_id"] = after_id
                    resp = await client.get(_anthropic_url(base, "models"), headers=headers, params=params)
                    if not (200 <= resp.status_code < 300):
                        break
                    page = resp.json()
                    page_models = page.get("data") if isinstance(page, dict) else None
                    if not isinstance(page_models, list):
                        break
                    raw.extend(page_models)
                    if not page.get("has_more") or not page.get("last_id"):
                        break
                    after_id = page["last_id"]
                data = {"data": raw}
            else:  # openai-compatible
                resp = await client.get(
                    f"{base}/models",
                    headers={"Authorization": f"Bearer {api_key or ''}"},
                )
                data = None
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout) as e:
        return {"status": "unreachable", "models": [], "detail": f"无法连接：{type(e).__name__}"}
    except Exception as e:
        failure = _request_failure(e)
        return {**failure, "models": []}

    code = resp.status_code
    if code in (401, 403):
        return {"status": "auth_failed", "models": [], "detail": "密钥无效或已过期"}
    if not (200 <= code < 300):
        return {"status": "error", "models": [], "detail": f"HTTP {code}"}

    if data is None:
        try:
            data = resp.json()
        except Exception:
            return {"status": "error", "models": [], "detail": "返回格式无法解析"}

    # OpenAI: {"data": [{"id": ...}]}; Anthropic: {"data": [{"id", "display_name"}]};
    # some vendors return a bare list.
    raw = data.get("data") if isinstance(data, dict) else data
    if not isinstance(raw, list):
        return {"status": "error", "models": [], "detail": "返回结构异常"}

    models: List[Dict[str, str]] = []
    seen = set()
    for m in raw:
        if isinstance(m, dict):
            mid = m.get("id") or m.get("name")
            label = m.get("display_name") or m.get("name") or mid
        else:
            mid = str(m)
            label = mid
        if not mid or mid in seen or _NON_CHAT_MODEL.search(str(mid)):
            continue
        if not _matches_provider_model(provider, str(mid)):
            continue
        seen.add(mid)
        models.append({"id": str(mid), "name": str(label)})

    models.sort(key=lambda x: _model_sort_key(provider, x["id"]))
    return {"status": "ok", "models": models, "detail": f"{len(models)} 个模型"}
