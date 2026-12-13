# Tasks: add-intent-classifier

Each phase fits one builder session. Run `uv run pytest -q` for the touched package after each phase. Don't start, stop or write to a shared live stack outside phase 6.

## 1. Configuration and the intent endpoint

- [x] 1.1 `packages/shared-py/src/opencg_shared/config.py`: `RetrievalIntentPlanCfg` (dense, keyword, graph_depth with bounds), `RetrievalIntentRuleCfg` (pattern compiled at load, intent), `RetrievalIntentCfg` (`enabled=False`, `timeout_seconds=5`, `max_query_chars=2000`, `rules=[]`, `sources={}`, `source_boost=1.5`, `plans` with the D1 table); validators for the five labels, both-zero weights and invalid rules (design D1, D6).
- [x] 1.2 Same file: `ProvidersCfg.intent: ProviderEndpoint | None`; add `"intent": "ollama"` to `DEFAULT_ADAPTERS` and `intent` to the `ollama` and `openai-compatible` sets in `ADAPTER_CAPABILITIES` (both tables, or the `_adapters_serve_their_capability` validator refuses every intent endpoint), so `endpoint_for("intent")` and the validator work unchanged (design D5).
- [x] 1.3 `opencg.yaml`: the `retrieval.intent` block (off) and a commented `providers.intent` example; `.env.example`: commented `OPENCG__RETRIEVAL__INTENT__ENABLED` and `OPENCG__PROVIDERS__INTENT__*` lines with `<API_KEY>` placeholders.
- [x] 1.4 `packages/shared-py/tests/`: config tests for every scenario under "Intent labels and the plan table", "Intent skip rules" (invalid rule) and "Intent endpoint".

## 2. Registry and weighted fusion

- [x] 2.1 `services/pipeline/src/opencg_pipeline/registry.py`: `CLIENTS` maps `("ollama", "intent")` and `("openai-compatible", "intent")` to `OllamaChat` and `OpenAICompatibleChat`; `build_intent(cfg) -> ChatProvider | None` calls `_build("intent", ...)` with the chat timeout, so the log key `("intent", adapter, provider, model)` gives it its own start-up line even when it names the same model as `providers.chat` (`_build("chat", ...)` would skip it).
- [x] 2.2 `services/pipeline/src/opencg_pipeline/app.py` start-up (`build_intent_for`, kept out of `registry.py` so ingestion, which imports the registry, needn't be given intent settings): with the switch on and no `providers.intent`, exit with an error naming it; close the client on shutdown.
- [x] 2.3 `services/pipeline/src/opencg_pipeline/util.py`: `reciprocal_rank_fusion(..., weights=None)`; unit test that weights of 1.0 equal today's scores.
- [x] 2.4 `services/pipeline/src/opencg_pipeline/stages/hybrid_retrieval.py`: `RetrievalOptions` gains `dense_weight`, `keyword_weight`, `boost_sources`, `source_boost`; a zero-weight leg isn't run (no embedding call for dense); the boost is skipped when `filters` has `source`. Tests with the fake pool pattern (`services/pipeline/tests/test_catalog.py`).
- [x] 2.5 Registry and start-up tests for "Registry builds the intent client".

## 3. The intent stage

- [x] 3.1 `services/pipeline/src/opencg_pipeline/stages/intent.py`: `RetrievalPlan` and `DEFAULT_PLAN`; skip rules; the fixed prompt and response schema; reply parsing and source intersection; `asyncio.wait_for` timeout; the six outcomes (design D2, D6, D7).
- [x] 3.2 `RetrievalPlan` in `packages/shared-py/src/opencg_shared/types.py` (pipeline-internal, not on `RetrievalResponse`).
- [x] 3.3 `services/pipeline/tests/test_intent.py` with a fake `ChatProvider`: each outcome, unknown source dropped, edited `general` not used as fallback, invalid reply tokens kept, and the prompt holding no fragment, principal, tenant or role.

## 4. Wire into `/retrieve`, accounting and audit

- [x] 4.1 `stages/intent.py` `stage(...)` (called from a guarded stage-2 block in `app.py` before hybrid retrieval): set `model`, `provider`, `tokens_in`, `tokens_out`, `latency_ms` on the `pipeline.intent` span, call `record_stage_tokens(stage="intent")` and set its returned cost as `cost_usd`, then `observe_stage("intent")` and append a `StageUsage` entry (design D8); pass the plan into `RetrievalOptions`.
- [x] 4.2 `packages/shared-py/src/opencg_shared/metrics.py`: `opencg_intent_classifications_total{tenant,intent,outcome}` and a helper that takes only a configured label or `none` (every fallback and `skipped_long`), never a raw reply; warning logs without the query text.
- [x] 4.3 `app.py`: build `intent_plan` as one dict; with the switch on, the classifier keys replace `mvp` and other keys (`routing`) are kept; `model_versions.intent` in the success row and in error rows written after the stage (design D9, D11). The pre-stage `policy_unavailable` row and every row with the switch off keep `{"mvp": "hybrid_only"}`. Endpoint tests for both, and for a classified row with `routing`.
- [x] 4.4 Pipeline tests: switch off is byte-for-byte unchanged (response and audit row); classified, rule and fallback requests return 200; token counter, `by_stage` and audit contents; a denied candidate stays denied under a boosting plan.
- [x] 4.5 `infra/grafana/dashboards/`: a classification-outcome panel on the pipeline dashboard; `make check-dashboards`.

## 5. Documentation

- [x] 5.1 `docs/OPERATIONS.md`: turning the classifier on, `providers.intent`, the plan table, skip rules with the code-identifier example, the egress note for hosted endpoints, and rollback.
- [x] 5.2 `docs/ARCHITECTURE.md` (stage 2) and `docs/API.md` (the `intent` usage stage); `CHANGELOG.md`.
- [x] 5.3 `make check-docs`; `make ci-static` runs in the final checks.

## 6. Live-stack checks and the benchmark row

- [ ] 6.1 With the switch off: `make smoke` and `make e2e` pass unchanged. (Owner, live stack: `make up-d && make smoke && make e2e`.)
- [ ] 6.2 (Owner, live stack: set `OPENCG__RETRIEVAL__INTENT__ENABLED=true` and `OPENCG__PROVIDERS__INTENT__*` in `.env`, then `make up-d`, extend `tests/smoke/run.sh` and run `make smoke`; this smoke check isn't written yet.) With the switch on and `providers.intent` set: a smoke check that `/retrieve` returns an `intent` usage entry, the audit row carries `intent_plan.outcome`, and the counter moves; then point `providers.intent` at an unreachable URL and check `/retrieve` still returns 200 with `fallback_error`.
- [ ] 6.3 (Owner, paid: `make bench` with the `A4-intent` configuration.) Development-slice rows for `A4-intent` to tune the plan table (design D10); record the chosen table in `opencg.yaml` and the design.
- [ ] 6.4 (Owner, paid: `make bench` three times, then `make bench-report`.) Evaluation run (three runs) against the ledger's reference row; record the keep decision in the ledger. Keep the default off unless the row is kept; a kept row's default flip is its own pull request (design D10, open question 3).

## 7. Archive

- [ ] 7.1 After `add-provider-adapters` is archived (and, if `add-structured-data-routing` archives later, its "Not triggered" scenario already carries the classifier-off condition added in this change): `openspec archive add-intent-classifier`, and delete the `add-intent-classifier` item from `ROADMAP.md` in the same pull request.
