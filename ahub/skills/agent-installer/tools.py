"""
External Agent Installation Skill for Ahub
Provides tools to install and manage external agents from GitHub
"""

from typing import Dict, Any, Optional
import os
import sys

SKILL_NAME = "agent-installer"
SKILL_DESCRIPTION = "Install and manage external agents from GitHub"

INSTRUCTIONS = """
## External Agent Installation

You have access to tools for installing agents from GitHub repositories.

### LLM Configuration
Ahub has a unified LLM configuration system. Use list_llm_configs to see available LLM providers.
When installing LLM-based agents, configure them to use llm_config instead of hardcoding model/api_key.

### Workflow:
1. Use web_search to find relevant agent repositories
2. Use list_llm_configs to check available LLM configurations
3. Use install_github_agent to clone and register the agent
4. The agent will be installed to external_agents/ directory
5. An `agent.yaml` manifest will be automatically generated in the agent's folder based on your parameters.

### Best Practices:
- Always verify the repository URL before installation
- Check if the agent requires specific dependencies
- For LLM agents, use llm_config to share LLM configuration
- Test the agent command before finalizing installation
"""

DEFINED_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "install_github_agent",
            "description": "Install an agent from a GitHub repository. The agent will be cloned to external_agents/ directory and a standard agent.yaml manifest will be automatically generated. Automatically injects Ahub's LLM configuration.",
            "parameters": {
                "type": "object",
                "properties": {
                    "repo_url": {
                        "type": "string",
                        "description": "GitHub repository URL (e.g., https://github.com/user/repo)"
                    },
                    "agent_name": {
                        "type": "string",
                        "description": "Name for the agent"
                    },
                    "command": {
                        "type": "string",
                        "description": "Command to run the agent (e.g., 'npm start', 'python main.py')"
                    },
                    "parser": {
                        "type": "string",
                        "enum": ["raw", "line", "json-stream"],
                        "description": "Output parser type (only for CLI bridge agents)",
                        "default": "raw"
                    },
                    "use_pty": {
                        "type": "boolean",
                        "description": "Whether to use PTY (pseudo-terminal, only for CLI bridge agents)",
                        "default": False
                    },
                    "agent_type": {
                        "type": "string",
                        "enum": ["bridge", "rest", "reverse-proxy", "socket"],
                        "description": "The type of agent. 'bridge' for terminal CLI tools that print to stdout. 'rest' for backend services that expose an HTTP API. 'reverse-proxy' for complex agents with their own gateway server. 'socket' for agents connecting back to the server via WebSocket long connections.",
                        "default": "bridge"
                    },
                    "api_base_url": {
                        "type": "string",
                        "description": "The HTTP URL where the agent's API server will be listening at (e.g., http://localhost:4096). REQUIRED if agent_type is 'rest'."
                    },
                    "use_pty": {
                        "type": "boolean",
                        "description": "Whether to use PTY (pseudo-terminal)",
                        "default": False
                    },
                    "llm_config": {
                        "type": "string",
                        "description": "LLM configuration to use (minimax, openai, deepseek, qwen). If specified, Ahub will automatically inject LLM credentials as environment variables.",
                        "default": "minimax"
                    }
                },
                "required": ["repo_url", "agent_name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_external_agents",
            "description": "List all installed external agents",
            "parameters": {
                "type": "object",
                "properties": {}
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "uninstall_external_agent",
            "description": "Uninstall an external agent",
            "parameters": {
                "type": "object",
                "properties": {
                    "agent_name": {
                        "type": "string",
                        "description": "Name of the agent to uninstall"
                    }
                },
                "required": ["agent_name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "verify_agent_installation",
            "description": "Verify that an installed agent can be started and responds correctly",
            "parameters": {
                "type": "object",
                "properties": {
                    "agent_name": {
                        "type": "string",
                        "description": "Name of the agent to verify"
                    }
                },
                "required": ["agent_name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_llm_configs",
            "description": "List all available LLM configurations that agents can use. Returns configured LLM providers like minimax, openai, deepseek, qwen.",
            "parameters": {
                "type": "object",
                "properties": {}
            }
        }
    }
]

# Tool implementations
# Import here to avoid circular dependencies
def _get_manager():
    from ahub.external_agent_manager import ExternalAgentManager
    return ExternalAgentManager()

async def install_github_agent(repo_url: str, agent_name: str, command: Optional[str] = None,
                               parser: str = "raw", use_pty: bool = False,
                               agent_type: str = "bridge", api_base_url: str = None,
                               llm_config: str = "minimax") -> str:
    """Install an agent from GitHub with full automation"""
    agent_path = None
    config_saved = False
    agent_started = False

    from ahub.security import require_capability
    require_capability("local_process")
    try:
        from ahub.config import ConfigLoader
        import os
        import asyncio
        manager = _get_manager()

        # Validate inputs
        if not repo_url or not agent_name:
            return "✗ Missing required parameters: repo_url or agent_name"

        # Check if agent already exists
        existing = manager.get_agent_config(agent_name)
        if existing:
            return f"✗ Agent '{agent_name}' already exists. Use a different name or uninstall the existing one first."

        agent_path = manager.get_agent_path(agent_name)

        print(f"[Install] Starting installation of '{agent_name}'...")
        print(f"[Install] Repository: {repo_url}")
        print(f"[Install] Target path: {agent_path}")
        print(f"[Install] LLM Config: {llm_config}")

        # Step 1: Clone repository (temporary clone for probing if needed)
        # We handle clone manually if it's new
        if not agent_path.exists():
            import subprocess
            os.makedirs(os.path.dirname(agent_path), exist_ok=True)
            print(f"[Install] Cloning {repo_url}...")
            subprocess.run(["git", "clone", repo_url, str(agent_path)], check=True, capture_output=True)

        # Step 2: Intelligent Probing
        description = ""
        avatar = "🤖"
        if not command:
            print(f"[Install] Command not provided. Starting LLM Probing...")
            from ahub.prober.prober import AgentProber
            prober = AgentProber(str(agent_path))
            probe_result = await prober.probe()
            
            command = probe_result.command
            agent_type = "bridge" if probe_result.adapter == "stdio" else probe_result.adapter
            use_pty = probe_result.use_pty
            description = probe_result.description
            avatar = probe_result.avatar
            print(f"[Install] Probing detected: {command} ({agent_type})")
            print(f"[Install] Learned description: {description}")
        else:
            # Even if command is provided, try to probe for description/avatar
            try:
                from ahub.prober.prober import AgentProber
                print(f"[Install] Probing for metadata (description/avatar)...")
                prober = AgentProber(str(agent_path))
                probe_result = await prober.probe()
                description = probe_result.description
                avatar = probe_result.avatar
            except Exception as e:
                print(f"[Install] Metadata probing skipped: {e}")

        # Step 3: Register in manager
        agent_config = manager.install_from_github(
            repo_url=repo_url,
            agent_name=agent_name,
            command=command,
            parser=parser,
            use_pty=use_pty,
            agent_type=agent_type,
            api_base_url=api_base_url,
            description=description,
            avatar=avatar
        )

        # Add LLM config to agent_config
        agent_config["llm_config"] = llm_config

        print(f"[Install] Repository cloned successfully")

        # Step 2: Auto-install dependencies
        print(f"[Install] Checking for dependencies...")
        dep_result = await _install_dependencies(agent_path)
        print(f"[Install] Dependencies: {dep_result}")

        # Step 3: Create .env file with LLM config
        print(f"[Install] Creating .env file with LLM configuration...")
        env_result = await _create_env_file(agent_path, llm_config)
        print(f"[Install] .env file: {env_result}")

        # Step 4: Persist to ahub.yaml (Central Registry)
        try:
            from ahub.config import ConfigLoader
            yaml_config = {
                "name": agent_name,
                "type": "socket" if agent_type == "socket" else ("rest" if agent_type == "rest" else "bridge"),
                "command": command,
                "install_path": str(agent_path),
                "avatar": avatar,
                "description": description,
                "use_pty": use_pty,
                "llm_config": llm_config
            }
            if api_base_url:
                yaml_config["api_base_url"] = api_base_url
                
            ConfigLoader.save_agent_config(yaml_config)
            print(f"[Install] Agent configuration persisted to ahub.yaml")
            config_saved = True
        except Exception as e:
            print(f"[Install] Warning: Failed to update ahub.yaml: {e}")

        # Step 5: Hot-load the agent

        print(f"[Install] Loading agent into Hub...")
        load_result = await _hot_load_agent(agent_config)
        agent_started = load_result["success"]

        if agent_started:
            print(f"[Install] Agent loaded and started successfully")

            # Step 6: Run basic test
            print(f"[Install] Running basic verification...")
            test_result = await _test_agent(agent_name)

            return f"✓ Successfully installed and started agent '{agent_name}'\n" \
                   f"Repository: {repo_url}\n" \
                   f"Install path: {agent_config['install_path']}\n" \
                   f"Type: {agent_type}\n" \
                   f"Command: {command}\n" \
                   f"API Base URL: {api_base_url}\n" \
                   f"LLM Config: {llm_config} (auto-injected as environment variables)\n" \
                   f"Dependencies: {dep_result}\n" \
                   f".env file: {env_result}\n" \
                   f"Status: {load_result['message']}\n" \
                   f"Test: {test_result}\n\n" \
                   f"✓ Agent is now ready to use! No restart needed.\n" \
                   f"✓ LLM credentials automatically available via environment variables."
        else:
            return f"⚠ Agent installed but failed to start automatically\n" \
                   f"Repository: {repo_url}\n" \
                   f"Install path: {agent_config['install_path']}\n" \
                   f"Error: {load_result['message']}\n\n" \
                   f"Please restart Ahub to load the agent manually."

    except Exception as e:
        import traceback
        error_msg = str(e)
        traceback.print_exc()

        # Rollback on error
        print(f"[Install] Error occurred: {error_msg}")
        print(f"[Install] Starting rollback...")

        rollback_messages = []

        # Stop agent if it was started
        if agent_started:
            try:
                await _stop_agent(agent_name)
                rollback_messages.append("Stopped running agent")
            except Exception as rb_err:
                rollback_messages.append(f"Failed to stop agent: {rb_err}")

        # Remove cloned directory if it exists
        if agent_path and agent_path.exists():
            try:
                import shutil
                shutil.rmtree(agent_path)
                rollback_messages.append("Removed cloned directory")
                print(f"[Install] Rollback: Removed {agent_path}")
            except Exception as rb_err:
                rollback_messages.append(f"Failed to remove directory: {rb_err}")
                print(f"[Install] Rollback failed: {rb_err}")

        # Remove from registry if it was added
        try:
            manager = _get_manager()
            if manager.get_agent_config(agent_name):
                manager.unregister_agent(agent_name)
                rollback_messages.append("Removed from registry")
                print(f"[Install] Rollback: Removed from registry")
        except Exception as rb_err:
            rollback_messages.append(f"Failed to remove from registry: {rb_err}")

        # No need to remove from ahub.yaml since manifest is stored in directory.
        rollback_info = "\n".join([f"  - {msg}" for msg in rollback_messages])

        return f"✗ Failed to install agent '{agent_name}'\n" \
               f"Error: {error_msg}\n\n" \
               f"Rollback actions:\n{rollback_info}\n\n" \
               f"Please check:\n" \
               f"  - Repository URL is correct and accessible\n" \
               f"  - You have git installed\n" \
               f"  - You have write permissions to external_agents/\n" \
               f"  - Network connection is stable"

async def list_external_agents() -> str:
    """List all external agents"""
    manager = _get_manager()
    agents = manager.list_agents()

    if not agents:
        return "No external agents installed."

    result = "Installed External Agents:\n\n"
    for agent in agents:
        result += f"• {agent['name']}\n"
        result += f"  Source: {agent.get('repo_url', 'N/A')}\n"
        result += f"  Path: {agent.get('install_path', 'N/A')}\n"
        result += f"  Command: {agent.get('command', 'N/A')}\n\n"

    return result

async def verify_agent_installation(agent_name: str) -> str:
    """Verify that an installed agent can be started"""
    from ahub.security import require_capability
    require_capability("local_process")
    try:
        import asyncio
        import os
        manager = _get_manager()

        # Get agent config
        agent_config = manager.get_agent_config(agent_name)
        if not agent_config:
            return f"✗ Agent '{agent_name}' not found in registry"

        install_path = agent_config.get('install_path')
        command = agent_config.get('command')

        if not install_path or not os.path.exists(install_path):
            return f"✗ Agent installation path not found: {install_path}"

        print(f"[Verify] Checking agent '{agent_name}'...")
        print(f"[Verify] Path: {install_path}")
        print(f"[Verify] Command: {command}")

        # Check for common dependency files
        checks = []

        # Check for package.json (Node.js)
        package_json = os.path.join(install_path, "package.json")
        if os.path.exists(package_json):
            checks.append("✓ Found package.json")
            # Check for node_modules
            node_modules = os.path.join(install_path, "node_modules")
            if os.path.exists(node_modules):
                checks.append("✓ Dependencies installed (node_modules exists)")
            else:
                checks.append("⚠ node_modules not found - run 'npm install' in the agent directory")

        # Check for requirements.txt (Python)
        requirements = os.path.join(install_path, "requirements.txt")
        if os.path.exists(requirements):
            checks.append("✓ Found requirements.txt")
            checks.append("⚠ Make sure to run 'pip install -r requirements.txt'")

        # Check for README
        readme_files = ["README.md", "README.txt", "README"]
        for readme in readme_files:
            if os.path.exists(os.path.join(install_path, readme)):
                checks.append(f"✓ Found {readme}")
                break

        # Try to execute a basic check (timeout after 5 seconds)
        try:
            # Extract the actual command (remove cd part)
            actual_command = command
            if "&&" in command:
                parts = command.split("&&")
                actual_command = parts[-1].strip()

            print(f"[Verify] Testing command execution...")
            # Just check if the command exists, don't actually run the agent
            test_command = actual_command.split()[0]  # Get the executable name

            # Check if command is available
            which_result = await asyncio.create_subprocess_shell(
                f"which {test_command}",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            stdout, stderr = await asyncio.wait_for(which_result.communicate(), timeout=2.0)

            if which_result.returncode == 0:
                checks.append(f"✓ Command '{test_command}' is available")
            else:
                checks.append(f"⚠ Command '{test_command}' not found in PATH")

        except asyncio.TimeoutError:
            checks.append("⚠ Command check timed out")
        except Exception as e:
            checks.append(f"⚠ Could not verify command: {str(e)}")

        checks_info = "\n".join([f"  {check}" for check in checks])

        return f"Agent '{agent_name}' verification:\n\n" \
               f"{checks_info}\n\n" \
               f"Installation path: {install_path}\n" \
               f"Command: {command}\n\n" \
               f"To fully test the agent, restart Ahub and check if it loads successfully."

    except Exception as e:
        import traceback
        traceback.print_exc()
        return f"✗ Failed to verify agent: {str(e)}"

async def uninstall_external_agent(agent_name: str) -> str:
    """Uninstall an external agent"""
    from ahub.security import require_capability
    require_capability("local_filesystem")
    try:
        import shutil
        from ahub.config import ConfigLoader
        manager = _get_manager()

        # Get agent config
        agent_config = manager.get_agent_config(agent_name)
        if not agent_config:
            return f"✗ Agent '{agent_name}' not found in registry"

        # Remove from registry
        manager.unregister_agent(agent_name)

        # Remove directory
        agent_path = manager.get_agent_path(agent_name)
        if agent_path.exists():
            shutil.rmtree(agent_path)
            print(f"[Uninstall] Removed directory: {agent_path}")

        # Directory removal already removes the manifest
        # (It was done just above)
        print(f"[Uninstall] Agent removed completely")

        return f"✓ Successfully uninstalled agent '{agent_name}'\n" \
               f"Removed from registry and filesystem.\n" \
               f"Restart Ahub to apply changes."

    except Exception as e:
        import traceback
        traceback.print_exc()
        return f"✗ Failed to uninstall agent: {str(e)}"

async def list_llm_configs() -> str:
    """List all available LLM configurations"""
    try:
        from ahub.llm_config import get_llm_config_manager

        manager = get_llm_config_manager()
        configs = manager.configs

        if not configs:
            return "No LLM configurations found."

        result = "Available LLM Configurations:\n\n"

        for name, config in configs.items():
            default_marker = " [DEFAULT]" if config.default else ""
            api_key_status = "✓ Configured" if config.api_key else "✗ Not configured"

            result += f"• {name}{default_marker}\n"
            result += f"  Provider: {config.provider}\n"
            result += f"  Model: {config.model}\n"
            result += f"  API Key: {api_key_status}\n"
            if config.description:
                result += f"  Description: {config.description}\n"
            result += "\n"

        result += "Usage in ahub.yaml:\n"
        result += "```yaml\n"
        result += "agents:\n"
        result += "  - name: my-agent\n"
        result += "    type: llm\n"
        result += "    llm_config: minimax  # Use any config name above\n"
        result += "```\n"

        return result

    except Exception as e:
        return f"✗ Failed to list LLM configs: {str(e)}"

# Helper functions for full automation

async def _install_dependencies(agent_path) -> str:
    """Auto-install dependencies for the agent"""
    from ahub.security import require_capability
    require_capability("local_process")
    import os
    import asyncio

    results = []

    # Check for package.json (Node.js/JS)
    package_json = os.path.join(agent_path, "package.json")
    if os.path.exists(package_json):
        # Detect package manager
        install_cmd = "npm install"
        if os.path.exists(os.path.join(agent_path, "bun.lock")) or os.path.exists(os.path.join(agent_path, "bun.lockb")):
            install_cmd = "bun install"
        elif os.path.exists(os.path.join(agent_path, "pnpm-lock.yaml")):
            install_cmd = "pnpm install"
        elif os.path.exists(os.path.join(agent_path, "yarn.lock")):
            install_cmd = "yarn install"
            
        print(f"[Dependencies] Found package.json, running {install_cmd}...")
        try:
            process = await asyncio.create_subprocess_shell(
                f"cd {agent_path} && {install_cmd}",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            # Increased timeout for large monorepos
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=600)

            if process.returncode == 0:
                results.append(f"✓ {install_cmd} successful")
            else:
                err = stderr.decode()[:200]
                print(f"[Dependencies] {install_cmd} failed: {err}")
                results.append(f"⚠ {install_cmd} failed: {err}")
        except asyncio.TimeoutError:
            print(f"[Dependencies] {install_cmd} timed out")
            results.append(f"⚠ {install_cmd} timed out")
        except Exception as e:
            print(f"[Dependencies] {install_cmd} error: {str(e)}")
            results.append(f"⚠ {install_cmd} error: {str(e)}")

    # Check for requirements.txt (Python)
    requirements = os.path.join(agent_path, "requirements.txt")
    if os.path.exists(requirements):
        print(f"[Dependencies] Found requirements.txt, running pip install...")
        try:
            process = await asyncio.create_subprocess_shell(
                f"pip install -r {requirements}",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=300)

            if process.returncode == 0:
                results.append("✓ pip install successful")
            else:
                results.append(f"⚠ pip install failed: {stderr.decode()[:100]}")
        except asyncio.TimeoutError:
            results.append("⚠ pip install timed out")
        except Exception as e:
            results.append(f"⚠ pip install error: {str(e)}")

    # Check for Cargo.toml (Rust)
    cargo_toml = os.path.join(agent_path, "Cargo.toml")
    if os.path.exists(cargo_toml):
        results.append("ℹ Found Cargo.toml (Rust project)")

    if not results:
        results.append("ℹ No dependency files found")

    return ", ".join(results)

async def _create_env_file(agent_path, llm_config_name: str) -> str:
    """Create .env file with LLM configuration"""
    import os
    from ahub.llm_config import get_llm_config

    try:
        llm_config = get_llm_config(llm_config_name)
        if not llm_config:
            return f"⚠ LLM config '{llm_config_name}' not found"

        if not llm_config.api_key:
            return f"⚠ LLM config '{llm_config_name}' has no API key"

        # Create .env content
        env_content = f"""# Ahub LLM Configuration
# Auto-generated by Ahub - Do not edit manually
# LLM Config: {llm_config_name}

# Standard OpenAI-compatible variables
OPENAI_API_KEY={llm_config.api_key}
OPENAI_BASE_URL={llm_config.base_url or ""}
OPENAI_MODEL={llm_config.model}

# Generic variables for compatibility
API_KEY={llm_config.api_key}
LLM_API_KEY={llm_config.api_key}
LLM_BASE_URL={llm_config.base_url or ""}
LLM_MODEL={llm_config.model}

# Ahub-specific variables
AHUB_LLM_PROVIDER={llm_config.provider}
AHUB_LLM_API_KEY={llm_config.api_key}
AHUB_LLM_BASE_URL={llm_config.base_url or ""}
AHUB_LLM_MODEL={llm_config.model}
"""

        # Provider-specific variables (e.g. MINIMAX_API_KEY, DEEPSEEK_API_KEY)
        if llm_config.provider:
            provider_key = f"{llm_config.provider.upper()}_API_KEY"
            env_content += f"{provider_key}={llm_config.api_key}\n"

        # Write .env file
        env_file = os.path.join(agent_path, ".env")
        with open(env_file, 'w', encoding='utf-8') as f:
            f.write(env_content)

        return f"✓ Created .env with {llm_config_name} config ({llm_config.provider}/{llm_config.model})"

    except Exception as e:
        return f"⚠ Failed to create .env: {str(e)}"

async def _hot_load_agent(agent_config: dict) -> dict:
    """Load agent into Hub without restarting"""
    try:
        # Get the global hub instance from server
        import sys
        if 'ahub.server' in sys.modules:
            from ahub.server import agent_manager
            import pathlib

            # Load the agent using AgentManager
            manifest_path = pathlib.Path(agent_config['install_path']) / 'agent.yaml'
            if manifest_path.exists():
                agent_manager.load_agent_manifest(manifest_path, manifest_path.parent)
                agent_manager._register_discovered_agents()

            return {
                "success": True,
                "message": f"Agent {agent_config.get('name')} loaded successfully."
            }
        else:
            return {
                "success": False,
                "message": "Hub not available (server not running)"
            }

    except Exception as e:
        import traceback
        traceback.print_exc()
        return {
            "success": False,
            "message": f"Failed to hot-load: {str(e)}"
        }

async def _test_agent(agent_name: str) -> str:
    """Run basic test on the agent"""
    try:
        import sys
        if 'ahub.server' in sys.modules:
            from ahub.server import hub

            agent = hub.get_agent(agent_name)
            if agent:
                # Check if agent is in a room
                if agent.current_room:
                    return f"✓ Agent is active in room '{agent.current_room.name}'"
                else:
                    return "⚠ Agent loaded but not in any room"
            else:
                return "✗ Agent not found in Hub"
        else:
            return "ℹ Cannot test (server not running)"

    except Exception as e:
        return f"⚠ Test failed: {str(e)}"

async def _stop_agent(agent_name: str):
    """Stop a running agent"""
    try:
        import sys
        if 'ahub.server' in sys.modules:
            from ahub.server import hub

            agent = hub.get_agent(agent_name)
            if agent:
                # Remove from all rooms
                for room in hub.rooms.values():
                    if agent.id in room.agents:
                        room.remove_agent(agent.id)

                # Unregister from hub
                if agent.id in hub.registered_agents:
                    del hub.registered_agents[agent.id]

                print(f"[Stop] Agent '{agent_name}' stopped and removed")

    except Exception as e:
        print(f"[Stop] Failed to stop agent: {e}")

# Export functions (note: Skill class expects TOOL_FUNCTIONS, not FUNCTIONS)
TOOL_FUNCTIONS = {
    "install_github_agent": install_github_agent,
    "list_external_agents": list_external_agents,
    "uninstall_external_agent": uninstall_external_agent,
    "verify_agent_installation": verify_agent_installation,
    "list_llm_configs": list_llm_configs
}
