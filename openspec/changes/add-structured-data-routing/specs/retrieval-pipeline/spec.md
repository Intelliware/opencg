## ADDED Requirements

### Requirement: Structured-data routing switch

The pipeline SHALL support one external structured-data MCP server, configured under `routing.structured` (environment `OPENCG__ROUTING__STRUCTURED__*`) and off by default. When `routing.structured.enabled` is false, `/retrieve` SHALL return `routing: null`, and the pipeline MUST NOT ask OPA for `route.structured`, contact any external server, or add a `routing` entry to `usage.by_stage`.

#### Scenario: Defaults

- **WHEN** the configuration sets nothing under `routing.structured`
- **THEN** `enabled` is false, `mode` is `hint`, `argument` is `question`, `levels` are `none` and `weak`, `timeout_seconds` is 20 and `max_result_chars` is 8000

#### Scenario: Off by default

- **WHEN** `/retrieve` runs with the default configuration and a question that would otherwise trigger routing
- **THEN** the response's `routing` is `null`
- **AND** no `route.structured` decision is requested, no external request is made, and `usage.by_stage` has no `routing` entry

#### Scenario: Comma-separated lists from the environment

- **WHEN** `OPENCG__ROUTING__STRUCTURED__TERMS` is `deposit, branch`
- **THEN** the loaded `terms` are `deposit` and `branch`

### Requirement: Routing configuration is validated

Loading the configuration SHALL fail, naming the setting, if `timeout_seconds` is not a finite number above 0 or `max_result_chars` is below 1. When `routing.structured.enabled` is true, it SHALL also fail if `retrieval.coverage.enabled` is false, `name`, `tool` or `argument` is empty, or `levels` is empty or names anything other than `none`, `weak` or `partial`; and in `forward` mode if `url` or `audience` is empty, or `url` is not an `http` or `https` URL with a host and no user information.

#### Scenario: Routing without coverage

- **WHEN** `routing.structured.enabled` is true and `retrieval.coverage.enabled` is false
- **THEN** loading the configuration fails with a message naming `retrieval.coverage.enabled`

#### Scenario: Forward mode without an audience

- **WHEN** routing is enabled in `forward` mode with a `url` and an empty `audience`
- **THEN** loading the configuration fails with a message naming `routing.structured.audience`

#### Scenario: URL without a host

- **WHEN** routing is enabled in `forward` mode with `url` `https:///mcp`
- **THEN** loading the configuration fails with a message naming `routing.structured.url`

#### Scenario: URL with user information

- **WHEN** routing is enabled in `forward` mode with `url` `https://svc:<PASSWORD>@warehouse.example/mcp`
- **THEN** loading the configuration fails with a message naming `routing.structured.url`, because the HTTP client would send that user information as Basic authentication in place of the caller's token

### Requirement: Unsafe forward mode refused at startup

The pipeline MUST refuse to start with routing enabled in `forward` mode when `OPENCG__AUTH__MODE` is `none`, when `url` uses plain `http` and `OPENCG__ENVIRONMENT` is not `dev` or `test`, or when `routing.structured.audience` equals `OPENCG__AUTH__OIDC__AUDIENCE`. Hint mode MUST start under any of these conditions.

#### Scenario: Plain HTTP in production

- **WHEN** routing is enabled in `forward` mode with `url` `http://warehouse.internal/mcp` and `OPENCG__ENVIRONMENT` is `production`
- **THEN** the pipeline refuses to start, naming `routing.structured.url`

#### Scenario: Forward mode with open auth

- **WHEN** routing is enabled in `forward` mode and `OPENCG__AUTH__MODE` is `none`
- **THEN** the pipeline refuses to start, naming `OPENCG__AUTH__MODE`

#### Scenario: Server audience equal to openCG's

- **WHEN** routing is enabled in `forward` mode with `audience` `opencg` and `OPENCG__AUTH__OIDC__AUDIENCE` is `opencg`
- **THEN** the pipeline refuses to start, naming both settings

#### Scenario: Hint mode with open auth

- **WHEN** routing is enabled in `hint` mode and `OPENCG__AUTH__MODE` is `none`
- **THEN** the pipeline starts

### Requirement: Routing trigger

With routing enabled, a `/retrieve` call SHALL trigger routing only when its `coverage` is not `null`, the coverage `level` is in `routing.structured.levels`, and the question contains a cue. A call that doesn't trigger routing SHALL return `routing: null`, and MUST NOT request a `route.structured` decision, emit a `pipeline.routing` span, add a `routing` usage entry or count a routing outcome. Triggering MUST NOT make a model call.

#### Scenario: Weak coverage and an aggregate cue

- **WHEN** routing is enabled, coverage is `weak`, and the question is "How many accounts were opened in Q3?"
- **THEN** routing triggers

#### Scenario: A configured term with a plural

- **WHEN** routing is enabled with `terms` `deposit`, coverage is `none`, and the question is "Which branches hold the most deposits?"
- **THEN** routing triggers

#### Scenario: Weak coverage without a cue

- **WHEN** routing is enabled, coverage is `weak`, and the question is "What is the Kestrel fee for returned cheques?"
- **THEN** `routing` is `null` and no `route.structured` decision is requested

#### Scenario: Strong coverage with a cue

- **WHEN** routing is enabled, coverage is `strong`, and the question is "What is the total fee for a wire transfer?"
- **THEN** `routing` is `null`

#### Scenario: Coverage unavailable

- **WHEN** routing is enabled and the coverage query fails, so `coverage` is `null`
- **THEN** `routing` is `null`, and the response is otherwise successful

### Requirement: Routing cue matching

A cue SHALL be an entry of `routing.structured.cues` or `routing.structured.terms`. Matching SHALL compare the question's words (runs of letters and digits) case-insensitively: a single-word entry matches a whole word, a multi-word entry matches the same words consecutively, and an entry's last word also matches with a trailing `s` or `es`. An entry with no words SHALL NOT match.

#### Scenario: Entry with no words

- **WHEN** routing is enabled with `terms` `""` and `"???"`, the default `cues` are replaced by an empty list, coverage is `weak`, and the question is "What is the Kestrel fee?"
- **THEN** routing does not trigger

#### Scenario: Plural of a multi-word term

- **WHEN** routing is enabled with `terms` `savings account`, coverage is `weak`, and the question is "Which savings accounts grew fastest?"
- **THEN** routing triggers

#### Scenario: Hyphenated multi-word cue

- **WHEN** routing is enabled, coverage is `weak`, and the question is "What was year-over-year card spend?"
- **THEN** routing triggers on the cue `year over year`

#### Scenario: A cue inside a word does not match

- **WHEN** routing is enabled, coverage is `weak`, and the question's only near-cue is "totally" or "topic"
- **THEN** routing does not trigger

### Requirement: Routing is authorized before any hint or forward

When routing triggers, the pipeline SHALL ask the `opencg.admin` policy for action `route.structured`, with `resource` set to `routing.structured.name` and the identity the request already resolved for entitlement, before building a hint or sending anything. On a deny, `routing` SHALL be `null`. On a policy failure, `routing` SHALL be `null` and `/retrieve` MUST still return its fragments with status `200`.

#### Scenario: Caller without the action

- **WHEN** routing triggers for a caller whose roles do not hold `route.structured`
- **THEN** the response's `routing` is `null`, as when routing does not trigger, and no external request is made
- **AND** the usage entry, the span and the counter still record the deny

#### Scenario: Policy unavailable

- **WHEN** routing triggers and the `route.structured` decision fails
- **THEN** `/retrieve` returns `200` with its fragments and `routing: null`
- **AND** no external request is made

### Requirement: Routing hint

With an allow in `hint` mode, `routing` SHALL be an object with `server` (the configured name), `tool`, `description`, `status: "suggested"`, `result: null`, `truncated: false` and a `note` that says the returned fragments don't answer the question well and names the server and its tool. The hint MUST be built only from the configuration, the coverage level and the caller's question, and MUST NOT quote the question, fragment text or anything about candidates the caller did not receive.

#### Scenario: Hint for an entitled caller

- **WHEN** routing is enabled in `hint` mode with name `auto-ontology` and tool `ask`, and routing triggers for a caller holding `route.structured`
- **THEN** `routing.status` is `suggested`, `routing.server` is `auto-ontology`, and `routing.note` contains `"auto-ontology"` and `"ask"`
- **AND** no external request is made

#### Scenario: Same hint whether nothing matched or everything was denied

- **WHEN** routing is enabled and the same data question is asked once with no matching candidates and once with every candidate denied by entitlement
- **THEN** both responses have the same `routing` object

### Requirement: Forwarding with the caller's identity

With an allow in `forward` mode, the pipeline SHALL call `tool` at `url` with the question only for a caller whose verified OIDC token has an `aud` entry equal to `routing.structured.audience`. Each request MUST carry the caller's own `Authorization` value and the correlation ID, and MUST NOT follow redirects. The pipeline MUST NOT send an API key, the stub identity or a credential of its own; without a qualifying token it SHALL return the hint and send nothing.

#### Scenario: Forward as the caller

- **WHEN** routing triggers in `forward` mode for an OIDC caller holding `route.structured` whose token's `aud` includes the configured audience
- **THEN** the fake MCP server receives `initialize`, then `tools/call` for the configured tool with the question, each with the caller's exact `Authorization` header
- **AND** `routing.status` is `forwarded` and `routing.result` is the server's text answer

#### Scenario: Token without the server's audience

- **WHEN** routing triggers in `forward` mode for an OIDC caller whose token's only `aud` entry is `opencg`, or an entry that merely contains the configured audience as a substring
- **THEN** no request reaches the fake MCP server
- **AND** `routing.status` is `suggested`

#### Scenario: API key caller

- **WHEN** routing triggers in `forward` mode for a caller authenticated with an `ock_` API key
- **THEN** no request reaches the fake MCP server and `routing.status` is `suggested`

#### Scenario: Session and protocol headers

- **WHEN** the fake MCP server issues a session ID on `initialize`
- **THEN** `notifications/initialized`, `tools/call` and the closing `DELETE` each carry that `Mcp-Session-Id` and the negotiated `MCP-Protocol-Version`
- **AND** each `POST` carries `Accept: application/json, text/event-stream`

#### Scenario: Environment proxy is not used

- **WHEN** routing forwards a question and the pipeline's environment sets `HTTPS_PROXY`
- **THEN** the request goes directly to `url`, and no proxy receives the question or the caller's token

#### Scenario: Redirect is not followed

- **WHEN** the configured server answers `initialize` with a `307` redirect to another host
- **THEN** no request is sent to the other host
- **AND** `routing.status` is `failed`

### Requirement: Forwarded result

After a successful forward, `routing.status` SHALL be `forwarded`, `routing.result` SHALL be the tool result's text cut to `max_result_chars`, and `routing.truncated` SHALL be true only when it was cut. `routing.note` SHALL tell the model to answer from `result` and that the coverage note concerns the fragments only. The result MUST NOT be added to `fragments`, counted against the token budget, or included in `final_context_hash`.

#### Scenario: Forwarded answer and coverage note together

- **WHEN** a forward succeeds and coverage is `none`, with its note to say the answer can't be found
- **THEN** the response has both `coverage` and `routing`
- **AND** `routing.note` says to answer from `"result"` and that the coverage note is about the document fragments only

#### Scenario: Result kept apart from the fragments

- **WHEN** a forward succeeds
- **THEN** `fragments` and `final_context_hash` are the same as with routing off

#### Scenario: Long answer is cut

- **WHEN** the server's answer is longer than `max_result_chars`
- **THEN** `routing.result` has exactly `max_result_chars` characters and `routing.truncated` is true

#### Scenario: Server answers with an event stream

- **WHEN** the fake MCP server answers `tools/call` as `text/event-stream` with a session ID
- **THEN** `routing.result` is the tool's text and the follow-up requests carry the session ID

### Requirement: Forwarding is audited before the question leaves

Before sending a forward, the pipeline SHALL write an `access_audit_log` row with `action = "route.structured"`, `resource` the server's name, `decision = "allow"` and the request's correlation ID. If that write fails, the pipeline MUST NOT send the question, and `routing.status` SHALL be `failed`. A hint MUST NOT write an allow row.

#### Scenario: Allow row precedes the forward

- **WHEN** a forward succeeds
- **THEN** an `access_audit_log` row with `action = "route.structured"` and `decision = "allow"` was written before the fake MCP server received its first request

#### Scenario: Failed audit write sends nothing

- **WHEN** routing triggers in `forward` mode and the `access_audit_log` insert fails
- **THEN** no request reaches the fake MCP server
- **AND** `/retrieve` returns `200` with its fragments and `routing.status` is `failed`

### Requirement: Routing denials are audited

The pipeline SHALL write an `access_audit_log` `deny` row for every `route.structured` deny. If that write fails, it SHALL count the failure in `opencg_audit_writes_total{log="access",outcome="error"}` and still return its fragments with `routing: null`.

#### Scenario: Deny is recorded

- **WHEN** routing triggers for a caller without `route.structured`
- **THEN** an `access_audit_log` row records `action = "route.structured"` and `decision = "deny"`

#### Scenario: Failed deny write

- **WHEN** routing triggers for a caller without `route.structured` and the `access_audit_log` insert fails
- **THEN** `/retrieve` returns `200` with its fragments and `routing: null`
- **AND** `opencg_audit_writes_total{log="access",outcome="error"}` increases by 1

### Requirement: Forwarding is best effort

When a forward fails (timeout, transport error, an HTTP status other than the step's 2xx, JSON-RPC error, a tool result with `isError: true` or no text, or a malformed response), `/retrieve` SHALL return `200` with its fragments, `routing.status` SHALL be `failed`, `routing.result` SHALL be `null`, and `routing.note` SHALL name the server and its tool. The logged warning MUST name the failure reason only, never the question, the token or the server's response.

#### Scenario: Server error

- **WHEN** the fake MCP server answers `tools/call` with a JSON-RPC error
- **THEN** `/retrieve` returns `200` with its fragments, and `routing.status` is `failed` with `routing.result` `null`

#### Scenario: Timeout

- **WHEN** the fake MCP server does not answer within `timeout_seconds`
- **THEN** `routing.status` is `failed`, and the audit row's outcome is `ok`

### Requirement: Routing in the retrieval audit record

When routing triggered, the `/retrieve` audit row's `intent_plan` SHALL include `routing` with `mode` and `outcome` (one of `suggested`, `forwarded`, `no_credential`, `failed`, `denied`, `policy_unavailable`). It SHALL add `server` only for an allowed outcome, because readers can read audit rows, and add `result_sha256`, the SHA-256 of the server's full text answer, after a successful forward. When routing did not trigger or is off, `intent_plan` MUST NOT have a `routing` key.

#### Scenario: Forward recorded

- **WHEN** a forward succeeds
- **THEN** the audit row's `intent_plan.routing` has `outcome = "forwarded"` and the `result_sha256` of the server's answer

#### Scenario: Deny recorded without the server

- **WHEN** routing triggers for a caller without `route.structured`
- **THEN** the audit row's `intent_plan.routing` is `{"mode": <mode>, "outcome": "denied"}`, with no `server`

#### Scenario: Not triggered

- **WHEN** routing is enabled and does not trigger, and `retrieval.intent.enabled` is false
- **THEN** the audit row's `intent_plan` is `{"mvp": "hybrid_only"}`
- **AND** with `retrieval.intent.enabled` true, `intent_plan` holds the classifier's keys and no `routing`

### Requirement: Routing tracing, usage and counter

When routing triggers, the pipeline SHALL emit a `pipeline.routing` span with `server`, `mode` and `outcome` (plus `error.reason` on a failed forward), observe `opencg_stage_latency_seconds{stage="routing"}`, add a `routing` entry with no model, no provider and zero tokens to `usage.by_stage`, and increment `opencg_structured_routing_total{tenant,outcome}` once. The span MUST NOT carry the question, the token or the result.

#### Scenario: Hint counted

- **WHEN** routing returns a hint in `hint` mode for tenant `default`
- **THEN** `opencg_structured_routing_total{tenant="default",outcome="suggested"}` increases by 1
- **AND** a `pipeline.routing` span has `outcome = "suggested"`

#### Scenario: Forward fallback counted

- **WHEN** routing in `forward` mode returns the hint because the caller has no qualifying token
- **THEN** `routing.status` is `suggested`
- **AND** `opencg_structured_routing_total{tenant="default",outcome="no_credential"}` increases by 1

#### Scenario: No model call

- **WHEN** a forward succeeds
- **THEN** the request makes the same model calls as with routing off: one query embedding
- **AND** the `routing` entry in `usage.by_stage` has zero tokens

## MODIFIED Requirements

### Requirement: Default action permissions

The default `opencg.admin` policy SHALL grant `reader` the actions `retrieve`, `search.vector`, `feedback.submit` and every `*.read` action, and MUST grant `admin` every action. It MUST NOT grant `reader` the action `route.structured`. Any action the policy does not know MUST be denied.

#### Scenario: Reader can browse

- **WHEN** a principal with roles `["reader"]` calls `GET /graph/concepts`
- **THEN** the response is `200`

#### Scenario: Admin can tombstone

- **WHEN** a principal with roles `["admin"]` calls `DELETE /entities/{id}` for a current-run entity
- **THEN** the entity is tombstoned

#### Scenario: Reader can rate a retrieval

- **WHEN** a principal with roles `["reader"]` posts valid feedback on their own retrieval
- **THEN** the policy allows `feedback.submit` and the response is `200`

#### Scenario: Structured routing is admin-only by default

- **WHEN** the default policy decides `route.structured` for roles `["reader"]` and for roles `["admin"]`
- **THEN** the reader is denied with reason `insufficient_role` and the admin is allowed
