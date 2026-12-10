## ADDED Requirements

### Requirement: Graph entitlement e2e coverage

In `oidc` mode the e2e suite SHALL ingest a `confidential:legal` copy of the fixture and check the graph pages as a reader without the `legal` role (`bob`) and a reader with it (`carol`). Searching for the legal run's ID MUST show `bob` no concepts and `carol` the run's concepts. In `none` mode these tests MUST be skipped with a stated reason.

#### Scenario: Reader without the legal role

- **WHEN** `bob` searches `/graph?tab=concepts` for the legal run's ID
- **THEN** the page lists no concepts

#### Scenario: Reader with the legal role

- **WHEN** `carol` searches for the same run ID
- **THEN** the legal run's "Smoke catalogue" and "Context windows" concepts are listed and their detail opens

### Requirement: Hidden concepts by URL

Opening a hidden concept by URL, either `/graph?concept_id=<id>` or the map's `/graph?tab=map&focus=<id>`, SHALL render the page as for a concept ID that does not exist: no concept name, detail or neighbourhood, and no error. The e2e suite MUST check both URLs as `bob` in `oidc` mode.

#### Scenario: Detail URL for a hidden concept

- **WHEN** `bob` opens `/graph?concept_id=<legal concept id>`
- **THEN** the page renders without the concept's name or detail, and without an error

#### Scenario: Map focus URL for a hidden concept

- **WHEN** `bob` opens `/graph?tab=map&focus=<legal concept id>`
- **THEN** the map shows the same state as for a missing concept ID, with no node or label from the legal run

### Requirement: Graph pages during a policy outage

When a graph read returns `503` with `code = "policy_unavailable"`, the graph pages SHALL show that the access policy is unavailable and show no graph data. They MUST NOT present the outage as an empty result such as "No concepts".

#### Scenario: OPA unavailable

- **WHEN** the pipeline answers `GET /graph/concepts` and `GET /graph/traverse` with `503 policy_unavailable`
- **THEN** the concepts tab and the map each show a policy-unavailable message and no concepts, edges or nodes
