## MODIFIED Requirements

### Requirement: MCP tool surface

The MCP server SHALL advertise the same five-tool surface as before (`search`, `retrieve_for_context`, `get_entity`, `traverse_graph`, `submit_feedback`). `retrieve_for_context` remains the canonical retrieval path. `opencg/traverse_graph` and `opencg/submit_feedback` MUST be functional. `search` and `get_entity` MUST continue to return `not_implemented_in_mvp` until their follow-up changes ship.

#### Scenario: `tools/list` still advertises five tools

- **WHEN** an MCP client calls `tools/list` after this change ships
- **THEN** the server returns the five tools above
- **AND** each tool name is namespaced under `opencg/<tool>`

#### Scenario: `traverse_graph` returns real results

- **WHEN** a client calls `opencg/traverse_graph` with `{concept_id, depth, types?, limit?, include_candidates?}` against a populated graph
- **THEN** the server forwards to the pipeline's `GET /graph/traverse` and returns the resulting `{nodes, edges}` payload
- **AND** the response is the JSON returned by the pipeline (no MCP-side filtering)

#### Scenario: `traverse_graph` rejects unknown concept

- **WHEN** a client calls `opencg/traverse_graph` with a `concept_id` that does not exist
- **THEN** the server returns a structured error with `code = "concept_not_found"`

#### Scenario: Other deferred tools still error

- **WHEN** a client calls `opencg/search` or `opencg/get_entity`
- **THEN** the server returns `isError: true` with `code = "not_implemented_in_mvp"`

## ADDED Requirements

### Requirement: submit_feedback forwards to the pipeline

`opencg/submit_feedback` SHALL accept `correlation_id`, `rating` (`useful`, `partially_useful`, `not_useful`), optional `notes` of at most 1,000 characters and optional `entity_ids` (1 to 200 strings). It MUST forward them to the pipeline's `POST /feedback` with the caller's identity and `channel = "mcp"`, and return the pipeline's `{feedback_id, rated_entity_ids}`.

#### Scenario: Rating a prior retrieval

- **WHEN** a client calls `opencg/retrieve_for_context`, then `opencg/submit_feedback` with the returned `correlation_id` and `rating = "useful"`
- **THEN** the tool returns a `feedback_id` and `rated_entity_ids` equal to the returned fragments' entity IDs

#### Scenario: Invalid arguments are rejected before forwarding

- **WHEN** a client calls `opencg/submit_feedback` with `rating = "great"` or `notes` over 1,000 characters
- **THEN** the tool returns `isError: true` with `code = "invalid_arguments"` and the pipeline is not called

### Requirement: submit_feedback surfaces pipeline errors

The tool MUST return the pipeline's error code unchanged as a structured error: `retrieval_not_found` for an unknown, foreign or expired correlation ID, `entity_not_in_retrieval` for an entity outside the retrieval, and `forbidden` on a policy deny. It MUST NOT return any rating, note or usage score other than the caller's own submission IDs.

#### Scenario: Someone else's correlation ID

- **WHEN** principal `bob` calls `opencg/submit_feedback` with a `correlation_id` from `alice`'s retrieval
- **THEN** the tool returns `isError: true` with `code = "retrieval_not_found"`
