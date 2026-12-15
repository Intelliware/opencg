## ADDED Requirements

### Requirement: Sandbox runs lookup_graph

The sandbox SHALL run the MCP server's `lookup_graph` tool in-process as the caller, under the same action and entitlement as an MCP client, so both the Chat and Agent pages offer it. Graph nodes it returns MUST be labelled `N1`, `N2` and so on in the order the question or run first reaches them.

#### Scenario: Offered to the model

- **WHEN** a Chat question or an agent run starts
- **THEN** the tools offered to the model include `lookup_graph` with the MCP server's description and input schema

#### Scenario: Node labels

- **WHEN** a `lookup_graph` call returns two concepts
- **THEN** its `tool_result` event labels them `N1` and `N2`

### Requirement: Navigation path in graph context

Every node in a `graph_context` event SHALL carry its label and the step at which it was first reached. The event SHALL also carry a path: the ordered visits to fragments and nodes, each with the tool call that reached it. Visits MUST follow the order of the tool calls.

#### Scenario: Path follows the calls

- **WHEN** an agent looks up `Wire transfer`, traverses to `Enhanced due diligence`, then retrieves the procedure for it
- **THEN** the path lists `Wire transfer`, `Enhanced due diligence` and the procedure's fragments in that order, each with its tool call
