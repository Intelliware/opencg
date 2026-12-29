## MODIFIED Requirements

### Requirement: Fail-closed policy evaluation

When OPA is unreachable, exceeds `OPENCG__OPA__TIMEOUT_MS` (default 2000), or returns no decision for some candidate or action, the calling service SHALL treat the request as denied. `/retrieve` MUST respond `503` with `code = "policy_unavailable"` and no fragments, and MUST still write an `audit_log` row with `outcome = "error"`. Admin endpoints MUST respond `503` with the same code without performing the action. The one exception is the `route.structured` decision, which `/retrieve` requests only after its own action and entitlement decisions succeeded: when that decision fails, only routing is denied, and `/retrieve` returns its fragments with `routing: null`.

#### Scenario: OPA down blocks retrieval

- **WHEN** OPA is stopped and a client calls `POST /retrieve`
- **THEN** the response is `503` with `code = "policy_unavailable"`
- **AND** an `audit_log` row is written with `outcome = "error"` and `error_code = "policy_unavailable"`

#### Scenario: Partial decision set is treated as deny

- **WHEN** OPA returns decisions for 9 of 10 candidates
- **THEN** the pipeline responds `503` with `code = "policy_unavailable"` and returns no fragments

#### Scenario: Routing decision fails after entitlement succeeded

- **WHEN** a `/retrieve` call's entitlement succeeds, routing triggers, and the `route.structured` decision fails
- **THEN** the response is `200` with the entitled fragments and `routing: null`
- **AND** no request is sent to the structured-data server

### Requirement: What the access audit log records

A row SHALL be written to `access_audit_log` for every `deny` and for every `allow` of a state-changing action (`entity.tombstone`, `graph.write`, `vocab.write`, `ingestion.run`, `audit.legal_hold`, `audit.replay`), in the same transaction as the action when the action writes to Postgres. An `allow` of `route.structured` for a forward to the structured-data server SHALL be written before the question is sent, and a failed write MUST stop the forward. Any other allow row MUST be written before the response is sent, so a failed write fails the request instead of returning success. Allowed reads, a `route.structured` allow that only returns a hint, and authentication failures MUST NOT be written; a `tenant_unknown` or `vocab_deployment_only` refusal is a deny and MUST be.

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

#### Scenario: Forward recorded before it is sent

- **WHEN** `alice` asks a question that the pipeline forwards to the structured-data server named `auto-ontology`
- **THEN** an `access_audit_log` row records `principal = "alice"`, `action = "route.structured"`, `resource = "auto-ontology"`, `decision = "allow"`, written before the server receives the question

#### Scenario: Hint not recorded

- **WHEN** an allowed `route.structured` decision returns only a hint
- **THEN** no `access_audit_log` row is written for it
