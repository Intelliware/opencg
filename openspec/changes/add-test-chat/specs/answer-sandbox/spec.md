## ADDED Requirements

### Requirement: Retrieval explanations in the trace

For each retrieval tool call, the sandbox SHALL ask retrieval for its explanation and add it to that call's `tool_result` event, keyed by fragment label. The tool result passed to the model MUST NOT contain the explanation.

#### Scenario: Explanation added to the trace only

- **WHEN** the model calls `retrieve_for_context` and retrieval returns fragments `F1` to `F4`
- **THEN** the `tool_result` event carries an explanation for each of `F1` to `F4` and the request's funnel
- **AND** the `context` event's tool-result block contains no explanation text

### Requirement: Graph context event

After each tool call that returns fragments or graph data, the sandbox SHALL emit a `graph_context` event with the nodes and edges involved in the question so far. Each node MUST have exactly one role, `used`, `retrieval` or `linked`, and a reason.

#### Scenario: One event per tool call

- **WHEN** a question makes a retrieval call and then a traversal call
- **THEN** the trace contains two `graph_context` events, the second including the nodes of the first

### Requirement: Graph context roles

A node SHALL be `used` when it is in the result of a `traverse_graph` call the model made, with that call's ID, start concept and depth as its reason. It SHALL be `retrieval` when retrieval added it through the graph, with the stage that added it. It SHALL be `linked` when its evidence includes the entity of a fragment in the context, with those fragments' labels. `linked` edges MUST be confirmed edges between two nodes in the event.

#### Scenario: Traversed nodes are marked used

- **WHEN** the model calls `traverse_graph` from concept `Fee schedule` at depth 1 and gets three neighbours
- **THEN** the next `graph_context` event marks `Fee schedule` and the three neighbours `used`, with that call's ID and depth

#### Scenario: Concepts supported by sources are marked linked

- **WHEN** retrieval returns `F2`, and concept `Wire transfer` has evidence in `F2`'s entity
- **THEN** the next `graph_context` event contains `Wire transfer` as `linked` with reason fragments `["F2"]`

#### Scenario: No retrieval role while retrieval ignores the graph

- **WHEN** retrieval adds no graph context
- **THEN** no node in the event has role `retrieval`

### Requirement: Graph context entitlement and size

Every node and edge in a `graph_context` event SHALL pass the same graph entitlement as the `/graph` routes for the caller. The event MUST hold at most 40 nodes and 80 edges, `used` first, then `retrieval`, then `linked`, and report how many more were left out.

#### Scenario: A reader never sees a confidential-only concept

- **WHEN** a principal with roles `["reader"]` asks a question, and a concept's only evidence is in a confidential entity
- **THEN** no `graph_context` event contains that concept or its edges

#### Scenario: Large neighbourhoods are capped

- **WHEN** the fragments link to 120 concepts
- **THEN** the event holds at most 40 nodes and reports how many were left out

### Requirement: Trace explanations come from the pipeline

Every reason in the trace SHALL come from retrieval's explanation, the tool calls or graph evidence. The sandbox MUST NOT call a model to explain a choice.

#### Scenario: No extra model calls

- **WHEN** a question needs two tool calls and a final answer
- **THEN** the chat model is called exactly three times, the same as without explanations
