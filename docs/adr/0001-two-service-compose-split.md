# Split Laya Engine and MCP Router into Two Compose Services

We run Laya's inference engine (`laya-engine` via `laya-serve`) and our MCP router (`laya-mcp`) as two separate Docker Compose services communicating over the internal Compose network, rather than bundling the model inside a single MCP container. Laya's built-in `laya-mcp-server` only supports `stdio` transport, and loading `laya-multilingual` (~322M parameters, ~1.5–2.5 GB RAM on CPU) in-process per `stdio` session would cause multi-second cold starts and duplicate RAM across clients. Separating the warm inference service from the stateless MCP layer lets `laya-mcp` switch cleanly between `stdio` (default) and Streamable HTTP via `.env` with sub-second startup and a single shared model instance.

## Considered Options

- **Single container running `laya-mcp-server` directly**: Simpler Compose topology, but no native HTTP transport and severe cold-start / RAM duplication penalties under `docker compose run -i` for `stdio`.
- **Two-service split (`laya-engine` + `laya-mcp`)**: Adds one lightweight container and a local loopback/bridge HTTP hop (~1–2 ms), while keeping the model warm and decoupling routing logic from PyTorch/Transformers dependencies.

## Consequences

- `laya-engine` must be running and healthy (`/health` with `LAYA_PRELOAD=1`) before `laya-mcp` serves requests; if unavailable, `laya-mcp` applies fail-safe escalation with a structured warning.
- `laya-mcp` stays small (no PyTorch or Hugging Face weights in its image) and can be updated or rebuilt independently of the inference runtime.
