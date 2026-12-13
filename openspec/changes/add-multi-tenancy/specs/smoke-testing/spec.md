## ADDED Requirements

### Requirement: Cross-tenant smoke assertions

In the `oidc` test overlay the smoke suite SHALL ingest a second fixture into tenant `acme` and check, in both directions, that retrieval, entity detail by ID, vector search, graph concept detail, traversal and audit reads return nothing from the other tenant. A token whose tenant is not listed MUST get `403 tenant_unknown`; because the bundled dev realm has no account in an unlisted tenant, the pipeline's unit tests (not the smoke suite) MUST cover that case.

#### Scenario: Retrieval does not cross tenants

- **WHEN** the `acme` smoke client retrieves a query that matches only the `default` fixture
- **THEN** the response holds no `default` entity ID and `opencg_wrong_tenant_hits_total` on the pipeline's `/metrics` has not increased

#### Scenario: Unlisted tenant is refused

- **WHEN** the pipeline unit tests call `/retrieve` with an identity whose tenant is not listed
- **THEN** the response is `403` with `code = "tenant_unknown"`

### Requirement: Cross-tenant admin UI check

The admin UI e2e suite SHALL sign in as an `acme` admin and check that the entities, vectors and graph pages show none of the `default` fixture's documents or concepts, and that the sidebar shows tenant `acme`.

#### Scenario: Second tenant admin sees only its own data

- **WHEN** `dave` (`acme`, `admin`) opens `/entities`
- **THEN** no `default` fixture document is listed
