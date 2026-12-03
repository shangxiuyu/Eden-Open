import os
import yaml
import asyncio
from typing import Dict, Any, List, Optional
from pathlib import Path
from .core import Hub
from .agent_factory import build_agent


class AgentManager:
    """
    Discovers, loads, starts, and stops external agents hosted by Ahub.
    An external agent is a directory inside `external_agents_dir` containing an `agent.yaml` file.
    """
    def __init__(self, hub: Hub, external_agents_dir: str = "external_agents"):
        self.hub = hub
        self.external_agents_dir = Path(external_agents_dir)
        self.managed_agents: Dict[str, Dict[str, Any]] = {}  # Store manifest configurations

    def discover_and_register(self):
        """Scans the external_agents directory and registers discovered agents."""
        if not self.external_agents_dir.exists():
            print(f"[AgentManager] Directory {self.external_agents_dir} not found.")
            return

        for entry in self.external_agents_dir.iterdir():
            if entry.is_dir():
                manifest_path = entry / "agent.yaml"
                if manifest_path.exists():
                    try:
                        self.load_agent_manifest(manifest_path, entry)
                    except Exception as e:
                        print(f"[AgentManager] Failed to load {manifest_path}: {e}")
                        
        self._register_discovered_agents()

    def load_agent_manifest(self, manifest_path: Path, install_path: Path):
        """Parse an agent.yaml file and store the agent config."""
        with open(manifest_path, 'r', encoding='utf-8') as f:
            manifest = yaml.safe_load(f)
        
        if not isinstance(manifest, dict) or 'name' not in manifest:
            print(f"[AgentManager] Invalid manifest format in {manifest_path}")
            return
            
        name = manifest['name']
        manifest['install_path'] = str(install_path.absolute())
        
        self.managed_agents[name] = manifest
        print(f"[AgentManager] Discovered managed agent: {name} (adapter: {manifest.get('adapter', 'unknown')})")

    def _register_discovered_agents(self):
        """Instantiates agents from the discovered manifests and registers them with the Hub."""
        # Check if already registered to avoid duplicates if called multiple times
        registered_names = {a.name for a in self.hub.registered_agents.values()}
        registered_ids = set(self.hub.registered_agents.keys())
        
        for name, config in self.managed_agents.items():
            if name in registered_names:
                continue
            agent_id = config.get('agent_id') or config.get('id')
            if agent_id in registered_ids:
                print(f"[AgentManager] Skipping managed agent {name}: agent_id {agent_id} is already registered.")
                continue
                
            try:
                self._instantiate_agent(config)
            except Exception as e:
                print(f"[AgentManager] Failed to instantiate managed agent {name}: {e}")

    def _instantiate_agent(self, config: Dict[str, Any]):
        """Creates the appropriate Abstract Agent / Adapter based on the manifest.

        Delegates construction to the unified factory (see
        AGENT_INTEGRATION_DESIGN.md S1); the manifest's `adapter` field is the
        kind. Note: `socket` here sets status=idle for auto-start, matching the
        factory's managed-socket behavior.
        """
        name = config['name']
        adapter = config.get('adapter', 'stdio')

        agent = build_agent(adapter, config)
        if agent is None:
            raise ValueError(f"Could not instantiate managed agent '{name}' (adapter='{adapter}')")

        if not hasattr(agent, "metadata") or agent.metadata is None:
            agent.metadata = {}
        if isinstance(config.get("metadata"), dict):
            agent.metadata.update(config["metadata"])
        for src_key, meta_key in (
            ("install_path", "installPath"),
            ("working_dir", "workingDir"),
            ("skill_dirs", "skillDirs"),
            ("skillDirs", "skillDirs"),
        ):
            if config.get(src_key) is not None:
                agent.metadata[meta_key] = config[src_key]

        self.hub.register(agent)
        print(f"[AgentManager] Instantiated & registered adapter for {name}")

    def get_all_managed(self) -> List[Dict[str, Any]]:
        return list(self.managed_agents.values())
