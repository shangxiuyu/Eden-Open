import os
from typing import Dict, List, Any, Optional, Callable
from .base import Skill

class SkillManager:
    """
    Manages loading and access to skills.
    """
    def __init__(self, skills_dir: Optional[str] = None):
        if skills_dir is None:
            # Default to the directory where this file resides
            skills_dir = os.path.dirname(os.path.abspath(__file__))
            
        self.skills_dir = skills_dir
        self.skills: Dict[str, Skill] = {}
        self.load_all_skills()

    def load_all_skills(self):
        if not os.path.exists(self.skills_dir):
            print(f"[SkillManager] Directory not found: {self.skills_dir}")
            return

        for item in os.listdir(self.skills_dir):
            # Skip hidden dirs and special files
            if item.startswith(".") or item.startswith("__"):
                continue
                
            skill_path = os.path.join(self.skills_dir, item)
            if os.path.isdir(skill_path):
                # A directory is a skill if it has SKILL.md or tools.py
                if os.path.exists(os.path.join(skill_path, "SKILL.md")) or \
                   os.path.exists(os.path.join(skill_path, "tools.py")):
                    try:
                        skill = Skill(skill_path)
                        self.skills[skill.name] = skill
                        print(f"[SkillManager] Loaded skill: {skill.name}")
                    except Exception as e:
                        print(f"[SkillManager] Failed to load skill {item}: {e}")

    def get_skill(self, name: str) -> Optional[Skill]:
        # Product-facing skill identifiers use kebab-case. Keep the historical
        # Python-style spelling working for existing agent configs.
        if name in {"eden-system", "eden_system"}:
            return self.skills.get("eden-system") or self.skills.get("eden_system")
        return self.skills.get(name)

    def get_all_tools(self) -> List[Dict[str, Any]]:
        all_tools = []
        for skill in self.skills.values():
            all_tools.extend(skill.tools)
        return all_tools

    def get_all_functions(self) -> Dict[str, Callable]:
        all_funcs = {}
        for skill in self.skills.values():
            all_funcs.update(skill.functions)
        return all_funcs
