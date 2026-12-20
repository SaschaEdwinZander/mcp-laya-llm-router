# Contributing to `mcp-laya-llm-router`

Thank you for your interest in contributing!

## Development Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Optional: enable pre-commit hooks locally:

```bash
pip install pre-commit
pre-commit install
```

## Before Opening a Pull Request

1. **Follow domain terminology**: Read [GLOSSARY.md](GLOSSARY.md) before naming MCP tools, schema fields, config keys, or writing docs.
2. **Check architecture & standards**: Review [docs/spec.md](docs/spec.md), [docs/adr/](docs/adr/), and [CODING_STANDARDS.md](CODING_STANDARDS.md) when changing the Routing Policy, MCP contract, or Docker setup.
3. **Run the full verification suite**:
   ```bash
   ruff check src tests evals
   ruff format --check src tests evals
   mypy src tests evals
   pytest --cov
   ```
4. **Keep docs in sync**: Any new or changed MCP tool or environment variable must be reflected in [README.md](README.md) and [.env.example](.env.example) (enforced by `tests/test_docs_sync.py`).
5. **Use Conventional Commits**: Prefix commits with `feat:`, `fix:`, `refactor:`, `docs:`, `test:`, `ci:`, or `chore:` so [git-cliff](cliff.toml) can generate release changelogs automatically (`git-cliff -o CHANGELOG.md`).
6. **Run evals when changing routing thresholds** (requires a running `laya-engine`):
   ```bash
   python evals/run_eval.py --engine-url http://localhost:8000
   ```
