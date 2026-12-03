import os
import yaml
from pathlib import Path
from typing import Dict, Any, Optional, List
from .config import ConfigLoader
from .prober import AgentProber

class ExternalAgentManager:
    """
    Manages external agents downloaded from GitHub.
    Now writes standard agent.yaml manifests to project directories.
    """

    def __init__(self, base_dir: str = "external_agents"):
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(exist_ok=True)

    def get_agent_path(self, agent_name: str) -> Path:
        """Get the installation path for an agent"""
        return self.base_dir / agent_name

    def list_agents(self) -> List[Dict[str, Any]]:
        """List all agents defined by agent.yaml manifests in external_agents/"""
        external = []
        if not self.base_dir.exists():
            return external
            
        for entry in self.base_dir.iterdir():
            if entry.is_dir():
                manifest_path = entry / "agent.yaml"
                if manifest_path.exists():
                    try:
                        with open(manifest_path, 'r', encoding='utf-8') as f:
                            config = yaml.safe_load(f) or {}
                        # augment with path for UI/Installer
                        config["install_path"] = str(entry)
                        config["avatar"] = config.get("avatar", "")
                        external.append(config)
                    except Exception as e:
                        print(f"[ExternalAgentManager] Error reading manifest {manifest_path}: {e}")
        return external

    def get_agent_config(self, agent_name: str) -> Optional[Dict[str, Any]]:
        """Get configuration for a specific agent from its manifest"""
        agents = self.list_agents()
        for agent in agents:
            if agent.get("name") == agent_name:
                return agent
        return None

    def unregister_agent(self, agent_name: str):
        """Deprecated: Unregistering is now just deleting the folder, handled in tools.py"""
        print(f"[ExternalAgentManager] Unregister is now a no-op, handled by folder deletion.")

    def install_from_github(self, repo_url: str, agent_name: str,
                           command: Optional[str] = None, parser: str = "raw",
                           use_pty: bool = False,
                           agent_type: str = "bridge",
                           api_base_url: str = None,
                           description: str = "",
                           avatar: str = "") -> Dict[str, Any]:
        """
        Install an agent from GitHub. If command is not provided, 
        performs intelligent probing to detect it.
        """
        import subprocess

        # Validate inputs
        if not repo_url or not agent_name:
            raise ValueError("repo_url and agent_name are required.")

        # Check if agent already exists
        if self.get_agent_config(agent_name):
            raise ValueError(f"Agent '{agent_name}' already exists in {self.config_path}")

        agent_path = self.get_agent_path(agent_name)

        # Clone repository
        if agent_path.exists():
            print(f"[ExternalAgentManager] Agent directory already exists: {agent_path}")
            print(f"[ExternalAgentManager] Pulling latest changes...")
            try:
                subprocess.run(["git", "pull"], cwd=agent_path, check=True, capture_output=True, text=True)
            except subprocess.CalledProcessError as e:
                raise RuntimeError(f"Git pull failed: {e.stderr}")
        else:
            print(f"[ExternalAgentManager] Cloning {repo_url} to {agent_path}")
            try:
                subprocess.run(["git", "clone", repo_url, str(agent_path)], check=True, capture_output=True, text=True)
            except subprocess.CalledProcessError as e:
                raise RuntimeError(f"Git clone failed: {e.stderr}")

        # Ensure command is present (fallback to dummy if still missing)
        if not command:
            print(f"[ExternalAgentManager] Warning: No command provided for {agent_name}. Using dummy.")
            command = "tail -f /dev/null"

        # Determine adapter type
        if agent_type == "rest":
            adapter = "rest"
        elif agent_type == "bridge":
            adapter = "stdio"
        elif agent_type == "reverse-proxy":
            adapter = "reverse-proxy"
        elif agent_type == "socket":
            adapter = "socket"
        else:
            adapter = "stdio"

        # Prepare config for agent.yaml
        agent_config = {
            "name": agent_name,
            "description": description or f"Auto-installed from {repo_url}",
            "avatar": avatar,
            "adapter": adapter,
            "command": command
        }
        
        if adapter == "stdio":
            agent_config["use_pty"] = use_pty
            agent_config["raw_fallback"] = True
        elif adapter == "socket":
            agent_config["raw_fallback"] = False
        elif adapter in ("rest", "reverse-proxy") and api_base_url:
            agent_config["api_base_url"] = api_base_url

        # Write agent.yaml directly to the cloned folder
        manifest_path = agent_path / "agent.yaml"
        try:
            with open(manifest_path, "w", encoding="utf-8") as f:
                yaml.dump(agent_config, f, sort_keys=False)
            print(f"[ExternalAgentManager] Generated manifest: {manifest_path}")
        except Exception as e:
            print(f"[ExternalAgentManager] Warning: failed to write manifest: {e}")

        # Add install_path so tools.py can find it
        agent_config["install_path"] = str(agent_path)
        agent_config["repo_url"] = repo_url
        
        return agent_config
