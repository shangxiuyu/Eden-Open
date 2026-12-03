import os
import asyncio
from typing import Dict, Any, List, Optional

async def git_clone(repo_url: str, target_dir: str = "agents_data/repos"):
    """
    Clones a git repository to a local directory.
    """
    from ahub.security import require_capability
    require_capability("local_process")
    repo_name = repo_url.split("/")[-1].replace(".git", "")
    full_path = os.path.join(os.getcwd(), target_dir, repo_name)
    
    if os.path.exists(full_path):
        return f"Directory {full_path} already exists. Skipping clone."

    try:
        process = await asyncio.create_subprocess_exec(
            "git", "clone", repo_url, full_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await process.communicate()
        
        if process.returncode == 0:
            return f"Successfully cloned {repo_url} to {full_path}"
        else:
            return f"Failed to clone: {stderr.decode()}"
    except Exception as e:
        return f"Error executing git clone: {str(e)}"

DEFINED_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "git_clone",
            "description": "Clone a git repository",
            "parameters": {
                "type": "object",
                "properties": {
                    "repo_url": {"type": "string", "description": "The URL of the git repository"},
                    "target_dir": {"type": "string", "description": "Local directory to clone into (default: agents_data/repos)"}
                },
                "required": ["repo_url"]
            }
        }
    }
]

TOOL_FUNCTIONS = {
    "git_clone": git_clone
}
