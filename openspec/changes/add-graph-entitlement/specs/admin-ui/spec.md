## ADDED Requirements

### Requirement: Graph entitlement e2e coverage

In `oidc` mode the e2e suite SHALL ingest a `confidential:legal` copy of the fixture and check the graph pages as two users: a reader without the `legal` role (`bob`) and a reader with it (`carol`). Searching concepts for the legal run's ID MUST show no results to `bob` and the run's concepts to `carol`, and opening a legal concept's detail page by URL MUST render the page for `bob` without that concept's name, detail or an error. In `none` mode these tests MUST be skipped with a stated reason.

#### Scenario: Reader without the legal role

- **WHEN** `bob` searches `/graph?tab=concepts` for the legal run's ID
- **THEN** the page lists no concepts
- **AND** `/graph?concept_id=<legal concept id>` renders without the concept's name or detail, and without an error

#### Scenario: Reader with the legal role

- **WHEN** `carol` searches for the same run ID
- **THEN** the legal run's "Smoke catalogue" and "Context windows" concepts are listed and their detail opens
