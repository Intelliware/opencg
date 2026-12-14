## Context

`infra/postgres/init/030_audit.sql` creates `opencg.audit_log` as `PARTITION BY RANGE (created_at)` with primary key `(id, created_at)` and a single `DEFAULT` partition. Its comment says "a future enrichment job pre-creates next-week partitions"; none exists. The row trigger `audit_log_no_update` forbids `DELETE`, clearing `legal_hold`, and any change to another column (an `UPDATE` that changes nothing is allowed). In Postgres 16 a row trigger defined on a partitioned table is cloned onto every partition, including ones created later, and so are indexes defined on the parent.

`AuditCfg.retention_days` (default 90) is loaded from `opencg.yaml` but read by nothing. The pipeline is the only writer of `audit_log` (`storage/audit.py`) and already opens a Postgres pool in its lifespan.

**Goals:** every new audit row lands in a weekly partition; partitions exist ahead of time without an operator; retention becomes a safe, documented `DROP` of a whole week that never loses a row under legal hold.

**Non-goals:** automatic dropping of old partitions; moving rows already in the default partition; partitioning `graph_audit_log` or `access_audit_log` (both are plain tables and much smaller); a `TRUNCATE` guard on `audit_log`; admin UI or API for partitions.

## Decisions

### D1. Weekly UTC partitions, named after their Monday

Each partition covers `[Monday 00:00 UTC, next Monday 00:00 UTC)`, computed with `date_trunc('week', ts AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'`, and is named `opencg.audit_log_pYYYYMMDD` after its Monday. The name sorts by time and says exactly which week it holds.

*Alternatives:* monthly partitions (coarser retention, fewer tables; rejected because the schema comment and the roadmap both say weekly); ISO week numbers in the name (`2026w50`), rejected because the ISO year differs from the calendar year around New Year, which confuses operators.

### D2. The logic lives in a SQL function; the pipeline only schedules it

`130_audit_partitions.sql` defines `opencg.ensure_audit_partitions(weeks_ahead int DEFAULT 4) RETURNS TABLE (partition text, action text)`. For each week from the current one through `weeks_ahead` weeks ahead it:

1. returns `exists` if the partition is already there;
2. returns `skipped_default_rows` if `audit_log_default` holds any row in that week's range, because `CREATE TABLE ... PARTITION OF` would fail its default-partition check;
3. otherwise runs `CREATE TABLE IF NOT EXISTS opencg.audit_log_pYYYYMMDD PARTITION OF opencg.audit_log FOR VALUES FROM (...) TO (...)` and returns `created`.

It sets `lock_timeout = '5s'` locally, because creating a partition takes a brief exclusive lock on the parent and the default partition; a timeout raises and is reported by the caller as `lock_timeout`. `weeks_ahead` is clamped to 0–52. The script is idempotent (`CREATE OR REPLACE FUNCTION`) and ends with `SELECT * FROM opencg.ensure_audit_partitions(4);`, so a fresh volume starts with five weekly partitions and an existing one gets them from `make db-apply`.

Keeping the logic in SQL means an operator can run it by hand (`SELECT * FROM opencg.ensure_audit_partitions(8)`) or from their own scheduler, and the pipeline code stays small.

*Alternatives:* `pg_cron` (rejected: it needs `shared_preload_libraries` and a rebuilt Apache AGE image, a new dependency for one weekly job); a separate cron container (rejected: another service in the default stack); Python that builds the DDL (rejected: the logic would be untestable from `psql` and duplicated for operators who schedule it themselves).

### D3. On an existing volume, the current week usually stays in the default partition

On a running deployment the default partition already holds rows for the current week, so step 2 skips it and partitions start from next week. That is expected and the task logs it once at `info`. Rows in the default partition are never moved: moving them needs `DELETE`, which the append-only trigger forbids, and the guarantee matters more than tidiness. The default partition therefore keeps the history written before this change, and it is dropped by nobody (D6).

### D4. The pipeline schedules the function under an advisory lock

A background `asyncio` task, started in `app.py`'s lifespan after the audit pool connects and cancelled on shutdown, runs at startup and then every `audit.partitions.check_interval_hours` (default 24, minimum 1). Each run checks out one connection, opens a transaction on it, and takes `pg_try_advisory_xact_lock` on a fixed key in that transaction; only when it returns true does it call `ensure_audit_partitions` on the same connection and transaction. The lock is released when the transaction ends, so no pooled connection keeps it after release and no other checkout can run the function without it. A session-level `pg_try_advisory_lock` is rejected: it is reentrant and outlives the checkout, and the audit pool has up to four connections. A replica that doesn't get the lock skips that run. With the default four weeks ahead and a daily check, a pipeline down for up to four weeks still finds partitions waiting.

Errors never escape the task: a missing function (`undefined_function`, the script not applied) counts `reason="missing_function"` and logs once per process with the `make db-apply` command; a lock timeout counts `reason="lock_timeout"`; anything else counts `reason="error"`. Retrieval and `/readyz` are unaffected, because a missing weekly partition only means rows land in the default partition, as they do today.

*Alternative:* add the function to `/readyz`'s schema check. Rejected: readiness would fail on every existing volume until the script is applied, for a feature whose absence loses nothing.

### D5. A read-only partition report, not an automatic drop

`opencg.audit_partitions()` returns, per partition of `audit_log` (the default included): `partition`, `range_from`, `range_to` (NULL for the default), `has_legal_hold` (`EXISTS (... WHERE legal_hold)`), and `past_retention`, with `retention_days` passed as an argument (default 90): `false` for the default partition, `false` for every partition when `retention_days` is 0 (0 means nothing is past retention), and otherwise `range_to <= now() - make_interval(days => retention_days)`. The explicit cases keep the value from being NULL for the default partition and from marking every finished week when the argument is 0. It is a `STABLE` SQL function with no side effects.

### D6. Retention is a documented operator procedure

`docs/OPERATIONS.md` gets a "Retention of the retrieval audit log" section:

1. Run `SELECT * FROM opencg.audit_partitions(<retention_days>);`.
2. For each row with `past_retention` true and `has_legal_hold` false: `ALTER TABLE opencg.audit_log DETACH PARTITION opencg.<partition> CONCURRENTLY;`.
   `DETACH PARTITION ... CONCURRENTLY` cannot run inside a transaction block, so run each detach as its own statement (not in `BEGIN`/`COMMIT` or a multi-statement script run as one transaction), and move on only after it returns.
3. Archive the detached table if your records policy requires it (for example `pg_dump -t opencg.<partition>`).
4. Only after the detach has returned: `DROP TABLE opencg.<partition>;`.

A partition with any row under legal hold is never detached or dropped, and the default partition is never dropped. `DROP TABLE` doesn't fire row triggers, which is exactly why partitioning makes retention possible, and also why the step is left to a human with a records policy rather than automated.

`audit.retention_days` keeps its name and default, and no code reads it. The database cannot see `opencg.yaml`, so the operator passes the configured value as the report's argument in step 1; the function's SQL default of 90 is not read from config and is not the configured value. The `opencg.yaml` comment changes from "0 disables pruning" to: "Retention in days for the audit partition report. openCG never drops audit data; pass this value to `opencg.audit_partitions(<retention_days>)` when you follow the retention procedure in docs/OPERATIONS.md. 0 marks nothing as past retention."

*Alternatives:* an automatic drop job (rejected as the default: deleting audit evidence is a records-management decision an open-source default shouldn't make; listed under Open questions); an event trigger blocking `DROP` of a partition with held rows (rejected for now: an event trigger needs superuser to create and cannot see a table's rows before the drop without fragile `ddl_command_start` parsing).

### D7. Configuration and metrics

`AuditCfg` gains `partitions: AuditPartitionsCfg` with `weeks_ahead: int = 4` (0–52) and `check_interval_hours: int = 24` (≥ 1); `opencg.yaml` documents both. Two counters join `opencg_shared/metrics.py`: `opencg_audit_partitions_created_total` (incremented by the number of `created` rows) and `opencg_audit_partition_errors_total{reason}` with `reason` in `missing_function`, `lock_timeout`, `error`. No gauge, so the metric rules for multiprocess services don't apply, and no dashboard change is required.

## Risks / Trade-offs

- **Brief write stall while a partition is created.** `CREATE TABLE ... PARTITION OF` with a default partition takes an `ACCESS EXCLUSIVE` lock on the parent and scans the default partition for conflicting rows. It runs about once a week per new partition; `lock_timeout` bounds the wait, and a timed-out run retries on the next check. As the default partition stops growing, its scan cost stays flat.
- **Clock skew.** A row written with a `created_at` past the last pre-created week still lands in the default partition, which is harmless; that week's partition is then skipped (D2 step 2) and reported.
- **A forgotten `db-apply`.** Existing volumes keep today's behaviour until the script is applied; the counter and a log line with the exact command make this visible.
- **`add-audit-search` (PR #51) adds an index on the parent.** Postgres creates it on existing and future partitions, so neither merge order needs a follow-up.

## Migration Plan

1. Fresh volumes: nothing to do; `130_audit_partitions.sql` runs at init and creates five partitions.
2. Existing volumes: `make db-apply SQL=130_audit_partitions.sql`, then rebuild and restart the pipeline. The current week stays in the default partition (D3).
3. Rollback: stop the pipeline task by reverting the code. The partitions and functions can stay; they are harmless. Dropping the functions is `DROP FUNCTION opencg.ensure_audit_partitions(int), opencg.audit_partitions(int);`. Empty future partitions can be dropped; partitions holding rows follow the retention procedure.

## Open Questions

1. **Automatic retention.** Should a later change add an opt-in drop job (off by default) that follows D6 and refuses partitions with held rows? Conservative default here: no automation, documented procedure only.
2. **Partitioning the other audit logs.** `graph_audit_log` and `access_audit_log` are plain tables. Converting them needs a table rewrite and is left out; raise it as a roadmap item if their volume warrants it.
