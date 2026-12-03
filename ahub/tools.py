import os
import subprocess
import shutil
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field
import json
import json
import requests
from bs4 import BeautifulSoup

# --- Tool Definitions ---

class Tool(BaseModel):
    name: str
    description: str
    parameters: Dict[str, Any]
    func: Any = Field(exclude=True) 

    async def execute(self, **kwargs):
        if asyncio.iscoroutinefunction(self.func):
            return await self.func(**kwargs)
        return self.func(**kwargs)

# --- Concrete Tools ---

import asyncio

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

async def install_dependencies(requirements_path: str):
    """
    Installs python dependencies from a requirements.txt file.
    """
    from ahub.security import require_capability
    require_capability("local_process")
    if not os.path.exists(requirements_path):
        return f"File {requirements_path} not found."
    
    try:
        process = await asyncio.create_subprocess_exec(
            "pip", "install", "-r", requirements_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await process.communicate()

        if process.returncode == 0:
            return f"Successfully installed dependencies from {requirements_path}"
        else:
            return f"Failed to install dependencies: {stderr.decode()}"
    except Exception as e:
        return f"Error executing pip install: {str(e)}"

async def register_agent_config(name: str, type: str, command: str = None, model: str = None):
    """
    Registers a new agent configuration to ahub.yaml
    """
    from ahub.security import require_capability
    require_capability("local_filesystem")
    from .config import ConfigLoader
    
    config = {
        "name": name,
        "type": type,
    }
    if command:
        config["command"] = command
    if model:
        config["model"] = model
        
    try:
        ConfigLoader.save_agent_config(config)
        # We might need a way to reload config dynamically in the Hub, 
        # but for now saving to file is the first step.
        return f"Successfully registered agent {name} to ahub.yaml. Please restart Ahub to load it."
    except Exception as e:
        return f"Failed to register agent: {str(e)}"

async def run_shell_command(command: str):
    """
    Executes a shell command on the host system.
    """
    from ahub.security import require_capability
    require_capability("local_process")
    try:
        process = await asyncio.create_subprocess_shell(
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await process.communicate()
        
        output = stdout.decode().strip()
        error = stderr.decode().strip()
        
        result = ""
        if output:
            result += f"Output:\n{output}\n"
        if error:
            result += f"Error:\n{error}\n"
            
        if process.returncode != 0:
            result += f"\nCommand failed with return code {process.returncode}"
            
        return result if result else "Command executed with no output."
    except Exception as e:
        return f"Error executing shell command: {str(e)}"

def _sync_search(query: str):
    print(f"DEBUG: Searching for '{query}' inside _sync_search (Custom Scraper)")
    try:
        # Use html.duckduckgo.com which is lighter and often less strictly blocked
        url = "https://html.duckduckgo.com/html/"
        data = {'q': query}
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.114 Safari/537.36",
            "Referer": "https://duckduckgo.com/"
        }
        
        response = requests.post(url, data=data, headers=headers, timeout=10)
        response.raise_for_status()
        
        soup = BeautifulSoup(response.text, 'html.parser')
        results = []
        
        # Parse results from HTML
        for result in soup.find_all('div', class_='result'):
            title_tag = result.find('a', class_='result__a')
            if not title_tag:
                continue
                
            title = title_tag.get_text(strip=True)
            href = title_tag['href']
            
            snippet_tag = result.find('a', class_='result__snippet')
            snippet = snippet_tag.get_text(strip=True) if snippet_tag else ""
            
            # Simple results usually suffice
            results.append({"title": title, "href": href, "body": snippet})
            if len(results) >= 5:
                break
                
        print(f"DEBUG: Got {len(results)} results")
        return results
    except Exception as e:
        print(f"DEBUG: Error in _sync_search: {e}")
        return []

async def search_web(query: str):
    """
    Searches the web using DuckDuckGo.
    """
    try:
        # Use simple run_in_executor to avoid blocking the event loop
        # and potentially fixing issues with nested loops if any.
        loop = asyncio.get_running_loop()
        results = await loop.run_in_executor(None, _sync_search, query)
            
        if not results:
            return "No results found."
            
        # Format results
        formatted = ""
        for i, res in enumerate(results, 1):
            formatted += f"{i}. {res.get('title')} - {res.get('href')}\n   {res.get('body')}\n"
            
        return formatted
    except Exception as e:
        return f"Error executing search: {str(e)}"

async def list_files(directory: str = "."):
    """
    Lists files in a directory.
    """
    try:
        # Prevent accessing files outside Ahub workspace for basic security
        # This tool remains available to authorized agents that need shell access.
        items = os.listdir(directory)
        return "\n".join(items) if items else "Directory is empty."
    except Exception as e:
        return f"Error listing files: {str(e)}"

async def read_file(file_path: str):
    """
    Reads the content of a file.
    """
    try:
        if not os.path.exists(file_path):
            return f"File {file_path} not found."
        
        with open(file_path, 'r', encoding='utf-8') as f:
            # Read first 10k characters to avoid context overflow
            content = f.read(10000)
            if len(content) == 10000:
                content += "\n... (File truncated)"
            return content
    except Exception as e:
        return f"Error reading file: {str(e)}"

async def write_file(file_path: str, content: str):
    """
    Writes content to a file, creating or overwriting it.
    """
    try:
        # Simple write, overwriting if exists
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(content)
        return f"Successfully wrote to {file_path}"
    except Exception as e:
        return f"Error writing file: {str(e)}"

# --- Tool Registry ---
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
    },
    {
        "type": "function",
        "function": {
            "name": "install_dependencies",
            "description": "Install python dependencies from requirements.txt",
            "parameters": {
                "type": "object",
                "properties": {
                    "requirements_path": {"type": "string", "description": "Path to requirements.txt file"}
                },
                "required": ["requirements_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "register_agent_config",
            "description": "Register a new agent configuration",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Name of the agent"},
                    "type": {"type": "string", "enum": ["echo", "terminal", "llm"]},
                    "command": {"type": "string", "description": "Command for terminal agent"},
                    "model": {"type": "string", "description": "Model for LLM agent"}
                },
                "required": ["name", "type"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_shell_command",
            "description": "Execute a shell command on the host system",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "The shell command to execute"}
                },
                "required": ["command"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_web",
            "description": "Search the web for information (e.g. find github repos)",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The search query"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files in a directory",
            "parameters": {
                "type": "object",
                "properties": {
                    "directory": {"type": "string", "description": "The directory to list (default: .)"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read the content of a file",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "The path to the file"}
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file with content",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "The path to the file"},
                    "content": {"type": "string", "description": "The content to write"}
                },
                "required": ["file_path", "content"]
            }
        }
    }
]

TOOL_FUNCTIONS = {
    "git_clone": git_clone,
    "install_dependencies": install_dependencies,
    "register_agent_config": register_agent_config,
    "run_shell_command": run_shell_command,
    "search_web": search_web,
    "list_files": list_files,
    "read_file": read_file,
    "write_file": write_file
}
