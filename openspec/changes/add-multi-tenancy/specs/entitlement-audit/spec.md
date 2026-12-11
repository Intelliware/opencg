## ADDED Requirements

### Requirement: Tenant mismatch denies a candidate

Every candidate sent to the `opencg.entitlement` package SHALL carry the `tenant` of its catalogue row. The policy MUST deny with reason `tenant_mismatch`, checked before every other reason, any candidate whose `tenant` is missing, empty or different from `input.principal.tenant`.

#### Scenario: Mismatched candidate tenant

- **WHEN** an `admin` principal in tenant `acme` is asked about a `public` candidate with tenant `default`
- **THEN** the decision is `{"allow": false, "reason": "tenant_mismatch"}`

#### Scenario: Missing candidate tenant

- **WHEN** a candidate has no `tenant` field
- **THEN** the decision is `{"allow": false, "reason": "tenant_mismatch"}`

#### Scenario: Matching tenant falls through to the existing rules

- **WHEN** a `reader` principal in tenant `acme` is asked about an `internal` candidate with tenant `acme`
- **THEN** the decision is `{"allow": true, "reason": "allowed"}`

### Requirement: Audit rows carry the caller's tenant

Every retrieval, access and graph audit row written for a request SHALL carry the caller's tenant, and audit reads MUST return only rows of the caller's tenant.

#### Scenario: Graph write by a second tenant

- **WHEN** an `acme` admin promotes an `acme` concept
- **THEN** the `graph_audit_log` row has tenant `acme`

#### Scenario: Audit read across tenants

- **WHEN** an `acme` caller calls `GET /audit/{id}` with the ID of a `default` row
- **THEN** the response is `404`
