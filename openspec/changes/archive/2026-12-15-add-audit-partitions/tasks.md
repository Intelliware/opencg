## 1. Database functions

- [x] 1.1 Add `infra/postgres/init/130_audit_partitions.sql`: `opencg.ensure_audit_partitions(weeks_ahead int DEFAULT 4)` per design D1–D2 (UTC weeks, `audit_log_pYYYYMMDD`, `exists` / `skipped_default_rows` / `created`, `SET LOCAL lock_timeout = '5s'`, clamp 0–52), `opencg.audit_partitions(retention_days int DEFAULT 90)` per D5 (`past_retention` false for the default partition and when `retention_days` is 0, else the `range_to` comparison), and a closing `SELECT * FROM opencg.ensure_audit_partitions(4);`. Re-runnable.
- [x] 1.2 Update the comment in `infra/postgres/init/030_audit.sql` that promises "a future enrichment job" to point at `130_audit_partitions.sql`.
- [ ] 1.3 Against a throwaway Postgres (`docker run` of the `infra/postgres` image on a spare port, never the shared `opencg` stack): apply all init scripts, then check every scenario in the spec's database requirements (fresh partitions, re-run, default-rows skip, DELETE refused, legal hold set and not cleared, report flags, including `audit_partitions(0)` returning `past_retention = false` for every row and the default partition's row being false, not NULL). Record the commands in the PR description.

## 2. Pipeline task, config and metrics

- [x] 2.1 `packages/shared-py/src/opencg_shared/config.py`: `AuditPartitionsCfg` (`weeks_ahead` 0–52 default 4, `check_interval_hours` ≥ 1 default 24) under `AuditCfg.partitions`; `opencg.yaml` documents both and rewrites the `retention_days` comment with the D6 wording (operator passes the value to `opencg.audit_partitions`; openCG never drops audit data).
- [x] 2.2 `packages/shared-py/src/opencg_shared/metrics.py`: `AUDIT_PARTITIONS_CREATED` (`opencg_audit_partitions_created_total`) and `AUDIT_PARTITION_ERRORS` (`opencg_audit_partition_errors_total{reason}`).
- [x] 2.3 `services/pipeline/src/opencg_pipeline/storage/audit_partitions.py`: `run_once(pool, weeks_ahead)` (on one connection and one transaction: `pg_try_advisory_xact_lock`, then, only if it returns true, call the function in that same transaction; count, classify errors per D4, log `skipped_default_rows` once at info) and `maintain(pool, cfg)` (loop with interval, cancellable).
- [x] 2.4 `services/pipeline/src/opencg_pipeline/app.py`: start `maintain` as a task after the audit pool connects; cancel and await it on shutdown.
- [x] 2.5 `services/pipeline/tests/test_audit_partitions.py` with the fake `_Pool`/`_Conn` pattern: lock not acquired skips without calling `ensure_audit_partitions`; the lock and the function call run on the same connection inside one transaction, and no session-level `pg_advisory_unlock` or `pg_try_advisory_lock` is issued (the lock ends with the transaction); created rows counted; `UndefinedFunctionError` → `missing_function` with the db-apply hint; lock timeout → `lock_timeout`; other errors → `error` and the loop continues; config validation bounds. Run `make test-pipeline test-shared`.

## 3. Docs and smoke

- [x] 3.1 `docs/OPERATIONS.md`: remove the "Audit partitioning is planned" known issue and the "only the default partition exists" wording; add "Retention of the retrieval audit log" per D6 (each `DETACH ... CONCURRENTLY` as its own statement outside a transaction, `DROP TABLE` only after it returns), including `make db-apply SQL=130_audit_partitions.sql` for existing volumes and how to run `ensure_audit_partitions` by hand.
- [x] 3.2 `docs/ARCHITECTURE.md`: describe the weekly partitions and the report in the `audit_log` paragraph.
- [x] 3.3 `tests/smoke/run.sh`: after the audit-row check, assert via `psql_value` that next week's `audit_log_p<monday>` exists and carries the cloned `audit_log_no_update` trigger (`pg_trigger` with a non-zero `tgparentid`). On a fresh CI volume, also assert that a `DELETE` of the run's own audit row (in the current week's partition) fails. On an existing volume the current week may still be in the default partition (design D3), so that step is skipped when the row's `tableoid` is `audit_log_default`.
- [x] 3.4 `CHANGELOG.md` entry. Run `make check-docs`, `make check-dashboards`, `make lint`, `make typecheck`.

## 4. Live stack and archive

- [ ] 4.1 On the live stack: `make db-apply SQL=130_audit_partitions.sql`, restart the pipeline, check its log and `/metrics` for the counters, then `make smoke` and `make e2e`.
- [x] 4.2 `openspec archive add-audit-partitions` and delete the item from `ROADMAP.md` in the same PR. (Done: archived on 2026-12-15.)

## Disposition at archive (2026-12-15)

| Task | Disposition |
|---|---|
| 1.3 Throwaway-Postgres scenario check | Carried to roadmap `run-live-stack-checks` |
| 4.1 `db-apply` on an existing volume, pipeline log and counters | Carried to roadmap `run-live-stack-checks`; its smoke and e2e part is covered by CI run 49646261738 |
| 4.2 Archive | Done |
