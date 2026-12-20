"""Additional edge-case, config validation, engine contract, and CLI entrypoint tests."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import httpx
import pytest

from laya_mcp import LayaRouter, build_router, route_request_live
from laya_mcp.app import main
from laya_mcp.config_api.routing_config import RoutingConfig, TruncationConfig
from laya_mcp.config_impl.yaml_config_loader_impl import load_routing_config, resolve_config_path
from laya_mcp.engine_impl.http_decision_engine_impl import HttpDecisionEngine
from laya_mcp.logging_utils import JsonStderrFormatter, configure_logging
from laya_mcp.mcp_impl.mcp_server_impl import _uvicorn_stderr_log_config, create_mcp_server
from laya_mcp.routing_api.models import ContextHints

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "routing.yaml"


def _parse_tool_result(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        return dict(structured)
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        return dict(result[1])
    if isinstance(result, dict):
        return result
    raise AssertionError(f"Unexpected tool result shape: {result!r}")


# --- Config resolution & validation ---


def test_resolve_config_path_uses_env_var_and_fallbacks(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    custom = tmp_path / "custom.yaml"
    monkeypatch.setenv("ROUTING_CONFIG_PATH", str(custom))
    assert resolve_config_path() == custom

    monkeypatch.delenv("ROUTING_CONFIG_PATH", raising=False)
    monkeypatch.chdir(tmp_path)
    assert resolve_config_path() == Path("/config/routing.yaml")

    local_cfg = tmp_path / "config" / "routing.yaml"
    local_cfg.parent.mkdir(parents=True)
    local_cfg.write_text("{}", encoding="utf-8")
    assert resolve_config_path() == Path("config/routing.yaml")


def test_load_routing_config_rejects_non_mapping_yaml(tmp_path: Path) -> None:
    bad_file = tmp_path / "bad.yaml"
    bad_file.write_text("- not-a-mapping\n", encoding="utf-8")
    with pytest.raises(ValueError, match="must be a YAML mapping"):
        load_routing_config(bad_file)


def test_truncation_config_rejects_slices_exceeding_max_chars() -> None:
    with pytest.raises(ValueError, match="must be <= max_chars"):
        TruncationConfig(max_chars=100, head_chars=60, tail_chars=40, marker="...")


def test_routing_config_rejects_missing_required_signals_and_uses_default_tiers_efforts() -> None:
    cfg = load_routing_config(CONFIG_PATH)
    raw = cfg.model_dump()
    raw.pop("tiers")
    raw.pop("efforts")
    rebuilt = RoutingConfig.model_validate(raw)
    assert rebuilt.tiers == ["fast", "balanced", "frontier"]
    assert rebuilt.efforts == ["low", "medium", "high", "max"]

    raw_missing = cfg.model_dump()
    raw_missing["signals"].pop("ambiguity")
    with pytest.raises(ValueError, match="Missing required routing signals"):
        RoutingConfig.model_validate(raw_missing)


# --- Engine client contract edge cases ---


async def test_engine_client_decide_without_model_and_non_dict_payload() -> None:
    captured_payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/systemone":
            body = json.loads(request.content.decode("utf-8"))
            captured_payloads.append(body)
            if body["state"] == "bad-json":
                return httpx.Response(200, json=["unexpected-list"])
            return httpx.Response(200, json={"answers": {}})
        return httpx.Response(200, json=["not-a-dict"])

    external_http = httpx.AsyncClient(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        http_client=external_http,
    )
    try:
        res = await client.decide("hello", {"q": {"type": "noul", "instructions": "ok?"}})
        assert res == {"answers": {}}
        assert "model" not in captured_payloads[0]

        with pytest.raises(ValueError, match="non-object JSON"):
            await client.decide("bad-json", {"q": {"type": "noul", "instructions": "ok?"}})

        health = await client.health()
        assert health.ready is False
        assert health.status == "error"
        assert health.error is not None

        # Externally supplied http_client must not be closed by client.aclose()
        await client.aclose()
        assert external_http.is_closed is False
    finally:
        await external_http.aclose()


# --- Router signal parsing, context hints, unknown profile, and from_url ---


@pytest.mark.parametrize(
    ("bad_body", "expected_error"),
    [
        ({"no_answers": True}, "missing 'answers'"),
        (
            {"answers": {"complexity": {"score": 1.0, "confidence": 0.9}}},
            "missing answer for signal",
        ),
        (
            {
                "answers": {
                    "complexity": {"confidence": 0.9},
                    "reasoning_depth": {"score": 1.0, "confidence": 0.9},
                    "failure_risk": {"score": 1.0, "confidence": 0.9},
                    "ambiguity": {"score": 1.0, "confidence": 0.9},
                }
            },
            "missing numeric 'score'",
        ),
    ],
)
async def test_route_request_escalates_on_malformed_engine_answers(
    bad_body: dict[str, Any],
    expected_error: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=bad_body)

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    server = create_mcp_server(LayaRouter(config=config, engine_client=client))

    try:
        data = _parse_tool_result(await server.call_tool("route_request", {"prompt": "test"}))
        assert data["fallback_applied"] is True
        assert data["tier"] == "frontier"
        assert data["effort"] == "high"
        assert data["notice"] is not None
        assert expected_error in data["notice"]
    finally:
        await client.aclose()


async def test_route_request_handles_act_probability_missing_confidence_context_hints_and_unknown_profile(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("WARNING")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "multilingual",
                "answers": {
                    # Confidence via action.act_probability fallback
                    "complexity": {"score": 1.0, "action": {"act_probability": 0.88}},
                    # Missing confidence -> defaults to 0.0 -> triggers low-confidence Escalation
                    "reasoning_depth": {"score": 1.0},
                    "failure_risk": {"score": 0.5, "confidence": 0.90},
                    "ambiguity": {"score": 0.5, "confidence": 0.90},
                },
            },
        )

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    router = LayaRouter(config=config, engine_client=client)

    try:
        # Pass ContextHints model directly with below-threshold values and an unknown profile
        decision = await router.route_request(
            prompt="Short prompt",
            profile="nonexistent-profile",
            context_hints=ContextHints(file_count=1, conversation_turns=2, uses_tools=False),
        )
        assert decision.signals["complexity"].confidence == pytest.approx(0.88)
        assert decision.signals["reasoning_depth"].confidence == 0.0
        assert decision.fallback_applied is True
        assert decision.model_id is None

        captured = capsys.readouterr()
        assert captured.out == ""
        events = [json.loads(line)["event"] for line in captured.err.splitlines() if line.strip()]
        assert "escalation" in events
        assert "unknown_profile" in events
    finally:
        await client.aclose()


async def test_router_from_url_and_route_request_live_use_context_manager(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "multilingual",
                "answers": {
                    "complexity": {"score": 0.2, "confidence": 0.95},
                    "reasoning_depth": {"score": 0.2, "confidence": 0.95},
                    "failure_risk": {"score": 0.1, "confidence": 0.95},
                    "ambiguity": {"score": 0.1, "confidence": 0.95},
                },
            },
        )

    original_init = HttpDecisionEngine.__init__

    def patched_init(self: HttpDecisionEngine, *args: Any, **kwargs: Any) -> None:
        kwargs["transport"] = httpx.MockTransport(handler)
        original_init(self, *args, **kwargs)

    monkeypatch.setattr(HttpDecisionEngine, "__init__", patched_init)

    async with build_router(
        engine_url="http://mock-laya:8000",
        config_path=CONFIG_PATH,
    ) as router:
        decision = await router.route_request("Rename variable x to count")
        assert decision.tier == "fast"
        assert decision.effort == "low"

    live_decision = await route_request_live(
        "Rename variable y to total",
        engine_url="http://mock-laya:8000",
        config_path=CONFIG_PATH,
    )
    assert live_decision.tier == "fast"
    assert live_decision.effort == "low"


# --- Logging exception formatting & CLI main() dispatch ---


def test_json_stderr_formatter_includes_exception_field() -> None:
    import sys

    formatter = JsonStderrFormatter()
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        record = logging.LogRecord(
            name="laya_mcp.test",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="Failure occurred",
            args=(),
            exc_info=sys.exc_info(),
        )
    formatted = json.loads(formatter.format(record))
    assert formatted["message"] == "Failure occurred"
    assert "RuntimeError: boom" in formatted["exception"]


def test_server_main_dispatches_stdio_http_and_rejects_invalid_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ROUTING_CONFIG_PATH", str(CONFIG_PATH))
    monkeypatch.setenv("LAYA_ENGINE_URL", "http://mock-laya:8000")

    # 1. stdio mode
    stdio_calls: list[str] = []

    class FakeServer:
        def run(self, *, transport: str) -> None:
            stdio_calls.append(transport)

    monkeypatch.setenv("MCP_TRANSPORT", "stdio")
    monkeypatch.setattr("laya_mcp.app.create_mcp_server", lambda router, skills=None: FakeServer())
    main()
    assert stdio_calls == ["stdio"]

    # 2. http mode
    uvicorn_calls: list[dict[str, Any]] = []

    def fake_uvicorn_run(app: Any, *, host: str, port: int, log_config: dict[str, Any]) -> None:
        uvicorn_calls.append({"app": app, "host": host, "port": port, "log_config": log_config})

    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_HOST", "127.0.0.1")
    monkeypatch.setenv("MCP_PORT", "8123")
    monkeypatch.setenv("MCP_API_KEY", "tok-1")
    monkeypatch.setattr(
        "laya_mcp.app.create_http_app",
        lambda router, api_key, host, skills=None: object(),
    )
    monkeypatch.setattr("laya_mcp.app.uvicorn.run", fake_uvicorn_run)
    main()
    assert len(uvicorn_calls) == 1
    assert uvicorn_calls[0]["host"] == "127.0.0.1"
    assert uvicorn_calls[0]["port"] == 8123
    assert uvicorn_calls[0]["log_config"] == _uvicorn_stderr_log_config("INFO")

    # 3. invalid transport
    monkeypatch.setenv("MCP_TRANSPORT", "grpc")
    with pytest.raises(ValueError, match="Unsupported MCP_TRANSPORT"):
        main()
