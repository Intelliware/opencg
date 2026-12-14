## ADDED Requirements

### Requirement: Weekly retrieval audit partitions

The database SHALL provide `opencg.ensure_audit_partitions(weeks_ahead int)`, which creates one partition of `opencg.audit_log` per UTC week, from Monday 00:00 UTC to the next Monday, for the current week and the next `weeks_ahead` weeks (clamped to 0–52). Each partition MUST be named `audit_log_pYYYYMMDD` after its Monday. The function MUST return one row per week with `action` `created`, `exists` or `skipped_default_rows`.

#### Scenario: Fresh volume starts with weekly partitions

- **WHEN** Postgres initialises a new volume
- **THEN** `130_audit_partitions.sql` has created partitions for the current week and the next four weeks
- **AND** a row inserted into `opencg.audit_log` with `created_at = now()` is stored in the current week's partition, not in `audit_log_default`

#### Scenario: Re-running is harmless

- **WHEN** `ensure_audit_partitions(4)` runs twice in a row
- **THEN** the second run returns `exists` for every week and creates nothing

### Requirement: Partition creation never moves or deletes audit rows

`ensure_audit_partitions` MUST NOT move, delete or rewrite any row. When `audit_log_default` already holds a row inside a week's range, the function SHALL skip that week, return `skipped_default_rows` for it, and continue with the later weeks. Rows already in the default partition SHALL stay there.

#### Scenario: Existing volume keeps the current week in the default partition

- **GIVEN** `audit_log_default` holds a row written this week
- **WHEN** `ensure_audit_partitions(4)` runs
- **THEN** the current week returns `skipped_default_rows`
- **AND** the next four weeks return `created`
- **AND** the row count of `audit_log_default` is unchanged

### Requirement: New partitions keep the append-only guarantee

Every partition of `opencg.audit_log` SHALL enforce the same immutability as the parent: `DELETE` MUST fail, an `UPDATE` that clears `legal_hold` MUST fail, and an `UPDATE` that changes any column other than `legal_hold` MUST fail.

#### Scenario: Delete on a weekly partition is refused

- **WHEN** a client runs `DELETE` against a row in a weekly partition, directly or through `opencg.audit_log`
- **THEN** the database raises `audit_log: DELETE forbidden` and the row remains

#### Scenario: Legal hold can be set on a weekly partition row

- **WHEN** a client sets `legal_hold = true` on a row in a weekly partition
- **THEN** the update succeeds
- **AND** a later update setting it back to false fails

### Requirement: Scheduled partition maintenance

The pipeline SHALL call `ensure_audit_partitions(audit.partitions.weeks_ahead)` (default 4) at startup and then every `audit.partitions.check_interval_hours` (default 24). Each run MUST take a transaction-scoped Postgres advisory lock and call the function on the same connection and transaction, so only one replica runs it at a time and the lock ends with the run. It SHALL add the number of created partitions to `opencg_audit_partitions_created_total`.

#### Scenario: Only one replica runs maintenance

- **GIVEN** two pipeline replicas start together
- **WHEN** both reach a maintenance run
- **THEN** only the replica holding the advisory lock calls `ensure_audit_partitions`
- **AND** the other skips that run without error

#### Scenario: Created partitions are counted

- **WHEN** a maintenance run returns two `created` rows
- **THEN** `opencg_audit_partitions_created_total` increases by 2

### Requirement: Partition maintenance failures are contained

A failed maintenance run MUST NOT stop the pipeline, fail a request or change `/readyz`. The pipeline SHALL log it and increment `opencg_audit_partition_errors_total{reason}`, with `reason` `missing_function` when the function does not exist, `lock_timeout` when Postgres times out waiting for a lock, and `error` otherwise.

#### Scenario: Script not yet applied on an existing volume

- **GIVEN** an existing volume without `130_audit_partitions.sql`
- **WHEN** the pipeline starts
- **THEN** `/readyz` reports ready and `/retrieve` writes its audit row to the default partition
- **AND** `opencg_audit_partition_errors_total{reason="missing_function"}` increases
- **AND** the log names `make db-apply SQL=130_audit_partitions.sql`

### Requirement: Audit partition report

The database SHALL provide `opencg.audit_partitions(retention_days int)`, a read-only function returning one row per partition of `opencg.audit_log` with `partition`, `range_from`, `range_to`, `has_legal_hold` and `past_retention`. `past_retention` MUST be false for the default partition and, when `retention_days` is 0, for every partition.

#### Scenario: A held partition is flagged

- **GIVEN** a weekly partition older than 90 days holding one row with `legal_hold = true`
- **WHEN** an operator runs `SELECT * FROM opencg.audit_partitions(90)`
- **THEN** that partition's row has `past_retention = true` and `has_legal_hold = true`

#### Scenario: The report changes nothing

- **WHEN** `opencg.audit_partitions(90)` runs
- **THEN** no partition is created, detached or dropped and no row changes

### Requirement: Documented retention keeps rows under legal hold

openCG SHALL NOT drop, detach or delete audit data on its own. `docs/OPERATIONS.md` SHALL document retention as an operator procedure that detaches and drops only partitions the report marks `past_retention` and not `has_legal_hold`, and that never drops the default partition.

#### Scenario: The runbook excludes held partitions

- **WHEN** a reader follows the retention section of `docs/OPERATIONS.md`
- **THEN** each step uses `opencg.audit_partitions` to choose partitions
- **AND** the procedure states that a partition with `has_legal_hold = true` and the default partition are never dropped
