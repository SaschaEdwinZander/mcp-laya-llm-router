# Laya LLM Router

Routes incoming tasks to an appropriate LLM model tier and reasoning effort level using a non-autoregressive decision engine, without executing the downstream LLM calls itself.

## Language

**Decision Engine**:
A non-autoregressive inference model that evaluates typed questions (choice, score, yes/no) over input text in a single pass with calibrated probabilities.
_Avoid_: LLM, classifier, generator

**Routing Request**:
An incoming task description submitted for routing, optionally accompanied by context hints, a **Budget Bias**, or a caller-supplied **Model Catalog**.
_Avoid_: Prompt, query, call

**Routing Signal**:
A single orthogonal property of a **Routing Request** (such as reasoning depth, task complexity, or failure risk) evaluated by the **Decision Engine** to inform a **Routing Decision**.
_Avoid_: Feature, metric, score

**Model Tier**:
A logical capability class (such as fast, balanced, or frontier) that decouples routing rules from concrete provider model identifiers.
_Avoid_: Model size, class, bucket

**Model Catalog**:
A mapping from logical **Model Tiers** (and supported **Effort Levels**) to concrete provider model identifiers, either defined as a profile or supplied by the calling agent in a **Routing Request**.
_Avoid_: Registry, model list, config

**Effort Level**:
The reasoning intensity recommended for executing a **Routing Request** on the selected **Model Tier** (such as low, medium, high, or max).
_Avoid_: Thinking budget, temperature, depth

**Budget Bias**:
A caller-specified preference that shifts the **Routing Policy** toward lower cost, balanced trade-offs, or maximum quality.
_Avoid_: Priority, mode, profile

**Routing Policy**:
A deterministic mapping that translates **Routing Signals**, their calibrated confidence, and any **Budget Bias** into a **Routing Decision**.
_Avoid_: Heuristic, prompt, algorithm

**Routing Decision**:
The router's output pairing a selected **Model Tier**, its resolved model identifier from the active **Model Catalog** (when provided), an **Effort Level**, calibrated confidence, and any **Escalation** notice.
_Avoid_: Prediction, response, result

**Escalation**:
A fail-safe upgrade of a **Routing Decision** to a higher **Model Tier** or **Effort Level** triggered by low confidence or unavailability of the **Decision Engine**, always surfaced with a notice to the caller.
_Avoid_: Fallback, retry, override
