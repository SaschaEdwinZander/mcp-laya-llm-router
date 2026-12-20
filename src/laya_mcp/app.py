"""Composition root wiring concrete `*_impl` packages together and exposing CLI `main()`."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import uvicorn

from laya_mcp.config_impl.yaml_config_loader_impl import YamlConfigLoader
from laya_mcp.engine_impl.http_decision_engine_impl import HttpDecisionEngine
from laya_mcp.logging_utils import configure_logging
from laya_mcp.mcp_impl.mcp_server_impl import (
    _uvicorn_stderr_log_config,
    create_http_app,
    create_mcp_server,
)
from laya_mcp.routing_api.models import BudgetBias, ContextHints, RoutingDecision
from laya_mcp.routing_impl.laya_router_impl import LayaRouter
from laya_mcp.skills_impl.filesystem_skill_repository_impl import FilesystemSkillRepository

logger = logging.getLogger("laya_mcp.app")


def build_router(
    engine_url: str = "http://localhost:8000",
    *,
    config_path: str | Path | None = None,
    timeout_seconds: float = 10.0,
) -> LayaRouter:
    """Wire YamlConfigLoader, HttpDecisionEngine, and LayaRouter."""
    config = YamlConfigLoader().load(config_path)
    engine = HttpDecisionEngine(base_url=engine_url, timeout_seconds=timeout_seconds)
    return LayaRouter(config=config, engine_client=engine)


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
    async with build_router(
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


def main() -> None:
    """CLI entrypoint for `laya-mcp` and `python -m laya_mcp`."""
    log_level = os.environ.get("LOG_LEVEL", "INFO")
    configure_logging(log_level)

    transport = os.environ.get("MCP_TRANSPORT", "stdio").strip().lower()
    host = os.environ.get("MCP_HOST", "127.0.0.1")
    port = int(os.environ.get("MCP_PORT", "8080"))
    api_key = os.environ.get("MCP_API_KEY", "").strip() or None
    engine_url = os.environ.get("LAYA_ENGINE_URL", "http://laya-engine:8000")
    timeout_seconds = float(os.environ.get("LAYA_ENGINE_TIMEOUT_SECONDS", "10.0"))
    config_path = os.environ.get("ROUTING_CONFIG_PATH")
    skills_dir: str | Path | None = os.environ.get("SKILLS_DIR")

    config = YamlConfigLoader().load(config_path)
    skills = FilesystemSkillRepository().load_all(skills_dir)
    engine_client = HttpDecisionEngine(
        base_url=engine_url,
        timeout_seconds=timeout_seconds,
    )
    router = LayaRouter(config=config, engine_client=engine_client)

    logger.info(
        "Starting laya-mcp server",
        extra={
            "event": "startup",
            "transport": transport,
            "engine_url": engine_url,
            "engine_model": config.engine.model,
            "auth_enabled": api_key is not None,
            "skills_loaded": sorted(skills.keys()),
        },
    )

    if transport == "stdio":
        server = create_mcp_server(router, skills=skills)
        server.run(transport="stdio")
    elif transport in ("http", "streamable-http"):
        app = create_http_app(router, api_key=api_key, host=host, skills=skills)
        uvicorn.run(
            app,
            host=host,
            port=port,
            log_config=_uvicorn_stderr_log_config(log_level),
        )
    else:
        raise ValueError(f"Unsupported MCP_TRANSPORT={transport!r}; expected 'stdio' or 'http'")
