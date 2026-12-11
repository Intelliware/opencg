## MODIFIED Requirements

### Requirement: Retrieval result keeps usage out of the model's context

The text content of a successful `opencg/retrieve_for_context` result SHALL be JSON with only `correlation_id` and `fragments`, plus `coverage` when the pipeline returns a non-null `coverage`, plus `routing` when the pipeline returns a non-null `routing`. The usage envelope and the final context hash SHALL be returned in the result's `_meta`, under `opencg/usage` and `opencg/final_context_hash`. When the pipeline's `coverage` is `null`, the text content MUST NOT contain a `coverage` key, and when its `routing` is `null`, the text content MUST NOT contain a `routing` key. The tool's advertised description and input schema SHALL NOT depend on coverage or routing.

#### Scenario: Text content has no usage

- **WHEN** a client calls `opencg/retrieve_for_context` and the pipeline returns fragments with usage
- **THEN** the text content parses as JSON with keys `correlation_id` and `fragments` only, plus `coverage` and `routing` when the pipeline returned them
- **AND** `_meta["opencg/usage"]` holds the usage envelope

#### Scenario: Coverage reaches the model

- **WHEN** a client calls `opencg/retrieve_for_context` and the pipeline returns a non-null `coverage` and `routing: null`
- **THEN** the text content parses as JSON with keys `correlation_id`, `fragments` and `coverage`
- **AND** `coverage` is the pipeline's object, unchanged

#### Scenario: Coverage off

- **WHEN** a client calls `opencg/retrieve_for_context` and the pipeline returns `coverage: null` and `routing: null`
- **THEN** the text content parses as JSON with keys `correlation_id` and `fragments` only

#### Scenario: Routing reaches the model

- **WHEN** a client calls `opencg/retrieve_for_context` and the pipeline returns a non-null `coverage` and a non-null `routing`
- **THEN** the text content parses as JSON with keys `correlation_id`, `fragments`, `coverage` and `routing`
- **AND** `routing` is the pipeline's object, unchanged

#### Scenario: Routing off

- **WHEN** a client calls `opencg/retrieve_for_context` and the pipeline returns `routing: null`
- **THEN** the text content has no `routing` key

#### Scenario: Tool listing does not mention coverage or routing

- **WHEN** a client calls `tools/list`
- **THEN** `opencg/retrieve_for_context`'s description and input schema contain no `coverage` or `routing` property and no mention of either, so the listing is the same whether the pipeline's switches are on or off

### Requirement: Caller identity propagation

For every tool call, the MCP server SHALL send the pipeline the caller's identity and a correlation ID. In `oidc` mode it MUST forward the caller's validated access token unchanged as `Authorization: Bearer` on every pipeline request, including `traverse_graph`, and MUST NOT forward it outside openCG. The only place the token may leave openCG is the pipeline's forward to the configured structured-data server, under the retrieval-pipeline requirement "Forwarding with the caller's identity". In `none` mode it MUST send the stub identity as before. The correlation ID MUST be the caller's `x-correlation-id` when present and a new UUID otherwise.

#### Scenario: Retrieval runs as the caller

- **WHEN** `alice` calls `opencg/retrieve_for_context` over HTTP with her access token
- **THEN** the pipeline receives her token
- **AND** the resulting `audit_log` row has `principal = "alice"` and `auth_method = "oidc"`

#### Scenario: Caller correlation ID is kept

- **WHEN** a client sets `x-correlation-id: abc-123` on a tool call
- **THEN** the pipeline request and the audit row use `abc-123`
