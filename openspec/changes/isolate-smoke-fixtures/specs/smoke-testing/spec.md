## MODIFIED Requirements

### Requirement: Deterministic full-stack fixture

The project SHALL provide a committed smoke fixture that produces fewer than 20 chunks and contains both prose and supported code. Each smoke run MUST construct a uniquely named local Git repository from the fixture so all generated `source_uri` values can be attributed to that run.

The fixture MUST contain enough information to exercise vector retrieval, Graphifyy symbol extraction, text relationship extraction, graph traversal, candidate promotion, and both audit stores.

Each fixture copy MUST carry a token derived from its ID, made only of lowercase letters and digits, as a whole word in every chunk it produces. Distinct IDs MUST give distinct tokens. Every smoke query whose assertion expects content from a copy MUST include that copy's token.

#### Scenario: Default fixture remains small

- **WHEN** the full smoke ingests the committed fixture with default chunking settings
- **THEN** ingestion reports fewer than 20 chunks
- **AND** at least one chunk contains symbol metadata
- **AND** at least one candidate relationship is supported by a fixture text chunk

#### Scenario: Repeated runs are isolated

- **WHEN** the full smoke is run twice against the same persistent development stack
- **THEN** each run uses a different `git://opencg-smoke-<run-id>/` source prefix
- **AND** apart from the start-of-run prune of earlier `git://opencg-smoke-` prefixes, every mutation in the second run targets only entities and edges supported by the second run

#### Scenario: Every chunk carries its copy's token

- **WHEN** the fixture is stamped for a copy and chunked by the ingestion chunkers
- **THEN** every prose chunk and every code symbol chunk contains the copy's token as a whole word
- **AND** no chunk contains another copy's token as a whole word

#### Scenario: IDs that fold alike get distinct tokens

- **WHEN** tokens are derived for IDs that differ only in case or in `-` and `_`, such as `AB`, `A-B`, `A_B`, `ab` and `Foo`, `foo`
- **THEN** every ID gets a different token

#### Scenario: Current-run queries carry the token

- **WHEN** the smoke calls `/retrieve`, `/search/vector` or the MCP `retrieve_for_context` tool and asserts that a fragment or hit from the main copy or the confidential:legal copy is returned or withheld
- **THEN** the query text includes the token of the copy the assertion targets

#### Scenario: Older copies do not match the lexical leg

- **WHEN** the catalogue holds live copies of the fixture from earlier runs and the smoke retrieves with its token query
- **THEN** the lexical leg's full-text match ranks only the targeted copy's entities above zero

## ADDED Requirements

### Requirement: Earlier-run selection

Before it creates its fixture, each full smoke run SHALL prune every fixture prefix that starts with `git://opencg-smoke-`, is in the configured tenant, belongs to no fixture ID the run keeps, has prune work left and is finished. The prune MUST NOT touch anything outside the selected prefixes, or anything in them that they don't own. It MUST prune in rounds and select each round's prefixes again before changing anything in that round.

#### Scenario: Kept IDs are left alone

- **WHEN** the prune runs with a fixture ID to keep whose directory is missing
- **THEN** that ID's prefix is not selected, and its entities, concepts, edges and Qdrant points are unchanged

#### Scenario: Data outside smoke prefixes is untouched

- **WHEN** the prune runs on a stack that also holds demo packs, the demo corpus, a user's own ingested repositories or another tenant's data
- **THEN** no entity, concept, edge or Qdrant point outside the selected `git://opencg-smoke-` prefixes in the configured tenant is tombstoned or deleted

#### Scenario: A run that starts during an earlier round is left alone

- **WHEN** the prune selects more prefixes than one round holds, and a selected prefix's run recreates its directory while an earlier round is being pruned
- **THEN** that prefix is not pruned in a later round

### Requirement: Prune work

A fixture prefix SHALL count as having prune work while it has a live entity, a non-tombstoned chat-stub concept or a non-tombstoned edge at one of those concepts, each of which it owns as `Fixture ownership` defines.

#### Scenario: Fully pruned prefixes are not selected again

- **WHEN** a prefix has no live entity, no non-tombstoned chat-stub concept and no non-tombstoned edge at one of its chat-stub concepts
- **THEN** the prune does not select it, whatever its age or directory

#### Scenario: A left-over edge is still work

- **WHEN** a prefix's entities and chat-stub concepts are tombstoned but an edge with an endpoint at one of those concepts is not
- **THEN** the prune selects the prefix and tombstones that edge

### Requirement: Finished prefixes

A fixture prefix SHALL count as finished when its directory no longer exists in the ingestion container, or when the newest `updated_at` among its entities is older than a configurable maximum age (default 7200 seconds). If the directories can't be listed, the prune MUST stop before changing anything.

#### Scenario: A prefix with its directory is left alone

- **WHEN** the prune runs while an earlier fixture prefix's directory exists in the ingestion container and its newest entity is younger than the maximum age
- **THEN** that prefix's entities, concepts, edges and Qdrant points are unchanged

#### Scenario: A prefix abandoned with its directory is pruned after the maximum age

- **WHEN** the prune runs and an earlier prefix's directory still exists but its newest entity `updated_at` is older than the maximum age
- **THEN** that prefix is pruned
- **AND** its directory is removed from the ingestion container

#### Scenario: A failed directory listing stops the prune

- **WHEN** the prune cannot list fixture directories in the ingestion container
- **THEN** it exits non-zero without tombstoning or deleting anything

### Requirement: Audited prune order

For each selected prefix the smoke SHALL, in this order, delete its owned chunk points that exist in the Qdrant git collection the pipeline uses, waiting for the deletion to apply, then tombstone through the pipeline API the non-tombstoned edges it owns at its chat-stub concepts, then tombstone the chat-stub concepts it owns, and last tombstone its live owned entities through the pipeline API. It MUST read the pipeline's Qdrant URL as the pipeline's Qdrant client does.

#### Scenario: A finished earlier run is pruned

- **WHEN** a smoke run starts on a stack holding live entities, stub concepts, candidate edges and Qdrant points from an earlier run whose directories are gone
- **THEN** that run's entities, stub concepts and stub edges are tombstoned
- **AND** in `oidc` mode, `access_audit_log` has an `entity.tombstone` allow row for each pruned entity, with the smoke service account as principal
- **AND** `graph_audit_log` has a tombstone row for each pruned concept and edge
- **AND** the Qdrant git collection holds no point with that run's entity IDs
- **AND** the smoke prints the number of prefixes, entities, concepts, edges and points pruned

#### Scenario: A Qdrant URL without a scheme or port

- **WHEN** the pipeline's Qdrant URL is `host:port` with no scheme, or an http(s) URL with no port
- **THEN** the prune deletes the points through http at that port, or at port 6333 when none is given

#### Scenario: Missing collection

- **WHEN** the prune runs and the Qdrant git collection does not exist
- **THEN** it deletes no point and does not fail

#### Scenario: Repeated runs on a long-lived stack stay green

- **WHEN** the full smoke runs on a stack that already holds the fixtures of at least 30 earlier runs
- **THEN** every current-run retrieval, vector search and review-queue assertion passes

### Requirement: Run-unique graph objects only

The prune SHALL tombstone only those of the chat stub's two concepts named after a selected prefix's ID (`Smoke catalogue <id>` and `Context windows <id>`) that the prefix owns, and the edges it owns with an endpoint at one of them. It MUST NOT tombstone Graphifyy concepts or edges.

#### Scenario: Shared code concepts survive

- **WHEN** the prune removes earlier runs and the current run then ingests its fixture
- **THEN** the Graphifyy concepts for `context_tools.py`, `select_context()` and `assemble_context()` are not tombstoned
- **AND** the current run's code-graph assertions pass

### Requirement: Bounded prune stage

The prune SHALL run as its own smoke stage whose deadline is capped at the overall smoke budget remaining, and the stage MUST fail at once when none remains. Every HTTP call it makes MUST have a timeout, and any failed call MUST fail the stage. On the stage deadline or an interrupt, the runner MUST stop every process the stage started before it exits.

#### Scenario: Stopping one prune leaves another running

- **WHEN** two prunes run against the same stack and one of them is stopped
- **THEN** only the stopped prune's helper process in the pipeline container is stopped

#### Scenario: Pruning failure stops the smoke

- **WHEN** a tombstone or Qdrant call fails, or the prune stage exceeds its deadline
- **THEN** the smoke exits non-zero naming the prune stage, its elapsed time and `tests/smoke/fixture.sh prune`
- **AND** a later prune continues from what is left

#### Scenario: A timed-out prune sends nothing after the runner exits

- **WHEN** the prune stage reaches its deadline while the prune helper is sending requests
- **THEN** the helper process has exited by the time the runner exits
- **AND** the pipeline receives no prune request after that

### Requirement: Resumable prune

The prune SHALL skip what is already tombstoned or deleted, so a later prune finishes a partial one. A failed prune stage MUST name the command that resumes it.

#### Scenario: The prune is idempotent

- **WHEN** the prune runs twice in a row with no fixture ingested in between
- **THEN** the second prune selects no prefix, tombstones nothing and deletes no point
- **AND** it exits zero

### Requirement: Pruning shared with the e2e suite

The prune SHALL be available as `tests/smoke/fixture.sh prune`, without a deadline. It MUST use the auth mode the running pipeline reports, sending service-account tokens only in `oidc` mode. The admin UI e2e global setup MUST run it before it creates its fixture.

#### Scenario: Standalone prune on an open-mode stack

- **WHEN** `tests/smoke/fixture.sh prune` runs, with `OPENCG_TEST_AUTH_MODE` unset, against a stack whose pipeline runs in `none` mode and has no Keycloak
- **THEN** it prunes without requesting a token and exits zero

#### Scenario: e2e prunes before it builds its fixture

- **WHEN** the admin UI e2e suite starts on a stack holding a finished smoke run's fixtures
- **THEN** that run's prefixes are pruned before the e2e fixture is created
- **AND** the e2e review-queue lookups and the admin UI's candidate tab show the e2e run's candidates

#### Scenario: A failed e2e setup restores the stack

- **WHEN** a step of the e2e global setup after the overlays are applied fails, such as the prune
- **THEN** the setup removes the run's fixture copies and, unless `E2E_KEEP_OVERLAY=1`, restores the stack to its `.env` settings before the suite fails

### Requirement: Fixture ownership

Every fixture commit the smoke and e2e create SHALL be recorded, by fixture ID, in the stack's Postgres before anything is ingested from it. A prefix SHALL own only its entities at one of its recorded commits, the chat-stub concepts named after its ID that were first seen in those entities and that no edge, live or tombstoned, links to evidence from another entity, and the edges at those named concepts whose evidence all comes from its entities.

#### Scenario: A real repository with a fixture-shaped name survives

- **WHEN** the prune runs on a stack where a user ingested a repository named `opencg-smoke-tests`, or a repository whose name matches a recorded fixture ID at a commit that was never recorded
- **THEN** none of its entities, concepts, edges or Qdrant points is tombstoned or deleted

#### Scenario: A stub concept linked to other evidence survives

- **WHEN** a prefix's chat-stub concept was first seen in its entities, but an edge at it, live or tombstoned, has evidence from a user's document
- **THEN** the prune does not tombstone that concept
- **AND** it still tombstones the edges at it whose evidence is only the prefix's

### Requirement: Ownership checked at each change

The prune SHALL check ownership again where it makes each change. It MUST stop, naming the entity, when an entity it tombstoned was written after it was checked, and it MUST delete a Qdrant point only while the point's payload holds the owned chunk's text and the tenant.

#### Scenario: An entity written again during the prune stops it

- **WHEN** a repository with a selected prefix's name and path is ingested after the prune checked one of that prefix's entities and before it tombstoned it
- **THEN** the prune exits non-zero, naming that entity, and tombstones nothing after it

#### Scenario: A rewritten Qdrant point is kept

- **WHEN** a selected prefix's chunk point holds text other than the chunk's catalogue text, or another tenant, at the moment of the delete
- **THEN** the prune does not delete that point

### Requirement: Adopting copies made before the registry

The smoke SHALL provide `tests/smoke/fixture.sh adopt`, which records, in the configured tenant, the commits of fixture copies made before fixture commits were recorded. It MUST offer only commits whose entities and README text match the fixture exactly, list them, and record them only after the user confirms at a terminal or passes `--yes`.

#### Scenario: Only exact look-alikes are offered

- **WHEN** `tests/smoke/fixture.sh adopt --yes` runs on a stack holding unrecorded copies in the fixture's current and earlier README formats, next to look-alikes with an extra file, no stamp, another ID's stamp or no amber-context paragraph, another tenant's copy and an already recorded copy
- **THEN** it records only the two unrecorded copies, whose entities are all `README.md` or `context_tools.py` (or their chunks) under `git://opencg-smoke-<id>/` and whose README has `Smoke run: <id>` on a line of its own and the amber-context paragraph
- **AND** a following prune prunes them and the already recorded copy, and nothing else

#### Scenario: Nothing is recorded without confirmation

- **WHEN** `tests/smoke/fixture.sh adopt` runs without `--yes` and its input is not a terminal, or the user does not answer `y`
- **THEN** it lists the copies it would record and records none of them
