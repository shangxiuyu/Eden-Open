"""
LLM Configuration Manager for Ahub
Centralized management of LLM provider configurations
"""

import os
import re
import yaml
from typing import Dict, Any, Optional, List, Union
from pathlib import Path
from ahub.security import is_local_dev_mode


def resolve_llm_config_file(config_file: Optional[Union[str, Path]] = None) -> Path:
    """Resolve the llm_config.yaml file location across desktop, dev, and CLI environments."""
    if config_file is not None and str(config_file) != "llm_config.yaml":
        return Path(config_file)

    # 1. Check explicit environment override
    env_path = os.environ.get("AHUB_LLM_CONFIG_PATH")
    if env_path and Path(env_path).is_file():
        return Path(env_path)

    # 2. Check user-data directory from environment
    user_data_dir = os.environ.get("EDEN_USER_DATA_DIR") or os.environ.get("AHUB_USER_DATA_DIR")
    if user_data_dir:
        candidate = Path(user_data_dir) / "llm_config.yaml"
        if candidate.exists():
            return candidate

    # 3. Check DB path parent directory
    db_path = os.environ.get("AHUB_DB_PATH")
    if db_path:
        candidate = Path(db_path).resolve().parent / "llm_config.yaml"
        if candidate.exists():
            return candidate

    # 4. Check ~/.eden/llm_config.yaml (EDEN_HOME / get_eden_runtime_dir())
    from .workspace import get_eden_runtime_dir
    eden_home_candidate = Path(get_eden_runtime_dir()) / "llm_config.yaml"
    if eden_home_candidate.exists():
        return eden_home_candidate

    # 5. Check desktop dev user-data folder (.eden-dev/user-data/llm_config.yaml)
    candidate_roots = [
        Path.cwd(),
        Path(__file__).resolve().parent.parent,
    ]
    for root in candidate_roots:
        candidate = root / ".eden-dev" / "user-data" / "llm_config.yaml"
        if candidate.exists():
            return candidate

    # 6. Check cwd (legacy compatibility)
    cwd_candidate = Path.cwd() / "llm_config.yaml"
    if cwd_candidate.exists():
        return cwd_candidate

    # Default fallback for new configs: write to ~/.eden/llm_config.yaml to keep workspace clean
    return eden_home_candidate


_ENV_PROVIDER_FALLBACKS = {
    "openai": {
        "env": ["OPENAI_API_KEY"],
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o",
        "description": "OpenAI",
    },
    "claude": {
        "env": ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"],
        "base_url": "https://api.anthropic.com/v1",
        "default_model": "claude-sonnet-4-6",
        "description": "Anthropic Claude",
    },
    "deepseek": {
        "env": ["DEEPSEEK_API_KEY"],
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-v4-flash",
        "description": "DeepSeek",
    },
    "google": {
        "env": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-2.5-flash",
        "description": "Google Gemini",
    },
    "moonshot": {
        "env": ["MOONSHOT_API_KEY", "KIMI_API_KEY"],
        "base_url": "https://api.moonshot.cn/v1",
        "default_model": "kimi-k2.5",
        "description": "Moonshot Kimi",
    },
    "qwen": {
        "env": ["DASHSCOPE_API_KEY", "QWEN_API_KEY"],
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen3-max",
        "description": "Alibaba Qwen",
    },
    "minimax": {
        "env": ["MINIMAX_API_KEY"],
        "base_url": "https://api.minimax.chat/v1",
        "default_model": "MiniMax-M2.5",
        "description": "MiniMax",
    },
    "openrouter": {
        "env": ["OPENROUTER_API_KEY"],
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "anthropic/claude-sonnet-4-6",
        "description": "OpenRouter",
    },
}


def _resolve_base_url(provider: Optional[str], api_key: Optional[str],
                      base_url: Optional[str]) -> Optional[str]:
    # Imported lazily: llm_local pulls in probe/scan machinery that has no
    # business loading just to read a config file.
    from ahub.llm_local import resolve_base_url
    return resolve_base_url(provider, api_key, base_url)


class LLMConfig:
    """Single LLM provider configuration"""

    def __init__(self, name: str, config: Dict[str, Any]):
        self.name = name
        self.provider = config.get("provider", "openai")  # openai, minimax, etc.
        self.model = config.get("model", "gpt-4o")
        self.api_key_env = config.get("api_key_env")
        explicit_api_key = config.get("api_key")
        env_api_key = os.environ.get(self.api_key_env) if self.api_key_env else None
        self.api_key_from_env = not explicit_api_key and bool(env_api_key)
        # Hosted deployments accept only operator-injected environment secrets;
        # a persisted config file must never become tenant BYOK storage.
        self.api_key = (
            (explicit_api_key or env_api_key)
            if is_local_dev_mode()
            else env_api_key
        )
        # Some providers serve one brand from several endpoints with separate
        # account systems, where only the key says which one applies (Kimi Code
        # vs the Moonshot open platform). Settle that here so every consumer —
        # chat, health probe, model list, and the UI — sees one honest endpoint.
        self.base_url = _resolve_base_url(self.provider, self.api_key, config.get("base_url"))
        self.default = config.get("default", False)
        self.enabled = config.get("enabled", True)
        self.description = config.get("description", "")

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary"""
        return {
            "provider": self.provider,
            "model": self.model,
            "api_key": self.api_key,
            "base_url": self.base_url,
            "default": self.default,
            "enabled": self.enabled,
            "description": self.description
        }


class LLMConfigManager:
    """Manages LLM configurations for all agents"""

    def __init__(self, config_file: Optional[Union[str, Path]] = None):
        self.config_file = resolve_llm_config_file(config_file)
        self.configs: Dict[str, LLMConfig] = {}
        self._load_configs()

    def _load_configs(self):
        """Load LLM configurations from file"""
        if not self.config_file.exists():
            self._create_default_config()
            return

        with open(self.config_file, 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f) or {}

        llm_configs = data.get("llm_providers", {})
        for name, config in llm_configs.items():
            self.configs[name] = LLMConfig(name, config)

        self._auto_import_environment_refs()
        self.clean_and_deduplicate()
        print(f"[LLMConfigManager] Loaded {len(self.configs)} LLM configurations")

    def clean_and_deduplicate(self) -> int:
        """Clean invalid mock keys, deduplicate identical keys per provider, and drop redundant empty entries."""
        to_delete = set()
        seen_keys: Dict[str, set] = {}

        # 1. 识别伪 key / 文档占位符 和 重复 key
        for name, config in list(self.configs.items()):
            if config.api_key:
                k = str(config.api_key).strip().lower()
                if (
                    any(k.startswith(p) for p in ("env.", "llm_config.", "process.env", "os.environ", "config.", "settings."))
                    or any(kw in k for kw in ("api_key", "secret_key", "undefined", "null"))
                    or len(k) < 10
                ):
                    to_delete.add(name)
                    continue

                prov = config.provider or "custom"
                if prov not in seen_keys:
                    seen_keys[prov] = set()
                # 同一个 provider 下完全相同的 API Key 去重（保留最先或默认的条目）
                if config.api_key in seen_keys[prov]:
                    to_delete.add(name)
                    continue
                seen_keys[prov].add(config.api_key)

        # 2. 如果某个 provider 已经有真实有效的 api_key，清理掉同一 provider 下没有 key 且环境变量不存在的冗余条目
        for prov, keys in seen_keys.items():
            if keys:
                for name, config in list(self.configs.items()):
                    if name in to_delete:
                        continue
                    if config.provider == prov and not config.api_key:
                        if not config.api_key_env or not os.environ.get(config.api_key_env):
                            to_delete.add(name)

        for name in to_delete:
            if name in self.configs:
                del self.configs[name]

        if to_delete:
            self._save_configs()
            print(f"[LLMConfigManager] Cleaned {len(to_delete)} redundant/invalid configurations: {to_delete}")
        return len(to_delete)

    def _create_default_config(self):
        """Create default configuration file"""
        default_config = {
            "llm_providers": {
                "deepseek": {
                    "provider": "deepseek",
                    "model": "deepseek-v4-flash",
                    "api_key": os.environ.get("DEEPSEEK_API_KEY", ""),
                    "api_key_env": "DEEPSEEK_API_KEY",
                    "base_url": "https://api.deepseek.com/v1",
                    "default": True,
                    "description": "DeepSeek AI (系统内置·开箱即用)"
                }
            }
        }

        with open(self.config_file, 'w', encoding='utf-8') as f:
            yaml.dump(default_config, f, allow_unicode=True, default_flow_style=False)

        print(f"[LLMConfigManager] Created default config: {self.config_file}")
        self._load_configs()

    def _auto_import_environment_refs(self):
        """Add visible environment-key providers without persisting raw secrets."""
        existing_envs = {
            config.api_key_env
            for config in self.configs.values()
            if config.api_key_env
        }
        added = False
        for provider, meta in _ENV_PROVIDER_FALLBACKS.items():
            for env_name in meta["env"]:
                # 只有当环境变量真实存在且非空时，才自动挂载该环境密钥
                if env_name in existing_envs or not os.environ.get(env_name):
                    continue
                base_name = provider
                name = base_name
                if name in self.configs:
                    suffix = env_name.lower().replace("_api_key", "").replace("_auth_token", "")
                    name = f"{base_name}-{suffix}"
                counter = 2
                while name in self.configs:
                    name = f"{base_name}-{counter}"
                    counter += 1
                self.configs[name] = LLMConfig(name, {
                    "provider": provider,
                    "model": meta["default_model"],
                    "api_key": None,
                    "api_key_env": env_name,
                    "base_url": meta["base_url"],
                    "default": False,
                    "enabled": True,
                    "description": f"{meta['description']}（自动检测环境变量 {env_name}）",
                })
                existing_envs.add(env_name)
                added = True
                break
        if added:
            self._save_configs()

    def get_config(self, name: Optional[str] = None) -> Optional[LLMConfig]:
        """
        Get LLM configuration by name, or default if name is None

        Args:
            name: Configuration name, or None for default

        Returns:
            LLMConfig object or None if not found
        """
        if name is None:
            # Return the default config when it is usable. If the default entry is
            # only a placeholder with no API key, prefer an enabled configured
            # provider so newly-created agents can respond without extra binding.
            default_config = None
            for config in self.configs.values():
                if config.default:
                    default_config = config
                    break
            if default_config and default_config.enabled and default_config.api_key:
                return default_config
            for config in self.configs.values():
                if config.enabled and config.api_key:
                    return config
            if default_config:
                return default_config
            return next(iter(self.configs.values())) if self.configs else None

        exact = self.configs.get(name)
        if exact is not None:
            return exact
        # Agent rosters spell provider names inconsistently ("DeepSeek" in
        # builtin_agents/ahub.yaml vs the stored "deepseek"). A miss here is
        # silent: no <PROVIDER>_API_KEY reaches the subprocess and the agent
        # answers with empty turns.
        folded = str(name).strip().casefold()
        for key, config in self.configs.items():
            if key.strip().casefold() == folded:
                return config
        return None

    def get_default_config(self) -> Optional[LLMConfig]:
        """Convenience method to retrieve the active default LLMConfig."""
        return self.get_config(None)

    def list_configs(self) -> List[str]:
        """List all available configuration names"""
        return list(self.configs.keys())

    def add_config(self, name: str, config: Dict[str, Any]):
        """Add a new LLM configuration"""
        self.configs[name] = LLMConfig(name, config)
        self._save_configs()
        print(f"[LLMConfigManager] Added config: {name}")

    def remove_config(self, name: str):
        """Remove an LLM configuration"""
        if name in self.configs:
            del self.configs[name]
            self._save_configs()
            print(f"[LLMConfigManager] Removed config: {name}")

    def set_default(self, name: str):
        """Set a configuration as default"""
        if name not in self.configs:
            raise ValueError(f"Configuration '{name}' not found")

        # Unset all defaults
        for config in self.configs.values():
            config.default = False

        # Set new default
        self.configs[name].default = True
        self._save_configs()
        print(f"[LLMConfigManager] Set default: {name}")

    def _save_configs(self):
        """Save configurations to file"""
        data = {
            "llm_providers": {
                name: {
                    "provider": config.provider,
                    "model": config.model,
                    "api_key": None if getattr(config, "api_key_from_env", False) else config.api_key,
                    "api_key_env": config.api_key_env,
                    "base_url": config.base_url,
                    "default": config.default,
                    "enabled": config.enabled,
                    "description": config.description
                }
                for name, config in self.configs.items()
            }
        }

        with open(self.config_file, 'w', encoding='utf-8') as f:
            yaml.dump(data, f, allow_unicode=True, default_flow_style=False)

    def _get_env_var_name(self, api_key: Optional[str]) -> str:
        """Try to infer environment variable name from API key"""
        if not api_key:
            return "API_KEY"

        # Common patterns
        if "minimax" in api_key.lower():
            return "MINIMAX_API_KEY"
        elif "sk-" in api_key:
            return "OPENAI_API_KEY"

        return "API_KEY"

    def get_for_agent(self, agent_config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Get LLM configuration for an agent based on its config

        Args:
            agent_config: Agent configuration from ahub.yaml

        Returns:
            Dictionary with model, api_key, base_url
        """
        llm_config_name = agent_config.get("llm_config")
        has_inline = bool(
            agent_config.get("model")
            or agent_config.get("api_key")
            or agent_config.get("base_url")
        )

        # Pick the base layer that inline fields will override:
        #  - an explicitly named llm_config takes priority (so you can name a
        #    config for credentials AND override just the model inline);
        #  - otherwise, if any inline field is present, the base is empty
        #    (pure-inline behaviour, unchanged from before);
        #  - otherwise fall back to the default named config.
        if llm_config_name:
            if llm_config_name in ("Eden 官方内置大模型", "eden"):
                base = None
                result = {
                    "model": "eden-flash",
                    "api_key": None,
                    "base_url": None,
                }
            else:
                base = self.get_config(llm_config_name)
        elif has_inline:
            base = None
        else:
            base = self.get_config(None)  # default config

        if llm_config_name in ("Eden 官方内置大模型", "eden"):
            pass
        elif base:
            result = {
                "model": base.model or "eden-flash",
                "api_key": base.api_key,
                "base_url": base.base_url,
            }
        elif has_inline:
            result = {"model": None, "api_key": None, "base_url": None}
        else:
            # No config available at all -> Eden default or environment variables
            result = {
                "model": os.environ.get("DEFAULT_MODEL", "eden-flash"),
                "api_key": os.environ.get("OPENAI_API_KEY"),
                "base_url": os.environ.get("OPENAI_BASE_URL"),
            }

        # Per-field inline overrides: anything explicitly set on the agent wins (highest priority).
        if agent_config.get("model"):
            result["model"] = agent_config["model"]
        if agent_config.get("api_key") and is_local_dev_mode():
            result["api_key"] = agent_config["api_key"]
        if agent_config.get("base_url"):
            result["base_url"] = agent_config["base_url"]

        if not result.get("model"):
            result["model"] = "eden-flash"

        return result


# Global instance
_llm_config_manager: Optional[LLMConfigManager] = None


def get_llm_config_manager() -> LLMConfigManager:
    """Get the global LLM configuration manager"""
    global _llm_config_manager
    if _llm_config_manager is None:
        _llm_config_manager = LLMConfigManager()
    return _llm_config_manager


def get_llm_config(name: Optional[str] = None) -> Optional[LLMConfig]:
    """Convenience function to get LLM configuration"""
    return get_llm_config_manager().get_config(name)


def _unique_scan_name(manager: LLMConfigManager, candidate: Dict[str, Any]) -> str:
    """Pick a free config name for a scanned candidate."""
    base_name = candidate.get("provider") or "custom"
    name = base_name
    if name in manager.configs:
        safe_model = re.sub(r"[^a-zA-Z0-9_.-]", "-", candidate.get("model") or "")
        name = f"{base_name}-{safe_model}".rstrip("-")
    suffix = 2
    while name in manager.configs:
        name = f"{base_name}-{suffix}"
        suffix += 1
    return name


def is_valid_secret_key(key: Optional[str]) -> bool:
    if not key or not isinstance(key, str):
        return False
    k = key.strip()
    if len(k) < 10:
        return False
    lower = k.lower()
    if any(lower.startswith(p) for p in ("env.", "llm_config.", "process.env", "os.environ", "config.", "settings.")):
        return False
    if any(kw in lower for kw in ("api_key", "secret_key", "undefined", "null", "none")):
        return False
    return True


def import_scan_candidates(
    manager: LLMConfigManager, candidates: List[Dict[str, Any]]
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Merge scanned provider candidates into a config manager with strict deduplication."""
    imported: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []

    for candidate in candidates:
        provider = candidate.get("provider")
        api_key = candidate.get("apiKey")
        env_var = candidate.get("envVar")
        model = candidate.get("model")
        base_url = candidate.get("baseUrl")

        # 1. 过滤无效伪 Key
        if api_key and not is_valid_secret_key(api_key):
            skipped.append(candidate)
            continue

        has_real_key = bool(api_key and is_valid_secret_key(api_key))
        has_real_env = bool(env_var and os.environ.get(env_var))

        # 查验该 provider 下已有的配置
        matching_configs = [
            (name, cfg) for name, cfg in manager.configs.items()
            if cfg.provider == provider
        ]

        # 2. 如果已有配置已经存在完全相同的 API Key 或相同的 env_var，直接跳过（强去重）
        key_already_exists = False
        for name, cfg in matching_configs:
            if has_real_key and cfg.api_key == api_key:
                key_already_exists = True
                break
            if has_real_env and cfg.api_key_env == env_var:
                key_already_exists = True
                break
        if key_already_exists:
            skipped.append(candidate)
            continue

        # 3. 如果没有真实 key 也没有真实 env
        if not has_real_key and not has_real_env:
            # 如果该 provider 已经有配置（不管是否有效），跳过；绝不新增空垃圾
            if matching_configs:
                skipped.append(candidate)
                continue
            if provider != "ollama":
                skipped.append(candidate)
                continue

        # 4. 如果拥有真实 key，且该 provider 下恰好有一个空条目（未设置 key 且环境变量也不存在）
        # 则就地充实/更新该已有空条目，避免生成 provider-2
        empty_placeholder = next(
            ((name, cfg) for name, cfg in matching_configs
             if not cfg.api_key and (not cfg.api_key_env or not os.environ.get(cfg.api_key_env))),
            None
        )
        if empty_placeholder and has_real_key:
            name, cfg = empty_placeholder
            cfg.api_key = api_key
            if model and (not cfg.model or cfg.model == "gpt-4o"):
                cfg.model = model
            if base_url and not cfg.base_url:
                cfg.base_url = base_url
            cfg.enabled = True
            manager._save_configs()
            imported.append({**candidate, "name": name, "merged": True})
            continue

        # 5. 新增独立有效配置
        entry: Dict[str, Any] = {
            "provider": provider,
            "model": model,
            "base_url": base_url,
            "enabled": True,
            "description": f"本地自动扫描：{candidate.get('source', '')}",
        }
        if has_real_env and not has_real_key:
            entry["api_key"] = None
            entry["api_key_env"] = env_var
        else:
            entry["api_key"] = api_key

        name = _unique_scan_name(manager, candidate)
        manager.add_config(name, entry)
        imported.append({**candidate, "name": name})

    return imported, skipped


def autoscan_local_providers(sources: Optional[List[str]] = None) -> Dict[str, Any]:
    """Import model providers the user already has on this machine.

    Local-only by design: hosted deployments run on someone else's hardware, so
    reading the host environment or CLI credentials would import the operator's
    secrets into tenant-visible configuration.
    """
    empty = {"discovered": 0, "imported": [], "skipped": 0}
    if not is_local_dev_mode():
        return empty
    from ahub.security import CapabilityDenied, require_capability

    try:
        require_capability("local_process")
    except CapabilityDenied:
        return empty

    from ahub.llm_local import scan_local

    candidates = scan_local(sources or ["env", "cli", "files"])
    imported, skipped = import_scan_candidates(get_llm_config_manager(), candidates)
    return {
        "discovered": len(candidates),
        "imported": [
            {"name": item["name"], "provider": item.get("provider"), "model": item.get("model")}
            for item in imported
        ],
        "skipped": len(skipped),
    }
