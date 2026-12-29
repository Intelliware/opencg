## MODIFIED Requirements

### Requirement: API action authorization

Every pipeline route other than `/healthz`, `/readyz` and `/metrics` SHALL map to exactly one action (`retrieve`, `search.vector`, `audit.read`, `audit.search`, `audit.legal_hold`, `audit.replay`, `entity.read`, `entity.tombstone`, `graph.read`, `graph.write`, `graph.import`, `vocab.write`, `ingestion.read`, `ingestion.run`, `feedback.submit`) and MUST be authorized by the `opencg.admin` policy before its handler runs. A deny MUST return `403` with `code = "forbidden"` and the policy's reason, without performing the action.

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

#### Scenario: Reader cannot import a semantic model

- **WHEN** a principal with roles `["reader"]` calls `POST /graph/import/ossie`
- **THEN** the response is `403` with `code = "forbidden"`
- **AND** no catalogue entity, concept or `graph_audit_log` row is written
