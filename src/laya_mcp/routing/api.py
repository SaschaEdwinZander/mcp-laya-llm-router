"""Routing domain models and RouterApi contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
from types import TracebackType
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from laya_mcp.engine.api import EngineHealth

ModelTier = Literal["fast", "balanced", "frontier"]
EffortLevel = Literal["low", "medium", "high", "max"]
BudgetBias = Literal["cost", "balanced", "quality"]


class ContextHints(BaseModel):
    """Optional structural scale hints accompanying a Routing Request."""

    model_config = ConfigDict(extra="allow")

    file_count: int | None = Field(default=None, ge=0)
    conversation_turns: int | None = Field(default=None, ge=0)
    uses_tools: bool | None = None


class SignalEvaluation(BaseModel):
    """Evaluated Routing Signal returned by the Decision Engine."""

    score: float = Field(ge=0.0, le=1.0)
    raw_score: float = Field(ge=0.0)
    confidence: float = Field(ge=0.0, le=1.0)


class RoutingDecision(BaseModel):
    """Output of the Routing Policy for a single Routing Request."""

    tier: ModelTier
    model_id: str | None = None
    effort: EffortLevel
    confidence: float = Field(ge=0.0, le=1.0)
    signals: dict[str, SignalEvaluation]
    truncated: bool
    fallback_applied: bool
    notice: str | None = None


class RoutingConfigSummary(BaseModel):
    """Runtime summary of the active Routing Policy and Model Catalog profiles."""

    engine_model: str
    tiers: list[ModelTier]
    efforts: list[EffortLevel]
    signals: dict[str, dict[str, Any]]
    policy: dict[str, Any]
    truncation: dict[str, Any]
    escalation: dict[str, Any]
    profiles: dict[str, dict[str, str]]


class RouterApi(ABC):
    """Abstract contract for routing requests, inspecting policy, and querying the engine."""

    @abstractmethod
    async def __aenter__(self) -> RouterApi:
        """Enter async context manager."""

    @abstractmethod
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Exit async context manager and release resources."""

    @abstractmethod
    async def aclose(self) -> None:
        """Close underlying engine resources."""

    @abstractmethod
    def get_routing_config(self) -> RoutingConfigSummary:
        """Return a summary of active Model Tiers, Effort Levels, signals, and profiles."""

    @abstractmethod
    async def route_request(
        self,
        prompt: str,
        *,
        model_catalog: dict[str, str] | None = None,
        profile: str | None = None,
        budget_bias: BudgetBias = "balanced",
        context_hints: dict[str, Any] | ContextHints | None = None,
    ) -> RoutingDecision:
        """Evaluate Routing Signals and apply deterministic Routing Policy and Escalation."""

    @abstractmethod
    async def laya_decide(
        self,
        state: Any,
        questions: dict[str, Any],
        *,
        model: str | None = None,
    ) -> dict[str, Any]:
        """Proxy raw typed questions directly to the Decision Engine."""

    @abstractmethod
    async def laya_health(self) -> EngineHealth:
        """Report Decision Engine readiness, loaded checkpoint, device, and latency."""
