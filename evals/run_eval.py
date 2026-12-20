#!/usr/bin/env python3
"""Run the golden prompt evaluation suite against a live laya-engine instance.

Executes every case in ``evals/golden_prompts.yaml`` through ``laya_mcp``'s real
``LayaRouter.route_request`` path with zero mocks, prints a summary table (or JSON
report with ``--json``), and exits non-zero if any case fails.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, ValidationError

from laya_mcp import RoutingDecision, build_router
from laya_mcp.logging_utils import configure_logging
from laya_mcp.routing_api.models import BudgetBias, EffortLevel, ModelTier

DEFAULT_PROMPTS_PATH = Path(__file__).resolve().parent / "golden_prompts.yaml"
DEFAULT_CONFIG_PATH = Path("config/routing.yaml")
DEFAULT_ENGINE_URL = "http://localhost:8000"


class GoldenPromptCase(BaseModel):
    """Single golden evaluation case loaded from YAML."""

    id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    prompt: str = Field(min_length=1)
    budget_bias: BudgetBias = "balanced"
    context_hints: dict[str, Any] | None = None
    expected_tiers: list[ModelTier] = Field(min_length=1)
    expected_efforts: list[EffortLevel] = Field(min_length=1)


class GoldenPromptSuite(BaseModel):
    """Top-level golden prompt suite schema."""

    version: int = 1
    prompts: list[GoldenPromptCase] = Field(min_length=1)


@dataclass(frozen=True, slots=True)
class CaseResult:
    """Evaluation outcome for a single golden prompt."""

    case: GoldenPromptCase
    decision: RoutingDecision
    latency_ms: float
    tier_ok: bool
    effort_ok: bool
    engine_error: bool

    @property
    def passed(self) -> bool:
        return self.tier_ok and self.effort_ok and not self.engine_error

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.case.id,
            "description": self.case.description,
            "passed": self.passed,
            "tier": self.decision.tier,
            "expected_tiers": list(self.case.expected_tiers),
            "tier_ok": self.tier_ok,
            "effort": self.decision.effort,
            "expected_efforts": list(self.case.expected_efforts),
            "effort_ok": self.effort_ok,
            "confidence": self.decision.confidence,
            "signals": {name: sig.model_dump() for name, sig in self.decision.signals.items()},
            "truncated": self.decision.truncated,
            "escalation": self.decision.fallback_applied,
            "engine_error": self.engine_error,
            "notice": self.decision.notice,
            "latency_ms": round(self.latency_ms, 2),
        }


def load_suite(path: Path) -> GoldenPromptSuite:
    """Load and validate a golden prompts YAML file."""
    with path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)
    if not isinstance(raw, dict):
        raise ValueError(f"Expected mapping at root of {path}")
    suite = GoldenPromptSuite.model_validate(raw)
    seen: set[str] = set()
    for item in suite.prompts:
        if item.id in seen:
            raise ValueError(f"Duplicate golden prompt id: '{item.id}'")
        seen.add(item.id)
    return suite


async def run_suite(
    suite: GoldenPromptSuite,
    *,
    engine_url: str,
    config_path: Path,
    timeout_seconds: float,
) -> list[CaseResult]:
    """Execute all golden prompts sequentially against the live Decision Engine."""
    results: list[CaseResult] = []
    async with build_router(
        engine_url=engine_url,
        config_path=config_path,
        timeout_seconds=timeout_seconds,
    ) as router:
        for case in suite.prompts:
            started = time.perf_counter()
            decision = await router.route_request(
                prompt=case.prompt,
                budget_bias=case.budget_bias,
                context_hints=case.context_hints,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            engine_error = decision.fallback_applied and not decision.signals
            results.append(
                CaseResult(
                    case=case,
                    decision=decision,
                    latency_ms=elapsed_ms,
                    tier_ok=decision.tier in case.expected_tiers,
                    effort_ok=decision.effort in case.expected_efforts,
                    engine_error=engine_error,
                )
            )
    return results


def _format_signals(decision: RoutingDecision) -> str:
    if not decision.signals:
        return "-"
    order = (
        ("complexity", "cmp"),
        ("reasoning_depth", "rsn"),
        ("failure_risk", "rsk"),
        ("ambiguity", "amb"),
    )
    parts: list[str] = []
    for key, label in order:
        if key in decision.signals:
            parts.append(f"{label}={decision.signals[key].score:.2f}")
    for key, sig in decision.signals.items():
        if key not in {k for k, _ in order}:
            parts.append(f"{key}={sig.score:.2f}")
    return " ".join(parts)


def render_table(
    results: list[CaseResult],
    *,
    engine_url: str,
    config_path: Path,
    prompts_path: Path,
) -> str:
    """Format a human-readable ASCII summary table of evaluation results."""
    headers = (
        "STATUS",
        "ID",
        "TIER",
        "EFFORT",
        "CONF",
        "SIGNALS",
        "ESC",
        "LAT(ms)",
    )
    rows: list[tuple[str, ...]] = []
    for res in results:
        status = "PASS" if res.passed else "FAIL"
        esc = "ERR" if res.engine_error else ("yes" if res.decision.fallback_applied else "no")
        rows.append(
            (
                status,
                res.case.id,
                res.decision.tier,
                res.decision.effort,
                f"{res.decision.confidence:.2f}",
                _format_signals(res.decision),
                esc,
                f"{res.latency_ms:.1f}",
            )
        )

    widths = [
        max(len(headers[col]), *(len(row[col]) for row in rows)) for col in range(len(headers))
    ]

    def fmt_row(cells: tuple[str, ...]) -> str:
        formatted: list[str] = []
        for idx, cell in enumerate(cells):
            if idx in (4, 7):
                formatted.append(cell.rjust(widths[idx]))
            else:
                formatted.append(cell.ljust(widths[idx]))
        return "  ".join(formatted)

    lines: list[str] = [
        f"Engine:  {engine_url}",
        f"Config:  {config_path}",
        f"Prompts: {prompts_path} ({len(results)} cases)",
        "",
        fmt_row(headers),
        "  ".join("-" * w for w in widths),
    ]
    lines.extend(fmt_row(row) for row in rows)

    passed_count = sum(1 for r in results if r.passed)
    failed_count = len(results) - passed_count
    avg_latency = sum(r.latency_ms for r in results) / len(results) if results else 0.0
    lines.append("")
    lines.append(
        f"Summary: {passed_count}/{len(results)} passed, "
        f"{failed_count} failed, avg latency {avg_latency:.1f} ms"
    )

    failures = [r for r in results if not r.passed]
    if failures:
        lines.append("")
        lines.append("Failures:")
        for res in failures:
            reasons: list[str] = []
            if res.engine_error:
                reasons.append("Decision Engine error/unreachable")
            if not res.tier_ok:
                reasons.append(f"tier={res.decision.tier} not in {res.case.expected_tiers}")
            if not res.effort_ok:
                reasons.append(f"effort={res.decision.effort} not in {res.case.expected_efforts}")
            detail = "; ".join(reasons)
            if res.decision.notice:
                detail = f"{detail} | notice: {res.decision.notice}"
            lines.append(f"  - {res.case.id}: {detail}")

    return "\n".join(lines)


def build_json_report(
    results: list[CaseResult],
    *,
    engine_url: str,
    config_path: Path,
    prompts_path: Path,
) -> dict[str, Any]:
    """Build structured JSON report payload."""
    passed_count = sum(1 for r in results if r.passed)
    avg_latency = sum(r.latency_ms for r in results) / len(results) if results else 0.0
    return {
        "engine_url": engine_url,
        "config_path": str(config_path),
        "prompts_path": str(prompts_path),
        "total": len(results),
        "passed": passed_count,
        "failed": len(results) - passed_count,
        "avg_latency_ms": round(avg_latency, 2),
        "results": [r.to_dict() for r in results],
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Evaluate Laya routing policy against a live laya-engine using golden prompts."
        )
    )
    parser.add_argument(
        "--engine-url",
        default=os.environ.get("LAYA_ENGINE_URL", DEFAULT_ENGINE_URL),
        help=f"Base URL of the live laya-engine service (default: {DEFAULT_ENGINE_URL}).",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(os.environ.get("ROUTING_CONFIG_PATH", str(DEFAULT_CONFIG_PATH))),
        help=f"Path to routing.yaml configuration (default: {DEFAULT_CONFIG_PATH}).",
    )
    parser.add_argument(
        "--prompts",
        type=Path,
        default=DEFAULT_PROMPTS_PATH,
        help=f"Path to golden prompts YAML file (default: {DEFAULT_PROMPTS_PATH}).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=float(os.environ.get("LAYA_ENGINE_TIMEOUT_SECONDS", "10.0")),
        help="Per-request HTTP timeout in seconds (default: 10.0).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON results to stdout.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    configure_logging("WARNING")
    args = parse_args(argv)

    try:
        suite = load_suite(args.prompts)
    except (OSError, ValueError, ValidationError, yaml.YAMLError) as exc:
        print(f"Error loading golden prompts from {args.prompts}: {exc}", file=sys.stderr)
        return 2

    results = asyncio.run(
        run_suite(
            suite,
            engine_url=args.engine_url,
            config_path=args.config,
            timeout_seconds=args.timeout,
        )
    )

    if args.json_output:
        report = build_json_report(
            results,
            engine_url=args.engine_url,
            config_path=args.config,
            prompts_path=args.prompts,
        )
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(
            render_table(
                results,
                engine_url=args.engine_url,
                config_path=args.config,
                prompts_path=args.prompts,
            )
        )

    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
