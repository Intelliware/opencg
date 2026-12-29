## 1. Schema, types and configuration

- [x] 1.1 `infra/postgres/init/160_usage_feedback.sql`: `opencg.usage_feedback` with its indexes and the append-only trigger, `opencg.usage_score`, `REVOKE UPDATE, DELETE` on `usage_feedback` and `GRANT DELETE` on `usage_score` (design D3). Idempotent.
- [x] 1.2 `services/pipeline/src/opencg_pipeline/storage/schema.py`: name both tables in the schema check; unit test.
- [x] 1.3 `packages/shared-py/src/opencg_shared/types.py`: `FeedbackRequest`, `FeedbackResponse`; mirror in `packages/shared/src/`.
- [x] 1.4 `packages/shared-py/src/opencg_shared/config.py`: `UsageCfg` (`feedback.max_age_hours`, `score.interval_minutes`, `score.window_days`, `score.min_raters`) and `retrieval.usage_boost` (`enabled: false`, `weight: 0.2`); `opencg.yaml`; config tests.
- [x] 1.5 `packages/shared-py/src/opencg_shared/metrics.py`: `opencg_feedback_total{rating,outcome}` (`ok`, `not_found`, `not_in_retrieval`, `invalid`, `error`) and `opencg_retrieval_usage_boosted_total{outcome}` (`boosted`, `unscored`, `error`), as the "Feedback and usage boost metrics" requirement names them.

## 2. Pipeline: `POST /feedback`

- [x] 2.1 `services/pipeline/src/opencg_pipeline/storage/feedback.py`: the audit-row lookup (design D1), the content-hash read, and the insert of one row per entity in one transaction. Fake `_Pool`/`_Conn` tests recording SQL and args.
- [x] 2.2 `app.py`: `POST /feedback` with the `404 retrieval_not_found` and `422 entity_not_in_retrieval` paths (design D2), the metric, and caller identity from `security.auth_of`.
- [x] 2.3 `security.py`: `ROUTE_ACTIONS[("POST", "/feedback")] = "feedback.submit"`; `infra/opa/data/opencg.json` grants it to `reader` and `admin`; a policy test; `make opa-revision && make opa-test`.
- [x] 2.4 Tests: own retrieval accepted; another principal's, another tenant's, expired and unknown IDs all `404`; a dropped candidate `422`; nothing written on error; `GET /audit/{id}` unchanged.

## 3. MCP server

- [x] 3.1 `services/mcp-server/src/tools.ts`: the tool's schema (`entity_ids`, `notes` max 1,000) and description; argument validation; forward through a new `submitFeedback` in the pipeline client with the caller's authorization; map pipeline error codes.
- [x] 3.2 `tools.test.ts`, `server.test.ts`: the tool is functional; `search` and `get_entity` still `not_implemented_in_mvp`; invalid arguments rejected without a pipeline call; `retrieval_not_found` passed through.

## 4. Worker: the usage score

- [x] 4.1 `services/ingestion/src/opencg_ingestion/enrichment/usage_score.py`: for every tenant with `usage_feedback` or `usage_score` rows, delete then insert in one transaction (design D4); raise on error so the runtime records the failed run.
- [x] 4.2 Register `runtime.every("usage-score", …)` in `enrichment/worker.py`.
- [x] 4.3 Unit tests with a fake pool: latest rating per principal, the rater floor, the formula (0.6875 for three `useful`), content-hash change, out-of-window ratings, a tenant whose ratings all aged out loses its rows, tombstoned entities, rollback on error.

## 5. Pipeline: the usage boost

- [x] 5.1 `services/pipeline/src/opencg_pipeline/stages/usage_boost.py` and its call in `app.py` after entitlement and rerank (if present), before compress (if present) and `assemble` (design D7); span attributes and counter.
- [x] 5.2 Tests: off by default gives identical order; the reorder scenario (0.925 vs about 1.021); a denied candidate's score is never queried; a query error leaves the order unchanged.

## 6. Docs

- [x] 6.1 `docs/MCP.md`, `docs/API.md`, `docs/OPERATIONS.md` (settings, `make db-apply SQL=160_usage_feedback.sql`, why the boost is off, how feedback stays inside entitlement), `docs/ARCHITECTURE.md`, CHANGELOG. Read `docs/STYLE.md` first; `make check-docs`.

## 7. Benchmark row

- [x] 7.1 `bench/seed_feedback.py`: seed development-set feedback as each entitled persona (design D9), with an optional flip rate for the sensitivity seeding; unit tests with recorded responses.
- [x] 7.2 `bench/config.yaml`: the `usage-boost` row; the report prints coverage and development/evaluation answer-document overlap. (Done: the `usage_boost` entry in `bench/config.yaml` and `seed_feedback.coverage_and_overlap`; `report.build` adds a `usage_boost` scorecard block, printed in the Markdown, for a run with the `usage_boost.arm` arm, with offline tests in `bench/tests/test_seed_feedback.py`. Which documents passed the three-rater floor lives in the stack's `usage_score` table, read when the row is first run.)

## 8. Live-stack checks and archive

- [x] 8.1 `make db-apply SQL=160_usage_feedback.sql`; extend `tests/smoke/run.sh`: retrieve, rate as the same principal (`200`), rate as another persona (`404`), rate a dropped candidate (`422`), `UPDATE` on `usage_feedback` refused. (Done: the "Usage feedback" smoke section: own fragment `200`, another principal `404` (the reader token in `oidc` mode, another body principal in `none` mode), a dropped candidate `422`, one row written, `UPDATE` and `DELETE` refused, and `160_usage_feedback.sql` re-applied twice with `make db-apply`'s `psql` call. A fresh CI volume runs the init scripts, so applying 160 to a pre-existing volume isn't proved in CI; passed in CI run https://github.com/Intelliware/opencg/actions/runs/49664797775.)
- [x] 8.2 `make smoke && make e2e` green, with the boost off. (Done: passed in CI run https://github.com/Intelliware/opencg/actions/runs/49664797775.)
- [x] 8.3 Note in the pull request the follow-ups: run the `usage-boost` row and record its ledger entry once `add-benchmark-harness` merges (flipping the default only if kept), and update the `usage-signals` sentence in `add-background-enrichment` D8. (Done: listed under Follow-ups in https://github.com/Intelliware/opencg/pull/95.)
- [x] 8.4 `openspec archive add-usage-feedback` and delete the `ROADMAP.md` item in the same pull request. (Done: archived on 2026-12-28. The smoke's usage-feedback step, merged in #95 and #101, also passed locally on 2026-12-28.)

## Disposition at archive (2026-12-28)

| Task | Disposition |
|---|---|
| 8.1–8.2 Smoke and e2e | Done (CI, and locally on 2026-12-28) |
| 8.3 Follow-up: run the `usage-boost` benchmark row | Open: the row is defined in `bench/config.yaml` (`usage_boost`, arm `A4-usage-boost`) and runs once the `add-benchmark-harness` baseline exists; the boost stays off until that row keeps it |
| 8.4 Archive | Done |
