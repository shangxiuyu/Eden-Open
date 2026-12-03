# External Agent Installation Skill

## Description
Install and manage external agents from GitHub repositories.

## Tools
- `install_github_agent`: Install an agent from GitHub
- `list_external_agents`: List all installed external agents
- `uninstall_external_agent`: Uninstall an external agent

## Usage
This skill provides tools for authorized agents to manage external agents in the `external_agents/` directory.

All installed agents are:
1. Cloned to `external_agents/{agent-name}/`
2. Registered in `external_agents/registry.yaml`
3. Added to `ahub.yaml` for automatic loading
