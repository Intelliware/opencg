# mcp-server Specification

## Purpose

Expose openCG's retrieval and graph tools to AI clients over the Model Context Protocol, through stdio and Streamable HTTP, with optional bearer-token and stopgap OAuth authorization for remote use.

## Requirements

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

### Requirement: Streamable HTTP transport

The MCP server SHALL expose the MCP protocol over the Streamable HTTP transport at the path `/mcp` on its existing HTTP server (the same port used for `/healthz` and `/readyz`, configured by `OPENCG__MCP__PORT`), in addition to the existing stdio transport. The stdio transport MUST remain available and unchanged. The tool surface and behaviour MUST be identical across both transports — the same five tools, the same `opencg/<tool>` namespacing, and the same results and error codes.

#### Scenario: HTTP client completes an MCP session over /mcp

- **WHEN** an MCP client connects to `POST /mcp` and performs an `initialize` then `tools/list`
- **THEN** the server responds over the Streamable HTTP transport and returns the same five `opencg/<tool>` tools advertised over stdio

#### Scenario: stdio transport still works

- **WHEN** a client spawns the server as a subprocess and speaks MCP over stdio
- **THEN** the server behaves exactly as before this change (same tools and results)

#### Scenario: Health endpoints remain available

- **WHEN** the HTTP server is serving `/mcp`
- **THEN** `GET /healthz` and `GET /readyz` continue to respond as before on the same port

### Requirement: Optional bearer-token authentication for HTTP

When `OPENCG__ENVIRONMENT` is `dev`, the HTTP `/mcp` endpoint SHALL accept `OPENCG__MCP__HTTP_TOKEN` as a legacy API key named `mcp-http-token`, compared in constant time, with the stub identity and `auth_method = "api_key"`. A missing or wrong token MUST get HTTP 401 without invoking a tool. In `none` mode with no token or API key configured, `/mcp` MUST be served open with a logged warning. Outside `dev`, a set token MUST stop the server from starting.

The `/healthz`, `/readyz` and `/metrics` endpoints MUST remain unauthenticated in every mode.

#### Scenario: Authenticated request is accepted

- **WHEN** the environment is `dev`, `OPENCG__MCP__HTTP_TOKEN` is set, and a client calls `/mcp` with a matching `Authorization: Bearer` header
- **THEN** the request is handled normally by the MCP transport with `auth_method = "api_key"`

#### Scenario: Missing or wrong token is rejected

- **WHEN** the environment is `dev`, `OPENCG__MCP__HTTP_TOKEN` is set, and a client calls `/mcp` without a matching bearer token
- **THEN** the server responds with HTTP 401 and does not invoke any tool

#### Scenario: Unauthenticated mode is explicit

- **WHEN** the mode is `none` and neither `OPENCG__MCP__HTTP_TOKEN` nor any API key is configured
- **THEN** `/mcp` is served without authentication AND the server logs a warning that the HTTP transport is unauthenticated

#### Scenario: Static token is refused outside dev

- **WHEN** the server starts with `OPENCG__ENVIRONMENT=production` and `OPENCG__MCP__HTTP_TOKEN` set
- **THEN** it exits non-zero naming `OPENCG__MCP__HTTP_TOKEN`

### Requirement: OAuth protected resource backed by an external authorization server

In `oidc` mode, the MCP server SHALL act as an OAuth 2.1 resource server and MUST NOT issue tokens itself. It MUST serve `/.well-known/oauth-protected-resource` with `resource` set to `${OPENCG__MCP__PUBLIC_URL}/mcp` and `authorization_servers` containing `OPENCG__AUTH__OIDC__ISSUER`. It MUST NOT serve `/authorize`, `/token`, `/register`, `/revoke` or `/.well-known/oauth-authorization-server`.

#### Scenario: Discovery points at the IdP

- **WHEN** a client requests `/.well-known/oauth-protected-resource` in `oidc` mode
- **THEN** the response lists the configured issuer in `authorization_servers`

#### Scenario: Self-issued OAuth endpoints are gone

- **WHEN** a client requests `/.well-known/oauth-authorization-server` or `POST /register` on the MCP server
- **THEN** the server responds `404`

### Requirement: Bearer token required on /mcp in OIDC mode

In `oidc` mode, every `/mcp` request SHALL carry a bearer access token that passes the identity-access token validation. A missing or invalid token MUST produce `401` with a `WWW-Authenticate: Bearer` header whose `resource_metadata` parameter points at the protected-resource metadata URL, and MUST NOT reach any tool.

#### Scenario: Unauthenticated request advertises the metadata

- **WHEN** a client calls `/mcp` without a token in `oidc` mode
- **THEN** the server responds `401` with a `WWW-Authenticate` header containing `resource_metadata="<public url>/.well-known/oauth-protected-resource"`

#### Scenario: IdP-issued token is accepted

- **WHEN** a client calls `/mcp` with a valid access token for audience `opencg` from the configured issuer
- **THEN** `initialize`, `tools/list` and `tools/call` succeed

### Requirement: Caller identity propagation

For every tool call, the MCP server SHALL send the pipeline the caller's identity and a correlation ID. In `oidc` mode it MUST forward the caller's validated access token unchanged as `Authorization: Bearer` on every pipeline request, including `traverse_graph`, and MUST NOT forward it outside openCG. In `none` mode it MUST send the stub identity as before. The correlation ID MUST be the caller's `x-correlation-id` when present and a new UUID otherwise.

#### Scenario: Retrieval runs as the caller

- **WHEN** `alice` calls `opencg/retrieve_for_context` over HTTP with her access token
- **THEN** the pipeline receives her token
- **AND** the resulting `audit_log` row has `principal = "alice"` and `auth_method = "oidc"`

#### Scenario: Caller correlation ID is kept

- **WHEN** a client sets `x-correlation-id: abc-123` on a tool call
- **THEN** the pipeline request and the audit row use `abc-123`

### Requirement: Authorization errors surfaced to MCP clients

A `401`, `403` or `503 policy_unavailable` response from the pipeline SHALL be returned to the MCP client as a tool error (`isError: true`) with `code` `unauthenticated`, `forbidden` or `policy_unavailable` respectively. The per-request span MUST record `principal` and `auth_method`.

#### Scenario: Forbidden is surfaced as a tool error

- **WHEN** a principal without `graph.read` permission calls `opencg/traverse_graph`
- **THEN** the tool result has `isError: true` and `code = "forbidden"`

### Requirement: stdio transport authentication in OIDC mode

In `oidc` mode, the stdio transport SHALL authenticate with the access token in `OPENCG__MCP__STDIO_TOKEN`, validated and propagated exactly as an HTTP token. When the variable is missing or the token is invalid or expired, each tool call MUST fail with `code = "unauthenticated"`; the server MUST still answer `initialize` and `tools/list`. In `none` mode the stdio transport MUST behave as before this change.

#### Scenario: stdio without a token in OIDC mode

- **WHEN** the server runs over stdio in `oidc` mode without `OPENCG__MCP__STDIO_TOKEN` and a client calls `opencg/retrieve_for_context`
- **THEN** the tool result has `isError: true` and `code = "unauthenticated"`

### Requirement: Retrieval result keeps usage out of the model's context

The text content of a successful `opencg/retrieve_for_context` result SHALL be JSON with only `correlation_id` and `fragments`. The usage envelope and the final context hash SHALL be returned in the result's `_meta`, under `opencg/usage` and `opencg/final_context_hash`.

#### Scenario: Text content has no usage

- **WHEN** a client calls `opencg/retrieve_for_context` and the pipeline returns fragments with usage
- **THEN** the text content parses as JSON with keys `correlation_id` and `fragments` only
- **AND** `_meta["opencg/usage"]` holds the usage envelope

### Requirement: Retrieval tool declares its filters

The `opencg/retrieve_for_context` input schema SHALL declare `filters` with only the `source` and `classification` keys, each a non-empty string or a non-empty array of non-empty strings, and no additional properties. The advertised schema MUST accept exactly the values the tool accepts at call time.

#### Scenario: Unknown filter key rejected by the schema

- **WHEN** a client calls `opencg/retrieve_for_context` with `filters = {"owner": "x"}`
- **THEN** the call fails with `isError: true` and `code = "invalid_arguments"`

#### Scenario: Empty filter values

- **WHEN** a client reads the tool's input schema, and calls the tool with `filters = {"source": ""}` or `{"classification": []}`
- **THEN** the schema declares `minLength: 1` for the strings and `minItems: 1` for the arrays
- **AND** each call fails with `code = "invalid_arguments"`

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
