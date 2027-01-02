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

Retrieval, `GET /entities/{id}` and the graph entitlement helper SHALL submit every candidate to `opencg.entitlement` with the input `{ principal, request, candidates }`, where `principal` carries `id`, `roles`, `tenant` and `auth_method`, and each candidate carries `entity_id`, `classification`, `source`, `source_uri` and `tenant`, the tenant taken from the candidate's database row. The policy MUST return `{allow, reason}` per `entity_id`. `/search/vector` and `GET /entities` SHALL instead ask OPA once per request for the caller's entitled classifications (`entitled_classifications`, which applies `tenant_mismatch` through the principal's tenant) and filter by them in the query (`classification_filter`); `/search/vector` then drops other-tenant and stale hits with `keep_visible_live`. Decisions MUST be requested once per request, never cached across requests.

#### Scenario: Policy denies access

- **WHEN** OPA returns `{ allow: false, reason: "classification_restricted" }` for a candidate
- **THEN** the candidate is excluded from the assembled context
- **AND** the audit record contains the policy package, revision, decision and reason for that candidate

#### Scenario: No decision reuse across requests

- **WHEN** the same principal sends the same query twice
- **THEN** the pipeline requests entitlement decisions from OPA for each request

### Requirement: Default entitlement rules

The policy MUST first deny with `reason = "tenant_mismatch"` a candidate whose `tenant` is missing or not the principal's. It SHALL then allow `public` and `internal` candidates to `reader` or `admin` principals, and `confidential:<domain>` candidates only to principals holding the role `<domain>`. Other classifications MUST get `unknown_classification`, and a principal with no recognised role `no_role`. The mapping MUST live in `infra/opa/data/opencg.json`.

#### Scenario: Confidential content needs the matching role

- **WHEN** a candidate is classified `confidential:legal` and the principal has roles `["reader"]`
- **THEN** the candidate is denied with `reason = "classification_restricted"`
- **AND** the same candidate is allowed for a principal with roles `["reader","legal"]`

#### Scenario: Unknown classification is denied

- **WHEN** a candidate is classified `secret` and the default data defines no rule for it
- **THEN** the candidate is denied with `reason = "unknown_classification"`, whatever the principal's roles

#### Scenario: Mismatched candidate tenant

- **WHEN** an `admin` principal in tenant `acme` is asked about a `public` candidate with tenant `default`
- **THEN** the decision is `{"allow": false, "reason": "tenant_mismatch"}`

#### Scenario: Missing candidate tenant precedes unknown classification

- **WHEN** a candidate classified `secret` has no `tenant` field
- **THEN** the decision is `{"allow": false, "reason": "tenant_mismatch"}`, not `unknown_classification`

#### Scenario: Matching tenant falls through to the existing rules

- **WHEN** a `reader` principal in tenant `acme` is asked about an `internal` candidate with tenant `acme`
- **THEN** the decision is `{"allow": true, "reason": "allowed"}`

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

A row SHALL be written to `access_audit_log` for every `deny` and for every `allow` of a state-changing action (`entity.tombstone`, `graph.write`, `vocab.write`, `ingestion.run`, `audit.legal_hold`, `audit.replay`), in the same transaction as the action when the action writes to Postgres. Any other allow row MUST be written before the response is sent, so a failed write fails the request instead of returning success. Allowed reads and authentication failures MUST NOT be written; a `tenant_unknown` or `vocab_deployment_only` refusal is a deny and MUST be.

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

#### Scenario: Allowed replay is recorded

- **WHEN** an admin replays an audit row
- **THEN** an `access_audit_log` row records `action = "audit.replay"`, `resource = <audit id>` and `decision = "allow"`, written in the replay log's transaction

#### Scenario: Unlisted tenant is recorded as a deny

- **WHEN** a valid token whose tenant is not listed calls `GET /entities`
- **THEN** the response is `403` and an `access_audit_log` row records the principal, `action = "authenticate"`, `decision = "deny"`, `reason = "tenant_unknown"`

### Requirement: Policy decisions in the retrieval audit record

Every `opencg.audit_log` row written by `/retrieve` SHALL record, for each candidate in `candidate_decisions`, the `decision` (`include`, `deny` or `drop`), the `reason`, the fused `score`, and for policy decisions the `policy_package` and `policy_revision`. The row MUST record `auth_method` (`oidc`, `none` or `api_key`) and the principal and roles derived by the pipeline, never values from the request body in `oidc` mode.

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

### Requirement: Replay record on each retrieval

Every `opencg.audit_log` row written by a successful `/retrieve` SHALL record `vector_collection` (the sorted collections searched), `vector_snapshot_id` (`rs1:` plus a SHA-256 over the embedding profile fingerprint, the collections and the ordered candidate IDs and scores), the request's `top_k`, `token_budget` and `filters` under `intent_plan.request`, and the retrieval settings and policy revision under `retriever_versions`.

#### Scenario: Snapshot fields are filled

- **WHEN** a reader retrieves and the request succeeds
- **THEN** the audit row's `vector_snapshot_id` starts with `rs1:` and `vector_collection` is not null
- **AND** `intent_plan.request` holds the request's `top_k`, `token_budget` and `filters`

#### Scenario: Equal candidate lists give equal fingerprints

- **WHEN** two retrievals return the same candidates with the same scores from the same collections and embedding profile
- **THEN** their `vector_snapshot_id` values are equal

### Requirement: Scores and text hashes in candidate decisions

Each entry of `candidate_decisions` SHALL carry the candidate's fused `score`, and each `include` entry MUST carry `text_sha256`, the SHA-256 of the fragment text returned. Audit rows MUST still hold no document text.

#### Scenario: Included fragments are hashed

- **WHEN** a retrieval returns 3 fragments
- **THEN** the 3 `include` entries each hold a `score` and a 64-character hex `text_sha256`
- **AND** no column of the row holds any fragment's text

### Requirement: Fragment text store

The body of every returned fragment SHALL be stored once per tenant in `opencg.context_text`, keyed by `(tenant, text_sha256)`, with one batched insert in the same transaction as the `audit_log` row. A text already stored MUST NOT be written again. The table MUST refuse `UPDATE` and `DELETE` by row trigger and `TRUNCATE` by statement trigger.

#### Scenario: Text is stored with the audit row

- **WHEN** a retrieval returns a fragment whose text is not yet stored
- **THEN** after the response a `context_text` row holds that text under its hash and the request's tenant

#### Scenario: Store and audit row fail together

- **WHEN** the `context_text` insert fails
- **THEN** no `audit_log` row is written for the request and the response is `500`

#### Scenario: Stored text cannot change

- **WHEN** any code path runs `UPDATE`, `DELETE` or `TRUNCATE` on `opencg.context_text`
- **THEN** the database raises an error and the rows are unchanged

### Requirement: Replay route

The pipeline SHALL expose `POST /audit/{audit_id}/replay` with body `{"mode": "reconstruct" | "rerun"}`, default `reconstruct`, for a row in the caller's tenant. A missing row or another tenant's row MUST answer `404`. Replay MUST NOT write to `opencg.audit_log`.

#### Scenario: Foreign row is not found

- **WHEN** an admin in tenant `acme` replays a row of tenant `default`
- **THEN** the response is `404`, no `audit_replay_log` row is written and the pending `audit.replay` allow row is dropped, so no `access_audit_log` row is written

#### Scenario: Unknown mode is rejected

- **WHEN** an admin sends `{"mode": "rewind"}`
- **THEN** the response is `422`

### Requirement: Reconstruct mode

`reconstruct` SHALL rebuild the returned fragments in order from the row's `final_entity_ids`, recorded scores and `context_text`, recompute the context hash, and answer `verified` when it equals `final_context_hash`, `diverged` when it differs or an included text is missing, and `unverifiable` only when the row predates the snapshot (no `rs1:` snapshot ID, or decisions without `score`). A row that included nothing is checked against `hash_context([])`. It MUST NOT call a model or Qdrant.

#### Scenario: Unchanged record verifies

- **WHEN** an admin reconstructs a row written after this change, after the source documents were re-ingested with new text
- **THEN** the outcome is `verified` and the fragments hold the text as originally returned

#### Scenario: Old rows are unverifiable

- **WHEN** an admin reconstructs a row written before this change
- **THEN** the outcome is `unverifiable` and no fragment text is returned

#### Scenario: A retrieval that returned nothing verifies

- **WHEN** an admin reconstructs a row written after this change whose candidates were all denied or dropped
- **THEN** the outcome is `verified`, because the recomputed empty-list hash equals `final_context_hash`, and no fragments are returned

### Requirement: Rerun mode

`rerun` SHALL run the recorded query, tool, `top_k`, `token_budget` and `filters` (current defaults, reported as `unknown`, for any not recorded) through the same retrieval code as `/retrieve`, with entitlement decided by OPA for the recorded principal, tenant, roles and auth method. It MUST write no `audit_log` row and MUST count its embedding tokens under stage `audit_replay`.

#### Scenario: Rerun uses the recorded identity

- **WHEN** an admin reruns a row recorded for `bob` with roles `["reader"]`
- **THEN** the entitlement input for every candidate names principal `bob` with roles `["reader"]`, not the admin

#### Scenario: Rerun leaves no retrieval row

- **WHEN** an admin reruns any row
- **THEN** the number of `audit_log` rows is unchanged

#### Scenario: A row without recorded settings reruns with current defaults

- **WHEN** an admin reruns a row written before this change, which has no `intent_plan.request`
- **THEN** the recorded query and tool run with the current defaults for `top_k`, `token_budget` and `filters`
- **AND** the report lists those settings as `unknown` and no `audit_log` row is written

### Requirement: Divergence report

A `rerun` SHALL answer `same` or `diverged` with the recorded and current `vector_snapshot_id`, candidates `added`, `removed` and `moved`, `decision_changes` with old and new decision and reason, `text_changes` by `text_sha256`, and differing settings and policy revisions. Score changes alone, with equal order and decisions, MUST NOT count as divergence.

#### Scenario: A newly denied document is reported

- **WHEN** a document returned to `bob` has since been reclassified `confidential:legal` and an admin reruns that row
- **THEN** the outcome is `diverged` and `decision_changes` lists the entity going from `include` to `deny` with the policy's reason

#### Scenario: Unchanged corpus is the same

- **WHEN** nothing changed since the recorded retrieval and an admin reruns it
- **THEN** the outcome is `same` and `added`, `removed`, `decision_changes` and `text_changes` are empty

### Requirement: Replay authorisation

`POST /audit/{audit_id}/replay` SHALL be authorised as the state-changing action `audit.replay`. `rerun` MUST also be allowed `audit.replay_as` by `opencg.admin`, with the recorded tenant, principal and roles as the target. The policy MUST deny `cross_tenant` when the target tenant differs from the replayer's and `role_escalation` when a target role isn't the replayer's.

#### Scenario: Reader may not replay

- **WHEN** a principal with roles `["reader"]` replays a row
- **THEN** the response is `403` and an `access_audit_log` row records `action = "audit.replay"` and `decision = "deny"`

#### Scenario: Replay as a more privileged identity is refused

- **WHEN** an admin without role `legal` reruns a row recorded with roles `["reader", "legal"]`
- **THEN** the response is `403` with reason `role_escalation` and no retrieval runs
- **AND** an `access_audit_log` row records `action = "audit.replay_as"` and `decision = "deny"`

#### Scenario: Replay into another tenant is refused

- **WHEN** an admin in tenant `acme` reruns a row whose recorded tenant is `default`
- **THEN** the response is `403` with reason `cross_tenant` and no retrieval runs

### Requirement: Replay text follows the replayer's entitlement

In both modes, disclosure of a fragment's text, title and source URI SHALL require entitlement to the live entity. Reconstruction SHALL also enforce entitlement to the recorded provenance. Any other fragment MUST carry only its entity ID, `text_sha256`, decision and `text_withheld: true`. Outcomes and diffs MUST be computed on the full text either way.

#### Scenario: Confidential text is withheld from an admin without access

- **WHEN** an admin without role `legal` reconstructs a row that returned a `confidential:legal` fragment
- **THEN** that fragment has `text_withheld: true` and none of its text, title or source URI
- **AND** the outcome is the same as when a replayer with access reconstructs it

### Requirement: Replay log

Every allowed replay SHALL write one row to `opencg.audit_replay_log`, which refuses `UPDATE`, `DELETE` and `TRUNCATE` by trigger, with the actor, actor roles, audit row ID, mode, the identity replayed as, the outcome, a divergence summary and the policy revision, in the same transaction as its `access_audit_log` allow row. If either insert fails, the response MUST be `500` with no replay result.

#### Scenario: A rerun is recorded

- **WHEN** `alice` reruns row 42 recorded for `bob`
- **THEN** an `audit_replay_log` row records `actor = "alice"`, `audit_id = 42`, `mode = "rerun"`, `as_principal = "bob"` and the outcome

#### Scenario: Failed log write returns nothing

- **WHEN** the `audit_replay_log` insert fails
- **THEN** the response is `500` and contains no fragments

#### Scenario: The replay log cannot be emptied

- **WHEN** any code path runs `TRUNCATE opencg.audit_replay_log`
- **THEN** the database raises an error and the rows remain

### Requirement: Fragment provenance is specific to the retrieval

Successful retrievals SHALL store the original title, source, source URI and classification by included entity ID, atomically with the audit row and deduplicated bodies. Ordinary audit responses SHALL omit this provenance. Reconstruction MUST use the provenance recorded for that entity in that retrieval.

#### Scenario: Identical bodies have independent provenance

- **WHEN** two returned fragments in one tenant share a text hash and have distinct titles or source URIs
- **THEN** one body is stored for the tenant and hash
- **AND** replay of an entitled fragment returns the metadata recorded for its own entity and retrieval

#### Scenario: Provenance is absent from ordinary audit responses

- **WHEN** a caller reads an audit row through recent, search or detail
- **THEN** the response omits provenance for every fragment

### Requirement: Historical disclosure requires provenance entitlement

Reconstruction MUST require current policy approval of both the recorded provenance and the live entity before returning any historical fragment text or metadata. Missing provenance and missing or tombstoned entities MUST cause withholding. Withholding SHALL preserve the replay outcome.

#### Scenario: Current access cannot reveal a restricted historical version

- **WHEN** an entity's live classification allows the replayer but current policy evaluated on its recorded classification denies the replayer
- **THEN** reconstruction withholds its historical text, title and source URI
- **AND** an intact record can still return `verified`

#### Scenario: Interim record has no provenance

- **WHEN** an audit row contains replay hashes and scores but omits the fragment's recorded provenance
- **THEN** replay can verify the record's body and score
- **AND** the fragment's text, title and source URI are withheld

### Requirement: Audit rows carry the caller's tenant

Every retrieval, access and graph audit row written for a request SHALL carry the caller's tenant, and audit reads MUST return only rows of the caller's tenant.

#### Scenario: Graph write by a second tenant

- **WHEN** an `acme` admin promotes an `acme` concept
- **THEN** the `graph_audit_log` row has tenant `acme`

#### Scenario: Audit read across tenants

- **WHEN** an `acme` caller calls `GET /audit/{id}` with the ID of a `default` row
- **THEN** the response is `404`

### Requirement: Entitlement on entity tombstone

`DELETE /entities/{id}` SHALL submit the entity to the `opencg.entitlement` policy, with `request.tool = "entity.tombstone"`, after the `entity.tombstone` action is allowed and before the entity is changed. The route MUST use the same entitlement helper as `GET /entities/{id}`. When the policy is unavailable or returns no decision, the route MUST respond `503` with `code = "policy_unavailable"` and MUST NOT tombstone the entity.

#### Scenario: Entitled admin tombstones an entity

- **WHEN** a principal with roles `["admin", "reader", "legal"]` calls `DELETE /entities/{id}` on a `confidential:legal` entity
- **THEN** the response is `200` with the tombstoned entity
- **AND** an `access_audit_log` row records `action = "entity.tombstone"`, `decision = "allow"`

#### Scenario: Policy down blocks the tombstone

- **WHEN** OPA is unreachable and an admin calls `DELETE /entities/{id}` on an existing entity
- **THEN** the response is `503` with `code = "policy_unavailable"`
- **AND** the entity's `tombstoned_at` is unchanged

### Requirement: Hidden entity tombstone answers as missing

When the entitlement policy denies the entity, `DELETE /entities/{id}` SHALL respond `404` with the same body as for an entity ID that does not exist. It MUST NOT set `tombstoned_at`, MUST NOT write an `allow` row for the action, and MUST NOT return any of the entity's fields.

#### Scenario: Admin without the classification's role is refused as missing

- **WHEN** a principal with roles `["admin", "reader"]` calls `DELETE /entities/{id}` on a `confidential:legal` entity
- **THEN** the response is `404` with `detail = "entity not found"`
- **AND** the body contains no title, source URI or classification
- **AND** the entity's `tombstoned_at` is unchanged

#### Scenario: Missing and hidden answers match

- **WHEN** the same admin calls `DELETE /entities/{id}` once on a hidden entity and once on an ID that does not exist
- **THEN** both responses have the same status code and body

### Requirement: Denied entity tombstone is audited

A tombstone denied by the entitlement policy SHALL write one `access_audit_log` row with `action = "entity.tombstone"`, `resource = <id>`, `decision = "deny"`, the policy's reason, `policy_package = "opencg.entitlement"` and the policy revision. The row MUST be written before the response is sent; if the write fails the response MUST be `500`.

#### Scenario: Denial is recorded with the entitlement decision

- **WHEN** a principal with roles `["admin", "reader"]` is refused a tombstone on a `confidential:legal` entity
- **THEN** an `access_audit_log` row records the principal, `action = "entity.tombstone"`, `resource = <id>`, `decision = "deny"` and `policy_package = "opencg.entitlement"`
- **AND** no `allow` row is written for that request

#### Scenario: A missing entity writes no row

- **WHEN** an admin calls `DELETE /entities/{id}` on an ID that does not exist
- **THEN** the response is `404`
- **AND** no `access_audit_log` row is written for that request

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
