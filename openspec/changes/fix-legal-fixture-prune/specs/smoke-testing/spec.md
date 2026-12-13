## ADDED Requirements

### Requirement: Fixture prune reaches every classification

The fixture prune SHALL tombstone the stub concepts and edges of earlier fixture copies of every classification the suites create, including `confidential:legal`. In oidc mode it MUST use the `opencg-smoke-prune` service account when a token can be obtained for it, and `opencg-smoke` otherwise.

#### Scenario: A legal copy left by e2e is pruned

- **WHEN** e2e has ingested a `confidential:legal` fixture copy and its directory is gone, and smoke or e2e starts on the same stack
- **THEN** the prune tombstones that copy's stub concepts and edges
- **AND** the run's setup succeeds

### Requirement: Direct tombstone for hidden fixture graph items

A graph item the prune selected that the API answers with `404` SHALL be tombstoned through the pipeline's graph store, with the same state change and `graph_audit_log` row the API writes, as actor `opencg-smoke-prune (direct)`. Entity tombstones MUST NOT use that path.

#### Scenario: An older realm falls back

- **WHEN** no token can be obtained for `opencg-smoke-prune` and a selected edge answers `DELETE /graph/edges/{id}` with `404`
- **THEN** the prune tombstones that edge through `GraphStore.transition_edge`
- **AND** a `graph_audit_log` row with actor `opencg-smoke-prune (direct)` records it

#### Scenario: An entity 404 still stops the prune

- **WHEN** a selected entity answers its tombstone with `404`
- **THEN** the prune stops and reports it
