## ADDED Requirements

### Requirement: Graph lookup tool

The MCP server SHALL offer `opencg/lookup_graph` with `query` (1 to 500 characters after trimming, no control characters) and optional `limit` (integer, 1 to 50), described as taking a concept name or a document reference and returning concept IDs for `traverse_graph` and the document's concepts and links. A call MUST forward to `GET /graph/lookup` with the caller's own credentials and return the pipeline's JSON unfiltered; invalid arguments MUST get `invalid_arguments` with no pipeline call.

#### Scenario: Lookup forwards the caller

- **WHEN** an authenticated client calls `opencg/lookup_graph` with `{query: "heloc-methodology", limit: 5}`
- **THEN** the server calls `GET /graph/lookup?q=heloc-methodology&limit=5` with the caller's bearer token and returns the response body

#### Scenario: Invalid arguments are rejected

- **WHEN** a client calls `opencg/lookup_graph` with `{query: "  "}`, with a 501-character `query`, or with `limit: 0`
- **THEN** the server returns `invalid_arguments` and makes no pipeline request

### Requirement: Graph lookup tool switch

`OPENCG__MCP__GRAPH_LOOKUP` SHALL control the graph lookup tool: on when unset, empty or `true`, off when `false` (any case); any other value MUST stop the server from starting. One config-derived tool list MUST drive `tools/list`, dispatch and the tool label on metrics and spans. With the switch `false`, the tool MUST NOT be listed and a call to it MUST be handled exactly as a call to any unknown tool name.

#### Scenario: Invalid switch value

- **WHEN** the server starts with `OPENCG__MCP__GRAPH_LOOKUP=flase`
- **THEN** it exits with a configuration error naming the variable

#### Scenario: Tool switched off

- **WHEN** the server runs with `OPENCG__MCP__GRAPH_LOOKUP=false`
- **THEN** `tools/list` returns the five tools without `opencg/lookup_graph`
- **AND** a call to `opencg/lookup_graph` gets the same error as a call to `opencg/no_such_tool`, and is counted under `tool="unknown"`

## MODIFIED Requirements

### Requirement: MCP tool surface

The MCP server SHALL advertise the five-tool surface (`search`, `retrieve_for_context`, `get_entity`, `traverse_graph`, `submit_feedback`), plus `lookup_graph` when the graph lookup tool is enabled. `retrieve_for_context` remains the canonical retrieval path. **`opencg/traverse_graph` MUST be functional** in this change — the `not_implemented_in_mvp` error path for this specific tool is removed.

The other three tools (`search`, `get_entity`, `submit_feedback`) MUST continue to return `not_implemented_in_mvp` until their respective follow-up changes ship.

#### Scenario: `tools/list` still advertises five tools

- **WHEN** an MCP client calls `tools/list` with the graph lookup tool disabled
- **THEN** the server returns the five tools above
- **AND** each tool name is namespaced under `opencg/<tool>`

#### Scenario: `tools/list` advertises six tools

- **WHEN** an MCP client calls `tools/list` with the graph lookup tool enabled
- **THEN** the server returns the five tools above and `lookup_graph`
- **AND** each tool name is namespaced under `opencg/<tool>`

#### Scenario: `traverse_graph` returns real results

- **WHEN** a client calls `opencg/traverse_graph` with `{concept_id, depth, types?, limit?, include_candidates?}` against a populated graph
- **THEN** the server forwards to the pipeline's `GET /graph/traverse` and returns the resulting `{nodes, edges}` payload
- **AND** the response is the JSON returned by the pipeline (no MCP-side filtering)

#### Scenario: `traverse_graph` rejects unknown concept

- **WHEN** a client calls `opencg/traverse_graph` with a `concept_id` that does not exist
- **THEN** the server returns a structured error with `code = "concept_not_found"`

#### Scenario: Other deferred tools still error

- **WHEN** a client calls `opencg/search`, `opencg/get_entity`, or `opencg/submit_feedback`
- **THEN** the server returns `isError: true` with `code = "not_implemented_in_mvp"`

### Requirement: Streamable HTTP transport

The MCP server SHALL expose the MCP protocol over the Streamable HTTP transport at the path `/mcp` on its existing HTTP server (the same port used for `/healthz` and `/readyz`, configured by `OPENCG__MCP__PORT`), in addition to the existing stdio transport. The stdio transport MUST remain available and unchanged. The tool surface and behaviour MUST be identical across both transports — the same tools, the same `opencg/<tool>` namespacing, and the same results and error codes.

#### Scenario: HTTP client completes an MCP session over /mcp

- **WHEN** an MCP client connects to `POST /mcp` and performs an `initialize` then `tools/list`
- **THEN** the server responds over the Streamable HTTP transport and returns the same `opencg/<tool>` tools advertised over stdio

#### Scenario: Both transports follow the lookup switch

- **WHEN** the server runs with the graph lookup tool enabled, and again with it disabled
- **THEN** each time, stdio and `/mcp` list the same tools: six when enabled, five when disabled

#### Scenario: stdio transport still works

- **WHEN** a client spawns the server as a subprocess and speaks MCP over stdio
- **THEN** it gets the configured tools with the same results as over `/mcp`

#### Scenario: Health endpoints remain available

- **WHEN** the HTTP server is serving `/mcp`
- **THEN** `GET /healthz` and `GET /readyz` continue to respond as before on the same port
