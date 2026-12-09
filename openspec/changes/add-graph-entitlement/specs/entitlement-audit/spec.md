## ADDED Requirements

### Requirement: Graph entitlement decisions

Graph reads SHALL submit the entities behind the concepts and edges they would return to `opencg.entitlement` with the same input shape as retrieval candidates (`entity_id`, `classification`, `source`, `source_uri`) and `request.tool` set to `graph.concepts`, `graph.concept`, `graph.edges` or `graph.traverse`. The default entitlement rules and data MUST apply unchanged, so an operator changes graph access in the same place as retrieval access.

#### Scenario: Tool name identifies the graph route

- **WHEN** a reader calls `GET /graph/traverse`
- **THEN** OPA receives an entitlement request with `request.tool = "graph.traverse"` and one candidate per entity behind the candidate subgraph

#### Scenario: Data change applies to the graph

- **WHEN** an operator grants the `reader` role `confidential:legal` in `infra/opa/data/opencg.json`
- **THEN** readers see concepts sourced only from `confidential:legal` content without any pipeline change

### Requirement: Denied writes on hidden graph items are audited

When a `graph.write` action is refused because its target concept or edge is hidden from the caller, the pipeline SHALL write an `access_audit_log` row with `decision = "deny"`, `reason = "item_not_entitled"`, the action and the target ID, before responding `404`.

#### Scenario: Hidden-edge promotion is recorded

- **WHEN** a principal `alice` with roles `["admin","reader"]` tries to promote an edge evidenced only by `confidential:legal` content
- **THEN** an `access_audit_log` row records `principal = "alice"`, `action = "graph.write"`, `resource = <edge id>`, `decision = "deny"` and `reason = "item_not_entitled"`
