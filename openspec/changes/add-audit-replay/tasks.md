Stacked on `add-audit-search` (PR #51): rebase onto `main` once #51 merges, before Phase 1 lands.

## 1. Schema and policy

- [ ] 1.1 Add `infra/postgres/init/120_audit_replay.sql` (re-runnable): `opencg.context_text(tenant, text_sha256, text, first_seen_at)` with primary key `(tenant, text_sha256)`; `opencg.audit_replay_log` (columns in design.md D6) with indexes on `(tenant, created_at DESC)` and `audit_id`; triggers forbidding `UPDATE` and `DELETE` on both; grants repeated as in `070_access_audit.sql`.
- [ ] 1.2 Readiness: add both tables to `services/pipeline/src/opencg_pipeline/storage/schema.py` naming `120_audit_replay.sql`; extend `tests/test_schema.py`.
- [ ] 1.3 Policy: `audit.replay` and `audit.replay_as` (`["admin"]`) in `infra/opa/data/opencg.json` and `infra/opa/demo/opencg-demo.json`; an `audit.replay_as` rule in `infra/opa/policies/admin.rego` with reasons `cross_tenant` and `role_escalation` checked before the role check; cases in `admin_test.rego`; `make opa-revision && make opa-test`.
- [ ] 1.4 `packages/shared-py/src/opencg_shared/authz.py` and its test: the admin decision input accepts an optional `target` (tenant, principal, roles).

## 2. Record replay inputs on every retrieval

- [ ] 2.1 `storage/vector.py` and `stages/hybrid_retrieval.py`: report the sorted collections queried in retrieval telemetry; tests in `test_vector_search_all.py` and `test_hybrid_retrieval.py`.
- [ ] 2.2 `stages/entitle.py` and `stages/assemble.py`: add `score` to every decision and `text_sha256` to each `include`; tests in `test_assemble.py`.
- [ ] 2.3 `util.py`: `snapshot_fingerprint(profile_fingerprint, collections, candidates)` returning `rs1:<sha256>`; tests in `test_util.py`, including the JSONB float round-trip of scores.
- [ ] 2.4 `app.py` `_retrieve`: fill `vector_collection`, `vector_snapshot_id`, `intent_plan.request` and `retriever_versions` (settings, profile fingerprint, policy revision).
- [ ] 2.5 `storage/audit.py` `write`: insert the included fragments' text into `context_text` (`ON CONFLICT DO NOTHING`, one statement) in the audit row's transaction; tests in `test_audit.py` with the fake `_Pool`/`_Conn`, including "store and audit row fail together".

## 3. Split the retrieval core

- [ ] 3.1 `app.py`: extract `retrieve_core(identity, auth_method, params, *, stage)` from `_retrieve` (design.md D8); `_retrieve` keeps the audit write and request metrics.
- [ ] 3.2 Run the whole pipeline test suite unchanged; it must pass before Phase 4.

## 4. Replay

- [ ] 4.1 `storage/audit.py`: `replay_inputs(audit_id, tenant)` (row plus stored texts) and `write_replay(row, on_conn)` (replay log insert in the access-audit transaction).
- [ ] 4.2 New `services/pipeline/src/opencg_pipeline/replay.py`: `reconstruct` (D4), `rerun` via `retrieve_core` with the recorded identity, and `diff` (D7); unit tests in a new `tests/test_replay.py` covering verified, diverged, unverifiable, same, decision change, text change, rank move and score-only change.
- [ ] 4.3 Withholding (D5): one batched entitlement decision for the replayer over the fragments; withheld items carry only ID, hash, decision and `text_withheld: true`; tests prove the outcome doesn't change.
- [ ] 4.4 `audit_routes.py`: `POST /audit/{audit_id}/replay` using #51's audit-ID validator; `audit.replay_as` decision for `rerun`, writing a deny `access_audit_log` row on refusal; `404` for missing or foreign rows; `422` on unknown mode.
- [ ] 4.5 `security.py`: `ROUTE_ACTIONS` entry and `audit.replay` in `STATE_CHANGING`; tests in `test_security.py` and `test_audit_routes.py` (reader 403, `role_escalation`, `cross_tenant`, failed log write is `500` with no fragments).
- [ ] 4.6 Metrics: `opencg_audit_replays_total{mode,outcome}` in `packages/shared-py/src/opencg_shared/metrics.py`; stage `audit_replay` token and cost accounting with span `pipeline.audit_replay`; `make check-dashboards`.
- [ ] 4.7 Wire types for the request and response in `packages/shared-py/src/opencg_shared/types.py` and `packages/shared/src/index.ts`.

## 5. Smoke, docs and roadmap

- [ ] 5.1 `tests/smoke/run.sh`: after the existing audit check, reconstruct the current run's row (expect `verified`), rerun it (expect `same`), check a reader gets `403`, and check an `audit_replay_log` row and an `access_audit_log` allow row exist.
- [ ] 5.2 `docs/API.md` (the route, modes and response), `docs/OPERATIONS.md` (replaying a decision, the two actions, applying `120_audit_replay.sql`, storage sizing query), `docs/ARCHITECTURE.md` (the init script and two tables), `CHANGELOG.md`; `make check-docs`.
- [ ] 5.3 Offline checks: `make ci-static`, pipeline and shared-py tests, `make opa-test`.

## 6. Live stack and archive

- [ ] 6.1 `make db-apply SQL=120_audit_replay.sql`, restart OPA, rebuild the pipeline; `/readyz` is `200`.
- [ ] 6.2 `make smoke` and `make e2e` pass against the live stack.
- [ ] 6.3 `openspec archive add-audit-replay` and delete its `ROADMAP.md` item in the same pull request.
