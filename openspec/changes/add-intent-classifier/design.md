# Design: add-intent-classifier

## Context

`/retrieve` runs identity (stage 1), hybrid retrieval (stage 3: dense search in Qdrant and English keyword search in Postgres, fused by reciprocal rank fusion with equal weight), entitlement (5), the optional rerank and compression from `add-rerank-and-compression` (5a, 5b), and assembly (6). Stage 2 was planned in the original vision (`add-foundation` 5.3) as "adapter call → `RetrievalPlan`; skip-rule support" and never built. The audit row's `intent_plan` column holds the constant `{"mvp": "hybrid_only"}`.

`add-provider-adapters` (PR #45, this branch's base) adds the `ChatProvider` protocol (`chat(system, user, response_schema) → ChatResult` with tokens, model, provider and cost) and a registry that builds clients from `providers.*` endpoints with adapter validation at config load.

The benchmark (`add-benchmark-harness`) keeps an A4-onward row only when a one-sided paired test on its target metric rejects at 0.01 against the reference row, with no leak and every other gated metric non-inferior.

## Goals

- Let a query's intent change how dense and keyword results are weighted, behind a switch that is off until a benchmark row is kept.
- Never make retrieval fail, slower than a bounded timeout, or less safe because of the classifier.
- Account for every classifier token like every other model call.

## Non-goals

- Routing a query to another server (`add-structured-data-routing`), deciding answerability (`add-answerability-check`), or adding a graph leg (`add-graph-enriched-retrieval`).
- Query rewriting or expansion, caching classifier results, or per-tenant plan tables.
- Changing the `/retrieve` or MCP contract.

## Decisions

### D1. The model returns a label, configuration returns the plan

The classifier asks for `{"intent": <label>, "sources": [<label>...]}` with a JSON response schema, where `intent` is one of `lookup`, `conceptual`, `code`, `relational`, `general`. The plan comes from `retrieval.intent.plans[<label>]`.

- **Why:** a small enum is easy for a 31B model to produce reliably, cheap in output tokens, and impossible to steer into extreme weights through a crafted query. The plan table is what the benchmark's development slice tunes, without touching the prompt.
- **Alternative:** the model emits weights and depth directly, as `add-foundation` sketched. Rejected: unbounded numbers from a model are hard to test, and prompt injection in the query could set them.

Shipped plan table (tuned on the development slice before the evaluation run):

| intent | dense | keyword | graph_depth |
|---|---|---|---|
| `lookup` | 0.7 | 1.3 | 0 |
| `conceptual` | 1.3 | 0.7 | 0 |
| `code` | 0.8 | 1.2 | 0 |
| `relational` | 1.0 | 1.0 | 1 |
| `general` | 1.0 | 1.0 | 0 |

Config loading refuses a table that lacks any of the five labels, has a weight outside `[0, 4]`, sets both weights to `0`, or has `graph_depth` outside `0..2`.

### D2. The fallback plan is built in, and is today's retrieval

On any failure the stage returns a built-in default plan: dense 1.0, keyword 1.0, no source boost, `graph_depth` 0. It doesn't read `plans.general`, so an operator who edits `general` can't change what "fall back to today's retrieval" means.

### D3. Weighted reciprocal rank fusion; zero skips the leg

`reciprocal_rank_fusion(lists, weights=None)` gives each list's contribution `w / (k + rank + 1)`. With no weights, or all `1.0`, scores are identical to today's, so the switch-off path is unchanged. A weight of `0` means the leg is not run at all: a dense weight of `0` skips the query embedding and the Qdrant search (and so the embedding tokens). The shipped table has no zero weight; a zero is an operator choice.

- **Alternative:** run both legs and only reweight. Rejected as the only option, because skipping the dense leg is the one real saving a plan can make, and the original vision lists stage skipping as a plan outcome.

### D4. Sources are a boost, never a filter

`retrieval.intent.sources` maps source labels (the catalogue's `source` field) to a one-line description. The prompt lists only these; the reply's `sources` is intersected with them. A preferred source multiplies a candidate's fused score by `retrieval.intent.source_boost` (default 1.5). The caller's `filters` always win: when the request has a `source` filter, the plan's sources are ignored.

- **Why a boost:** a wrong guess as a filter would drop the right document; as a boost it only reorders.
- **Today:** every fragment's source is `git`, so the shipped `sources` map is empty and the benchmark row runs without it. It becomes useful once `add-connector-framework` adds other sources.

### D5. A dedicated `providers.intent` endpoint, with no fallback to `providers.chat`

The classifier gets its client from `registry.build_intent(cfg)`, built from `providers.intent` with any chat adapter. With the classifier on and `providers.intent` unset, the pipeline refuses to start and names the setting.

- **Why:** retrieval queries today go only to the embeddings endpoint, usually the local Ollama. `providers.chat` defaults to Ollama Cloud. Falling back to it would silently send every user's question to a hosted model the moment the switch is turned on. An explicit endpoint is the operator's opt-in, and lets the classifier use a small, fast local model while extraction uses a larger one. `add-chat-model-selection` already assumes the classifier keeps its own single model.
- **Alternative:** fall back to `providers.chat` when `providers.intent` is unset. Simpler to configure; listed as open question 1.
- **Validation:** `providers.intent` is checked like `providers.chat` by the same validator: `intent` joins `DEFAULT_ADAPTERS` (default `ollama`) and the `ollama` and `openai-compatible` capability sets, and the registry maps those pairs to the chat clients, and its calls are labelled, priced and traced under its own `provider:model`.

### D6. Skip rules before the model

In order, with no model call:

1. Switch off: the stage doesn't run; no span, no counter, no `by_stage` entry.
2. The query is longer than `max_query_chars` (default 2000): outcome `skipped_long`, default plan.
3. The first `retrieval.intent.rules` entry whose `pattern` (a Python regular expression, compiled at config load) matches the query: outcome `rule`, that entry's `intent`, no sources.
4. Otherwise the model is called.

No rules ship by default; the docs give a code-identifier example (`\w+\.\w+\(|::|\.py\b`). An invalid pattern or an unknown intent in a rule fails config loading.

### D7. Fail open, with a short timeout

The call runs under `asyncio.wait_for` with `retrieval.intent.timeout_seconds` (default 5, under the chat client's own 60). Outcomes: `classified`, `rule`, `skipped_long`, `fallback_timeout`, `fallback_error` (provider or transport error), `fallback_invalid` (not JSON, wrong shape, unknown intent). Every fallback logs a warning without the query text, sets `error.reason` on the span, counts the outcome, and uses the default plan. Tokens of a reply that arrived but was invalid are still counted; a failed call has none to count.

### D8. Token accounting like every other stage

The stage follows hybrid retrieval in `app.py`: it sets `model`, `provider`, `tokens_in`, `tokens_out` and `latency_ms` on the `pipeline.intent` span; calls `record_stage_tokens(stage="intent", ...)`, which only increments `opencg_tokens_total` and the cost counters and returns the cost; sets that cost as `cost_usd` on the span; then calls `observe_stage("intent", ...)` and appends a `StageUsage(stage="intent")` with the same fields to `by_stage`. Rule and skip outcomes record a zero-token `by_stage` entry with no model, so `by_stage` shows the stage ran. A new counter `opencg_intent_classifications_total{tenant,intent,outcome}` (counter only; the pipeline is not multiprocess, but the convention costs nothing) shows how often each label and fallback occurs; its `intent` label is one of the five labels, or `none` on every fallback and on `skipped_long`, never the model's raw text, so its cardinality stays bounded.

### D9. What the audit row records

Switch off: `intent_plan` stays `{"mvp": "hybrid_only"}`. Switch on, the success row and every error row written after the intent stage get the keys below in place of `mvp` (other keys, such as #49's `routing`, are kept; D11). An error row written before the stage, such as `_retrieve`'s pre-stage `policy_unavailable` row (no candidates), keeps `{"mvp": "hybrid_only"}`, and the model is not called:

```json
{"classifier": "1", "outcome": "classified", "intent": "lookup", "rule": null,
 "weights": {"dense": 0.7, "keyword": 1.3}, "sources": [], "graph_depth": 0}
```

`model_versions.intent` names the model only when the model was called and its reply was used. The query is already in the row; the prompt and the raw reply are not stored.

### D10. Benchmark row `A4-intent`

- **Arm:** A3 (openCG today) against a stack started with `OPENCG__RETRIEVAL__INTENT__ENABLED=true` and `providers.intent` set to the benchmark's model, gemma4:31b on Ollama Cloud (the same model the arms answer with, so no new model enters the comparison). The harness already hashes the stack's env files into the run configuration, so the row is distinguishable without a harness change.
- **Reference:** the ledger's current reference row (the most recently kept row).
- **Order:** development-slice rows first to tune the plan table (D1), then three evaluation runs.
- **Target metric:** `entitled_accuracy`, a one-sided paired t-test at the harness's `gain_alpha` of 0.01, with the per-kind breakdown (`lookup`, `synonym`, `multi_hop`, `calculation`, `supersession`) reported so a gain or loss on one kind is visible.
- **Guards:** the harness's other gated metrics, `entitled_calculation_accuracy`, `reader_withheld` and `unanswerable_abstention`, each non-inferior at its pre-registered margin at `guard_alpha` 0.05 (`bench/src/opencg_bench/hypotheses.py` `GATED`, `bench/hypotheses.template.yaml` `keep_rule`).
- **Reported, not gated:** tokens per correct answer (the classifier's tokens reach it through `usage.by_stage`, so its cost is visible) and latency.
- **Keep decision:** if the row is kept, a follow-up pull request flips the default to `true` and names the kept row in the changelog. If not, the switch stays off and the result is recorded in the ledger; the code stays for a later plan table or model.

### D11. Boundaries with neighbouring changes

- `add-structured-data-routing` (PR #49) writes `intent_plan.routing` after coverage. Both build one `intent_plan` dict: it starts as `{"mvp": "hybrid_only"}`; with the classifier on, the D9 keys replace the `mvp` key only, and routing then adds `routing` when it triggers. Neither reads the other's keys. #49's "Not triggered" scenario (`intent_plan` exactly `{"mvp": "hybrid_only"}`) holds only while the classifier is off; whichever change archives second restates that scenario with this condition. There is no `data` intent here: data questions are #49's trigger, not a classifier label.
- `add-answerability-check` (PR #38) computes coverage from the returned fragments and the dense score. When a plan skips the dense leg, `top_dense_score` has nothing to read; that change already treats a missing score as unavailable. The shipped table never skips the dense leg.
- `add-graph-enriched-retrieval` owns the graph leg; `graph_depth` is advisory input for it.
- `add-chat-model-selection` (PR #47) leaves the classifier on its own single model; `providers.intent` is that model.

## Risks and trade-offs

- **Latency:** one chat call per retrieve, up to the timeout (5 s), on the hot path. Mitigated by the timeout, the fail-open fallback, a local model option (D5) and the skip rules. Reported in the benchmark row.
- **Cost:** the classifier adds input and output tokens per retrieve. The keep rule doesn't gate cost; tokens per correct answer is reported in the row, and the keep pull request states it so the owner can refuse a gain that costs too much.
- **Prompt injection:** a query can try to steer the label. The worst outcome is a different weighting among fragments the caller may already read; labels and sources are enums, entitlement is untouched, and filters are never widened.
- **Egress:** with a hosted `providers.intent`, queries leave the deployment. The explicit endpoint, the start-up log line naming it, and the docs make this a deliberate choice.
- **Dense skip and coverage:** see D11.
- **Overfitting the plan table** to the development slice. Mitigated by tuning only on the development slice and keeping the decision on the evaluation set.

## Migration plan

1. Ship with `retrieval.intent.enabled: false` and `providers.intent` unset. Nothing changes for existing deployments.
2. Run `A4-intent` on the benchmark stack.
3. If kept, a separate pull request flips the default (and sets `providers.intent` in the shipped config to a local model, or documents it as required).
4. Rollback at any time: set the switch to `false` and restart the pipeline. No data to migrate back.

## Open questions

1. **Fall back to `providers.chat`?** Conservative default: no, the pipeline refuses to start without `providers.intent`, so no query goes to a hosted model by accident. The owner may prefer the fallback for simpler configuration.
2. **Which model for the benchmark row?** Default: gemma4:31b on Ollama Cloud, the arms' own model, so the comparison has one model. A small local model (for example `gemma3:4b`) would be cheaper and faster, and could be a second development row.
3. **Default when kept.** Under D5, a switch that is on by default would stop every deployment without `providers.intent` from starting. Default: the follow-up that flips the switch also makes an unset `providers.intent` mean "classifier inactive" with a start-up warning, so those deployments keep today's retrieval. The owner may prefer the switch to stay opt-in even after the row is kept.
4. **Timeout value.** Default 5 s. The owner may want a lower bound for interactive use once latency numbers exist.
