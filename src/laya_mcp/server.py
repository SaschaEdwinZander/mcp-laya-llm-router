"""MCP server wiring for laya-mcp (stdio and Streamable HTTP transports)."""

from __future__ import annotations

import hmac
import json
import logging
import os
from pathlib import Path
from typing import Any

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from laya_mcp.config import load_routing_config
from laya_mcp.engine_client import DecisionEngineClient
from laya_mcp.logging_utils import configure_logging
from laya_mcp.models import BudgetBias
from laya_mcp.router import LayaRouter
from laya_mcp.skills import SkillDocument, load_skills

logger = logging.getLogger("laya_mcp.server")


class BearerAuthMiddleware(BaseHTTPMiddleware):
    """Enforces static Bearer token authentication when MCP_API_KEY is configured."""

    def __init__(self, app: Any, *, api_key: str) -> None:
        super().__init__(app)
        self._api_key = api_key

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        auth_header = request.headers.get("authorization", "")
        prefix = "Bearer "
        if not auth_header.startswith(prefix):
            return JSONResponse(
                status_code=401,
                content={"error": "Missing or invalid Authorization Bearer token"},
                headers={"WWW-Authenticate": "Bearer"},
            )
        provided = auth_header[len(prefix) :]
        if not hmac.compare_digest(provided, self._api_key):
            return JSONResponse(
                status_code=401,
                content={"error": "Invalid API key"},
                headers={"WWW-Authenticate": "Bearer"},
            )
        return await call_next(request)


def create_mcp_server(
    router: LayaRouter,
    *,
    skills: dict[str, SkillDocument] | None = None,
) -> MCPServer[Any]:
    """Create the MCPServer instance exposing routing tools and Skills over MCP."""
    server: MCPServer[Any] = MCPServer(name="laya-mcp")
    loaded_skills = load_skills() if skills is None else skills

    @server.tool()
    async def route_request(
        prompt: str,
        model_catalog: dict[str, str] | None = None,
        profile: str | None = None,
        budget_bias: BudgetBias = "balanced",
        context_hints: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Route a task prompt to a logical Model Tier, Effort Level, and optional concrete model_id."""
        decision = await router.route_request(
            prompt=prompt,
            model_catalog=model_catalog,
            profile=profile,
            budget_bias=budget_bias,
            context_hints=context_hints,
        )
        return decision.model_dump()

    @server.tool()
    def get_routing_config() -> dict[str, Any]:
        """Inspect active Model Tiers, Effort Levels, Routing Signals, thresholds, and Model Catalog profiles."""
        return router.get_routing_config().model_dump()

    @server.tool()
    async def laya_decide(
        state: Any,
        questions: dict[str, Any],
        model: str | None = None,
    ) -> dict[str, Any]:
        """Proxy raw typed questions (choice, score, noul) to the Decision Engine in a single pass."""
        return await router.laya_decide(state=state, questions=questions, model=model)

    @server.tool()
    async def laya_health() -> dict[str, Any]:
        """Report Decision Engine readiness, loaded checkpoint, active device, and round-trip latency."""
        return (await router.laya_health()).model_dump()

    @server.tool()
    def get_skill(name: str | None = None) -> dict[str, Any]:
        """List available MCP skills (when name is omitted) or return a skill's full Markdown instructions."""
        if name is None:
            return {
                "skills": [
                    {
                        "name": doc.name,
                        "description": doc.description,
                        "uri": doc.uri,
                    }
                    for doc in loaded_skills.values()
                ]
            }
        skill = loaded_skills.get(name)
        if skill is None:
            available = sorted(loaded_skills.keys())
            raise ToolError(f"Unknown skill {name!r}; available skills: {available}")
        return skill.model_dump()

    @server.resource(
        "skill://index",
        name="skills-index",
        description="JSON index of all agent skills exposed by laya-mcp",
        mime_type="application/json",
    )
    def read_skills_index() -> str:
        return json.dumps(
            [
                {
                    "name": doc.name,
                    "description": doc.description,
                    "uri": doc.uri,
                }
                for doc in loaded_skills.values()
            ],
            ensure_ascii=False,
            indent=2,
        )

    @server.resource(
        "skill://{skill_name}",
        name="skill-document",
        description="Read a Markdown agent skill by name (e.g. skill://model-catalog)",
        mime_type="text/markdown",
    )
    def read_skill_resource(skill_name: str) -> str:
        skill = loaded_skills.get(skill_name)
        if skill is None:
            available = sorted(loaded_skills.keys())
            raise ResourceError(f"Unknown skill {skill_name!r}; available skills: {available}")
        return skill.content

    for skill_doc in loaded_skills.values():

        def _make_prompt_handler(doc: SkillDocument) -> Any:
            def _prompt_handler() -> str:
                return doc.content

            return _prompt_handler

        server.prompt(
            name=f"skill-{skill_doc.name}",
            description=skill_doc.description or f"Agent skill: {skill_doc.name}",
        )(_make_prompt_handler(skill_doc))

    return server


def create_http_app(
    router: LayaRouter,
    *,
    api_key: str | None = None,
    host: str = "127.0.0.1",
    skills: dict[str, SkillDocument] | None = None,
) -> Starlette:
    """Build the Starlette ASGI app for Streamable HTTP mode with optional Bearer auth."""
    server = create_mcp_server(router, skills=skills)
    app = server.streamable_http_app(
        streamable_http_path="/mcp",
        json_response=True,
        stateless_http=True,
        host=host,
    )
    if api_key:
        app.add_middleware(BearerAuthMiddleware, api_key=api_key)
    return app


def _uvicorn_stderr_log_config(level: str) -> dict[str, Any]:
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "json": {
                "()": "laya_mcp.logging_utils.JsonStderrFormatter",
            },
        },
        "handlers": {
            "stderr": {
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stderr",
                "formatter": "json",
            },
        },
        "loggers": {
            "uvicorn": {"handlers": ["stderr"], "level": level.upper(), "propagate": False},
            "uvicorn.error": {"handlers": ["stderr"], "level": level.upper(), "propagate": False},
            "uvicorn.access": {"handlers": ["stderr"], "level": level.upper(), "propagate": False},
        },
    }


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

    config = load_routing_config(config_path)
    skills = load_skills(skills_dir)
    engine_client = DecisionEngineClient(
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
