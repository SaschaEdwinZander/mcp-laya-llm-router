"""Streamable HTTP transport and optional Bearer-token authentication tests.

Exercises the HTTP MCP application layer against the single Decision Engine HTTP seam.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from laya_mcp.config_impl.yaml_config_loader_impl import load_routing_config
from laya_mcp.engine_impl.http_decision_engine_impl import HttpDecisionEngine
from laya_mcp.mcp_impl.mcp_server_impl import create_http_app
from laya_mcp.routing_impl.laya_router_impl import LayaRouter

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "routing.yaml"

MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


def _make_router() -> tuple[LayaRouter, HttpDecisionEngine]:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(
                200,
                json={"status": "ok", "loaded": ["multilingual"], "device": "cpu"},
            )
        return httpx.Response(
            200,
            json={
                "model": "multilingual",
                "answers": {
                    "complexity": {"score": 0.4, "confidence": 0.92},
                    "reasoning_depth": {"score": 0.3, "confidence": 0.91},
                    "failure_risk": {"score": 0.2, "confidence": 0.95},
                    "ambiguity": {"score": 0.2, "confidence": 0.90},
                },
            },
        )

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    return LayaRouter(config=config, engine_client=client), client


def _jsonrpc_request(
    method: str, params: dict[str, Any] | None = None, req_id: int = 1
) -> dict[str, Any]:
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        payload["params"] = params
    return payload


async def test_http_transport_serves_mcp_tools_without_api_key() -> None:
    router, engine_client = _make_router()
    app = create_http_app(router, api_key=None)

    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://127.0.0.1:8080",
            ) as http_client,
        ):
            init_resp = await http_client.post(
                "/mcp",
                headers=MCP_HEADERS,
                json=_jsonrpc_request(
                    "initialize",
                    {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "pytest", "version": "1.0"},
                    },
                    req_id=1,
                ),
            )
            assert init_resp.status_code == 200
            init_body = init_resp.json()
            assert init_body["result"]["serverInfo"]["name"] == "laya-mcp"

            list_resp = await http_client.post(
                "/mcp",
                headers=MCP_HEADERS,
                json=_jsonrpc_request("tools/list", {}, req_id=2),
            )
            assert list_resp.status_code == 200
            tool_names = {t["name"] for t in list_resp.json()["result"]["tools"]}
            assert tool_names == {
                "route_request",
                "get_routing_config",
                "laya_decide",
                "laya_health",
                "get_skill",
            }

            call_resp = await http_client.post(
                "/mcp",
                headers=MCP_HEADERS,
                json=_jsonrpc_request(
                    "tools/call",
                    {
                        "name": "route_request",
                        "arguments": {"prompt": "Format this JSON snippet"},
                    },
                    req_id=3,
                ),
            )
            assert call_resp.status_code == 200
            call_result = call_resp.json()["result"]
            assert call_result["isError"] is False
            structured = call_result["structuredContent"]
            assert structured["tier"] == "fast"
            assert structured["effort"] == "low"
    finally:
        await engine_client.aclose()


async def test_http_transport_enforces_bearer_api_key_when_configured() -> None:
    router, engine_client = _make_router()
    app = create_http_app(router, api_key="secret-token-123")

    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://127.0.0.1:8080",
            ) as http_client,
        ):
            # Missing Authorization header -> 401
            no_auth = await http_client.post(
                "/mcp",
                headers=MCP_HEADERS,
                json=_jsonrpc_request("tools/list", {}, req_id=1),
            )
            assert no_auth.status_code == 401
            assert "error" in no_auth.json()

            # Wrong Bearer token -> 401
            bad_auth = await http_client.post(
                "/mcp",
                headers={**MCP_HEADERS, "Authorization": "Bearer wrong-token"},
                json=_jsonrpc_request("tools/list", {}, req_id=2),
            )
            assert bad_auth.status_code == 401

            # Valid Bearer token -> 200
            good_auth = await http_client.post(
                "/mcp",
                headers={**MCP_HEADERS, "Authorization": "Bearer secret-token-123"},
                json=_jsonrpc_request("tools/list", {}, req_id=3),
            )
            assert good_auth.status_code == 200
            tool_names = {t["name"] for t in good_auth.json()["result"]["tools"]}
            assert "route_request" in tool_names
    finally:
        await engine_client.aclose()
