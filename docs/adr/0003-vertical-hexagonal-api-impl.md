# ADR 0003: Vertical Hexagonal Architecture (`*_api` / `*_impl`)

## Status

Accepted

## Context

`laya-mcp` started as a flat set of modules (`models.py`, `router.py`, `engine_client.py`, `config.py`, `skills.py`, `server.py`). As MCP tools, Skills over MCP, and transport options grew, concrete dependencies (HTTP client, YAML loader, MCP server) were directly referenced across modules, making dependency boundaries implicit.

We want clean hexagonal dependency inversion in the Python codebase without heavy boilerplate or abstract architecture jargon (`port`, `adapter`, `ingoing`, `outgoing`).

## Decision

Organize `src/laya_mcp/` into paired `${feature}_api` and `${feature}_impl` packages (and plain `${feature}` without suffix when a feature has no API contract of its own, such as `mcp`), wired together in a single composition root (`app.py`):

```text
src/laya_mcp/
├── app.py                                           # Composition root: main(), build_router(), route_request_live()
├── logging_utils.py                                 # Shared structured JSON stderr logging
├── config_api/
│   └── routing_config.py                            # RoutingConfig schema + ConfigLoader (ABC)
├── config_impl/
│   └── yaml_config_loader_impl.py                   # YamlConfigLoader(ConfigLoader)
├── engine_api/
│   └── decision_engine.py                           # EngineHealth + DecisionEngine (ABC)
├── engine_impl/
│   └── http_decision_engine_impl.py                 # HttpDecisionEngine(DecisionEngine)
├── routing_api/
│   ├── models.py                                    # Domain models (RoutingDecision, SignalEvaluation, ...)
│   └── router.py                                    # Router (ABC)
├── routing_impl/
│   └── laya_router_impl.py                          # LayaRouter(Router) — depends only on *_api
├── skills_api/
│   └── skill_repository.py                          # SkillDocument + SkillRepository (ABC)
├── skills_impl/
│   └── filesystem_skill_repository_impl.py          # FilesystemSkillRepository(SkillRepository)
└── mcp/
    └── mcp_server.py                                # MCP server (stdio + Streamable HTTP) — depends only on *_api
```

### Naming & Dependency Rules (Enforced Mechanically)

1. **`*_api` packages** define `abc.ABC` contracts (without an `Api` class suffix, e.g. `Router`, `DecisionEngine`, `ConfigLoader`, `SkillRepository`) and Pydantic domain models. They never import any `*_impl` package, `app.py`, or infrastructure library (`httpx`, `yaml`, `mcp`, `starlette`, `uvicorn`).
2. **`*_impl` packages** contain concrete implementation modules with the `_impl.py` suffix and never import another feature's `*_impl` package or `app.py`.
3. **`routing_impl/`** remains pure domain/policy logic with zero infrastructure dependencies.
4. **`app.py`** is the sole composition root allowed to import and wire concrete `*_impl` packages together.

These boundaries and naming rules are enforced automatically by `tests/test_architecture.py`.

## Consequences

- Every external dependency (Decision Engine HTTP client, YAML config loader, filesystem skills repository, MCP transport) is isolated behind an explicit `abc.ABC` contract in a dedicated `*_api` package.
- Adding alternative implementations requires zero changes to `routing_impl/`.
- Naming stays concise and concrete (`*_api` / `*_impl`, `_impl.py`, clean contract names) without introducing `port` / `adapter` / `ingoing` / `outgoing` terminology.
