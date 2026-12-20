"""Filesystem implementation of SkillRepository."""

from __future__ import annotations

import os
from pathlib import Path

import yaml

from laya_mcp.skills_api.skill_repository import SkillDocument, SkillRepository


def resolve_skills_dir(path: str | Path | None = None) -> Path:
    """Resolve the skills directory from explicit arg, SKILLS_DIR env, or defaults."""
    if path is not None:
        return Path(path)
    env_path = os.environ.get("SKILLS_DIR")
    if env_path:
        return Path(env_path)
    local_default = Path("skills")
    if local_default.is_dir():
        return local_default
    return Path("/skills")


def _parse_frontmatter(raw: str, fallback_name: str) -> tuple[str, str]:
    """Extract (name, description) from optional YAML frontmatter."""
    if raw.startswith("---\n"):
        end_idx = raw.find("\n---\n", 4)
        if end_idx != -1:
            meta = yaml.safe_load(raw[4:end_idx])
            if isinstance(meta, dict):
                name = str(meta.get("name") or fallback_name).strip()
                description = str(meta.get("description") or "").strip()
                return name, description
    return fallback_name, ""


class FilesystemSkillRepository(SkillRepository):
    """Loads `<skills_dir>/*/SKILL.md` Markdown skills from disk."""

    def load_all(self, skills_dir: str | Path | None = None) -> dict[str, SkillDocument]:
        resolved = resolve_skills_dir(skills_dir)
        if not resolved.is_dir():
            return {}

        skills: dict[str, SkillDocument] = {}
        for skill_file in sorted(resolved.glob("*/SKILL.md")):
            raw = skill_file.read_text(encoding="utf-8")
            name, description = _parse_frontmatter(raw, fallback_name=skill_file.parent.name)
            skills[name] = SkillDocument(
                name=name,
                description=description,
                uri=f"skill://{name}",
                content=raw,
            )
        return skills


def load_skills(skills_dir: str | Path | None = None) -> dict[str, SkillDocument]:
    """Load all `<skills_dir>/*/SKILL.md` documents sorted by skill name."""
    return FilesystemSkillRepository().load_all(skills_dir)
