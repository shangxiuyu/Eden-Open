import os
import json
import asyncio
from pathlib import Path
from typing import Dict, Any, List, Optional
from dataclasses import dataclass

@dataclass
class ProbingResult:
    name: str
    adapter: str
    command: str
    description: str
    avatar: str = "🤖"
    args: List[str] = None
    env: Dict[str, str] = None
    use_pty: bool = False
    raw_fallback: bool = True
    api_base_url: Optional[str] = None

class AgentProber:
    """
    Analyzes a directory to determine how to run it as an Ahub agent.
    Uses LLM for deep code understanding.
    """
    
    PIVOT_FILES = [
        "package.json",
        "requirements.txt",
        "pyproject.toml",
        "setup.py",
        "Cargo.toml",
        "go.mod",
        "agent.yaml",
        "README.md",
        "main.py",
        "app.py",
        "index.js",
        "index.ts",
        "server.py",
        "server.js",
        "api.py"
    ]

    def __init__(self, project_path: str):
        self.path = Path(project_path)

    def get_structure_summary(self, max_depth: int = 2) -> str:
        """Returns a string representing the file structure."""
        if not self.path.exists():
            return "Path does not exist."
            
        summary = []
        for root, dirs, files in os.walk(self.path):
            rel_root = os.path.relpath(root, self.path)
            depth = 0 if rel_root == "." else len(rel_root.split(os.sep))
            
            if depth >= max_depth:
                continue
                
            # Filter hidden dirs and common noise
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "venv", "__pycache__", "dist", "build")]
            
            indent = "  " * depth
            summary.append(f"{indent}{os.path.basename(root)}/")
            for f in files:
                if not f.startswith(".") and not f.endswith((".pyc", ".png", ".jpg", ".zip")):
                    summary.append(f"{indent}  {f}")
                    
        return "\n".join(summary)

    def get_pivot_contents(self) -> Dict[str, str]:
        """Reads contents of key files for analysis."""
        contents = {}
        for filename in self.PIVOT_FILES:
            file_path = self.path / filename
            if file_path.exists() and file_path.is_file():
                try:
                    # Read first 8KB for better context
                    with open(file_path, "r", encoding="utf-8") as f:
                        contents[filename] = f.read(8192)
                except Exception as e:
                    contents[filename] = f"Error reading file: {e}"
        return contents

    async def _get_provider(self):
        """Helper to get a functioning LLM provider."""
        from ahub.llm_config import get_llm_config
        config = get_llm_config() # Default
        
        from ahub.providers.openai_provider import OpenAIProvider
        
        if config:
            return OpenAIProvider(
                api_key=config.api_key,
                base_url=config.base_url
            ), config.model
        
        return OpenAIProvider(
            api_key=os.environ.get("OPENAI_API_KEY"),
            base_url=os.environ.get("OPENAI_BASE_URL")
        ), os.environ.get("LLM_MODEL", "gpt-4o")

    async def probe(self) -> ProbingResult:
        """
        Asks the LLM to analyze the project and suggest a configuration.
        """
        structure = self.get_structure_summary()
        pivots = self.get_pivot_contents()
        
        context = f"File Structure:\n{structure}\n\n"
        for fname, content in pivots.items():
            context += f"--- Content of {fname} ---\n{content}\n\n"

        system_prompt = """You are an expert systems engineer specializing in Agent Frameworks.
Analyze the provided project data and suggest the BEST configuration to run it as an Ahub Agent."""

        user_prompt = f"""
Ahub supports 3 adapter types:
- 'stdio': CLI tools using standard I/O.
- 'rest': HTTP servers exposing a REST API.
- 'mcp': Model Context Protocol servers.

Return a JSON object:
{{
  "name": "suggested_name",
  "description": "1-2句核心功能的中文字符串介绍，例如：'一个专业的 Python 脚本执行器，支持绘图和数据处理'。必须是中文，语气专业。",
  "avatar": "一个最能代表该 Agent 核心特征的单字符 Emoji，例如：'🐍' 或 '🌐'",
  "adapter": "stdio|rest|mcp",
  "command": "startup_command",
  "use_pty": true|false,
  "raw_fallback": true|false,
  "api_base_url": "optional_url_for_rest"
}}

Rules:
1. 'description' MUST be in simplified Chinese.
2. 'avatar' MUST be a single emoji character.
3. If it has 'mcp' in package.json/requirements or mentions MCP/stdio/sse in README, choose 'mcp'.
4. If it's a web server (FastAPI, Express, Flask), choose 'rest' and suggest a local URL.
5. Otherwise, use 'stdio'. 
6. 'command' should be the exact shell command to start it.
7. If it's interactive (shell, repl), set 'use_pty': true.

Project Data:
{context}
"""
        
        try:
            provider, model = await self._get_provider()
            from ahub.providers.base import ProviderMessage
            
            messages = [
                ProviderMessage(role="system", content=system_prompt),
                ProviderMessage(role="user", content=user_prompt)
            ]
            
            print(f"[AgentProber] Requesting LLM analysis using model: {model}...")
            # Use non-streaming chat
            response = await provider.chat(model=model, messages=messages, response_format={"type": "json_object"})
            
            # OpenAI response format usually includes message.content
            # Depending on provider wrapper, it might vary.
            # BaseProvider says chat returns Dict[str, Any]
            content = response.get("message", {}).get("content", "")
            if not content:
                # Some wrappers return content directly in a different field
                content = response.get("content", "")
            
            # Clean up potential markdown formatting
            if "```json" in content:
                content = content.split("```json")[-1].split("```")[0].strip()
            elif "```" in content:
                content = content.split("```")[-1].split("```")[0].strip()
            
            data = json.loads(content)
            
            return ProbingResult(
                name=data.get("name", self.path.name.lower()),
                adapter=data.get("adapter", "stdio"),
                command=data.get("command", "python main.py"),
                description=data.get("description", ""),
                avatar=data.get("avatar", "🤖"),
                use_pty=data.get("use_pty", False),
                raw_fallback=data.get("raw_fallback", True),
                api_base_url=data.get("api_base_url")
            )
        except Exception as e:
            print(f"[AgentProber] LLM Probing failed: {e}. Falling back to heuristic.")
            return self._heuristic_probe(pivots)

    def _heuristic_probe(self, pivots: Dict[str, str]) -> ProbingResult:
        """Original heuristic logic as fallback."""
        name = self.path.name.lower().replace("-", "_")
        if "mcp" in str(pivots.get("package.json", "")).lower() or \
           "mcp" in str(pivots.get("requirements.txt", "")).lower():
            cmd = "npm start" if "package.json" in pivots else "python main.py"
            return ProbingResult(name=name, adapter="mcp", command=cmd, description="Heuristic MCP", avatar="🔌")
        if "package.json" in pivots:
            return ProbingResult(name=name, adapter="stdio", command="npm start", description="Heuristic Node", avatar="📦")
        return ProbingResult(name=name, adapter="stdio", command="python main.py", description="Heuristic Python", avatar="🐍")
