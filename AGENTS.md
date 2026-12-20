# Agent Navigation

- **Domain terminology**: Read [GLOSSARY.md](GLOSSARY.md) before naming MCP tools, schema fields, config keys, or writing documentation.
- **Specification & architecture**: Read [docs/spec.md](docs/spec.md) and [docs/adr/](docs/adr/) before changing the Routing Policy, MCP contract, or Docker service split.
- **Skills over MCP**: Skills in [skills/](skills/) are baked into the `laya-mcp` image and served via `get_skill`, `skill://*` resources, and `skill-*` prompts.
- **Architecture**: Follow the vertical `api`/`impl` hexagonal split in [ADR 0003](docs/adr/0003-vertical-hexagonal-api-impl.md) (enforced by `tests/test_architecture.py`).
- **Verification**: Run `ruff check src tests evals && ruff format --check src tests evals && mypy src tests evals && pytest --cov` before finishing.
- **Docs sync**: Keep [README.md](README.md) and [.env.example](.env.example) aligned with exposed MCP tools and environment variables (enforced by `tests/test_docs_sync.py`).
