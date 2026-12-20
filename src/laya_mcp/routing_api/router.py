"""Router abstract contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
from types import TracebackType
from typing import Any

from laya_mcp.engine_api.decision_engine import EngineHealth
from laya_mcp.routing_api.models import (
    BudgetBias,
    ContextHints,
    RoutingConfigSummary,
    RoutingDecision,
)


class Router(ABC):
    """Abstract contract for routing requests, inspecting policy, and querying the engine."""

    @abstractmethod
    async def __aenter__(self) -> Router:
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
