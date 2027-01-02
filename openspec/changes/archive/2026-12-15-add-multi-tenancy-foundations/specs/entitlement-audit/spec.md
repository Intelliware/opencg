## MODIFIED Requirements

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

## ADDED Requirements

### Requirement: Audit rows carry the caller's tenant

Every retrieval, access and graph audit row written for a request SHALL carry the caller's tenant, and audit reads MUST return only rows of the caller's tenant.

#### Scenario: Graph write by a second tenant

- **WHEN** an `acme` admin promotes an `acme` concept
- **THEN** the `graph_audit_log` row has tenant `acme`

#### Scenario: Audit read across tenants

- **WHEN** an `acme` caller calls `GET /audit/{id}` with the ID of a `default` row
- **THEN** the response is `404`
