"""Decision Engine API contract and health model."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field


class EngineHealth(BaseModel):
    """Health report for the persistent Decision Engine."""

    ready: bool
    status: str
    loaded_models: list[str]
    device: str | None = None
    latency_ms: float = Field(ge=0.0)
    error: str | None = None


class DecisionEngineApi(ABC):
    """Abstract contract for communicating with a Laya Decision Engine."""

    @abstractmethod
    async def decide(
        self,
        state: Any,
        questions: dict[str, Any],
        *,
        model: str | None = None,
    ) -> dict[str, Any]:
        """Evaluate typed questions over state in a single pass."""

    @abstractmethod
    async def health(self) -> EngineHealth:
        """Query readiness, loaded checkpoints, device, and round-trip latency."""

    @abstractmethod
    async def aclose(self) -> None:
        """Release underlying transport resources."""
