"""Domain models for Laya MCP router requests, signals, decisions, and health."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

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


class EngineHealth(BaseModel):
    """Health report for the persistent Decision Engine."""

    ready: bool
    status: str
    loaded_models: list[str]
    device: str | None = None
    latency_ms: float = Field(ge=0.0)
    error: str | None = None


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
