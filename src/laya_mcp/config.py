"""YAML Routing Policy configuration schema and loader."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

from laya_mcp.models import BudgetBias, EffortLevel, ModelTier

REQUIRED_SIGNALS = ("complexity", "reasoning_depth", "failure_risk", "ambiguity")


class EngineConfig(BaseModel):
    model: str = "multilingual"


class SignalConfig(BaseModel):
    type: Literal["score", "choice", "noul"] = "score"
    instructions: str
    criteria: list[str] | dict[str, str]


class TruncationConfig(BaseModel):
    max_chars: int = Field(default=6000, gt=0)
    head_chars: int = Field(default=3500, gt=0)
    tail_chars: int = Field(default=2450, gt=0)
    marker: str = "\n\n[... TRUNCATED ...]\n\n"

    @model_validator(mode="after")
    def _validate_slices(self) -> TruncationConfig:
        if self.head_chars + self.tail_chars + len(self.marker) > self.max_chars:
            raise ValueError(
                "truncation.head_chars + truncation.tail_chars + len(marker) must be <= max_chars"
            )
        return self


class BudgetBiasOffset(BaseModel):
    tier_offset: float = 0.0
    effort_offset: float = 0.0


class CriticalRiskOverride(BaseModel):
    failure_risk_min: float = Field(default=0.80, ge=0.0, le=1.0)
    min_tier: ModelTier = "frontier"
    min_effort: EffortLevel = "high"


class ContextHintsPolicy(BaseModel):
    long_prompt_chars_threshold: int = Field(default=4000, gt=0)
    long_prompt_boost: float = Field(default=0.08, ge=0.0)
    very_long_prompt_chars_threshold: int = Field(default=12000, gt=0)
    very_long_prompt_boost: float = Field(default=0.15, ge=0.0)
    many_files_threshold: int = Field(default=5, gt=0)
    many_files_boost: float = Field(default=0.10, ge=0.0)
    high_turns_threshold: int = Field(default=10, gt=0)
    high_turns_boost: float = Field(default=0.06, ge=0.0)
    uses_tools_boost: float = Field(default=0.04, ge=0.0)


class TierThresholds(BaseModel):
    balanced: float = Field(default=0.35, ge=0.0, le=1.0)
    frontier: float = Field(default=0.68, ge=0.0, le=1.0)


class EffortThresholds(BaseModel):
    medium: float = Field(default=0.30, ge=0.0, le=1.0)
    high: float = Field(default=0.58, ge=0.0, le=1.0)
    max: float = Field(default=0.80, ge=0.0, le=1.0)


class PolicyConfig(BaseModel):
    tier_weights: dict[str, float]
    effort_weights: dict[str, float]
    tier_thresholds: TierThresholds = Field(default_factory=TierThresholds)
    effort_thresholds: EffortThresholds = Field(default_factory=EffortThresholds)
    critical_risk_override: CriticalRiskOverride = Field(default_factory=CriticalRiskOverride)
    budget_bias_offsets: dict[BudgetBias, BudgetBiasOffset]
    context_hints: ContextHintsPolicy = Field(default_factory=ContextHintsPolicy)


class EscalationConfig(BaseModel):
    confidence_threshold: float = Field(default=0.60, ge=0.0, le=1.0)
    low_confidence_tier_bump: int = Field(default=1, ge=0)
    low_confidence_effort_bump: int = Field(default=1, ge=0)
    engine_failure_tier: ModelTier = "frontier"
    engine_failure_effort: EffortLevel = "high"


def _default_tiers() -> list[ModelTier]:
    return ["fast", "balanced", "frontier"]


def _default_efforts() -> list[EffortLevel]:
    return ["low", "medium", "high", "max"]


class RoutingConfig(BaseModel):
    engine: EngineConfig = Field(default_factory=EngineConfig)
    tiers: list[ModelTier] = Field(default_factory=_default_tiers)
    efforts: list[EffortLevel] = Field(default_factory=_default_efforts)
    signals: dict[str, SignalConfig]
    truncation: TruncationConfig = Field(default_factory=TruncationConfig)
    policy: PolicyConfig
    escalation: EscalationConfig = Field(default_factory=EscalationConfig)
    profiles: dict[str, dict[ModelTier, str]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_required_signals(self) -> RoutingConfig:
        missing = [sig for sig in REQUIRED_SIGNALS if sig not in self.signals]
        if missing:
            raise ValueError(f"Missing required routing signals in config: {missing}")
        return self


def resolve_config_path(path: str | Path | None = None) -> Path:
    """Resolve routing.yaml path from explicit argument, env var, or defaults."""
    if path is not None:
        return Path(path)
    env_path = os.environ.get("ROUTING_CONFIG_PATH")
    if env_path:
        return Path(env_path)
    local_default = Path("config/routing.yaml")
    if local_default.is_file():
        return local_default
    return Path("/config/routing.yaml")


def load_routing_config(path: str | Path | None = None) -> RoutingConfig:
    """Load and validate the YAML routing configuration."""
    resolved = resolve_config_path(path)
    with resolved.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    if not isinstance(raw, dict):
        raise ValueError(f"Routing config at {resolved} must be a YAML mapping")
    return RoutingConfig.model_validate(raw)
