"""Prepare Eden-managed local Skill references for the Pi runtime.

Pi agents run in a separate Node process, so local SKILL.md folders must be
resolved by Eden before launch. The manifest intentionally contains only the
instruction body and a canonical root path; the sidecar enforces all file and
script access relative to that root.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Iterable

import yaml


MAX_PI_SKILLS = 12
MAX_SKILL_INSTRUCTIONS_CHARS = 12_000
MAX_TOTAL_SKILL_INSTRUCTIONS_CHARS = 48_000


class PiSkillConfigurationError(ValueError):
    """A selected local Skill cannot be safely loaded by a Pi Agent."""


def _instruction_body(content: str) -> str:
    stripped = content.lstrip()
    if not stripped.startswith("---"):
        return content.strip()
    parts = stripped.split("---", 2)
    return parts[2].strip() if len(parts) >= 3 else content.strip()


def _frontmatter_dict(content: str) -> dict[str, Any]:
    stripped = content.lstrip()
    if not stripped.startswith("---"):
        return {}
    parts = stripped.split("---", 2)
    if len(parts) < 3:
        return {}
    try:
        frontmatter = yaml.safe_load(parts[1])
    except yaml.YAMLError:
        return {}
    return frontmatter if isinstance(frontmatter, dict) else {}


def _frontmatter_name(content: str) -> str:
    return str(_frontmatter_dict(content).get("name") or "").strip()


def _frontmatter_description(content: str) -> str:
    desc = str(_frontmatter_dict(content).get("description") or "").strip()
    if desc:
        return " ".join(desc.split())[:260]
    for line in _instruction_body(content).splitlines():
        clean = line.strip().lstrip("#>-* ").strip()
        if clean:
            return clean[:200]
    return ""


def _raw_references(value: Any) -> Iterable[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    references: list[dict[str, Any]] = []
    for item in value:
        if isinstance(item, str):
            references.append({"path": item})
        elif isinstance(item, dict):
            references.append(item)
    return references


def build_pi_skill_manifest(
    value: Any,
    *,
    strict: bool,
    include_instructions: bool = True,
) -> list[dict[str, Any]]:
    """Return canonical Pi Skill specs from selected local Skill directories.

    ``strict=True`` is for creation requests and rejects stale or malformed
    selections. Startup uses ``strict=False`` so a removed Skill does not stop
    every other configured Agent from loading.
    """

    references = list(_raw_references(value))
    if len(references) > MAX_PI_SKILLS:
        raise PiSkillConfigurationError(f"最多可选择 {MAX_PI_SKILLS} 个本地 Skill")

    manifests: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    total_instructions = 0

    for reference in references:
        raw_path = str(reference.get("path") or "").strip()
        if not raw_path:
            if strict:
                raise PiSkillConfigurationError("每个本地 Skill 都需要有效路径")
            continue
        skill_dir = Path(os.path.expanduser(raw_path))
        if not skill_dir.is_dir():
            # Intelligent fallback: resolve relative to eden_root or ~/.agents/skills
            eden_root = Path(__file__).resolve().parent.parent
            name = str(reference.get("name") or skill_dir.name).strip()
            for cand in (
                Path.home() / ".agents" / "skills" / name,
                eden_root / ".agents" / "skills" / name,
                eden_root / "builtin_lifestyle_skills" / name,
                eden_root / "ahub" / "agent_skills" / name,
            ):
                if cand.is_dir() and (cand / "SKILL.md").is_file():
                    skill_dir = cand
                    break

        try:
            real_dir = skill_dir.resolve(strict=True)
        except OSError:
            if strict:
                raise PiSkillConfigurationError(f"本地 Skill 不存在：{raw_path}")
            continue
        skill_md = real_dir / "SKILL.md"
        if not skill_md.is_file():
            if strict:
                raise PiSkillConfigurationError(f"本地 Skill 缺少 SKILL.md：{raw_path}")
            continue
        try:
            real_md = skill_md.resolve(strict=True)
        except OSError:
            if strict:
                raise PiSkillConfigurationError(f"无法读取本地 Skill：{raw_path}")
            continue
        if real_md.parent != real_dir or not real_md.is_file():
            if strict:
                raise PiSkillConfigurationError(f"本地 Skill 缺少 SKILL.md：{raw_path}")
            continue
        canonical_path = str(real_dir)
        if canonical_path in seen_paths:
            continue
        try:
            raw_content = real_md.read_text(encoding="utf-8", errors="ignore")
        except OSError as exc:
            if strict:
                raise PiSkillConfigurationError(f"无法读取本地 Skill：{raw_path}") from exc
            continue

        name = (
            str(reference.get("name") or "").strip()
            or _frontmatter_name(raw_content)
            or real_dir.name
        )
        if not name:
            if strict:
                raise PiSkillConfigurationError(f"本地 Skill 缺少名称：{raw_path}")
            continue

        description = (
            str(reference.get("description") or "").strip()
            or _frontmatter_description(raw_content)
        )
        preload = bool(reference.get("preload", False))

        if include_instructions or preload:
            instructions = _instruction_body(raw_content)
            remaining = MAX_TOTAL_SKILL_INSTRUCTIONS_CHARS - total_instructions
            if remaining <= 0:
                break
            limit = min(MAX_SKILL_INSTRUCTIONS_CHARS, remaining)
            truncated = len(instructions) > limit
            instructions = instructions[:limit]
            total_instructions += len(instructions)
        else:
            instructions = ""
            truncated = False

        entry: dict[str, Any] = {
            "name": name[:160],
            "path": canonical_path,
            "description": description,
            "preload": preload,
            "instructions": instructions,
            "truncated": truncated,
        }
        manifests.append(entry)
        seen_paths.add(canonical_path)

    return manifests
