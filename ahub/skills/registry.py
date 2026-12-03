import os
from .manager import SkillManager

# The directory where skills are located
SKILLS_DIR = os.path.dirname(os.path.abspath(__file__))

# Initialize the global skill manager
_skill_manager = SkillManager(SKILLS_DIR)

def get_skill_manager() -> SkillManager:
    """
    Returns the global SkillManager instance.
    """
    return _skill_manager
