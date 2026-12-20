# ADR 0003: Vertical Hexagonal Architecture (`api` / `impl`)

## Status

Accepted

## Context

`laya-mcp` started as a flat set of modules (`models.py`, `router.py`, `engine_client.py`, `config.py`, `skills.py`, `server.py`). As MCP tools, Skills over MCP, and transport options grew, concrete dependencies (HTTP client, YAML loader, MCP server) were directly referenced across modules, making dependency boundaries implicit.

We want clean hexagonal dependency inversion in the Python codebase without heavy boilerplate or abstract architecture jargon (`port`, `adapter`, `ingoing`, `outgoing`).

## Decision

Organize `src/laya_mcp/` vertically by feature package, separating each feature into explicit `api` and `impl` modules, wired together in a single composition root (`app.py`):

```text
src/laya_mcp/
├── app.py              # Composition root: wires concrete impls, exposes main() & build_router()
├── logging_utils.py    # Shared structured JSON stderr logging
├── config/
│   ├── api.py          # RoutingConfig schema + ConfigLoaderApi (ABC)
│   └── impl.py         # YamlConfigLoader(ConfigLoaderApi)
├── engine/
│   ├── api.py          # EngineHealth + DecisionEngineApi (ABC)
│   └── impl.py         # HttpDecisionEngine(DecisionEngineApi)
├── routing/
│   ├── api.py          # Routing models + RouterApi (ABC)
│   └── impl.py         # LayaRouter(RouterApi) — depends only on *.api
├── skills/
│   ├── api.py          # SkillDocument + SkillRepositoryApi (ABC)
│   └── impl.py         # FilesystemSkillRepository(SkillRepositoryApi)
└── mcp/
    └── impl.py         # MCP server (stdio + Streamable HTTP) — depends only on *.api
```

### Dependency Rules (Enforced Mechanically)

1. **`*/api.py`** defines `abc.ABC` contracts and Pydantic domain models; it never imports any `impl` module, `app.py`, or infrastructure library (`httpx`, `yaml`, `mcp`, `starlette`, `uvicorn`).
2. **`*/impl.py`** implements its own `api.py` (or drives another feature's `api.py`) and never imports another feature's `impl.py` or `app.py`.
3. **`routing/impl.py`** remains pure domain/policy logic with zero infrastructure dependencies.
4. **`app.py`** is the sole composition root allowed to import and wire concrete `impl` classes together.

These boundaries are enforced automatically by `tests/test_architecture.py`.

## Consequences

- Every external dependency (Decision Engine HTTP client, YAML config loader, filesystem skills repository, MCP transport) is isolated behind an explicit `abc.ABC` contract in `api.py`.
- Adding alternative implementations (e.g., an in-memory engine fake, a different config source, or a new transport) requires zero changes to `routing/impl.py`.
- Naming stays concise and concrete (`api` / `impl`) rather than introducing `port` / `adapter` / `ingoing` / `outgoing` terminology.
