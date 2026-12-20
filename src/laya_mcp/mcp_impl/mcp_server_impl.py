"""MCP server implementation (stdio and Streamable HTTP transports).

Depends exclusively on `routing_api` and `skills_api` contracts.
"""

from __future__ import annotations

import hmac
import json
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from laya_mcp.routing_api.models import BudgetBias
from laya_mcp.routing_api.router import Router
from laya_mcp.skills_api.skill_repository import SkillDocument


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
    router: Router,
    *,
    skills: dict[str, SkillDocument] | None = None,
) -> MCPServer[Any]:
    """Create the MCPServer instance exposing routing tools and Skills over MCP."""
    server: MCPServer[Any] = MCPServer(name="laya-mcp")
    loaded_skills: dict[str, SkillDocument] = {} if skills is None else skills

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
    router: Router,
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
