## ADDED Requirements

### Requirement: Feedback endpoint bound to the caller's retrieval

`POST /feedback` SHALL accept `correlation_id`, `rating`, optional `notes`, `entity_ids` and `channel`. It MUST find the latest `ok` retrieval audit row with that correlation ID, the caller's tenant and principal, newer than `usage.feedback.max_age_hours`. Omitted `entity_ids` means the row's `final_entity_ids`.

#### Scenario: Valid feedback is recorded

- **WHEN** a reader rates the fragments of their own retrieval from an hour ago
- **THEN** the response is `200` with `feedback_id` and `rated_entity_ids`
- **AND** one `usage_feedback` row per rated entity is written with the audit row's ID

### Requirement: Feedback cannot reach beyond the rater's fragments

`POST /feedback` MUST answer `404 retrieval_not_found` alike for a missing, another principal's, another tenant's or an expired correlation ID, and MUST answer `422 entity_not_in_retrieval` when any rated entity is not in the row's `final_entity_ids`, writing nothing in either case.

#### Scenario: Rating a candidate that entitlement dropped

- **WHEN** a reader's retrieval had a `confidential:legal` candidate denied, and the reader rates that entity ID with the retrieval's correlation ID
- **THEN** the response is `422 entity_not_in_retrieval` and no row is written

#### Scenario: Another principal's correlation ID

- **WHEN** `bob` posts feedback with the correlation ID of `alice`'s retrieval
- **THEN** the response is `404 retrieval_not_found`, the same as for an unknown ID

### Requirement: Feedback is not readable through the API

No pipeline route or MCP tool SHALL return stored ratings, notes or usage scores. Feedback MUST NOT be written to `opencg.audit_log`.

#### Scenario: Audit reads hold no feedback

- **WHEN** a reader calls `GET /audit/{id}` for a retrieval that was later rated with notes
- **THEN** the response contains no rating and no note text

### Requirement: Optional usage boost on entitled candidates

When `retrieval.usage_boost.enabled` is true, retrieval SHALL multiply each entitled candidate's score by `1 + weight × (2 × usage − 1)`, where `usage` is its `usage_score` row's score, then stably re-sort, after entitlement and any rerank and before compression and assembly. It MUST NOT read scores for candidates entitlement denied. The default MUST be `false`.

#### Scenario: Off by default

- **WHEN** usage scores exist and `retrieval.usage_boost` is not configured
- **THEN** retrieval returns the same fragments in the same order as without the scores

#### Scenario: Boost reorders entitled fragments

- **WHEN** the boost is on with `weight = 0.2`, and two entitled candidates score 1.00 and 0.95 with usage scores 0.3125 and 0.6875
- **THEN** their boosted scores are 0.925 and about 1.021, and the second comes first

#### Scenario: Hidden documents have no effect

- **WHEN** the boost is on and a candidate the caller may not read has a high usage score
- **THEN** the caller's fragments and their order are the same as if that candidate had no score

### Requirement: Usage boost failures and telemetry

The boost stage MUST make no model call. It SHALL record `usage_boosted` on the retrieval span. A score read error MUST be logged and counted, and the retrieval MUST continue with the unboosted order.

#### Scenario: Score table unavailable

- **WHEN** the boost is on and the `usage_score` query fails
- **THEN** the retrieval returns `200` with the unboosted order and the error is counted

### Requirement: Feedback and usage boost metrics

The shared metrics module SHALL define `opencg_feedback_total{rating,outcome}`, incremented once per submission with `outcome` in `ok`, `not_found`, `not_in_retrieval`, `invalid`, `error`, and `opencg_retrieval_usage_boosted_total{outcome}`, incremented per candidate with `boosted` or `unscored` and once per failed score read with `error`.

#### Scenario: Errors land on their own series

- **WHEN** a feedback insert fails and, in another request, the boost's score read fails
- **THEN** `opencg_feedback_total{outcome="error"}` and `opencg_retrieval_usage_boosted_total{outcome="error"}` each increment once

## MODIFIED Requirements

### Requirement: API action authorization

Every pipeline route other than `/healthz`, `/readyz` and `/metrics` SHALL map to exactly one action (`retrieve`, `search.vector`, `audit.read`, `audit.search`, `audit.legal_hold`, `audit.replay`, `entity.read`, `entity.tombstone`, `graph.read`, `graph.write`, `vocab.write`, `ingestion.read`, `ingestion.run`, `feedback.submit`) and MUST be authorized by the `opencg.admin` policy before its handler runs. A deny MUST return `403` with `code = "forbidden"` and the policy's reason, without performing the action.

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

### Requirement: Default action permissions

The default `opencg.admin` policy SHALL grant `reader` the actions `retrieve`, `search.vector`, `feedback.submit` and every `*.read` action, and MUST grant `admin` every action. Any action the policy does not know MUST be denied.

#### Scenario: Reader can browse

- **WHEN** a principal with roles `["reader"]` calls `GET /graph/concepts`
- **THEN** the response is `200`

#### Scenario: Admin can tombstone

- **WHEN** a principal with roles `["admin"]` calls `DELETE /entities/{id}` for a current-run entity
- **THEN** the entity is tombstoned

#### Scenario: Reader can rate a retrieval

- **WHEN** a principal with roles `["reader"]` posts valid feedback on their own retrieval
- **THEN** the policy allows `feedback.submit` and the response is `200`
