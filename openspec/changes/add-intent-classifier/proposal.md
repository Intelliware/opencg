# add-intent-classifier

Roadmap item: [`add-intent-classifier`](../../../ROADMAP.md#add-intent-classifier)

Status: approved for implementation under the owner's instruction to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-intent-classifier` (Next band). Pipeline stage 2, intent classification, has never been built: every query gets the same retrieval plan. Dense and keyword search are fused with equal weight, whether the question asks for one exact figure ("What is the EFT cut-off time?"), a concept ("How does the bank treat dormant accounts?") or a code symbol. The audit row records this as `intent_plan: {"mvp": "hybrid_only"}`.

This item is outside the Now band, but it is a retrieval change, so it follows the Now band's rule: it is measured as a benchmark row and kept only if it beats run-to-run noise without raising leaks. Until that row is kept, the classifier is off by default and retrieval is unchanged. It is built now because the owner instructed on 2026-12-08 that the whole roadmap be executed, and because `add-provider-adapters` (PR #45), which this branch is stacked on, gives it the chat-provider seam the Scope asks for ("through a provider adapter").

## What Changes

- **A new stage 2, `intent`, behind `retrieval.intent.enabled` (default `false`).** With the switch off, no model is called and retrieval, the response and the audit row are unchanged, byte for byte.
- **The model picks a label; configuration picks the plan.** The classifier asks a chat model for one intent label from a fixed set (`lookup`, `conceptual`, `code`, `relational`, `general`) and, optionally, preferred source labels. A configured table, `retrieval.intent.plans`, turns the label into a `RetrievalPlan`:
  - leg weights for dense and keyword search, applied as weighted reciprocal rank fusion; a weight of `0` skips that leg (and, for dense, its embedding call);
  - `sources`: a soft boost for fragments from the preferred sources, never a filter;
  - `graph_depth`: recorded in the plan for `add-graph-enriched-retrieval` to read; this change adds no graph leg.
- **Skip rules, with no model call.** Ordered operator rules (`retrieval.intent.rules`, a regular expression and an intent) choose the label directly when they match. A query longer than `retrieval.intent.max_query_chars` skips classification and uses the default plan.
- **Fail open.** A timeout, a provider error, a reply that isn't valid JSON or names an unknown label all fall back to the built-in default plan, which is today's retrieval (equal weights, both legs, no boost). The request never fails because of the classifier.
- **Its own endpoint, `providers.intent`.** The classifier talks to a chat model through the provider registry, using any chat adapter (`ollama`, `openai-compatible`). It does not fall back to `providers.chat`: turning the classifier on sends every query to that endpoint, so the operator names it explicitly. The pipeline refuses to start with the classifier on and `providers.intent` unset.
- **The plan can only reorder what the caller may already see.** It never widens the caller's `filters`, never touches entitlement, and only labels and sources from configuration are accepted from the model. The model sees only the query and the configured source labels and descriptions, never fragments.
- **Token accounting:** a `pipeline.intent` span with model, provider, tokens, latency and cost; `opencg_tokens_total{stage="intent"}` and the cost counters; an `intent` entry in the usage envelope's `by_stage`; the stage latency histogram; and a new counter `opencg_intent_classifications_total{tenant,intent,outcome}`.
- **Audit:** with the classifier on, the row's `intent_plan` holds the outcome, label, rule, leg weights, sources and graph depth, and `model_versions.intent` names the model that classified. No migration: `intent_plan` is already JSONB.
- **Benchmark row `A4-intent`:** A3 against a stack with the classifier on, compared with the current reference row under the keep rule. Its target is entitled accuracy, a one-sided paired t-test at 0.01; the harness's other gated metrics (entitled calculation accuracy, reader-withheld and unanswerable abstention) must be non-inferior at 0.05. Tokens per correct answer and latency are reported, not gated (design D10).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `retrieval-pipeline`: new requirements for the intent stage, its configuration and skip rules, plan execution in hybrid retrieval, fail-open behaviour, token accounting, the audit record and the default-off switch.
- `model-providers`: a `providers.intent` chat endpoint built through the registry, with the same adapter validation as `providers.chat`. These requirements build on the registry that `add-provider-adapters` adds, so this change archives after it.

## Impact

- **New module:** `services/pipeline/src/opencg_pipeline/stages/intent.py` (skip rules, the prompt, reply parsing, the plan table, the stage outcome).
- **Small edits to shared files:**
  - `stages/hybrid_retrieval.py`: `RetrievalOptions` gains the plan's leg weights and source boost; a zero-weight leg is not run;
  - `util.py`: `reciprocal_rank_fusion` takes optional per-list weights (default 1.0, so results are identical without them);
  - `app.py`: one guarded stage-2 block before hybrid retrieval, the plan passed into stage 3, and `intent_plan` / `model_versions.intent` in the audit row;
  - `registry.py`: `build_intent(cfg)`;
  - `opencg_shared/config.py` and `opencg.yaml`: `retrieval.intent.*` and `providers.intent`;
  - `opencg_shared/metrics.py`: one counter;
  - `opencg_shared/types.py`: the `RetrievalPlan` model (pipeline-internal; not on the wire).
- **API and MCP:** no change. `/retrieve` and `retrieve_for_context` keep their inputs and outputs; only `usage.by_stage` gains an `intent` entry when the classifier runs.
- **Data:** no migration, no re-ingest.
- **Dependencies:** none added.
- **Security:** with the classifier on, every query is sent to the `providers.intent` endpoint. If that is a hosted model, queries leave the deployment, which today happens only for ingest-time extraction. The docs say so, and the explicit endpoint is the operator's opt-in (design D5).
- **Docs:** `docs/OPERATIONS.md` (turning it on, the plan table, the egress note, rollback), `docs/ARCHITECTURE.md` (stage 2), `docs/API.md` (the `intent` usage stage), `CHANGELOG.md`.
- **Roadmap:** the item's `Depends on` changes from `none` to `add-provider-adapters, add-benchmark-harness`: the first for the chat-provider seam, the second for the benchmark row the keep decision needs.
- **Overlap with in-flight work:**
  - `add-structured-data-routing` (PR #49) decides, after retrieval, whether a question belongs to a structured-data server, and writes `intent_plan.routing`. This change has no data-question intent and never routes a query elsewhere. Both write keys of the same `intent_plan` object: with the classifier on, its keys replace only the `mvp` marker and `routing` is kept, so #49's exact `{"mvp": "hybrid_only"}` row applies only while the classifier is off (design D11).
  - `add-answerability-check` (PR #38) judges coverage after retrieval with no model call. This change has no "unanswerable" intent and doesn't decide whether to answer. A plan that skips the dense leg leaves no dense score for coverage to read (design D11, risks).
  - `add-chat-model-selection` (PR #47) chooses chat models for the Ask page and says the classifier keeps its own single model. `providers.intent` is that model.
  - `add-graph-enriched-retrieval` (Now) owns any graph leg in retrieval; it can read `graph_depth` from the plan.
- **Rollback:** set `OPENCG__RETRIEVAL__INTENT__ENABLED=false` (or unset it) and restart the pipeline.
