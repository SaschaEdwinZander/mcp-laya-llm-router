# Laya LLM Model & Effort Router MCP

A Dockerized Model Context Protocol (MCP) router that pairs a persistent, CPU-only **Decision Engine** (`laya-multilingual`) with a lightweight, stateless MCP router service (`laya-mcp`). Calling agents and orchestrators submit a **Routing Request** and receive a calibrated **Routing Decision** containing a **Model Tier** (`fast`, `balanced`, `frontier`), an **Effort Level** (`low`, `medium`, `high`, `max`), an optional resolved concrete model identifier from the active **Model Catalog**, evaluated **Routing Signals**, calibrated confidence, and transparent **Escalation** notices.

The router never executes downstream LLM completions itself. It builds on the open-source [Laya](https://github.com/NandhaKishorM/laya) decision engine and the [`convaiinnovations/laya-multilingual`](https://huggingface.co/convaiinnovations/laya-multilingual) checkpoint (Apache 2.0).

## Example

Calling `route_request` with a task description and a named profile (or caller-supplied `model_catalog`):

```json
{
  "prompt": "Diagnose intermittent deadlock in the async worker pool under high load",
  "profile": "anthropic",
  "budget_bias": "balanced"
}
```

Returns a calibrated **Routing Decision**:

```json
{
  "tier": "frontier",
  "model_id": "claude-opus-5-5",
  "effort": "high",
  "confidence": 0.84,
  "signals": {
    "complexity": 0.78,
    "reasoning_depth": 0.86,
    "failure_risk": 0.72,
    "ambiguity": 0.35
  },
  "truncated": false,
  "fallback_applied": false,
  "notice": null
}
```

## Architecture

The stack is split into two Docker Compose services (see [ADR 0001](docs/adr/0001-two-service-compose-split.md)):

- **`laya-engine`** — Persistent **Decision Engine** (`laya[serve]` with CPU-only PyTorch wheels) pinned to `laya-multilingual` (~322M parameters). Model weights are downloaded once into the persistent `laya-model-cache` Docker volume and preloaded on startup (`LAYA_PRELOAD=1`). A container health check verifies `GET http://localhost:8000/health` before reporting ready.
- **`laya-mcp`** — Lightweight, stateless Python 3.11 MCP server (no PyTorch/Transformers) that evaluates four orthogonal **Routing Signals** (`complexity`, `reasoning_depth`, `failure_risk`, `ambiguity`) in a single forward pass against `laya-engine`, then applies the deterministic YAML **Routing Policy** mounted from `./config/routing.yaml`.

## Prerequisites

- Docker Engine with Docker Compose v2 (`docker compose`) — or Podman Compose on Linux
- CPU-only Linux host (~2–3 GB RAM for `laya-multilingual`)

> **SELinux / Podman note:** Volume mounts in [`compose.yaml`](compose.yaml) use `:ro,z` so containers on SELinux-enforcing hosts (Fedora/RHEL/Podman) can read mounted files cleanly. Standard Docker Engine and Docker Desktop accept `:ro,z` without changes.

## Quickstart

Copy the example environment file if you want to customize defaults:

```bash
cp .env.example .env
```

### Option 1: `stdio` Mode (Default — Local CLI Agents)

In `stdio` mode, `laya-engine` stays warm in the background while each MCP client spawns an ephemeral, sub-second `laya-mcp` container over stdin/stdout without reloading model weights.

`compose.yaml` pulls prebuilt `linux/amd64` images from GitHub Container Registry (`ghcr.io`) by default — no local PyTorch build required.

1. Start and wait for the persistent **Decision Engine**:

   ```bash
   docker compose up -d --wait laya-engine
   ```

   *(First startup pulls the `laya-engine` image and downloads `laya-multilingual` into the `laya-model-cache` volume; subsequent starts load directly from cache.)*

2. Pull the lightweight `laya-mcp` image once:

   ```bash
   docker compose pull laya-mcp
   ```

3. Run an interactive `stdio` MCP session (used by MCP clients below):

   ```bash
   docker compose run --rm -i --no-deps laya-mcp
   ```

> **Local builds (`compose.dev.yaml`):** To build both images locally from source (for development or ARM64 hosts), layer `compose.dev.yaml` on top of `compose.yaml`:
> ```bash
> docker compose -f compose.yaml -f compose.dev.yaml up -d --build laya-engine
> docker compose -f compose.yaml -f compose.dev.yaml build laya-mcp
> ```

> **Note:** `laya-mcp` is configured with `restart: "no"` and `tty: false`. If you run `docker compose up -d` while `MCP_TRANSPORT=stdio`, `laya-engine` stays running and `laya-mcp` exits cleanly instead of crash-looping.

### Option 2: Streamable HTTP Mode (Networked or Shared Clients)

In HTTP mode, both services run persistently and `laya-mcp` serves MCP over Streamable HTTP, bound to `127.0.0.1:8080` by default.

1. Configure `.env` (or pass environment variables inline):

   ```bash
   MCP_TRANSPORT=http
   MCP_BIND_HOST=127.0.0.1
   MCP_PORT=8080
   # Recommended whenever binding beyond localhost:
   MCP_API_KEY=change-me-to-a-strong-token
   ```

2. Start the full stack:

   ```bash
   MCP_TRANSPORT=http docker compose up -d
   ```

3. The Streamable HTTP MCP endpoint is available at `http://127.0.0.1:8080/mcp`. When `MCP_API_KEY` is set, include `Authorization: Bearer <MCP_API_KEY>` on every request.

## MCP Client Configuration

### Claude Code

**`stdio` mode** (ensure `docker compose up -d laya-engine` is running first):

```bash
claude mcp add laya-router -- \
  docker compose -f /path/to/laya/compose.yaml run --rm -i --no-deps laya-mcp
```

Or in `.mcp.json`:

```json
{
  "mcpServers": {
    "laya-router": {
      "command": "docker",
      "args": [
        "compose",
        "-f",
        "/path/to/laya/compose.yaml",
        "run",
        "--rm",
        "-i",
        "--no-deps",
        "laya-mcp"
      ]
    }
  }
}
```

**Streamable HTTP mode**:

```json
{
  "mcpServers": {
    "laya-router": {
      "type": "http",
      "url": "http://127.0.0.1:8080/mcp",
      "headers": {
        "Authorization": "Bearer ${MCP_API_KEY}"
      }
    }
  }
}
```

### Cursor

Add to `.cursor/mcp.json`:

**`stdio` mode**:

```json
{
  "mcpServers": {
    "laya-router": {
      "command": "docker",
      "args": [
        "compose",
        "-f",
        "/path/to/laya/compose.yaml",
        "run",
        "--rm",
        "-i",
        "--no-deps",
        "laya-mcp"
      ]
    }
  }
}
```

**Streamable HTTP mode**:

```json
{
  "mcpServers": {
    "laya-router": {
      "url": "http://127.0.0.1:8080/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_API_KEY"
      }
    }
  }
}
```

## Offline / Air-Gapped Operation

After `laya-engine` has completed its initial startup and cached `laya-multilingual` in the `laya-model-cache` volume, set `HF_HUB_OFFLINE=1` in `.env` and restart `laya-engine`:

```bash
HF_HUB_OFFLINE=1 docker compose up -d laya-engine
```

No outbound Hugging Face network access is required thereafter.

## Environment Variables

| Variable | Default | Service | Description |
| :--- | :--- | :--- | :--- |
| `LAYA_IMAGE_TAG` | `latest` | `compose.yaml` | Image tag pulled from GHCR (`latest` or SemVer tag) |
| `MCP_TRANSPORT` | `stdio` | `laya-mcp` | MCP transport mode: `stdio` or `http` |
| `MCP_BIND_HOST` | `127.0.0.1` | `compose.yaml` | Host interface bound for HTTP mode (`127.0.0.1` by default) |
| `MCP_HOST` | `0.0.0.0` | `laya-mcp` | Container listen address in HTTP mode |
| `MCP_PORT` | `8080` | `laya-mcp` | Container and host port in HTTP mode |
| `MCP_API_KEY` | *(empty)* | `laya-mcp` | Optional Bearer token enforced in HTTP mode |
| `LOG_LEVEL` | `INFO` | `laya-mcp` | Structured JSON log level emitted to `stderr` (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `LAYA_ENGINE_URL` | `http://laya-engine:8000` | `laya-mcp` | Base URL of the **Decision Engine** |
| `LAYA_ENGINE_TIMEOUT_SECONDS` | `10.0` | `laya-mcp` | HTTP timeout (seconds) when calling `laya-engine` |
| `ROUTING_CONFIG_PATH` | `/config/routing.yaml` | `laya-mcp` | Path to the mounted **Routing Policy** YAML |
| `SKILLS_DIR` | `/skills` | `laya-mcp` | Directory containing Markdown agent skills exposed over MCP |
| `LAYA_DEVICE` | `cpu` | `laya-engine` | Inference device (`cpu`) |
| `LAYA_MODELS` | `multilingual` | `laya-engine` | Allowed checkpoints (pinned to `multilingual`) |
| `LAYA_DEFAULT_MODEL` | `multilingual` | `laya-engine` | Default checkpoint name |
| `LAYA_MODEL` | `multilingual` | `laya-engine` | Active checkpoint name |
| `LAYA_PRELOAD` | `1` | `laya-engine` | Eagerly load checkpoint before `/health` reports ready |
| `HF_HUB_OFFLINE` | `0` | `laya-engine` | Set to `1` to disable Hugging Face Hub network calls |

## MCP Tools

1. **`route_request`** — Evaluates a **Routing Request** (`prompt`, plus optional `model_catalog`, `profile`, `budget_bias`, and `context_hints`) and returns a **Routing Decision** (`tier`, nullable `model_id`, `effort`, `confidence`, `signals`, `truncated`, `fallback_applied`, `notice`).
2. **`get_routing_config`** — Returns the active **Model Tiers**, **Effort Levels**, **Routing Signals**, **Escalation** thresholds, and configured **Model Catalog** profiles.
3. **`laya_decide`** — Proxies raw typed Laya questions (`choice`, `score`, `noul`) directly to the **Decision Engine** in a single forward pass.
4. **`laya_health`** — Queries the **Decision Engine** health endpoint and returns readiness, loaded checkpoint, active device, and round-trip latency.
5. **`get_skill`** — Lists available MCP agent skills (when `name` is omitted) or returns a skill's full Markdown instructions by name.

## Skills over MCP

`laya-mcp` ships built-in Markdown agent skills under [`skills/`](skills/) (baked into the `laya-mcp` container image at `/skills`, with an optional host override mount in [`compose.yaml`](compose.yaml)):

- **`model-catalog`** — Guides calling agents on mapping their available models to `fast` / `balanced` / `frontier` via `model_catalog` or a named `profile`.
- **`truncation-recheck`** — Defines the summarize-and-recheck protocol whenever `route_request` returns `truncated: true`.

Skills are exposed through three standard MCP primitives so any client can consume them:

- **Tool**: `get_skill(name=None)`
- **Resources**: `skill://index` (JSON index) and `skill://{skill_name}` (Markdown body)
- **Prompts**: `skill-model-catalog`, `skill-truncation-recheck` (one `skill-<name>` prompt per loaded skill)

## Routing Policy Configuration

The **Routing Signal** questions, deterministic **Routing Policy** thresholds, head-and-tail truncation limits, fail-safe **Escalation** defaults, and named **Model Catalog** profiles live in [`config/routing.yaml`](config/routing.yaml), mounted read-only into `laya-mcp` at `/config/routing.yaml`. Edit the YAML and restart `laya-mcp` (no image rebuild required) to tune routing behavior.

## Security & Logging

- **Localhost by default**: HTTP mode binds `${MCP_BIND_HOST:-127.0.0.1}:${MCP_PORT:-8080}` so the service is not exposed on external interfaces unless explicitly configured.
- **Optional Bearer authentication**: Set `MCP_API_KEY` to require `Authorization: Bearer <token>` on all HTTP MCP requests.
- **Clean `stdout` for `stdio` framing**: All application and **Escalation** logs are emitted as structured JSON strictly to `stderr`; `stdout` is reserved exclusively for MCP JSON-RPC frames.

## Development & Verification

```bash
# Install package and dev dependencies locally
pip install -e ".[dev]"

# Run linter and formatter checks
ruff check src tests evals
ruff format --check src tests evals

# Run unit & component tests with coverage (no model weights required)
pytest --cov

# Run static type checks
mypy src tests evals

# Run golden prompt evaluation suite against a live Decision Engine
python evals/run_eval.py --engine-url http://localhost:8000
```

## Documentation

- [Specification](docs/spec.md)
- [Domain Glossary](GLOSSARY.md)
- [ADR 0001: Two-Service Compose Split](docs/adr/0001-two-service-compose-split.md)
- [ADR 0002: Factored Routing Policy](docs/adr/0002-factored-routing-policy.md)
- [ADR 0003: Vertical Hexagonal Architecture (`api` / `impl`)](docs/adr/0003-vertical-hexagonal-api-impl.md)
- [Contributing Guide](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)

## License

`laya-mcp` is licensed under the [MIT License](LICENSE).  
Upstream [Laya](https://github.com/NandhaKishorM/laya) and [`convaiinnovations/laya-multilingual`](https://huggingface.co/convaiinnovations/laya-multilingual) are licensed under the Apache License 2.0.
