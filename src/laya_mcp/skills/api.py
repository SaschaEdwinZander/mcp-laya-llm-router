"""Skill domain model and SkillRepositoryApi contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from pydantic import BaseModel


class SkillDocument(BaseModel):
    """A Markdown skill exposed over MCP Resources, Prompts, and get_skill."""

    name: str
    description: str
    uri: str
    content: str


class SkillRepositoryApi(ABC):
    """Abstract contract for discovering and loading Markdown agent skills."""

    @abstractmethod
    def load_all(self, skills_dir: str | Path | None = None) -> dict[str, SkillDocument]:
        """Return all discovered skills keyed by skill name."""
