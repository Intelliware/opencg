## ADDED Requirements

### Requirement: Tenant-scoped graph routes

Every `/graph` route SHALL read and change only concepts, edges, sources and evidence in the caller's tenant, including traversal and the AGE Cypher it runs. A concept or edge ID from another tenant MUST get the same status and body as a missing one, and a write on it MUST change nothing.

#### Scenario: Concept detail by another tenant's ID

- **WHEN** an `acme` caller calls `GET /graph/concepts/{id}` with the ID of a `default` concept
- **THEN** the response matches the response for a random UUID

#### Scenario: Same concept name in two tenants

- **WHEN** both tenants have a concept named `Payments Gateway` and an `acme` caller lists concepts
- **THEN** only the `acme` concept is listed and `total` counts only `acme` concepts

#### Scenario: Traversal stays in the tenant

- **WHEN** an `acme` caller traverses from an `acme` concept
- **THEN** no concept or edge from `default` appears in the result

### Requirement: Vocabulary writes are deployment-only

The relationship vocabulary SHALL stay shared by all tenants. `POST /graph/vocab`, `PATCH /graph/vocab/{name}` and `POST /graph/vocab/{name}/deprecate` MUST return `403` with `code = "vocab_deployment_only"` unless the caller's tenant is the configured deployment tenant, decided before OPA is asked and recorded as an `access_audit_log` deny row. `GET /graph/vocab` stays readable by every tenant.

#### Scenario: Second tenant cannot change the vocabulary

- **WHEN** an `acme` admin calls `POST /graph/vocab`
- **THEN** the response is `403` with `code = "vocab_deployment_only"`, the vocabulary is unchanged, no OPA decision is requested, and an access audit deny row with reason `vocab_deployment_only` is written

#### Scenario: Deployment tenant can change the vocabulary

- **WHEN** a `default` admin calls `POST /graph/vocab` with a new type
- **THEN** the type is created as before
