## ADDED Requirements

### Requirement: Graph entitlement decisions

Graph routes SHALL submit the entities behind the concepts and edges they would return to `opencg.entitlement` with the same input shape as retrieval candidates (`entity_id`, `classification`, `source`, `source_uri`) and `request.tool` set to `graph.concepts`, `graph.concept`, `graph.edges`, `graph.traverse` or `graph.write`. The default entitlement rules and data MUST apply unchanged, so an operator changes graph access in the same place as retrieval access.

#### Scenario: Tool name identifies the graph route

- **WHEN** a reader calls `GET /graph/traverse`
- **THEN** OPA receives an entitlement request with `request.tool = "graph.traverse"` and one candidate per entity behind the candidate subgraph

#### Scenario: Data change applies to the graph

- **WHEN** an operator grants the `reader` role `confidential:legal` in `infra/opa/data/opencg.json`
- **THEN** readers see concepts sourced only from `confidential:legal` content without any pipeline change

### Requirement: Denied writes on hidden graph items are audited

When a `graph.write` action is refused because a concept or edge it names is hidden from the caller, the pipeline SHALL write one `access_audit_log` row per hidden ID, with `decision = "deny"`, `reason = "item_not_entitled"`, `action = "graph.write"`, `resource` set to that hidden ID, `policy_package = "opencg.entitlement"` and the `policy_revision` of that decision, before responding.

#### Scenario: Hidden-edge promotion is recorded

- **WHEN** a principal `alice` with roles `["admin","reader"]` tries to promote an edge evidenced only by `confidential:legal` content
- **THEN** an `access_audit_log` row records `principal = "alice"`, `action = "graph.write"`, `resource = <edge id>`, `decision = "deny"`, `reason = "item_not_entitled"`, `policy_package = "opencg.entitlement"` and the revision OPA returned

#### Scenario: Hidden merge member is recorded by its own ID

- **WHEN** `alice` merges visible concept B and hidden concept H into visible concept A
- **THEN** the deny row's `resource` is H's ID, not A's
