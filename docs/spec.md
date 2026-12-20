# Laya LLM Model & Effort Router MCP

## Problem Statement

When operating agentic coding workflows or multi-step LLM orchestrators, routing every task to a frontier model at maximum reasoning effort is slow and expensive, while routing complex or high-risk tasks to a small model causes silent quality regressions and wasted retries. Using a generative LLM as a router adds latency, cost, and non-determinism.

At the same time, running `NandhaKishorM/laya` as a Dockerized MCP server presents practical hurdles: Laya's built-in MCP server only supports `stdio` transport, loading a ~322M-parameter encoder inside an ephemeral `stdio` container incurs multi-second cold starts and duplicated RAM on CPU-only hosts, and different calling agents have different available LLM models.

## Solution

We provide a Docker Compose stack that pairs a persistent, warm **Decision Engine** (`laya-multilingual` on CPU) with a lightweight, stateless MCP router service (`laya-mcp`). Calling agents and orchestrators send a **Routing Request** over MCP (using `stdio` by default, or Streamable HTTP via environment configuration) and receive a calibrated **Routing Decision** containing a **Model Tier**, an **Effort Level**, an optional resolved concrete model identifier from the active **Model Catalog**, calibrated confidence, and transparent **Escalation** notices when uncertainty or engine failures occur. In addition, the MCP server exposes direct access to Laya's raw decision primitives (`choice`, `score`, `noul`) and engine health.

## User Stories

1. As an operator, I want to run the complete Laya router stack with Docker Compose on a CPU-only Linux host, so that I do not require an NVIDIA GPU to get fast local routing decisions.
2. As an operator, I want to switch the MCP transport between `stdio` (default) and Streamable HTTP using an environment variable, so that I can integrate both local CLI agents and networked clients without rebuilding images.
3. As an operator, I want the **Decision Engine** to stay warm in a dedicated persistent container while the MCP service remains stateless and lightweight, so that `stdio` invocations start in milliseconds without reloading model weights or duplicating RAM.
4. As an operator, I want `laya-multilingual` model weights to be downloaded once into a persistent Docker volume and preloaded at container startup, so that container images stay small and the first **Routing Request** has no cold-start penalty.
5. As an operator, I want a health check on the **Decision Engine** container that only reports healthy once the model is loaded and ready, so that dependent services and orchestrators know when routing is available.
6. As an operator, I want an optional offline mode after the initial model download, so that I can operate the stack in restricted or air-gapped environments.
7. As an operator, I want the **Decision Engine** pinned exclusively to the multilingual checkpoint, so that the heavier English checkpoint is not accidentally loaded into CPU RAM alongside it.
8. As an operator, I want the HTTP MCP endpoint to bind to localhost by default, so that the service is not inadvertently exposed on external network interfaces.
9. As an operator, I want to optionally require a Bearer API key in HTTP mode via environment configuration, so that I can protect the endpoint when exposing it beyond localhost.
10. As an operator, I want all service logs to be emitted as structured JSON strictly to `stderr`, so that `stdout` remains exclusively reserved for MCP JSON-RPC framing in `stdio` mode.
11. As an agent orchestrator, I want to submit a **Routing Request** with only a task prompt as the required input, so that simple routing calls stay minimal.
12. As an agent orchestrator, I want to pass multilingual prompts mixing German, English, and source code or stack traces, so that routing accuracy holds across real-world developer inputs.
13. As an agent orchestrator, I want to attach optional context hints (such as file count, tool usage, or conversation length) to a **Routing Request**, so that the **Routing Policy** can factor structural task scale into its decision.
14. As an agent orchestrator, I want to pass an optional **Budget Bias** (`cost`, `balanced`, or `quality`) per **Routing Request**, so that I can trade off spend against capability dynamically per workflow.
15. As an agent orchestrator, I want to pass my own **Model Catalog** mapping **Model Tiers** (`fast`, `balanced`, `frontier`) to the concrete models available in my environment, so that multiple different agents (e.g., Claude Code, Cursor, Gemini, OpenCode) can share one router stack.
16. As an agent orchestrator, I want to optionally select a named profile from the router's configured **Model Catalog**, so that I do not have to repeat model mappings on every call when using a known setup.
17. As an agent orchestrator, I want the router to still return a valid logical **Model Tier** and **Effort Level** (with no concrete model ID) when no **Model Catalog** or profile is provided, so that I can handle concrete model mapping myself.
18. As an agent orchestrator, I want the **Routing Decision** to include the evaluated **Routing Signals** (`complexity`, `reasoning_depth`, `failure_risk`, `ambiguity`) and calibrated confidence, so that I can inspect and audit why a model and effort were chosen.
19. As an agent orchestrator, I want the router to evaluate all **Routing Signals** in a single forward pass of the **Decision Engine**, so that multi-signal routing incurs minimal latency.
20. As an agent orchestrator, I want overly long prompts to be deterministically truncated using head-and-tail preservation while feeding the original length into the **Routing Policy**, so that critical instructions at the end of long logs are not silently dropped.
21. As an agent orchestrator, I want the **Routing Decision** to indicate when prompt truncation occurred, so that I know the **Decision Engine** saw an abridged input.
22. As an agent orchestrator, I want automatic fail-safe **Escalation** to a higher **Model Tier** or **Effort Level** whenever calibrated confidence falls below a configurable threshold, so that ambiguous or borderline tasks are not under-routed.
23. As an agent orchestrator, I want automatic fail-safe **Escalation** to a configurable fallback decision if the **Decision Engine** times out, returns an error, or is unreachable, so that my workflow degrades safely instead of crashing.
24. As an agent orchestrator, I want every **Escalation** to be surfaced both in the **Routing Decision** (flag plus human-readable notice) and as a structured warning log on `stderr`, so that users and operators immediately see when and why fallback routing occurred.
25. As an agent orchestrator, I want an MCP tool to inspect the active **Routing Policy**, configured **Model Tiers**, **Effort Levels**, **Routing Signals**, thresholds, and available **Model Catalog** profiles, so that I can discover how the router is configured at runtime.
26. As an agent orchestrator, I want direct MCP access to Laya's raw decision primitives (`choice`, `score`, `noul`) in a single call, so that I can also use the running **Decision Engine** for guardrails, triage, or custom yes/no checks.
27. As an agent orchestrator, I want an MCP health tool reporting **Decision Engine** readiness, loaded model checkpoint, active device, and round-trip latency, so that I can verify system status before or during a run.
28. As a router maintainer, I want both the **Routing Signal** questions and the deterministic **Routing Policy** thresholds to live in a mounted YAML configuration, so that I can tune routing behavior without modifying code or rebuilding Docker images.
29. As a router maintainer, I want a golden prompt evaluation suite covering German, English, and code tasks from trivial to critical, so that I can objectively validate changes to the **Routing Policy** against the live **Decision Engine**.
30. As a router maintainer, I want fast unit tests that verify routing, truncation, **Model Catalog** resolution, **Escalation**, and auth without loading model weights, so that I can iterate quickly in local development and CI.

## Implementation Decisions

- **Two-service Docker Compose topology**: Separate the stack into a persistent **Decision Engine** service (running `laya-serve` with `laya[serve]`) and a thin, stateless MCP router service (`laya-mcp`) communicating over the internal Compose network. This avoids multi-second cold starts and duplicated RAM under `stdio` and enables both `stdio` and Streamable HTTP transports from one codebase.
- **Decision Engine configuration**: Pin the inference service to CPU mode and the multilingual checkpoint (`laya-multilingual`, ~322M parameters), enable eager model preloading at startup, mount a persistent Hugging Face cache volume, support an offline-mode environment toggle, and expose a container health check against the engine's health endpoint.
- **MCP router stack**: Build `laya-mcp` in Python 3.11+ using the official MCP Python SDK (`FastMCP`), an async HTTP client for talking to `laya-engine`, Pydantic for strict request/response/config validation, and PyYAML for policy loading. Keep PyTorch and Transformers out of the `laya-mcp` container image.
- **Configurable MCP transport**: Control transport mode via an environment variable defaulting to `stdio`, with Streamable HTTP as the alternative. Ensure the Compose definition handles `stdio` cleanly without crash-looping when started in detached mode.
- **HTTP security & logging contract**: Bind the HTTP MCP listener to localhost by default (overridable via environment variable), support an optional Bearer token check when an API key environment variable is set, and route all application and **Escalation** logs as structured JSON exclusively to `stderr`.
- **MCP tool surface (v1)**: Expose exactly four tools:
  - `route_request`: Accepts required `prompt` plus optional `model_catalog`, `profile`, `budget_bias`, and `context_hints`; returns `tier`, `model_id` (nullable), `effort`, `confidence`, `signals`, `truncated`, `fallback_applied`, and `notice`.
  - `get_routing_config`: Returns the active **Model Tiers**, **Effort Levels**, **Routing Signals**, escalation thresholds, and configured **Model Catalog** profiles.
  - `laya_decide`: Proxies raw typed questions (`choice`, `score`, `noul`) directly to the **Decision Engine** single-pass inference endpoint.
  - `laya_health`: Queries the **Decision Engine** health endpoint and reports readiness, loaded checkpoint, device, and measured latency.
- **Factored signal evaluation + deterministic policy**: Evaluate four orthogonal **Routing Signals** (`complexity`, `reasoning_depth`, `failure_risk`, `ambiguity`) in a single forward pass against the **Decision Engine** HTTP inference endpoint, then deterministically map those signal scores, prompt length, context hints, and **Budget Bias** to one of three **Model Tiers** (`fast`, `balanced`, `frontier`) and four **Effort Levels** (`low`, `medium`, `high`, `max`).
- **Externalized YAML configuration**: Define the **Routing Signal** question definitions, policy mapping rules/thresholds, truncation limits, escalation defaults, and optional **Model Catalog** profiles in a mounted YAML configuration validated at startup.
- **Agent-supplied Model Catalog**: Allow callers to supply a per-request **Model Catalog** mapping tiers to concrete model IDs, or reference a named profile from YAML. If neither resolves a concrete model ID for the selected tier, return the logical tier and effort with `model_id` set to `null`.
- **Long-prompt head-and-tail truncation**: When a prompt exceeds the configured character threshold, deterministically preserve a head slice and a tail slice joined by an explicit truncation marker, pass the original character count into the **Routing Policy** as a complexity hint, and set `truncated: true` in the **Routing Decision**.
- **Fail-safe Escalation**: When calibrated signal confidence falls below the configured threshold, upgrade the selected **Model Tier** and/or **Effort Level** by one step (clamped to maximum). When the **Decision Engine** times out, errors, or is unreachable, return the configured fail-safe fallback tier and effort. In all escalation cases, set `fallback_applied: true`, populate a clear `notice` field in the response, and emit a structured warning log to `stderr`.

## Testing Decisions

- **What makes a good test**: Tests must assert strictly on external behavior (MCP tool outputs, HTTP auth responses, `stderr` log entries, and `stdout` cleanliness) rather than internal helper functions or private state. Tests should remain green when internal policy or client code is refactored without changing external contracts.
- **Primary testing seam (unit & component tests)**: Introduce a single architectural seam at the **Decision Engine** HTTP boundary (injectable HTTP transport / engine client mock). Drive tests from the top through the MCP tool surface (`route_request`, `get_routing_config`, `laya_decide`, `laya_health`) so that YAML config parsing, prompt truncation, single-pass request construction, deterministic policy mapping, **Model Catalog** resolution, fail-safe **Escalation** (both low-confidence and engine-failure paths), and `stderr` logging are verified together end-to-end without loading model weights.
- **HTTP transport & auth tests**: Exercise the HTTP MCP application layer against the same single **Decision Engine** seam to verify Streamable HTTP routing and optional Bearer-token enforcement.
- **Golden prompt evaluation suite (integration, zero mocks)**: Provide an evaluation suite of ~15–20 representative German, English, and mixed code prompts spanning trivial to critical tasks, executed through `route_request` directly against a live `laya-engine` container to validate and calibrate the YAML **Routing Policy**.
- **Prior art**: This is a greenfield repository with no pre-existing test suite; the `pytest` unit suite and golden evaluation harness establish the project's testing conventions.

## Out of Scope

- Executing downstream LLM completions or acting as an OpenAI/Anthropic-compatible HTTP API proxy.
- Batch routing tools (`route_batch`, `laya_decide_batch`) in v1.
- Fine-tuning, training, or distilling custom Laya checkpoints.
- NVIDIA CUDA / GPU Docker Compose profiles in v1 (architecture remains compatible for a future override).
- Persistent request history, metrics dashboards, or multi-tenant user management.

## Further Notes

- Domain terminology is governed by the project's `GLOSSARY.md` (`Decision Engine`, `Routing Request`, `Routing Signal`, `Model Tier`, `Model Catalog`, `Effort Level`, `Budget Bias`, `Routing Policy`, `Routing Decision`, `Escalation`).
- Key architectural trade-offs are recorded as ADRs for the two-service Compose split and the factored-signal deterministic routing policy.
- Because no external issue tracker is configured in this repository yet, this specification is stored locally. Once an issue tracker is configured via `/setup-matt-pocock-skills`, this spec can be published directly with the `ready-for-agent` label.
