# Coding Standards (Review Checklist)

Mechanical checks (`ruff`, `mypy --strict`, `pytest --cov`, `tests/test_docs_sync.py`, `tests/test_architecture.py`) enforce formatting, typing, coverage, doc sync, and vertical `api`/`impl` boundaries. This document covers judgement calls checked during code review:

- **Use `*_api` and `*_impl` naming**: Organize feature packages as `${feature}_api` (clean `abc.ABC` contracts without `Api` suffix + models) and `${feature}_impl` (modules ending with `_impl.py`), wired in `app.py`. Avoid `port`/`adapter`/`ingoing`/`outgoing` naming.

- **Strict `stdout` hygiene**: Never print or log anything to `stdout` in `laya_mcp` — `stdout` is exclusively reserved for MCP JSON-RPC framing in `stdio` mode. All logs must go to `stderr` as structured JSON.
- **Keep `laya-mcp` lightweight and stateless**: Never add PyTorch, Transformers, or heavy ML libraries to `pyproject.toml` or `docker/laya-mcp.Dockerfile`; inference belongs exclusively in `laya-engine` (see [ADR 0001](docs/adr/0001-two-service-compose-split.md)).
- **Fail-safe Escalation**: Any engine error, timeout, or malformed response during `route_request` must trigger a transparent **Escalation** (`fallback_applied=True` and a clear `notice`), never crash an agent loop silently.
- **Domain language consistency**: Public tool names, Pydantic field names, config keys, and docs must match [GLOSSARY.md](GLOSSARY.md).
- **Security defaults**: HTTP mode must default to `127.0.0.1`, use constant-time token comparison (`hmac.compare_digest`), and never leak secrets in logs or error notices.
