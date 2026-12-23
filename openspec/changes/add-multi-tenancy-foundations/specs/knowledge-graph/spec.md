## MODIFIED Requirements

### Requirement: Named relationship vocabulary

The graph schema SHALL represent concept-to-concept relationships as **named edges** drawn from a curated, extensible vocabulary stored in `opencg.relationship_vocab`. Vocabulary rows SHALL include `name` (primary key), `description`, `inverse` (optional name of the inverse relation), `directed` (boolean, default true), and `deprecated_at` (nullable timestamp). The vocabulary MUST be seeded at DB init with at least: `depends_on`, `defined_in`, `supersedes`, `mentions`, `related_to`, `causes`, `derived_from`.

The deterministic code extractor also requires the seeded names `calls`, `imports`, and `uses`, for a total of ten default vocabulary entries.

Edges in `opencg.relationship_edge` SHALL carry a `type TEXT` column with a FK to `relationship_vocab.name`. Inserts with an unknown name MUST fail at the database level.

The vocabulary table MUST be editable through an admin API: add a row, edit `description` / `inverse` / `directed`, mark a row deprecated. Marking a row deprecated MUST NOT delete it nor cascade to existing edges.

The vocabulary SHALL remain shared across all tenants and readable by every tenant (`GET /graph/vocab`). Vocabulary writes (`POST /graph/vocab`, `PATCH /graph/vocab/{name}`, `POST /graph/vocab/{name}/deprecate`, `POST /graph/link-vocab`) MUST be allowed only for a deployment-tenant admin; any other tenant MUST receive `403` with `code = "vocab_deployment_only"` before OPA with an `access_audit_log` deny row.

#### Scenario: Vocabulary FK rejects unknown names

- **WHEN** any caller attempts to insert into `opencg.relationship_edge` with `type = "nonsense"`
- **THEN** the insert fails with a foreign key violation

#### Scenario: Vocabulary seeded at init

- **WHEN** the database first starts under this change
- **THEN** `relationship_vocab` contains the ten seeded semantic and code relationship names with `deprecated_at IS NULL`

#### Scenario: Admin adds a new relationship type

- **WHEN** an admin in the deployment tenant posts `{name:"compatible_with", description:"…", inverse:"compatible_with", directed:false}` to the vocabulary admin endpoint
- **THEN** subsequent inserts using `compatible_with` are accepted

#### Scenario: Non-deployment admin cannot change the vocabulary

- **WHEN** an `acme` admin calls `POST /graph/vocab` while the deployment tenant is `default`
- **THEN** the response is `403` with `code = "vocab_deployment_only"`, the vocabulary is unchanged, no OPA decision is requested, and an access audit deny row with reason `vocab_deployment_only` is written

#### Scenario: Deprecation preserves existing edges

- **WHEN** a deployment-tenant admin deprecates the `causes` vocabulary row
- **THEN** existing edges with `type = "causes"` continue to traverse normally
- **AND** new edge inserts with `type = "causes"` are rejected with a `vocab_deprecated` error

## ADDED Requirements

### Requirement: Tenant-scoped graph routes

Every `/graph` route SHALL read and change only concepts, edges, sources and evidence in the caller's tenant, including traversal and the AGE Cypher it runs, and `load_entitlement_inputs` MUST filter both its source and evidence joins by tenant. A concept or edge ID from another tenant MUST get the same status and body as a missing one, and a write on it MUST change nothing.

#### Scenario: Concept detail by another tenant's ID

- **WHEN** an `acme` caller calls `GET /graph/concepts/{id}` with the ID of a `default` concept
- **THEN** the response matches the response for a random UUID

#### Scenario: Same concept name in two tenants

- **WHEN** both tenants have a concept named `Payments Gateway` and an `acme` caller lists concepts
- **THEN** only the `acme` concept is listed and `total` counts only `acme` concepts

#### Scenario: Traversal stays in the tenant

- **WHEN** an `acme` caller traverses from an `acme` concept
- **THEN** no concept or edge from `default` appears in the result

#### Scenario: Another tenant's source text is never projected

- **WHEN** `load_entitlement_inputs` loads a concept for tenant `acme`
- **THEN** its `concept_source` and `entity` joins require `acme`, and no `default` source text is projected
