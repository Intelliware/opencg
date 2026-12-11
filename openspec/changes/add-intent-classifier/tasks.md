# Tasks: add-intent-classifier

Each phase fits one builder session. Run `uv run pytest -q` for the touched package after each phase. Don't start, stop or write to a shared live stack outside phase 6.

## 1. Configuration and the intent endpoint

- [ ] 1.1 `packages/shared-py/src/opencg_shared/config.py`: `RetrievalIntentPlanCfg` (dense, keyword, graph_depth with bounds), `RetrievalIntentRuleCfg` (pattern compiled at load, intent), `RetrievalIntentCfg` (`enabled=False`, `timeout_seconds=5`, `max_query_chars=2000`, `rules=[]`, `sources={}`, `source_boost=1.5`, `plans` with the D1 table); validators for the five labels, both-zero weights and invalid rules (design D1, D6).
- [ ] 1.2 Same file: `ProvidersCfg.intent: ProviderEndpoint | None`; validate its adapter as a chat adapter; `endpoint_for("intent")` fills the chat default adapter (design D5).
- [ ] 1.3 `opencg.yaml`: the `retrieval.intent` block (off) and a commented `providers.intent` example; `.env.example`: commented `OPENCG__RETRIEVAL__INTENT__ENABLED` and `OPENCG__PROVIDERS__INTENT__*` lines with `<API_KEY>` placeholders.
- [ ] 1.4 `packages/shared-py/tests/`: config tests for every scenario under "Intent labels and the plan table", "Intent skip rules" (invalid rule) and "Intent endpoint".

## 2. Registry and weighted fusion

- [ ] 2.1 `services/pipeline/src/opencg_pipeline/registry.py`: `build_intent(cfg) -> ChatProvider | None` through `_build("chat", ...)` with the intent endpoint and its own log line.
- [ ] 2.2 `services/pipeline/src/opencg_pipeline/app.py` start-up: with the switch on and no `providers.intent`, exit with an error naming it; close the client on shutdown.
- [ ] 2.3 `services/pipeline/src/opencg_pipeline/util.py`: `reciprocal_rank_fusion(..., weights=None)`; unit test that weights of 1.0 equal today's scores.
- [ ] 2.4 `services/pipeline/src/opencg_pipeline/stages/hybrid_retrieval.py`: `RetrievalOptions` gains `dense_weight`, `keyword_weight`, `boost_sources`, `source_boost`; a zero-weight leg isn't run (no embedding call for dense); the boost is skipped when `filters` has `source`. Tests with the fake pool pattern (`services/pipeline/tests/test_catalog.py`).
- [ ] 2.5 Registry and start-up tests for "Registry builds the intent client".

## 3. The intent stage

- [ ] 3.1 `services/pipeline/src/opencg_pipeline/stages/intent.py`: `RetrievalPlan` and `DEFAULT_PLAN`; skip rules; the fixed prompt and response schema; reply parsing and source intersection; `asyncio.wait_for` timeout; the six outcomes (design D2, D6, D7).
- [ ] 3.2 `RetrievalPlan` in `packages/shared-py/src/opencg_shared/types.py` (pipeline-internal, not on `RetrievalResponse`).
- [ ] 3.3 `services/pipeline/tests/test_intent.py` with a fake `ChatProvider`: each outcome, unknown source dropped, edited `general` not used as fallback, invalid reply tokens kept, and the prompt holding no fragment, principal, tenant or role.

## 4. Wire into `/retrieve`, accounting and audit

- [ ] 4.1 `app.py`: a guarded stage-2 block before hybrid retrieval with a `pipeline.intent` span, `record_stage_tokens(stage="intent")`, `observe_stage("intent")` and a `StageUsage` entry; pass the plan into `RetrievalOptions`.
- [ ] 4.2 `packages/shared-py/src/opencg_shared/metrics.py`: `opencg_intent_classifications_total{tenant,intent,outcome}` and a helper; warning logs without the query text.
- [ ] 4.3 `app.py`: `intent_plan` and `model_versions.intent` in the success row and in `_write_error_audit` (design D9); unchanged `{"mvp": "hybrid_only"}` with the switch off.
- [ ] 4.4 Pipeline tests: switch off is byte-for-byte unchanged (response and audit row); classified, rule and fallback requests return 200; token counter, `by_stage` and audit contents; a denied candidate stays denied under a boosting plan.
- [ ] 4.5 `infra/grafana/dashboards/`: a classification-outcome panel on the pipeline dashboard; `make check-dashboards`.

## 5. Documentation

- [ ] 5.1 `docs/OPERATIONS.md`: turning the classifier on, `providers.intent`, the plan table, skip rules with the code-identifier example, the egress note for hosted endpoints, and rollback.
- [ ] 5.2 `docs/ARCHITECTURE.md` (stage 2) and `docs/API.md` (the `intent` usage stage); `CHANGELOG.md`.
- [ ] 5.3 `make check-docs`, `make ci-static`.

## 6. Live-stack checks and the benchmark row

- [ ] 6.1 With the switch off: `make smoke` and `make e2e` pass unchanged.
- [ ] 6.2 With the switch on and `providers.intent` set: a smoke check that `/retrieve` returns an `intent` usage entry, the audit row carries `intent_plan.outcome`, and the counter moves; then point `providers.intent` at an unreachable URL and check `/retrieve` still returns 200 with `fallback_error`.
- [ ] 6.3 Development-slice rows for `A4-intent` to tune the plan table (design D10); record the chosen table in `opencg.yaml` and the design.
- [ ] 6.4 Evaluation run (three runs) against the ledger's reference row; record the keep decision in the ledger. Keep the default off unless the row is kept; a kept row's default flip is its own pull request (design D10, open question 3).

## 7. Archive

- [ ] 7.1 After `add-provider-adapters` is archived: `openspec archive add-intent-classifier`, and delete the `add-intent-classifier` item from `ROADMAP.md` in the same pull request.
