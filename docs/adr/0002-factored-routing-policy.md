# Use Factored Routing Signals with a Deterministic Policy

Instead of asking Laya to directly choose a vendor model name via a single `choice` question, `laya-mcp` evaluates four orthogonal routing signals (`complexity`, `reasoning_depth`, `failure_risk`, `ambiguity`) in a single Laya forward pass (`POST /v1/systemone`) and maps those signals, calibrated confidences, and any budget bias to a `(Model Tier, Effort Level)` pair via a deterministic, YAML-configured policy. Laya's encoder checkpoints are trained to judge text properties reliably, not to track rapidly changing LLM product names and capabilities across providers.

## Considered Options

- **Direct `choice` over model names**: Fewer moving parts, but couples routing quality to vendor-specific prompt descriptions, breaks when different calling agents have different model catalogs, and makes threshold tuning opaque.
- **Factored signals + deterministic policy**: Leverages Laya's single-pass multi-question inference (no extra forward-pass latency), supports agent-supplied model catalogs cleanly, and makes escalation rules transparent and testable against a golden prompt set.

## Consequences

- Both the Laya signal questions and the policy thresholds live in a mounted YAML config and can be iterated without rebuilding containers or retraining models.
- Every routing decision can expose the exact signal scores and escalation reason for debugging and auditing.
