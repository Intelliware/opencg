## MODIFIED Requirements

### Requirement: What the access audit log records

A row SHALL be written to `access_audit_log` for every `deny` and for every `allow` of a state-changing action (`entity.tombstone`, `graph.write`, `graph.import`, `vocab.write`, `ingestion.run`, `audit.legal_hold`, `audit.replay`), in the same transaction as the action when the action writes to Postgres. Any other allow row MUST be written before the response is sent, so a failed write fails the request instead of returning success. Allowed reads and authentication failures MUST NOT be written; a `tenant_unknown` or `vocab_deployment_only` refusal is a deny and MUST be.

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

#### Scenario: An allowed import is recorded with the import

- **WHEN** a principal `alice` with role `admin` imports an Ossie model
- **THEN** an `access_audit_log` row records `principal = "alice"`, `action = "graph.import"`, `decision = "allow"`, in the import's transaction when it writes, or before the response when it is `unchanged`
