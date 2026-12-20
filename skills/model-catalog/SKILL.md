---
name: model-catalog
description: >-
  How a calling agent maps its own available LLM models onto laya-mcp's logical
  Model Tiers (fast, balanced, frontier) and passes them via model_catalog or a
  named profile when calling route_request.
---

# Model Catalog Skill

Use this skill whenever you call `route_request` on `laya-mcp` so the router can
return a concrete `model_id` that actually exists in your runtime environment.

## Steps

1. **Discover your available models.**
   Check which LLM models you can invoke in your current agent harness or
   subscription (e.g. fast/cheap model, balanced daily driver, and frontier
   reasoning model).
2. **Map them to the three logical Model Tiers:**
   - `fast`: quick, low-cost model for trivial edits, formatting, and lookups.
   - `balanced`: strong general-purpose coding and analysis model.
   - `frontier`: highest-capability reasoning model for complex architecture,
     security, concurrency, or high-risk changes.
3. **Pass `model_catalog` in `route_request`:**
   ```json
   {
     "prompt": "<task description>",
     "model_catalog": {
       "fast": "<your-fast-model-id>",
       "balanced": "<your-balanced-model-id>",
       "frontier": "<your-frontier-model-id>"
     }
   }
   ```
4. **Alternative — reuse a named profile:**
   Call `get_routing_config` to inspect preconfigured `profiles` (for example
   `anthropic`, `openai`, `gemini`). If one matches your environment,
   pass `"profile": "<profile-name>"` instead of repeating `model_catalog`.
5. **Fallback behavior:**
   If you omit both `model_catalog` and `profile`, `route_request` returns
   `model_id: null` together with the logical `tier` and `effort`, which you
   map yourself.
