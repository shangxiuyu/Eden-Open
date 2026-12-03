import os
import sys
import importlib.util
import types
from typing import List, Dict, Any, Optional, Callable
from pydantic import BaseModel

class SkillMetadata(BaseModel):
    name: str
    description: str
    version: str = "0.1.0"
    author: Optional[str] = None

class Skill:
    """
    Representation of a Skill, including instructions and tools.
    """
    def __init__(self, path: str):
        self.path = path
        # Keep the filesystem name for Python module loading; the frontmatter
        # name is the public identifier shown to agents and the UI.
        self.runtime_name = os.path.basename(path)
        self.name = self.runtime_name
        self.metadata: Optional[SkillMetadata] = None
        self.instructions: str = ""
        self.tools: List[Dict[str, Any]] = []
        self.functions: Dict[str, Callable] = {}
        # Optional dynamic providers (functions in tools.py) for capabilities whose
        # tools/instructions are computed at request time rather than static — e.g.
        # mini-programs, whose set changes as apps are deployed. This lets such
        # capabilities be owned by a skill instead of a parallel injection path.
        self.dynamic_tools_provider: Optional[Callable] = None
        self.dynamic_functions_provider: Optional[Callable] = None
        self.dynamic_instructions_provider: Optional[Callable] = None
        self._load()

    def _load(self):
        # Load SKILL.md for instructions and metadata
        skill_md_path = os.path.join(self.path, "SKILL.md")
        if os.path.exists(skill_md_path):
            with open(skill_md_path, 'r', encoding='utf-8') as f:
                content = f.read()
                # Simple parsing of frontmatter (search for separator ---)
                if content.startswith("---"):
                    parts = content.split("---")
                    if len(parts) >= 3:
                        # Attempt to parse as key-value pairs since PyYAML is missing
                        frontmatter_raw = parts[1].strip()
                        metadata_dict = {}
                        for line in frontmatter_raw.split("\n"):
                            if ":" in line:
                                k, v = line.split(":", 1)
                                metadata_dict[k.strip()] = v.strip()
                        
                        if metadata_dict:
                            self.metadata = SkillMetadata(**metadata_dict)
                            self.name = self.metadata.name
                        self.instructions = parts[2].strip()
                else:
                    self.instructions = content

        # Load tools.py for function implementations
        tools_py_path = os.path.join(self.path, "tools.py")
        if os.path.exists(tools_py_path):
            try:
                package_leaf = self.runtime_name.replace('-', '_')
                package_name = f"ahub.skills.{package_leaf}"
                module_name = f"{package_name}.tools"
                # The dynamic loader historically registered only the leaf
                # ``tools`` module. A later normal dotted import then failed
                # because Python could not resolve/attach its parent package.
                # Register a real package boundary first so dynamic discovery
                # and ordinary imports behave identically.
                if package_name not in sys.modules:
                    init_py_path = os.path.join(self.path, "__init__.py")
                    if os.path.exists(init_py_path):
                        package_spec = importlib.util.spec_from_file_location(
                            package_name,
                            init_py_path,
                            submodule_search_locations=[self.path],
                        )
                        package = importlib.util.module_from_spec(package_spec)
                        sys.modules[package_name] = package
                        package_spec.loader.exec_module(package)
                    else:
                        package = types.ModuleType(package_name)
                        package.__path__ = [self.path]
                        package.__package__ = package_name
                        sys.modules[package_name] = package
                    parent = sys.modules.get("ahub.skills")
                    if parent is not None:
                        setattr(parent, package_leaf, package)
                spec = importlib.util.spec_from_file_location(module_name, tools_py_path)
                module = importlib.util.module_from_spec(spec)
                sys.modules[module_name] = module
                spec.loader.exec_module(module)
                setattr(sys.modules[package_name], "tools", module)
                
                if hasattr(module, "DEFINED_TOOLS"):
                    self.tools = getattr(module, "DEFINED_TOOLS")
                if hasattr(module, "TOOL_FUNCTIONS"):
                    self.functions = getattr(module, "TOOL_FUNCTIONS")
                # Optional dynamic providers (computed per request).
                self.dynamic_tools_provider = getattr(module, "get_dynamic_tools", None)
                self.dynamic_functions_provider = getattr(module, "get_dynamic_functions", None)
                self.dynamic_instructions_provider = getattr(module, "get_dynamic_instructions", None)
            except Exception as e:
                print(f"[Skill] Error loading tools for {self.name}: {e}")
