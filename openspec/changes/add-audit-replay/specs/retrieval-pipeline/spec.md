## ADDED Requirements

### Requirement: Replay token accounting

The embedding call of an audit replay in `rerun` mode SHALL be counted on `opencg_tokens_total{stage="audit_replay"}` and on the existing `opencg_cost_usd_total` (or `opencg_cost_unpriced_tokens_total` when unpriced), which keep their labels and gain no `stage`, with an OTel span `pipeline.audit_replay`, and MUST NOT be counted under `hybrid_retrieval`. Each replay SHALL increment `opencg_audit_replays_total{mode,outcome}`.

#### Scenario: A rerun is counted as a replay

- **WHEN** an admin reruns an audit row
- **THEN** `opencg_tokens_total{stage="audit_replay",direction="in"}` increases by the embedding call's `tokens_in`
- **AND** `opencg_tokens_total{stage="hybrid_retrieval"}` does not change
- **AND** `opencg_audit_replays_total{mode="rerun"}` increases by 1

## MODIFIED Requirements

### Requirement: API action authorization

Every pipeline route other than `/healthz`, `/readyz` and `/metrics` SHALL map to exactly one action (`retrieve`, `search.vector`, `audit.read`, `audit.search`, `audit.legal_hold`, `audit.replay`, `entity.read`, `entity.tombstone`, `graph.read`, `graph.write`, `vocab.write`, `ingestion.read`, `ingestion.run`) and MUST be authorized by the `opencg.admin` policy before its handler runs. A deny MUST return `403` with `code = "forbidden"` and the policy's reason, without performing the action.

#### Scenario: Reader cannot edit the graph

- **WHEN** a principal with roles `["reader"]` calls `POST /graph/edges/{id}/promote`
- **THEN** the response is `403` with `code = "forbidden"`
- **AND** the edge's state is unchanged and no `graph_audit_log` row is written

#### Scenario: Unmapped route fails the build

- **WHEN** a contributor adds a pipeline route without an action mapping
- **THEN** the route-coverage unit test fails and names the route

#### Scenario: Audit routes have their own actions

- **WHEN** a client calls `GET /audit/search`, `POST /audit/{audit_id}/legal-hold` or `POST /audit/{audit_id}/replay`
- **THEN** the pipeline asks the `opencg.admin` policy for `audit.search`, `audit.legal_hold` or `audit.replay` respectively, not `audit.read`

### Requirement: Readiness requires the current schema

The pipeline's and the ingestion service's `/readyz` SHALL respond `503` when Postgres lacks a table or column that a later init script adds (`060_audit_cost.sql`, `070_access_audit.sql`, `118_audit_replay.sql`), naming the missing objects and the script to apply. Both services share one list, so both wait on `118_audit_replay.sql`.

#### Scenario: Unapplied init script makes the service unready

- **WHEN** an existing volume has `opencg.access_audit_log` but no `opencg.audit_log.auth_method` column
- **THEN** the pipeline's `/readyz` responds `503` naming `opencg.audit_log.auth_method` and `070_access_audit.sql`

#### Scenario: Missing replay tables make both services unready

- **WHEN** an existing volume lacks `opencg.context_text`
- **THEN** the pipeline's and the ingestion service's `/readyz` respond `503` naming `opencg.context_text` and `118_audit_replay.sql`
