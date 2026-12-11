## ADDED Requirements

### Requirement: Tenant-scoped catalogue routes

`GET /entities`, `GET /entities/{id}`, `DELETE /entities/{id}` and `POST /search/vector` SHALL read and change only entities in the caller's tenant. Lists and counts MUST include only that tenant's rows.

#### Scenario: Entity list contains only the caller's tenant

- **WHEN** tenants `default` and `acme` each hold an entity with source URI `README.md` and an `acme` caller calls `GET /entities`
- **THEN** the response holds only the `acme` entity and `total` counts only `acme` entities

### Requirement: Another tenant's entity is answered as missing

A request naming an entity ID that belongs to another tenant MUST get the same status, body and audit outcome as an unknown ID (`404 {"detail": "entity not found"}`), and MUST change nothing. A tombstone attempt on it, like one on an unknown ID, MUST NOT write an `access_audit_log` row.

#### Scenario: Detail by another tenant's ID

- **WHEN** an `acme` caller calls `GET /entities/{id}` with the ID of a `default` entity
- **THEN** the response is `404` with the same body as for a random UUID

#### Scenario: Tombstone of another tenant's entity

- **WHEN** an `acme` admin calls `DELETE /entities/{id}` with the ID of a `default` entity
- **THEN** the response is `404` with the same body as for a random UUID, the `default` entity is not tombstoned, and no `access_audit_log` row is written, as for a random UUID

### Requirement: Composite tenant keys on catalogue and graph rows

The database SHALL reject a row that links two tenants. `entity`, `concept` and `relationship_edge` MUST have unique `(tenant, id)` keys, and every child reference (`entity.parent_entity_id`, `concept.source_entity_id`, edge concept links, `concept_source`, `relationship_evidence`, `entity_graph_state`) MUST be a foreign key that includes `tenant`.

#### Scenario: Cross-tenant concept source is rejected

- **WHEN** a `concept_source` row is inserted with tenant `acme`, an `acme` concept and a `default` entity
- **THEN** Postgres raises a foreign-key violation and no row is written

#### Scenario: Migration is idempotent

- **WHEN** `170_tenant_keys.sql` is applied twice to the same database
- **THEN** the second run succeeds and changes nothing
