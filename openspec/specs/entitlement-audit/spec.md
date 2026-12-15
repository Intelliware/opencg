# entitlement-audit Specification

## Purpose

Record every knowledge-graph state change (concept and relationship promotions, demotions, edits, merges and tombstones) in an append-only audit log, so each review decision stays attributable and inspectable.

## Requirements

### Requirement: Graph audit log

A new append-only table `opencg.graph_audit_log` SHALL capture every state transition on graph artifacts (`concept`, `edge`, `vocab`). It MUST share the same immutability semantics as `opencg.audit_log`: a row-level trigger MUST forbid `DELETE` and forbid `UPDATE` on every column.

Required columns: `id BIGSERIAL`, `created_at TIMESTAMPTZ`, `actor TEXT`, `tenant TEXT`, `target_kind TEXT CHECK (target_kind IN ('concept','edge','vocab'))`, `target_id TEXT`, `from_state TEXT`, `to_state TEXT`, `reason TEXT`, `before JSONB`, `after JSONB`.

#### Scenario: Update forbidden

- **WHEN** any code path attempts to `UPDATE` a row in `graph_audit_log`
- **THEN** the database raises an error and the operation fails

#### Scenario: Delete forbidden

- **WHEN** any code path attempts to `DELETE` a row in `graph_audit_log`
- **THEN** the database raises an error and the operation fails

#### Scenario: Every state transition writes a row

- **WHEN** an admin API endpoint changes a `state` on any graph artifact
- **THEN** a `graph_audit_log` row is written in the same transaction
- **AND** the row contains `before` and `after` JSONB snapshots of the affected artifact

### Requirement: OPA policy service

The compose `dev` profile SHALL include an Open Policy Agent service, pinned to an exact image tag, serving `infra/opa/policies/` and `infra/opa/data/` mounted read-only. It MUST be healthchecked, MUST publish `${OPENCG__OPA__HOST_PORT:-8281}` only on `127.0.0.1` whatever `OPENCG__BIND_ADDRESS` is, and MUST be reachable at `OPENCG__OPA__URL` (default `http://opa:8181`). OPA MUST run with API authorization so that only `POST /v1/data/opencg/...` decision queries and `GET /health` are allowed; any write to policies or data through its API MUST be refused. The pipeline's `/readyz` MUST fail when OPA is unreachable.

#### Scenario: OPA is part of the default stack

- **WHEN** an operator runs `make up-d`
- **THEN** the `opa` service starts and reports healthy
- **AND** the pipeline's `/readyz` returns `200`

#### Scenario: Policy cannot be changed through OPA's API

- **WHEN** a client on the compose network sends `PUT /v1/data/actions` to OPA
- **THEN** OPA responds `401` and later decisions are unchanged

#### Scenario: Readiness fails without OPA

- **WHEN** the `opa` service is stopped
- **THEN** the pipeline's `/readyz` returns `503` naming `opa`

### Requirement: Policy packages and revision

The policies SHALL define two packages: `opencg.entitlement` (retrieval candidates) and `opencg.admin` (API actions). Every decision MUST return the deciding `package` and the policy `revision`. The revision MUST be the SHA-256 of the policy and data files, recorded in `infra/opa/data/opencg.json` as `meta.revision`, and `make opa-test` MUST fail when the recorded revision is stale.

#### Scenario: Stale revision is caught

- **WHEN** a contributor edits `infra/opa/policies/entitlement.rego` without running `make opa-revision`
- **THEN** `make opa-test` fails and names the expected revision

#### Scenario: Decisions carry the revision

- **WHEN** the pipeline requests an entitlement decision
- **THEN** the response contains `package = "opencg.entitlement"` and the current `meta.revision`

### Requirement: OPA-backed entitlement policy

The retrieval pipeline SHALL submit every retrieved candidate to `opencg.entitlement` with the input `{ principal, request, candidates }`, where `principal` carries `id`, `roles`, `tenant` and `auth_method`, and each candidate carries `entity_id`, `classification`, `source` and `source_uri`. The policy MUST return `{allow, reason}` per `entity_id`. Decisions MUST be requested once per request and MUST NOT be cached across requests.

#### Scenario: Policy denies access

- **WHEN** OPA returns `{ allow: false, reason: "classification_restricted" }` for a candidate
- **THEN** the candidate is excluded from the assembled context
- **AND** the audit record contains the policy package, revision, decision and reason for that candidate

#### Scenario: No decision reuse across requests

- **WHEN** the same principal sends the same query twice
- **THEN** the pipeline requests entitlement decisions from OPA for each request

### Requirement: Default entitlement rules

The default policy SHALL allow `public` and `internal` candidates to principals with `reader` or `admin`, and MUST allow `confidential:<domain>` candidates only to principals holding the role `<domain>`. It MUST deny any other classification with `reason = "unknown_classification"`, and MUST deny every candidate to a principal with no recognised role with `reason = "no_role"`. The mapping MUST live in `infra/opa/data/opencg.json` so operators change it without editing Rego.

#### Scenario: Confidential content needs the matching role

- **WHEN** a candidate is classified `confidential:legal` and the principal has roles `["reader"]`
- **THEN** the candidate is denied with `reason = "classification_restricted"`
- **AND** the same candidate is allowed for a principal with roles `["reader","legal"]`

#### Scenario: Unknown classification is denied

- **WHEN** a candidate is classified `secret` and the default data defines no rule for it
- **THEN** the candidate is denied with `reason = "unknown_classification"`, whatever the principal's roles

### Requirement: Fail-closed policy evaluation

When OPA is unreachable, exceeds `OPENCG__OPA__TIMEOUT_MS` (default 2000), or returns no decision for some candidate or action, the calling service SHALL treat the request as denied. `/retrieve` MUST respond `503` with `code = "policy_unavailable"` and no fragments, and MUST still write an `audit_log` row with `outcome = "error"`. Admin endpoints MUST respond `503` with the same code without performing the action.

#### Scenario: OPA down blocks retrieval

- **WHEN** OPA is stopped and a client calls `POST /retrieve`
- **THEN** the response is `503` with `code = "policy_unavailable"`
- **AND** an `audit_log` row is written with `outcome = "error"` and `error_code = "policy_unavailable"`

#### Scenario: Partial decision set is treated as deny

- **WHEN** OPA returns decisions for 9 of 10 candidates
- **THEN** the pipeline responds `503` with `code = "policy_unavailable"` and returns no fragments

### Requirement: Access audit log

A new append-only table `opencg.access_audit_log` SHALL record API authorization decisions, with columns `id BIGSERIAL`, `created_at TIMESTAMPTZ`, `correlation_id`, `service`, `principal`, `roles TEXT[]`, `tenant`, `auth_method`, `action`, `resource`, `decision` (`allow` or `deny`), `reason`, `policy_package` and `policy_revision`. A row-level trigger MUST forbid `UPDATE` and `DELETE`. The init script MUST be safe to re-run against an existing database.

#### Scenario: Access audit rows are immutable

- **WHEN** any code path attempts to `UPDATE` or `DELETE` a row in `access_audit_log`
- **THEN** the database raises an error and the operation fails

#### Scenario: Re-running the init script is safe

- **WHEN** `070_access_audit.sql` is applied to a database that already has the table
- **THEN** it completes without error and existing rows are untouched

### Requirement: What the access audit log records

A row SHALL be written to `access_audit_log` for every `deny` and for every `allow` of a state-changing action (`entity.tombstone`, `graph.write`, `vocab.write`, `ingestion.run`, `audit.legal_hold`), in the same transaction as the action when the action writes to Postgres. Any other allow row MUST be written before the response is sent, so a failed write fails the request instead of returning success. Allowed read actions and authentication failures MUST NOT be written to this table.

#### Scenario: Denied tombstone is recorded

- **WHEN** a principal with roles `["reader"]` calls `DELETE /entities/{id}`
- **THEN** the response is `403` and the entity is unchanged
- **AND** an `access_audit_log` row records the principal, `action = "entity.tombstone"`, `resource = <id>`, `decision = "deny"` and the policy's reason

#### Scenario: Allowed write is recorded with the real actor

- **WHEN** a principal `alice` with role `admin` promotes a candidate edge
- **THEN** an `access_audit_log` row records `principal = "alice"`, `action = "graph.write"`, `decision = "allow"`

#### Scenario: Failed audit write fails the request

- **WHEN** an admin's allowed `vocab.write` succeeds but its `access_audit_log` insert fails
- **THEN** the response is `500`, not `200`

#### Scenario: Reads and bad tokens are not recorded

- **WHEN** a reader lists entities, and separately a client sends an expired token
- **THEN** no `access_audit_log` row is written for either request

#### Scenario: Allowed legal hold is recorded

- **WHEN** an admin places a legal hold on an audit row
- **THEN** an `access_audit_log` row records `action = "audit.legal_hold"` and `decision = "allow"`, written in the hold's transaction

### Requirement: Policy decisions in the retrieval audit record

Every `opencg.audit_log` row written by `/retrieve` SHALL record, for each candidate in `candidate_decisions`, the `decision` (`include`, `deny` or `drop`), the `reason`, and for policy decisions the `policy_package` and `policy_revision`. The row MUST record `auth_method` (`oidc`, `none` or `api_key`) and the principal and roles derived by the pipeline, never values from the request body in `oidc` mode.

#### Scenario: Denied and budget-dropped candidates are distinguishable

- **WHEN** a retrieval returns 10 candidates, the policy denies 2 and the token budget drops 3
- **THEN** `candidate_decisions` lists all 10, with 2 `deny` entries carrying the policy package and revision, 3 `drop` entries with `reason = "budget_exhausted"`, and 5 `include` entries

#### Scenario: Body identity cannot spoof the audit row

- **WHEN** in `oidc` mode a client authenticated as `bob` sends `/retrieve` with `identity.principal = "alice"` in the body
- **THEN** the audit row's principal is `bob`

### Requirement: Graph entitlement decisions

Graph routes SHALL submit the entities behind the concepts and edges they would return to `opencg.entitlement` with the same input shape as retrieval candidates (`entity_id`, `classification`, `source`, `source_uri`) and `request.tool` set to `graph.concepts`, `graph.concept`, `graph.edges`, `graph.traverse` or `graph.write`. The default entitlement rules and data MUST apply unchanged, so an operator changes graph access in the same place as retrieval access.

#### Scenario: Tool name identifies the graph route

- **WHEN** a reader calls `GET /graph/traverse`
- **THEN** OPA receives an entitlement request with `request.tool = "graph.traverse"` and one candidate per entity behind the candidate subgraph

#### Scenario: Data change applies to the graph

- **WHEN** an operator grants the `reader` role `confidential:legal` in `infra/opa/data/opencg.json`
- **THEN** readers see concepts sourced only from `confidential:legal` content without any pipeline change

### Requirement: Denied writes on hidden graph items are audited

When a `graph.write` action is refused because a concept or edge it names is hidden from the caller, the pipeline SHALL write one `access_audit_log` row per hidden ID, with `decision = "deny"`, `reason = "item_not_entitled"`, `action = "graph.write"`, `resource` set to that hidden ID, `policy_package = "opencg.entitlement"` and the `policy_revision` of that decision, before responding.

#### Scenario: Hidden-edge promotion is recorded

- **WHEN** a principal `alice` with roles `["admin","reader"]` tries to promote an edge evidenced only by `confidential:legal` content
- **THEN** an `access_audit_log` row records `principal = "alice"`, `action = "graph.write"`, `resource = <edge id>`, `decision = "deny"`, `reason = "item_not_entitled"`, `policy_package = "opencg.entitlement"` and the revision OPA returned

#### Scenario: Hidden merge member is recorded by its own ID

- **WHEN** `alice` merges visible concept B and hidden concept H into visible concept A
- **THEN** the deny row's `resource` is H's ID, not A's

### Requirement: Entitled classification set

The `opencg.entitlement` package SHALL expose a `classification_filter` rule that, given `{principal, request}` and no candidates, returns `{classifications, package, revision}`: the sorted list of classifications the principal is permitted. It MUST be computed from the same rules as the per-candidate decision, MUST be empty for a principal with no recognised role, and MUST NOT contain an unknown classification.

#### Scenario: Reader gets public and internal

- **WHEN** the pipeline queries `classification_filter` for a principal with roles `["reader"]` under the default data
- **THEN** the result's `classifications` is `["internal", "public"]`
- **AND** the result carries `package = "opencg.entitlement"` and the current `meta.revision`

#### Scenario: A domain role adds its confidential classification

- **WHEN** the pipeline queries `classification_filter` for a principal with roles `["reader", "legal"]`
- **THEN** `classifications` is `["confidential:legal", "internal", "public"]`

#### Scenario: No recognised role gives an empty set

- **WHEN** the pipeline queries `classification_filter` for a principal with roles `["nobody"]`
- **THEN** `classifications` is an empty list

#### Scenario: A malformed answer fails closed

- **WHEN** OPA answers `classification_filter` without a `classifications` list, or with a non-string entry
- **THEN** the policy client raises `PolicyUnavailable`
- **AND** the calling route responds `503` with `code = "policy_unavailable"`

### Requirement: Entitlement depends only on classification and roles

Every `opencg.entitlement` decision SHALL depend only on the candidate's `classification` and the principal. Policy tests MUST check, over every known classification, one unknown classification and a fixed set of role combinations, that a classification is in `classification_filter` exactly when the per-candidate decision allows it, and that candidates differing only in `entity_id`, `source` or `source_uri` get the same decision.

#### Scenario: Filter and decision agree

- **WHEN** `make opa-test` runs the agreement test for roles `["reader", "legal"]` and the classification `confidential:legal`
- **THEN** the classification is in `classification_filter` and `decisions` allows a candidate with it

#### Scenario: A rule on source breaks the build

- **WHEN** a contributor adds an `opencg.entitlement` rule that denies candidates whose `source` is `wiki`
- **THEN** the source-independence test fails in `make opa-test`

### Requirement: Audit search filters

The pipeline SHALL expose `GET /audit/search`, which lists retrieval audit rows from `opencg.audit_log` in the caller's tenant, newest first by `(created_at, id)`, running only `SELECT` statements. It MUST accept these optional filters, combined with AND: `correlation_id`, `principal` and `tool` (exact matches), `entity_id` (rows whose `candidate_ids` contain it), `since` (inclusive) and `until` (exclusive).

#### Scenario: Filters combine

- **WHEN** an admin calls `GET /audit/search?principal=alice&tool=retrieve_for_context&since=2026-12-01T00:00:00Z&until=2026-12-02T00:00:00Z`
- **THEN** every returned row has `principal = "alice"`, `tool = "retrieve_for_context"` and a `created_at` on 1 December 2026 (UTC), in the caller's tenant, newest first

#### Scenario: Entity filter finds denied and returned candidates

- **WHEN** one retrieval returned entity `E1` and another had `E1` denied by policy, and an admin calls `GET /audit/search?entity_id=E1`
- **THEN** both rows are returned, and only the first lists `E1` in `final_entity_ids`

#### Scenario: Another tenant's rows are not found

- **WHEN** an admin in tenant `acme` searches by the correlation ID of a row written in tenant `default`
- **THEN** the response has no items

#### Scenario: Search route is not shadowed

- **WHEN** a client calls `GET /audit/search`
- **THEN** it is handled by the search route and authorised as `audit.search`, not as `GET /audit/{audit_id}`

### Requirement: Audit search paging and fields

`GET /audit/search` SHALL accept `limit` (1 to 200, default 50) and `before` (an opaque keyset cursor) and return `{items, next_cursor}`, where `next_cursor` is `null` on the last page. Each item MUST carry the fields `GET /audit/recent` returns, plus `legal_hold`.

#### Scenario: Pages are stable while rows arrive

- **WHEN** an admin reads a first page with `limit=2`, three new retrievals are audited, and the admin reads again with `before=<next_cursor>`
- **THEN** the second page starts with the row after the last row of the first page, and no row appears on both pages

#### Scenario: Last page has no cursor

- **WHEN** a search matches three rows and the admin calls it with `limit=50`
- **THEN** the response has three items and `next_cursor` is `null`

#### Scenario: Items carry the hold flag

- **WHEN** a search returns a row that is under legal hold
- **THEN** that item has `legal_hold = true`

### Requirement: Audit search input validation

`GET /audit/search` MUST answer `422`, without querying the audit log, for an `entity_id` that is not a UUID, a `since` or `until` without a timezone offset, a `since` not earlier than `until`, an empty text filter, a `limit` outside 1 to 200, or a malformed cursor, including one whose ID is outside 1 to 2⁶³−1.

#### Scenario: Invalid parameters are refused

- **WHEN** an admin calls `GET /audit/search` with `entity_id=abc`, or `since=2026-12-01T00:00:00` (no offset), or `since=2026-12-02T00:00:00Z&until=2026-12-01T00:00:00Z`, or `principal=` (empty), or `limit=500`, or `before=not-a-cursor`
- **THEN** the response is `422` and no audit query runs

### Requirement: Audit search authorisation

`GET /audit/search` SHALL be authorised as the action `audit.search`, which the default policy grants only to `admin`. An allowed search is a read and MUST NOT write an `access_audit_log` row.

#### Scenario: Readers may not search

- **WHEN** a principal with roles `["reader"]` calls `GET /audit/search`
- **THEN** the response is `403` with `code = "forbidden"`
- **AND** an `access_audit_log` row records `action = "audit.search"` and `decision = "deny"`

#### Scenario: Allowed audit search is not recorded

- **WHEN** an admin calls `GET /audit/search` and is allowed
- **THEN** no `access_audit_log` row is written for the search

### Requirement: Audit search returns no document content

`GET /audit/search` SHALL read only `opencg.audit_log` and MUST NOT return document text, titles or snippets. Each item MUST hold only fields that `GET /audit/{audit_id}` returns for the same row, so search reveals nothing beyond `audit.read`. When the policy decision for `audit.search` cannot be made, the route MUST answer `503` with `code = "policy_unavailable"` and no rows.

#### Scenario: Items hold audit fields only

- **WHEN** a search returns a row whose retrieval returned a `confidential:legal` entity
- **THEN** the item holds that entity's ID in `final_entity_ids` and none of the entity's text, title or source URI

#### Scenario: Policy failure returns no rows

- **WHEN** OPA is unreachable and an admin calls `GET /audit/search`
- **THEN** the response is `503` with `code = "policy_unavailable"` and contains no audit rows

### Requirement: Legal hold on retrieval audit rows

The pipeline SHALL expose `POST /audit/{audit_id}/legal-hold`, which sets `legal_hold = true` on that `opencg.audit_log` row in the caller's tenant, changing no other column, and answers `200` with `{id, legal_hold: true, changed}`, where `changed` is `false` when the row was already held. A row that does not exist, or belongs to another tenant, MUST answer `404` and change nothing. No API SHALL clear a legal hold.

#### Scenario: Admin places a hold

- **WHEN** an admin calls `POST /audit/42/legal-hold` for an unheld row in their tenant
- **THEN** the response is `200` with `{"id": 42, "legal_hold": true, "changed": true}`
- **AND** row 42 has `legal_hold = true` and every other column unchanged

#### Scenario: Holding a held row changes nothing

- **WHEN** an admin calls `POST /audit/42/legal-hold` for a row that is already held
- **THEN** the response is `200` with `changed = false` and the row is unchanged

#### Scenario: Missing or foreign row

- **WHEN** an admin in tenant `acme` calls `POST /audit/42/legal-hold` for a row of tenant `default`
- **THEN** the response is `404` and the row is unchanged
- **AND** no `access_audit_log` allow row is written

#### Scenario: Holds cannot be cleared

- **WHEN** any code path attempts `UPDATE opencg.audit_log SET legal_hold = FALSE` on a held row
- **THEN** the database raises an error and the row stays held

### Requirement: Legal hold authorisation and record

`POST /audit/{audit_id}/legal-hold` SHALL be authorised as the state-changing action `audit.legal_hold`, which the default policy grants only to `admin`. The allowed `access_audit_log` row MUST be written in the same transaction as the hold, so a failed insert leaves the row unheld.

#### Scenario: The hold records its actor

- **WHEN** a principal `alice` with role `admin` places a hold on row 42
- **THEN** an `access_audit_log` row records `principal = "alice"`, `action = "audit.legal_hold"`, `resource = "42"` and `decision = "allow"`

#### Scenario: Reader may not place a hold

- **WHEN** a principal with roles `["reader"]` calls `POST /audit/42/legal-hold`
- **THEN** the response is `403`, row 42 is unchanged, and an `access_audit_log` row records `action = "audit.legal_hold"` and `decision = "deny"`

#### Scenario: A failed access audit write leaves no hold

- **WHEN** the hold's `access_audit_log` insert fails inside the transaction
- **THEN** the response is `500` and the row's `legal_hold` is unchanged
