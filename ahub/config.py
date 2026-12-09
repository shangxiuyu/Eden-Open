import yaml
import os
from pathlib import Path
from typing import Dict, Any, List, Optional
from .core import Hub, Agent
from .agent_factory import build_agent
from .agent_address import is_agent_address
from .llm_config import get_llm_config_manager
from .security import CapabilityDenied

class ConfigLoader:
    """Loads Ahub configuration from YAML"""

    @staticmethod
    def load_from_file(hub: Hub, config_path: str):
        resolved = ConfigLoader._resolve_config_path(config_path)
        if not resolved or not resolved.exists():
            raise FileNotFoundError(f"Config file not found: {config_path}")

        with open(resolved, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f) or {}

        # Local compatibility profiles are configured before agents so every
        # profile Agent resolves through the same registry as built-in CLIs.
        from .cli_runtime_registry import configure_local_runtime_profiles
        configure_local_runtime_profiles(config.get('runtime_profiles'), source=str(resolved))

        # Central MCP registry: enabled servers are auto-projected into managed
        # CLI agents (see mcp_registry.py / AGENT_INTEGRATION_DESIGN.md S3).
        from .mcp_registry import get_mcp_registry
        get_mcp_registry().load(config.get('mcp_servers', []))

        ConfigLoader.load_agents(hub, config.get('agents', []))

    @staticmethod
    def load_agents(hub: Hub, agents_config: List[Dict[str, Any]]):
        llm_manager = get_llm_config_manager()

        for agent_cfg in agents_config:
            name = agent_cfg.get('name')
            agent_type = agent_cfg.get('type')
            avatar = agent_cfg.get('avatar', "")
            description = agent_cfg.get('description', "")

            if not name or not agent_type:
                print(f"[Config] Skipping invalid agent config: {agent_cfg}")
                continue

            # 核心主 AI（Eden）及兼容旧内置秘书/Tree：动态从 builtin_agents 刷新最新系统指令与技能，杜绝静态 yaml 锁死旧 prompt
            agent_id = agent_cfg.get("agent_id")
            meta_cfg = agent_cfg.get("metadata") or {}
            if (
                (isinstance(agent_id, str) and agent_id.lower().startswith("eden@"))
                or (isinstance(name, str) and name.strip().lower() == "eden")
                or meta_cfg.get("is_primary")
            ):
                try:
                    from .builtin_agents import _get_eden_primary_config
                    fresh_eden = _get_eden_primary_config()
                    agent_type = fresh_eden["type"]
                    agent_cfg["type"] = fresh_eden["type"]
                    agent_cfg["system_prompt"] = fresh_eden["system_prompt"]
                    agent_cfg["description"] = fresh_eden["description"]
                    agent_cfg["skill_paths"] = fresh_eden["skill_paths"]
                    agent_cfg["skills"] = fresh_eden["skills"]
                    if not agent_cfg.get("avatar") or agent_cfg.get("avatar") in ("/avatars/eve.png", "/avatars/eden.svg"):
                        agent_cfg["avatar"] = fresh_eden["avatar"]
                except Exception as e:
                    print(f"[Config] Failed to refresh Eden primary config: {e}")
            elif agent_id == "secretary@suhe.ai" or name == "秘书" or meta_cfg.get("is_secretary"):
                try:
                    from .builtin_agents import _get_secretary_config
                    fresh_sec = _get_secretary_config()
                    agent_cfg["system_prompt"] = fresh_sec["system_prompt"]
                    agent_cfg["description"] = fresh_sec["description"]
                except Exception as e:
                    print(f"[Config] Failed to refresh secretary config: {e}")
            elif name == "Tree" or meta_cfg.get("is_tree_gardener"):
                try:
                    from .builtin_agents import _get_tree_agent_config
                    fresh_tree = _get_tree_agent_config()
                    agent_cfg["system_prompt"] = fresh_tree["system_prompt"]
                    agent_cfg["description"] = fresh_tree["description"]
                    agent_cfg["skill_paths"] = fresh_tree["skill_paths"]
                    if not agent_cfg.get("avatar") or agent_cfg.get("avatar") == "/avatars/tree.svg":
                        agent_cfg["avatar"] = fresh_tree["avatar"]
                except Exception as e:
                    print(f"[Config] Failed to refresh Tree agent config: {e}")

            # Unified dispatch: a single factory builds the agent for both
            # ahub.yaml (`type`) and external_agents (`adapter`). See
            # AGENT_INTEGRATION_DESIGN.md (S1).
            try:
                agent = build_agent(agent_type, agent_cfg, llm_manager)
            except CapabilityDenied as exc:
                print(f"[Config] Refusing agent '{name}' in current runtime: {exc}")
                continue

            if agent:
                # Equip skills if specified in config
                skills = agent_cfg.get('skills', [])
                for skill_name in skills:
                    agent.equip(skill_name)
                
                # Record the LLM binding so the UI can show the real model/provider.
                if not hasattr(agent, "metadata") or agent.metadata is None:
                    agent.metadata = {}
                if isinstance(agent_cfg.get('metadata'), dict):
                    existing_cr = agent.metadata.get("channelRuntime")
                    existing_cli = agent.metadata.get("cliRuntime")
                    agent.metadata.update(agent_cfg['metadata'])
                    if isinstance(existing_cr, dict) and existing_cr.get("adapter") == "local_runtime_v2":
                        agent.metadata["channelRuntime"] = existing_cr
                    if isinstance(existing_cli, dict) and existing_cli.get("transcriptSync"):
                        merged_cli = dict(agent.metadata.get("cliRuntime") or {}) if isinstance(agent.metadata.get("cliRuntime"), dict) else {}
                        merged_cli.update(existing_cli)
                        agent.metadata["cliRuntime"] = merged_cli
                # Preserve local filesystem hints for feature scanners (skills,
                # native memory, etc.). These are config-level fields rather
                # than agent runtime state, so keep a copy in metadata.
                for src_key, meta_key in (
                    ("install_path", "installPath"),
                    ("working_dir", "workingDir"),
                    ("skill_dirs", "skillDirs"),
                    ("skillDirs", "skillDirs"),
                ):
                    if agent_cfg.get(src_key) is not None:
                        agent.metadata[meta_key] = agent_cfg[src_key]
                if agent_cfg.get('llm_config'):
                    agent.metadata["llm_config"] = agent_cfg['llm_config']
                if agent_cfg.get('model'):
                    agent.metadata["model"] = agent_cfg['model']
                # Token pricing: a paid agent charges `price` Token per user
                # message, paid to `owner`. Absent/0 price = free (default).
                if agent_cfg.get('price') is not None:
                    agent.metadata["price"] = agent_cfg['price']
                if agent_cfg.get('owner'):
                    agent.metadata["owner"] = agent_cfg['owner']

                hub.register(agent)
                print(f"[Config] Loaded agent: {name} ({agent_type})")

    @staticmethod
    def save_agent_config(agent_config: Dict[str, Any], config_path: str = "ahub.yaml"):
        """Appends a new agent configuration to the yaml file"""
        write_path = ConfigLoader._resolve_config_write_path(config_path)
        if not write_path.exists():
            write_path.parent.mkdir(parents=True, exist_ok=True)
            with open(write_path, 'w', encoding='utf-8') as f:
                yaml.dump({"agents": []}, f)

        # Read existing config
        with open(write_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f) or {}

        if "agents" not in config:
            config["agents"] = []

        # Check if agent with same name/id exists
        for existing in config["agents"]:
            if existing.get("name") == agent_config.get("name"):
                 raise ValueError(f"Agent with name '{agent_config.get('name')}' already exists.")
            existing_id = existing.get("agent_id")
            agent_id = agent_config.get("agent_id")
            if existing_id and agent_id and existing_id == agent_id:
                 raise ValueError(f"Agent with id '{agent_id}' already exists.")

        if agent_config.get("agent_id") and is_agent_address(agent_config["agent_id"]):
            metadata = agent_config.setdefault("metadata", {})
            if isinstance(metadata, dict):
                metadata.setdefault("address", agent_config["agent_id"])

        config["agents"].append(agent_config)

        # Write back
        with open(write_path, 'w', encoding='utf-8') as f:
            yaml.dump(config, f, allow_unicode=True)

    @staticmethod
    def _resolve_config_path(config_path: str = "ahub.yaml") -> Optional[Path]:
        target = Path(config_path)
        if target.is_absolute() and target.exists():
            return target

        from .workspace import get_eden_runtime_dir
        eden_home = Path(get_eden_runtime_dir())
        eden_candidate = eden_home / config_path
        if eden_candidate.exists():
            return eden_candidate

        candidates = [
            Path(os.environ.get("AHUB_CWD", ".")) / config_path,
            target,
            Path(__file__).resolve().parent.parent / config_path,
        ]
        for cand in candidates:
            if cand.exists():
                return cand
        return None

    @staticmethod
    def _resolve_config_write_path(config_path: str = "ahub.yaml") -> Path:
        target = Path(config_path)
        if target.is_absolute():
            return target

        from .workspace import get_eden_runtime_dir
        eden_home = Path(get_eden_runtime_dir())
        eden_candidate = eden_home / config_path
        if eden_candidate.exists():
            return eden_candidate

        # 默认的用户核心配置文件 ahub.yaml 始终写入 ~/.eden/ahub.yaml，避免污染用户工作台
        if config_path == "ahub.yaml":
            return eden_candidate

        resolved = ConfigLoader._resolve_config_path(config_path)
        if resolved:
            return resolved

        return eden_candidate

    @staticmethod
    def update_agent_llm_config(agent_name: str, llm_config_name: Optional[str],
                                model: Optional[str] = None,
                                config_path: str = "ahub.yaml") -> bool:
        """Persist an agent's LLM binding (named config and/or inline model override).

        Passing llm_config_name=None leaves the binding untouched; passing an
        empty string clears it. Same semantics for model.
        """
        resolved_path = ConfigLoader._resolve_config_path(config_path)
        if not resolved_path:
            return False

        with open(resolved_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f) or {}

        updated = False
        target_name = (agent_name or "").strip()
        for agent_cfg in config.get("agents", []):
            cfg_name = str(agent_cfg.get("name") or "").strip()
            cfg_id = str(agent_cfg.get("agent_id") or "").strip()
            if (cfg_name == target_name or cfg_id == target_name or
                (cfg_name and cfg_name.lower() == target_name.lower()) or
                (cfg_id and cfg_id.lower() == target_name.lower())):
                meta = agent_cfg.setdefault("metadata", {})
                if llm_config_name is not None:
                    if llm_config_name == "":
                        agent_cfg.pop("llm_config", None)
                        if isinstance(meta, dict):
                            meta.pop("llm_config", None)
                    else:
                        agent_cfg["llm_config"] = llm_config_name
                        if isinstance(meta, dict):
                            meta["llm_config"] = llm_config_name
                if model is not None:
                    if model == "":
                        agent_cfg.pop("model", None)
                        if isinstance(meta, dict):
                            meta.pop("model", None)
                    else:
                        agent_cfg["model"] = model
                        if isinstance(meta, dict):
                            meta["model"] = model
                updated = True
                break

        if updated:
            with open(resolved_path, 'w', encoding='utf-8') as f:
                yaml.dump(config, f, allow_unicode=True)
        return updated

    @staticmethod
    def update_agent_fields(agent_id_or_name: str, fields: Dict[str, Any],
                            config_path: str = "ahub.yaml") -> bool:
        """Persist editable top-level fields for an agent config.

        Matches by stable `agent_id` first, then by `name` for older configs.
        The caller is responsible for passing only allowed field names.
        """
        resolved_path = ConfigLoader._resolve_config_path(config_path)
        if not resolved_path:
            return False

        with open(resolved_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f) or {}

        updated = False
        target = (agent_id_or_name or "").strip()
        for agent_cfg in config.get("agents", []):
            cfg_name = str(agent_cfg.get("name") or "").strip()
            cfg_id = str(agent_cfg.get("agent_id") or "").strip()
            if (cfg_id == target or cfg_name == target or
                (cfg_id and cfg_id.lower() == target.lower()) or
                (cfg_name and cfg_name.lower() == target.lower())):
                for key, value in fields.items():
                    if value is None:
                        agent_cfg.pop(key, None)
                    else:
                        agent_cfg[key] = value
                updated = True
                break

        if updated:
            with open(resolved_path, 'w', encoding='utf-8') as f:
                yaml.dump(config, f, allow_unicode=True)
        return updated

    @staticmethod
    def remove_agent_config(agent_id_or_name: str, config_path: str = "ahub.yaml") -> bool:
        """Remove an agent configuration from the yaml file"""
        resolved_path = ConfigLoader._resolve_config_path(config_path)
        if not resolved_path or not resolved_path.exists():
            return False

        # Read existing config
        with open(resolved_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f) or {}

        if "agents" not in config:
            return False

        # Filter out the agent. Prefer the stable agent_id, but keep name
        # matching for older configs created before agent_id was persisted.
        original_count = len(config["agents"])
        config["agents"] = [
            a for a in config["agents"]
            if a.get("agent_id") != agent_id_or_name and a.get("name") != agent_id_or_name
        ]

        if len(config["agents"]) == original_count:
            return False  # Agent not found

        # Write back
        with open(resolved_path, 'w', encoding='utf-8') as f:
            yaml.dump(config, f, allow_unicode=True)

        return True

    @staticmethod
    def save_mcp_server(server_config: Dict[str, Any], config_path: str = "ahub.yaml") -> bool:
        """Create or replace a top-level MCP server config by name."""
        write_path = ConfigLoader._resolve_config_write_path(config_path)
        if not write_path.exists():
            write_path.parent.mkdir(parents=True, exist_ok=True)
            with open(write_path, 'w', encoding='utf-8') as f:
                yaml.dump({"agents": [], "mcp_servers": []}, f)

        with open(write_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f) or {}

        servers = config.setdefault("mcp_servers", [])
        replaced = False
        for idx, existing in enumerate(servers):
            if existing.get("name") == server_config.get("name"):
                servers[idx] = server_config
                replaced = True
                break
        if not replaced:
            servers.append(server_config)

        with open(write_path, 'w', encoding='utf-8') as f:
            yaml.dump(config, f, allow_unicode=True)
        return True

    @staticmethod
    def load_mcp_servers(config_path: str = "ahub.yaml") -> List[Dict[str, Any]]:
        resolved_path = ConfigLoader._resolve_config_path(config_path)
        if not resolved_path or not resolved_path.exists():
            return []
        with open(resolved_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f) or {}
        return [s for s in (config.get("mcp_servers") or []) if isinstance(s, dict)]
