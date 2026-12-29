## ADDED Requirements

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
