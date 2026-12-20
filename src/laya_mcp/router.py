"""Core LayaRouter implementing Routing Policy, truncation, and Escalation."""

from __future__ import annotations

import logging
from pathlib import Path
from types import TracebackType
from typing import Any

from laya_mcp.config import RoutingConfig, load_routing_config
from laya_mcp.engine_client import DecisionEngineClient
from laya_mcp.models import (
    BudgetBias,
    ContextHints,
    EffortLevel,
    EngineHealth,
    ModelTier,
    RoutingConfigSummary,
    RoutingDecision,
    SignalEvaluation,
)

logger = logging.getLogger("laya_mcp.router")


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


class LayaRouter:
    """Stateless router coordinating Decision Engine calls and deterministic policy."""

    def __init__(
        self,
        config: RoutingConfig,
        engine_client: DecisionEngineClient,
    ) -> None:
        self._config = config
        self._engine = engine_client

    @classmethod
    def from_url(
        cls,
        engine_url: str = "http://localhost:8000",
        *,
        config_path: str | Path | None = None,
        timeout_seconds: float = 10.0,
    ) -> LayaRouter:
        """Create a LayaRouter connected to a live Decision Engine URL."""
        config = load_routing_config(config_path)
        client = DecisionEngineClient(base_url=engine_url, timeout_seconds=timeout_seconds)
        return cls(config=config, engine_client=client)

    async def __aenter__(self) -> LayaRouter:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._engine.aclose()

    def get_routing_config(self) -> RoutingConfigSummary:
        return RoutingConfigSummary(
            engine_model=self._config.engine.model,
            tiers=list(self._config.tiers),
            efforts=list(self._config.efforts),
            signals={name: sig.model_dump() for name, sig in self._config.signals.items()},
            policy=self._config.policy.model_dump(),
            truncation=self._config.truncation.model_dump(),
            escalation=self._config.escalation.model_dump(),
            profiles={
                profile_name: {str(k): v for k, v in mapping.items()}
                for profile_name, mapping in self._config.profiles.items()
            },
        )

    def _truncate_prompt(self, prompt: str) -> tuple[str, bool, int]:
        original_length = len(prompt)
        trunc = self._config.truncation
        if original_length <= trunc.max_chars:
            return prompt, False, original_length
        head = prompt[: trunc.head_chars]
        tail = prompt[-trunc.tail_chars :]
        return f"{head}{trunc.marker}{tail}", True, original_length

    def _build_signal_questions(self) -> dict[str, dict[str, Any]]:
        return {
            name: {
                "type": sig.type,
                "instructions": sig.instructions,
                "criteria": sig.criteria,
            }
            for name, sig in self._config.signals.items()
        }

    def _parse_signals(self, engine_response: dict[str, Any]) -> dict[str, SignalEvaluation]:
        answers = engine_response.get("answers")
        if not isinstance(answers, dict):
            raise ValueError("Decision Engine response missing 'answers' object")

        evaluated: dict[str, SignalEvaluation] = {}
        for name, sig_cfg in self._config.signals.items():
            raw_answer = answers.get(name)
            if not isinstance(raw_answer, dict):
                raise ValueError(f"Decision Engine response missing answer for signal '{name}'")
            if "score" not in raw_answer:
                raise ValueError(f"Decision Engine answer for '{name}' missing numeric 'score'")

            raw_score = float(raw_answer["score"])
            max_level = (
                float(max(len(sig_cfg.criteria) - 1, 1))
                if isinstance(sig_cfg.criteria, list)
                else 1.0
            )
            normalized = _clamp(raw_score / max_level)

            raw_conf = raw_answer.get("confidence")
            if raw_conf is None:
                action = raw_answer.get("action")
                if isinstance(action, dict) and "act_probability" in action:
                    raw_conf = action["act_probability"]
                else:
                    raw_conf = 0.0
            confidence = _clamp(float(raw_conf))

            evaluated[name] = SignalEvaluation(
                score=round(normalized, 4),
                raw_score=round(raw_score, 4),
                confidence=round(confidence, 4),
            )
        return evaluated

    def _context_hint_boost(
        self,
        original_length: int,
        hints: ContextHints | None,
    ) -> float:
        cfg = self._config.policy.context_hints
        boost = 0.0
        if original_length >= cfg.very_long_prompt_chars_threshold:
            boost += cfg.very_long_prompt_boost
        elif original_length >= cfg.long_prompt_chars_threshold:
            boost += cfg.long_prompt_boost

        if hints is not None:
            if hints.file_count is not None and hints.file_count >= cfg.many_files_threshold:
                boost += cfg.many_files_boost
            if (
                hints.conversation_turns is not None
                and hints.conversation_turns >= cfg.high_turns_threshold
            ):
                boost += cfg.high_turns_boost
            if hints.uses_tools:
                boost += cfg.uses_tools_boost
        return boost

    def _select_tier(self, score: float) -> ModelTier:
        thresholds = self._config.policy.tier_thresholds
        if score >= thresholds.frontier:
            return "frontier"
        if score >= thresholds.balanced:
            return "balanced"
        return "fast"

    def _select_effort(self, score: float) -> EffortLevel:
        thresholds = self._config.policy.effort_thresholds
        if score >= thresholds.max:
            return "max"
        if score >= thresholds.high:
            return "high"
        if score >= thresholds.medium:
            return "medium"
        return "low"

    def _bump_tier(self, tier: ModelTier, steps: int) -> ModelTier:
        tiers = self._config.tiers
        idx = tiers.index(tier)
        return tiers[min(idx + steps, len(tiers) - 1)]

    def _bump_effort(self, effort: EffortLevel, steps: int) -> EffortLevel:
        efforts = self._config.efforts
        idx = efforts.index(effort)
        return efforts[min(idx + steps, len(efforts) - 1)]

    def _max_tier(self, a: ModelTier, b: ModelTier) -> ModelTier:
        tiers = self._config.tiers
        return a if tiers.index(a) >= tiers.index(b) else b

    def _max_effort(self, a: EffortLevel, b: EffortLevel) -> EffortLevel:
        efforts = self._config.efforts
        return a if efforts.index(a) >= efforts.index(b) else b

    def _resolve_model_id(
        self,
        tier: ModelTier,
        model_catalog: dict[str, str] | None,
        profile: str | None,
    ) -> str | None:
        if model_catalog is not None:
            resolved = model_catalog.get(tier)
            return str(resolved) if resolved is not None else None
        if profile is not None:
            profile_map = self._config.profiles.get(profile)
            if profile_map is None:
                logger.warning(
                    "Unknown Model Catalog profile requested; returning null model_id",
                    extra={"event": "unknown_profile", "profile": profile, "tier": tier},
                )
                return None
            resolved = profile_map.get(tier)
            return str(resolved) if resolved is not None else None
        return None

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
        parsed_hints: ContextHints | None = None
        if isinstance(context_hints, ContextHints):
            parsed_hints = context_hints
        elif isinstance(context_hints, dict):
            parsed_hints = ContextHints.model_validate(context_hints)

        eval_prompt, truncated, original_length = self._truncate_prompt(prompt)
        questions = self._build_signal_questions()

        try:
            raw_response = await self._engine.decide(
                state=eval_prompt,
                questions=questions,
                model=self._config.engine.model,
            )
            signals = self._parse_signals(raw_response)
        except Exception as exc:
            esc = self._config.escalation
            tier = esc.engine_failure_tier
            effort = esc.engine_failure_effort
            model_id = self._resolve_model_id(tier, model_catalog, profile)
            notice = (
                f"Escalation applied due to Decision Engine error ({type(exc).__name__}: {exc}); "
                f"routed safely to tier={tier}, effort={effort}."
            )
            logger.warning(
                notice,
                extra={
                    "event": "escalation",
                    "reason": "engine_failure",
                    "error_type": type(exc).__name__,
                    "tier": tier,
                    "effort": effort,
                    "truncated": truncated,
                },
            )
            return RoutingDecision(
                tier=tier,
                model_id=model_id,
                effort=effort,
                confidence=0.0,
                signals={},
                truncated=truncated,
                fallback_applied=True,
                notice=notice,
            )

        policy = self._config.policy
        tier_score = sum(
            signals[name].score * weight
            for name, weight in policy.tier_weights.items()
            if name in signals
        )
        effort_score = sum(
            signals[name].score * weight
            for name, weight in policy.effort_weights.items()
            if name in signals
        )

        hint_boost = self._context_hint_boost(original_length, parsed_hints)
        bias_offset = policy.budget_bias_offsets[budget_bias]

        adjusted_tier_score = _clamp(tier_score + hint_boost + bias_offset.tier_offset)
        adjusted_effort_score = _clamp(effort_score + hint_boost + bias_offset.effort_offset)

        tier = self._select_tier(adjusted_tier_score)
        effort = self._select_effort(adjusted_effort_score)

        # Critical failure risk override
        risk_override = policy.critical_risk_override
        if signals["failure_risk"].score >= risk_override.failure_risk_min:
            tier = self._max_tier(tier, risk_override.min_tier)
            effort = self._max_effort(effort, risk_override.min_effort)

        # Conservative calibrated confidence across all signals
        confidence = round(min(sig.confidence for sig in signals.values()), 4)

        fallback_applied = False
        escalation_notice: str | None = None
        esc = self._config.escalation
        if confidence < esc.confidence_threshold:
            original_tier = tier
            original_effort = effort
            tier = self._bump_tier(tier, esc.low_confidence_tier_bump)
            effort = self._bump_effort(effort, esc.low_confidence_effort_bump)
            fallback_applied = True
            escalation_notice = (
                f"Escalation applied due to low signal confidence "
                f"({confidence:.2f} < {esc.confidence_threshold:.2f}); "
                f"upgraded from ({original_tier}, {original_effort}) to ({tier}, {effort})."
            )
            logger.warning(
                escalation_notice,
                extra={
                    "event": "escalation",
                    "reason": "low_confidence",
                    "confidence": confidence,
                    "threshold": esc.confidence_threshold,
                    "original_tier": original_tier,
                    "original_effort": original_effort,
                    "tier": tier,
                    "effort": effort,
                    "truncated": truncated,
                },
            )

        model_id = self._resolve_model_id(tier, model_catalog, profile)
        return RoutingDecision(
            tier=tier,
            model_id=model_id,
            effort=effort,
            confidence=confidence,
            signals=signals,
            truncated=truncated,
            fallback_applied=fallback_applied,
            notice=escalation_notice,
        )

    async def laya_decide(
        self,
        state: Any,
        questions: dict[str, Any],
        *,
        model: str | None = None,
    ) -> dict[str, Any]:
        target_model = model if model is not None else self._config.engine.model
        return await self._engine.decide(state=state, questions=questions, model=target_model)

    async def laya_health(self) -> EngineHealth:
        return await self._engine.health()


async def route_request_live(
    prompt: str,
    *,
    engine_url: str = "http://localhost:8000",
    config_path: str | Path | None = None,
    model_catalog: dict[str, str] | None = None,
    profile: str | None = None,
    budget_bias: BudgetBias = "balanced",
    context_hints: dict[str, Any] | ContextHints | None = None,
    timeout_seconds: float = 10.0,
) -> RoutingDecision:
    """Convenience entrypoint for evaluating a single Routing Request against a live engine URL."""
    async with LayaRouter.from_url(
        engine_url=engine_url,
        config_path=config_path,
        timeout_seconds=timeout_seconds,
    ) as router:
        return await router.route_request(
            prompt,
            model_catalog=model_catalog,
            profile=profile,
            budget_bias=budget_bias,
            context_hints=context_hints,
        )
