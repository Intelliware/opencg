## MODIFIED Requirements

### Requirement: Deterministic full-stack fixture

The project SHALL provide a committed smoke fixture that produces fewer than 20 chunks and contains both prose and supported code. Each smoke run MUST construct a uniquely named local Git repository from the fixture so all generated `source_uri` values can be attributed to that run.

The fixture MUST contain enough information to exercise vector retrieval, Graphifyy symbol extraction, text relationship extraction, graph traversal, candidate promotion, and both audit stores.

Each run MUST stamp a run token into the fixture's prose and code before ingesting it. The run token MUST be derived from the run ID, MUST consist only of lowercase letters and digits, and MUST differ between runs. Every smoke query whose assertion expects current-run content MUST include the run token.

#### Scenario: Default fixture remains small

- **WHEN** the full smoke ingests the committed fixture with default chunking settings
- **THEN** ingestion reports fewer than 20 chunks
- **AND** at least one chunk contains symbol metadata
- **AND** at least one candidate relationship is supported by a fixture text chunk

#### Scenario: Repeated runs are isolated

- **WHEN** the full smoke is run twice against the same persistent development stack
- **THEN** each run uses a different `git://opencg-smoke-<run-id>/` source prefix
- **AND** mutations in the second run target only entities and edges supported by the second run

#### Scenario: Every chunk carries the run token

- **WHEN** a smoke run ingests its fixture
- **THEN** every chunk under the run's source prefix contains the run's token
- **AND** no chunk of another run contains it

#### Scenario: Current-run queries carry the run token

- **WHEN** the smoke calls `/retrieve`, `/search/vector` or the MCP `retrieve_for_context` tool and asserts that a current-run fragment or hit is returned
- **THEN** the query text includes the current run's token

#### Scenario: Older copies do not match the lexical leg

- **WHEN** the catalogue holds live copies of the fixture from earlier runs and the smoke retrieves with its run-token query
- **THEN** the lexical leg's full-text match ranks only current-run entities above zero

## ADDED Requirements

### Requirement: Earlier-run selection

Before it creates its fixture, each full smoke run SHALL prune the fixtures of earlier smoke runs. A run MUST be pruned only when its source prefix starts with `git://opencg-smoke-`, it is not the current run, and either its fixture directory no longer exists in the ingestion container or its newest entity is older than a configurable maximum age (default 7200 seconds).

#### Scenario: A running run is left alone

- **WHEN** a smoke run starts while another smoke or e2e run is in progress against the same stack and that run's fixture directory exists and is younger than the maximum age
- **THEN** the other run's entities, concepts, edges and Qdrant points are unchanged

#### Scenario: A run abandoned with its directory is pruned after the maximum age

- **WHEN** a smoke run starts and an earlier run's fixture directory still exists but its newest entity is older than the maximum age
- **THEN** that run is pruned

#### Scenario: Data outside smoke prefixes is untouched

- **WHEN** a smoke run starts on a stack that also holds demo packs, the demo corpus or a user's own ingested repositories
- **THEN** no entity, concept, edge or Qdrant point whose source URI does not start with `git://opencg-smoke-` is tombstoned or deleted

### Requirement: Audited earlier-run pruning

For each pruned run, the smoke SHALL tombstone its live entities, its relationship edges and its concepts through the pipeline API, so every tombstone is audited, and SHALL delete the points of all its entities, live or tombstoned, from the Qdrant git collection. An edge MUST be tombstoned only when all its evidence comes from pruned runs; a concept only when its source entity belongs to a pruned run and no relationship with evidence outside the pruned runs uses it.

#### Scenario: A finished earlier run is pruned

- **WHEN** a smoke run starts on a stack holding live entities, concepts, candidate edges and Qdrant points from an earlier run whose fixture directory is gone
- **THEN** the earlier run's entities, concepts and edges are tombstoned
- **AND** in `oidc` mode, `access_audit_log` has an `entity.tombstone` allow row for each pruned entity, with the smoke service account as principal
- **AND** `graph_audit_log` has a tombstone row for each pruned concept and edge
- **AND** the Qdrant git collection holds no point with an earlier-run entity ID
- **AND** the smoke prints the number of runs, entities, concepts, edges and points pruned

#### Scenario: Shared graph objects are kept

- **WHEN** a concept or edge from a pruned run also has evidence from an entity outside the pruned runs
- **THEN** it is not tombstoned

#### Scenario: Repeated runs on a long-lived stack stay green

- **WHEN** the full smoke runs on a stack that already holds the fixtures of at least 30 earlier runs
- **THEN** every current-run retrieval, vector search and review-queue assertion passes

### Requirement: Bounded, resumable pruning

The prune SHALL run as its own smoke stage with a deadline within the overall smoke budget. It MUST skip what is already tombstoned or deleted, so it is safe to run again after a partial run, and any failed call MUST fail the stage.

#### Scenario: The prune is idempotent

- **WHEN** the prune runs twice in a row with no smoke run in between
- **THEN** the second prune tombstones nothing and deletes no point
- **AND** it exits zero

#### Scenario: Pruning failure stops the smoke

- **WHEN** a tombstone or Qdrant delete call fails, or the prune stage exceeds its deadline
- **THEN** the smoke exits non-zero naming the prune stage and its elapsed time
- **AND** a later prune continues from what is left

### Requirement: Pruning shared with the e2e suite

The prune SHALL be available as `tests/smoke/fixture.sh prune`, without a deadline. The admin UI e2e global setup MUST run it before it creates its fixture.

#### Scenario: e2e prunes before it builds its fixture

- **WHEN** the admin UI e2e suite starts on a stack holding a finished smoke run's fixtures
- **THEN** that run is pruned before the e2e fixture is created
