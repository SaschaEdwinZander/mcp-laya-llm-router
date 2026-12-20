---
name: truncation-recheck
description: >-
  Automatic summarize-and-recheck protocol when route_request reports
  truncated=true: re-route a concise summary, compare both Routing Decisions,
  and either auto-select the higher tier/effort (if opted in) or ask the user
  to decide.
---

# Truncation Recheck Skill

Whenever `route_request` returns `"truncated": true`, the **Decision Engine**
only evaluated a head-and-tail slice of the original prompt. Follow this
protocol before committing to the recommended model and effort:

## Steps

1. **Keep the first Routing Decision (`D1`)** returned for the truncated prompt
   (`tier`, `effort`, `model_id`, `confidence`, `fallback_applied`).
2. **Summarize the task concisely (without truncation):**
   Write a dense summary well under `truncation.max_chars` (target <= 2,500
   characters / ~600–800 tokens) that preserves:
   - overall goal and scope (components, files, integrations),
   - technical complexity and required reasoning depth,
   - failure, security, concurrency, or data-loss risks,
   - constraints and any open ambiguities.
3. **Call `route_request` a second time (`D2`)** with that summary and the
   exact same `model_catalog` / `profile`, `budget_bias`, and `context_hints`.
   Verify that `D2.truncated` is `false`.
4. **Compare `D1` and `D2`:**
   - **If `D1.tier == D2.tier` and `D1.effort == D2.effort`:**
     Both views agree — proceed directly with that recommendation.
   - **If `D1` and `D2` differ:**
     - **User opted into "use the higher of both"** (e.g. user explicitly
       stated to always take the larger model/effort on mismatch):
       Pick `max(D1.tier, D2.tier)` (order: `fast < balanced < frontier`) and
       `max(D1.effort, D2.effort)` (order: `low < medium < high < max`), resolve
       the corresponding `model_id`, and briefly inform the user why the higher
       option was chosen.
     - **Otherwise (default):**
       **Ask the user to decide** before proceeding. Present both `D1`
       (truncated full prompt) and `D2` (untruncated summary) side by side with
       `tier`, `model_id`, `effort`, `confidence`, and `fallback_applied`, and
       let the user pick one (or opt into always taking the higher one).
