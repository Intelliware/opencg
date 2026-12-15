Roadmap item: [`add-audit-partitions`](../../../ROADMAP.md#add-audit-partitions)

## Why

Roadmap item `add-audit-partitions` (Next band; from `add-foundation` task 2.2 and the known issue in `docs/OPERATIONS.md`). `opencg.audit_log`, the retrieval audit log, is range-partitioned on `created_at` so that retention can drop a week at a time instead of deleting rows, which its append-only trigger forbids. But only `audit_log_default` exists, and nothing creates weekly partitions, so every row lands in the default partition. Retention is therefore impossible without breaking the append-only guarantee, and the default partition grows without bound. `opencg.yaml` also carries `audit.retention_days: 90` with the comment "0 disables pruning", yet nothing reads it, so operators are told pruning happens when it doesn't.

The item sits in Next, outside the Now band's benchmark programme. It changes no retrieval behaviour, so it isn't measured as a benchmark row and doesn't wait for the programme.

## What Changes

- **A re-runnable init script, `infra/postgres/init/130_audit_partitions.sql`,** defining `opencg.ensure_audit_partitions(weeks_ahead int)`. It creates one partition per UTC ISO week (Monday 00:00 to the next Monday), named `audit_log_pYYYYMMDD` after the week's Monday, for the current week and the next `weeks_ahead` weeks. It skips a week that exists, and skips (and reports) a week for which the default partition already holds rows, because Postgres refuses that partition. It moves no rows and deletes nothing. The script calls it once, so a fresh volume starts with partitions.
- **A read-only report, `opencg.audit_partitions()`,** listing each partition with its range, whether it holds any row under `legal_hold`, and whether it is past retention. It never drops anything.
- **A pipeline maintenance task** started in the pipeline's lifespan: at startup and then every `audit.partitions.check_interval_hours` (default 24), it calls `ensure_audit_partitions(audit.partitions.weeks_ahead)` (default 4) under a Postgres advisory lock, so several pipeline replicas don't race. A failure is logged and counted and never stops the pipeline or fails a retrieval.
- **Two counters** in `opencg_shared.metrics`: `opencg_audit_partitions_created_total` and `opencg_audit_partition_errors_total{reason}`.
- **Retention is documented, not automated.** `docs/OPERATIONS.md` gains a retention procedure: run the report, detach a partition past retention that holds no row under legal hold, archive it if your policy says so, then drop it. A partition holding any held row is never dropped. `audit.retention_days` keeps its name and default (90), but no code reads it: the database cannot see `opencg.yaml`, so the operator passes the configured value into the report (`opencg.audit_partitions(<retention_days>)`). The function's SQL default of 90 is not the configured value. The `opencg.yaml` comment is rewritten to say this and that openCG never drops audit data itself.
- **Docs:** `docs/OPERATIONS.md` removes the "partitioning is planned" known issue; `docs/ARCHITECTURE.md` describes the weekly partitions.
- **No change to the append-only guarantees.** The immutability trigger on `audit_log` is cloned onto every new partition by Postgres, and a spec scenario and a smoke check prove it. Rows already in the default partition stay there.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `entitlement-audit`: adds requirements for weekly audit partitions, their scheduled pre-creation, immutability on new partitions, the partition report, and the documented retention procedure that keeps rows under legal hold.

## Impact

- **Roadmap:** `add-audit-partitions` goes to `proposed`. Its Scope already says "pre-create weekly partitions on a schedule and document retention"; this change stays inside it and adds the legal-hold constraint that `add-audit-search` (PR #51) also proposes to write into the item.
- **Neighbours:** `add-audit-search` (PR #51) adds `115_audit_search.sql`, a GIN index on `audit_log.candidate_ids`, and a legal-hold route. An index created on the partitioned parent is created on every new partition automatically, so the two changes compose in either merge order. `add-ossie-import` (PR #53) uses `120_`; this change uses `130_`. `graph_audit_log` and `access_audit_log` are not partitioned and stay as they are (design.md, Non-goals).
- **Database:** `130_audit_partitions.sql`. Existing volumes apply it with `make db-apply SQL=130_audit_partitions.sql`; until then the pipeline's task logs `missing_function` and the default partition keeps working as today.
- **Pipeline:** a new `storage/audit_partitions.py` and a background task in `app.py`'s lifespan.
- **Config:** `audit.partitions.weeks_ahead` and `audit.partitions.check_interval_hours` in `AuditCfg` and `opencg.yaml`.
- **Tests:** pipeline unit tests with the fake `_Pool`/`_Conn` pattern; a smoke step that checks next week's partition exists and that a `DELETE` on a weekly partition is refused.
