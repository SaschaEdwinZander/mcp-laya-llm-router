"""Component tests driving the laya-mcp server through its public MCP tool surface.

All tests inject a mock Decision Engine at the single pre-agreed HTTP boundary
(httpx.MockTransport).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp.types import CallToolResult, TextContent

from laya_mcp.config_impl.yaml_config_loader_impl import load_routing_config
from laya_mcp.engine_impl.http_decision_engine_impl import HttpDecisionEngine
from laya_mcp.mcp_impl.mcp_server_impl import create_mcp_server
from laya_mcp.routing_impl.laya_router_impl import LayaRouter

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "routing.yaml"


def _parse_tool_result(result: Any) -> dict[str, Any]:
    assert isinstance(result, CallToolResult)
    assert not result.is_error, f"Tool returned error: {result.content}"
    if result.structured_content is not None:
        return dict(result.structured_content)
    text_blocks = [c for c in result.content if isinstance(c, TextContent)]
    assert text_blocks, "Expected TextContent in CallToolResult"
    return dict(json.loads(text_blocks[0].text))


async def test_get_routing_config_exposes_policy_signals_and_profiles() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected HTTP call: {request.method} {request.url}")

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    router = LayaRouter(config=config, engine_client=client)
    server = create_mcp_server(router)

    try:
        raw = await server.call_tool("get_routing_config", {})
        data = _parse_tool_result(raw)

        assert data["engine_model"] == "multilingual"
        assert data["tiers"] == ["fast", "balanced", "frontier"]
        assert data["efforts"] == ["low", "medium", "high", "max"]
        assert set(data["signals"].keys()) == {
            "complexity",
            "reasoning_depth",
            "failure_risk",
            "ambiguity",
        }
        assert data["policy"]["tier_thresholds"] == {"balanced": 0.47, "frontier": 0.62}
        assert data["policy"]["effort_thresholds"] == {
            "medium": 0.465,
            "high": 0.55,
            "max": 0.75,
        }
        assert set(data["policy"]["tier_weights"].keys()) == {
            "complexity",
            "reasoning_depth",
            "failure_risk",
            "ambiguity",
        }
        assert data["policy"]["critical_risk_override"]["min_tier"] == "frontier"
        assert set(data["policy"]["budget_bias_offsets"].keys()) == {
            "cost",
            "balanced",
            "quality",
        }
        assert "long_prompt_chars_threshold" in data["policy"]["context_hints"]
        assert data["escalation"]["confidence_threshold"] == pytest.approx(0.20)
        assert data["escalation"]["engine_failure_tier"] == "frontier"
        assert data["escalation"]["engine_failure_effort"] == "high"
        assert {"anthropic", "openai", "gemini"}.issubset(data["profiles"].keys())
        assert data["profiles"]["anthropic"]["fast"] == config.profiles["anthropic"]["fast"]
    finally:
        await client.aclose()


async def test_laya_health_reports_ready_engine_and_latency() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/health"
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "loaded": ["multilingual"],
                "device": "cpu",
            },
        )

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    server = create_mcp_server(LayaRouter(config=config, engine_client=client))

    try:
        data = _parse_tool_result(await server.call_tool("laya_health", {}))
        assert data["ready"] is True
        assert data["status"] == "ok"
        assert data["loaded_models"] == ["multilingual"]
        assert data["device"] == "cpu"
        assert data["latency_ms"] >= 0.0
        assert data["error"] is None
    finally:
        await client.aclose()


async def test_laya_health_reports_unready_when_engine_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    server = create_mcp_server(LayaRouter(config=config, engine_client=client))

    try:
        data = _parse_tool_result(await server.call_tool("laya_health", {}))
        assert data["ready"] is False
        assert data["status"] == "unreachable"
        assert data["loaded_models"] == []
        assert data["error"]
    finally:
        await client.aclose()


async def test_laya_decide_proxies_raw_typed_questions_in_single_pass() -> None:
    captured_requests: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/v1/systemone"
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append(body)
        return httpx.Response(
            200,
            json={
                "model": "multilingual",
                "answers": {
                    "category": {
                        "choice": "security",
                        "probabilities": {"security": 0.94, "docs": 0.06},
                        "confidence": 0.91,
                    },
                    "needs_review": {
                        "noul": 0.96,
                        "confidence": 0.93,
                    },
                },
            },
        )

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    server = create_mcp_server(LayaRouter(config=config, engine_client=client))

    questions = {
        "category": {
            "type": "choice",
            "instructions": "Classify the PR",
            "criteria": {"security": "Auth/crypto", "docs": "Documentation"},
        },
        "needs_review": {
            "type": "noul",
            "instructions": "Does this require security review?",
            "criteria": {"true": "Yes", "false": "No"},
        },
    }

    try:
        data = _parse_tool_result(
            await server.call_tool(
                "laya_decide",
                {"state": "Rotate JWT signing secret", "questions": questions},
            )
        )
        assert len(captured_requests) == 1
        assert captured_requests[0]["model"] == "multilingual"
        assert captured_requests[0]["state"] == "Rotate JWT signing secret"
        assert captured_requests[0]["questions"] == questions
        assert data["answers"]["category"]["choice"] == "security"
        assert data["answers"]["needs_review"]["noul"] == pytest.approx(0.96)
    finally:
        await client.aclose()


def _mock_engine_response(
    *,
    complexity: tuple[float, float],
    reasoning_depth: tuple[float, float],
    failure_risk: tuple[float, float],
    ambiguity: tuple[float, float],
) -> dict[str, Any]:
    """Build a realistic laya-serve /v1/systemone response for the 4 routing signals.

    Each tuple is (raw_score_on_0_to_3_scale, confidence).
    """
    return {
        "model": "multilingual",
        "answers": {
            "complexity": {"score": complexity[0], "confidence": complexity[1]},
            "reasoning_depth": {"score": reasoning_depth[0], "confidence": reasoning_depth[1]},
            "failure_risk": {"score": failure_risk[0], "confidence": failure_risk[1]},
            "ambiguity": {"score": ambiguity[0], "confidence": ambiguity[1]},
        },
        "usage": {"input_tokens": 120, "output_tokens": 0},
    }


async def test_route_request_trivial_task_single_pass_no_catalog() -> None:
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/v1/systemone"
        body = json.loads(request.content.decode("utf-8"))
        captured.append(body)
        return httpx.Response(
            200,
            json=_mock_engine_response(
                complexity=(0.3, 0.92),
                reasoning_depth=(0.2, 0.90),
                failure_risk=(0.1, 0.95),
                ambiguity=(0.1, 0.91),
            ),
        )

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    server = create_mcp_server(LayaRouter(config=config, engine_client=client))

    try:
        data = _parse_tool_result(
            await server.call_tool("route_request", {"prompt": "Fix typo in README: teh -> the"})
        )
        assert len(captured) == 1
        assert captured[0]["model"] == "multilingual"
        assert set(captured[0]["questions"].keys()) == {
            "complexity",
            "reasoning_depth",
            "failure_risk",
            "ambiguity",
        }
        assert data["tier"] == "fast"
        assert data["effort"] == "low"
        assert data["model_id"] is None
        assert data["truncated"] is False
        assert data["fallback_applied"] is False
        assert data["notice"] is None
        assert data["confidence"] == pytest.approx(0.90)
        assert set(data["signals"].keys()) == {
            "complexity",
            "reasoning_depth",
            "failure_risk",
            "ambiguity",
        }
    finally:
        await client.aclose()


async def test_route_request_resolves_caller_catalog_profile_and_missing_tier() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_mock_engine_response(
                complexity=(1.7, 0.88),
                reasoning_depth=(1.6, 0.85),
                failure_risk=(1.3, 0.87),
                ambiguity=(1.2, 0.86),
            ),
        )

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    server = create_mcp_server(LayaRouter(config=config, engine_client=client))

    try:
        # Caller-supplied Model Catalog takes precedence over profile
        with_catalog = _parse_tool_result(
            await server.call_tool(
                "route_request",
                {
                    "prompt": "Implement pagination for /users endpoint",
                    "profile": "anthropic",
                    "model_catalog": {
                        "fast": "custom-fast",
                        "balanced": "custom-balanced",
                        "frontier": "custom-frontier",
                    },
                },
            )
        )
        assert with_catalog["tier"] == "balanced"
        assert with_catalog["effort"] == "medium"
        assert with_catalog["model_id"] == "custom-balanced"

        # Named profile from YAML
        with_profile = _parse_tool_result(
            await server.call_tool(
                "route_request",
                {
                    "prompt": "Implement pagination for /users endpoint",
                    "profile": "anthropic",
                },
            )
        )
        assert with_profile["tier"] == "balanced"
        assert with_profile["model_id"] == config.profiles["anthropic"]["balanced"]

        # Partial catalog missing the selected tier returns model_id=None
        with_partial = _parse_tool_result(
            await server.call_tool(
                "route_request",
                {
                    "prompt": "Implement pagination for /users endpoint",
                    "model_catalog": {"fast": "only-fast"},
                },
            )
        )
        assert with_partial["tier"] == "balanced"
        assert with_partial["model_id"] is None
    finally:
        await client.aclose()


async def test_route_request_budget_bias_and_context_hints_shift_decision() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        # Borderline score around 0.57 (below frontier=0.62, above balanced=0.47;
        # quality +0.10 -> 0.67 frontier, cost -0.10 -> 0.473 medium effort)
        return httpx.Response(
            200,
            json=_mock_engine_response(
                complexity=(1.8, 0.88),
                reasoning_depth=(1.8, 0.88),
                failure_risk=(1.4, 0.88),  # 0.467 < 0.50 critical_risk_override
                ambiguity=(1.8, 0.88),
            ),
        )

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    server = create_mcp_server(LayaRouter(config=config, engine_client=client))

    try:
        balanced = _parse_tool_result(
            await server.call_tool(
                "route_request",
                {"prompt": "Refactor order state machine", "budget_bias": "balanced"},
            )
        )
        quality = _parse_tool_result(
            await server.call_tool(
                "route_request",
                {"prompt": "Refactor order state machine", "budget_bias": "quality"},
            )
        )
        cost = _parse_tool_result(
            await server.call_tool(
                "route_request",
                {"prompt": "Refactor order state machine", "budget_bias": "cost"},
            )
        )
        with_hints = _parse_tool_result(
            await server.call_tool(
                "route_request",
                {
                    "prompt": "Refactor order state machine",
                    "budget_bias": "balanced",
                    "context_hints": {
                        "file_count": 12,
                        "conversation_turns": 15,
                        "uses_tools": True,
                    },
                },
            )
        )

        assert balanced["tier"] == "balanced"
        assert quality["tier"] == "frontier"
        assert cost["effort"] == "medium"
        assert with_hints["tier"] == "frontier"
    finally:
        await client.aclose()


async def test_route_request_critical_failure_risk_forces_frontier_and_high_effort() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_mock_engine_response(
                complexity=(0.6, 0.90),
                reasoning_depth=(0.6, 0.90),
                failure_risk=(2.7, 0.92),  # 0.90 normalized >= 0.80
                ambiguity=(0.3, 0.90),
            ),
        )

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    server = create_mcp_server(LayaRouter(config=config, engine_client=client))

    try:
        data = _parse_tool_result(
            await server.call_tool(
                "route_request",
                {"prompt": "Patch JWT signature verification bypass in auth middleware"},
            )
        )
        assert data["tier"] == "frontier"
        assert data["effort"] in ("high", "max")
        assert data["fallback_applied"] is False
    finally:
        await client.aclose()


async def test_route_request_truncates_long_prompt_head_and_tail_and_boosts_policy() -> None:
    captured_states: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_states.append(body["state"])
        # Borderline low-moderate signals (~0.35) that alone would be fast/low,
        # but with very_long_prompt_boost (+0.15) cross balanced/medium thresholds (0.50).
        return httpx.Response(
            200,
            json=_mock_engine_response(
                complexity=(1.05, 0.90),
                reasoning_depth=(1.05, 0.90),
                failure_risk=(1.05, 0.90),
                ambiguity=(1.05, 0.90),
            ),
        )

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    server = create_mcp_server(LayaRouter(config=config, engine_client=client))

    long_prompt = "HEAD_CONTEXT_START " + ("x" * 13000) + " CRITICAL_TAIL_INSTRUCTION"
    try:
        data = _parse_tool_result(await server.call_tool("route_request", {"prompt": long_prompt}))
        assert data["truncated"] is True
        assert len(captured_states) == 1
        sent = captured_states[0]
        assert sent.startswith("HEAD_CONTEXT_START ")
        assert sent.endswith(" CRITICAL_TAIL_INSTRUCTION")
        assert "[... TRUNCATED ...]" in sent
        assert len(sent) <= config.truncation.max_chars
        assert len(sent) < len(long_prompt)
        # Original length (13,045 chars >= 12,000) boosts score from 0.25 to 0.40 -> balanced/medium
        assert data["tier"] == "balanced"
        assert data["effort"] == "medium"

        # Boundary check: 6,001-char prompt must also shrink to <= max_chars (6,000)
        boundary_prompt = "a" * (config.truncation.max_chars + 1)
        boundary_data = _parse_tool_result(
            await server.call_tool("route_request", {"prompt": boundary_prompt})
        )
        assert boundary_data["truncated"] is True
        assert len(captured_states[1]) <= config.truncation.max_chars
    finally:
        await client.aclose()


async def test_route_request_low_confidence_escalation_upgrades_and_logs_json_to_stderr(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from laya_mcp.logging_utils import configure_logging

    configure_logging("WARNING")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_mock_engine_response(
                complexity=(0.3, 0.85),
                reasoning_depth=(0.3, 0.14),  # below 0.20 threshold
                failure_risk=(0.2, 0.88),
                ambiguity=(0.3, 0.80),
            ),
        )

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    server = create_mcp_server(LayaRouter(config=config, engine_client=client))

    try:
        data = _parse_tool_result(
            await server.call_tool("route_request", {"prompt": "Make it faster somehow"})
        )
        # Base decision would be (fast, low); bumped by (+1, +1) -> (balanced, medium)
        assert data["tier"] == "balanced"
        assert data["effort"] == "medium"
        assert data["confidence"] == pytest.approx(0.14)
        assert data["fallback_applied"] is True
        assert data["notice"] is not None
        assert "0.14" in data["notice"]

        captured = capsys.readouterr()
        assert captured.out == ""
        log_lines = [line for line in captured.err.splitlines() if line.strip()]
        assert log_lines, "Expected structured JSON warning log on stderr"
        parsed = json.loads(log_lines[-1])
        assert parsed["level"] == "WARNING"
        assert parsed["event"] == "escalation"
        assert parsed["reason"] == "low_confidence"
    finally:
        await client.aclose()


async def test_route_request_engine_failure_escalation_returns_failsafe_and_logs_stderr(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from laya_mcp.logging_utils import configure_logging

    configure_logging("WARNING")

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Engine timed out", request=request)

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    server = create_mcp_server(LayaRouter(config=config, engine_client=client))

    try:
        data = _parse_tool_result(
            await server.call_tool(
                "route_request",
                {
                    "prompt": "Diagnose intermittent deadlock in worker pool",
                    "profile": "anthropic",
                },
            )
        )
        assert data["tier"] == "frontier"
        assert data["effort"] == "high"
        assert data["model_id"] == config.profiles["anthropic"]["frontier"]
        assert data["confidence"] == 0.0
        assert data["signals"] == {}
        assert data["fallback_applied"] is True
        assert data["notice"] is not None
        assert "ReadTimeout" in data["notice"]

        captured = capsys.readouterr()
        assert captured.out == ""
        log_lines = [line for line in captured.err.splitlines() if line.strip()]
        assert log_lines, "Expected structured JSON warning log on stderr"
        parsed = json.loads(log_lines[-1])
        assert parsed["level"] == "WARNING"
        assert parsed["event"] == "escalation"
        assert parsed["reason"] == "engine_failure"
    finally:
        await client.aclose()


async def test_route_request_low_confidence_escalation_clamps_at_frontier_max() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_mock_engine_response(
                complexity=(2.9, 0.15),
                reasoning_depth=(2.9, 0.12),
                failure_risk=(2.8, 0.18),
                ambiguity=(2.7, 0.16),
            ),
        )

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    server = create_mcp_server(LayaRouter(config=config, engine_client=client))

    try:
        data = _parse_tool_result(
            await server.call_tool(
                "route_request",
                {"prompt": "Design a zero-downtime distributed Raft consensus migration"},
            )
        )
        assert data["tier"] == "frontier"
        assert data["effort"] == "max"
        assert data["fallback_applied"] is True
        assert data["notice"] is not None
    finally:
        await client.aclose()
