## Context

`/retrieve` runs identity, hybrid retrieval, entitlement (one OPA call), token-budget assembly and, when `retrieval.coverage.enabled` is on, the coverage stage from `add-answerability-check` (`services/pipeline/src/opencg_pipeline/app.py`, `_retrieve`; `stages/coverage.py`). Coverage reports `level` (`strong`, `partial`, `weak` or `none`), `terms`, `term_coverage`, `top_dense_score` and a `note`. It is computed only from the question and the fragments the caller receives, so `none` looks the same whether nothing matched or every candidate was denied (that change's design D1).

The route guard (`security.py`, `make_guard`) authenticates each request and asks OPA's `opencg.admin` policy for the route's action. It writes an `access_audit_log` row for every deny and for every allowed state-changing action. `request.state.auth` is an `AuthenticatedIdentity` with the identity, the `auth_method` (`oidc`, `api_key` or `none`), and `bearer`, the exact `Authorization` value. The bearer is set for OIDC tokens and for API keys, and is `None` in `none` mode (`opencg_shared/auth.py`, `Authenticator.authenticate`). The verified claims themselves are dropped after `identity_from_claims`.

The MCP server (`services/mcp-server/src/server.ts`, `toolResult`) gives the model `correlation_id` and `fragments`, plus `coverage` when the pipeline returns one. It keeps usage in `_meta`. It forwards the caller's `Authorization` header only to the pipeline (mcp-server spec, "Caller identity propagation").

auto-ontology is a separate MCP server that answers questions over a relational database with text-to-SQL. openCG must not depend on it: the server is configured, and the tests use a fake.

## Goals / Non-Goals

**Goals:**
- Point an agent at the right structured-data server when openCG's fragments don't answer a data question, or ask that server for it.
- Nothing leaves openCG unless an operator configured it. Off by default.
- Forward only as the caller, with a credential that can't reach more than the caller can.
- Decide `route.structured` in OPA, and write the audit row, before anything leaves.
- Hints reveal nothing about data the caller can't read.
- No model call, no new dependency, and no change to any benchmark arm while off.

**Non-Goals:**
- Text-to-SQL, SQL accuracy or a structured-data benchmark: that is auto-ontology's lane (roadmap item).
- Several servers or a server registry. The Scope says "an external MCP server". A list can come later without breaking this configuration (open question 3).
- An intent classifier. `add-intent-classifier` (Next) adds a model-based retrieval plan and can replace the cue list later (D3).
- Token exchange (RFC 8693) for a server-specific token (open question 1).
- A new MCP tool (D1).

## Decisions

### D1. Routing runs in the pipeline, after coverage, inside `retrieve_for_context`

The pipeline already has everything routing needs: the coverage level, the OPA client, both audit stores, the caller's verified identity and bearer, and `opencg.yaml`. A new stage, `stages/routing.py`, runs after the coverage block in `_retrieve`. The routing result goes on the response, and the outcome goes into the retrieval audit row written at the end of the same request.

*Alternatives:*
- **Forward from the MCP server**, which already ships an MCP client in `@modelcontextprotocol/sdk`. Rejected. The MCP server has no OPA client and no audit store, so the decision and the audit would happen in the pipeline and the send in another process. The configuration would be split across TypeScript and Python. Other pipeline callers would get no routing, and the retrieval audit row couldn't record the outcome.
- **A separate MCP tool** such as `opencg/ask_structured`. Rejected, for the reason `add-answerability-check` D6 gives for `check_answerable`. The benchmark's A3 arm offers every listed tool and counts every call, so a new tool changes the reference arm even with routing off. The agent would also still have to choose the tool, which is the Problem.

### D2. One server, off by default, refused when unsafe

```yaml
routing:
  structured:
    enabled: false
    mode: hint            # hint | forward
    name: ""              # e.g. auto-ontology; shown to the agent, the OPA resource
    description: ""       # one line on what data it holds, shown to the agent
    tool: ""              # the server's tool that takes a question
    argument: question    # that tool's argument for the question text
    url: ""               # forward: the server's Streamable HTTP endpoint
    audience: ""          # forward: the caller's token must name this audience
    levels: [none, weak]  # coverage levels that may trigger routing
    cues: [...]           # aggregate cues (D3); replace to tune
    terms: []             # words naming this server's data, e.g. deposit, branch
    timeout_seconds: 20
    max_result_chars: 8000
```

`OPENCG__ROUTING__STRUCTURED__*` overrides each key. `levels`, `cues` and `terms` also accept a comma-separated string, because environment values are strings.

When `enabled` is true, startup fails, naming the setting, if:
- `retrieval.coverage.enabled` is false, because routing reads the coverage level;
- `name`, `tool` or `argument` is empty;
- `levels` is empty or holds anything other than `none`, `weak` or `partial`;
- `timeout_seconds` is not a finite number above 0, or `max_result_chars` is below 1 (these bounds hold whether or not routing is on);
- in forward mode, `url` or `audience` is empty, or `url` is not an `http` or `https` URL with a host and no user information (`httpx` would send `user:password@` as Basic authentication in place of the caller's token);
- in forward mode, `url` is plain `http` and `OPENCG__ENVIRONMENT` is not `dev` or `test`, because the caller's token would cross the network in clear;
- in forward mode, `OPENCG__AUTH__MODE` is `none`, because no caller would have a token to forward (D6);
- in forward mode, `audience` equals `OPENCG__AUTH__OIDC__AUDIENCE`. Every token openCG accepts already names that audience, so the D6 audience test would pass for every caller and forward tokens issued only for openCG.

The checks up to the `url` shape are a Pydantic validator on the configuration model, so loading `opencg.yaml` fails in every service that reads it. The last three need the auth settings, so they run in the pipeline's startup, beside `startup_checks`. Both fail before anything is served.

### D3. Trigger: a weak coverage level and a data cue, with no model call

Routing is considered only when both are true:
1. coverage returned an object (not `null`) and its `level` is in `levels` (default `none` and `weak`);
2. the question contains a cue: one of `cues` or one of `terms`.

The default `cues` are aggregate phrases that ask for a figure computed from records:

```text
how many, how much, number of, count, total, sum, average, median,
percentage, percent, ratio, proportion, trend, growth, per month, per quarter,
per year, monthly, quarterly, year over year, top, highest, lowest,
largest, smallest, maximum, minimum
```

The question is split into words, which are runs of letters and digits, compared case-insensitively. So "year-over-year" is the three words "year", "over" and "year". A single-word cue matches a whole word, so "total" doesn't match "totally". A multi-word cue matches the same words consecutively. A single-word cue or term, or the last word of a multi-word one, also matches with a trailing `s` or `es` (`deposit` matches `deposits`, and `savings account` matches "savings accounts"). The rule works one way only, so operators write terms in the singular. Configured cues and terms are split into words by the same rule, and an entry with no words (empty, or punctuation only) is ignored, so it can't match every question. The match uses the caller's question only. "mean" is left out of the defaults, because "What does NSF mean?" is a document question.

`partial` is left out by default. It means most of the question's words are supported, which usually points to a document question with one missing word, the case coverage's note already handles. An operator can add it.

*Alternatives:*
- **A model call** to classify the question. Rejected for this change: it adds cost, latency and token accounting to every weak retrieval. `add-intent-classifier` brings a model-based plan, and the cue list is one function it can replace.
- **Route on weak coverage alone.** Rejected: an unanswerable document question ("What is the Kestrel fee?") would be sent to a database server. The benchmark's unanswerable set is built from exactly those.
- **Postgres stemming**, as coverage uses. Rejected: it costs a round trip for a short configured list, and the plural rule covers the cases operators write.

### D4. Authorization: `route.structured`, decided before anything else

When routing triggers, the stage asks OPA's `opencg.admin` policy for action `route.structured`, with the server's `name` as the resource, through the same `OpaClient.decide` the guard uses. The decision comes before the hint is built and before anything is sent. The identity it sends, and records in any access row, is the one `_retrieve` already resolved (`ident`): the token's in `oidc` and API-key mode, and the body's or the stub's in `none` mode. Entitlement and the retrieval audit row use the same identity. The `auth_method`, the bearer and the token's audiences come from `request.state.auth`.

- **Allow:** continue to the hint (D5) or the forward (D6).
- **Deny:** `routing` is `null`, as when routing doesn't trigger, so the model's text is the same. The usage envelope in `_meta`, which the model doesn't read, still shows the zero-token `routing` stage, as for every triggered call (D10). That tells the caller only that their own question looked like a data question, nothing about any data. An `access_audit_log` row records the deny, as for every deny (entitlement-audit, "What the access audit log records"). If that write fails, the failure is logged and counted (`opencg_audit_writes_total{log="access",outcome="error"}`, through `write_access_row`), and the retrieval still returns 200 with `routing: null`. Nothing left openCG and nothing changed, so losing the caller's fragments would gain nothing.
- **Policy unavailable:** `routing` is `null` (fail closed), counted as `policy_unavailable`. The retrieval still returns 200, because routing is advice and the retrieval's own action and entitlement decisions already succeeded. This is a deliberate exception to "Fail-closed policy evaluation", which makes `/retrieve` respond 503 when any of its decisions fails. That requirement is modified to say that a failed `route.structured` decision denies only routing.

The default policy data grants `route.structured` to `admin` only. Routing is off by default, so the role list matters only once an operator configures a server. The operator then chooses who may use it, for example by adding `reader` in `infra/opa/data/opencg.json`. The default is the narrowest one, so turning routing on doesn't send readers' questions to a new system unasked (open question 2).

*Alternative:* gate only the forward and let anyone see the hint. Rejected: a hint names a server and steers the agent to it, and an operator may want that limited to some roles. One action is simpler than two.

### D5. The hint reveals nothing beyond what the caller receives

The hint is built from three inputs only:
- the configuration: the name, the description and the tool;
- the coverage level, which is computed from the returned fragments only;
- the caller's own question, which is used for the cue match but not quoted back.

It never uses fragment text, denied candidates, catalogue-wide counts or anything the external server returns. So:
- **Nothing matched versus everything denied:** both give coverage `none` with the same note (`add-answerability-check` D1). The routing decision therefore matches, and so does the hint.
- **A caller without `route.structured`:** gets `routing: null`, the same as when routing doesn't trigger.

The note is fixed text with the configured strings filled in:

- `suggested`: `The returned fragments don't answer this well, and it reads as a question about figures held in a database. The structured-data server "<name>" may answer it with its tool "<tool>"[: <description>].`
- `forwarded`: `openCG asked the structured-data server "<name>" this question as you; its answer is in "result". Answer from "result" and cite it as "<name>": the coverage note is about the document fragments only, not this answer.`

On a forward, coverage is `none` or `weak` by construction, so the same text also holds coverage's note telling the model to say it can't find the answer. The forwarded note says which instruction applies to what: coverage judges the fragments, and the forwarded answer stands on its own. Coverage's note is left unchanged, so `add-answerability-check`'s wording stays the same in every arm.
- `failed`: `openCG could not get an answer from the structured-data server "<name>". It may answer the question directly with its tool "<tool>"[: <description>].`

### D6. Forwarding propagates the caller's own token, and nothing else

In forward mode, after an allow, the pipeline forwards the question only when all of these hold:
- the caller authenticated with an OIDC access token (`auth_method == "oidc"`);
- that verified token's `aud` claim names the configured `audience`.

The request carries `Authorization: Bearer <the caller's token>`, the same value the caller sent openCG. The external server validates it against the same issuer and applies its own access control for that user, so the caller gets at most what they could get by asking the server directly.

The audience test stops openCG from handing a token to a server it wasn't issued for. An operator gives the client an audience mapper in the IdP (in Keycloak, the "Audience" mapper), so tokens name both `opencg` and the server. A token naming only `opencg` is never forwarded. To make the test possible, `AuthenticatedIdentity` gains `audiences: tuple[str, ...]`, filled from the verified `aud` claim (a string or a list) and empty for API keys and `none`.

The pipeline never forwards:
- **an API key** (`ock_…`): it is an openCG credential, and the external server would gain a key to openCG;
- **the stub identity** (`none` mode): there is no caller to propagate;
- **a service credential of its own:** one shared identity would reach everything any caller may reach, widening access.

In those cases, and when the audience test fails, the stage returns the hint instead (`status: suggested`), counted as `no_credential`. Nothing is sent, and nothing is logged beyond the outcome.

The request goes only to the configured `url`, with redirects off (`httpx`'s default, set explicitly), so a redirect can't carry the token elsewhere. The client is built on an explicit transport, so `httpx` ignores `HTTP_PROXY`, `HTTPS_PROXY` and `ALL_PROXY` and no proxy sees the request; `SSL_CERT_FILE` and `SSL_CERT_DIR` still work for a private CA. The token is never logged and never put on a span.

*Alternatives:*
- **Token exchange (RFC 8693):** the pipeline swaps the caller's token for one issued to the server's audience. This is cleaner, because the server never holds a token openCG accepts. But it needs a client secret for the pipeline at the IdP, and IdP support varies. Deferred (open question 1). The audience test makes sure openCG only hands a token to a server it was issued for. It doesn't stop that server holding a token openCG also accepts; only exchange does that (see Risks).
- **A shared service credential.** Rejected (above).

### D7. A small MCP client over Streamable HTTP

`structured_client.py` calls one tool with `httpx`, in four steps. The bodies are complete JSON-RPC 2.0 messages, because SDK servers validate them. For example, the TypeScript SDK's `InitializeRequestParamsSchema` requires `capabilities` and `clientInfo.version`.

1. `POST` `{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "opencg-pipeline", "version": "<pipeline version>"}}}`. The client keeps the `Mcp-Session-Id` response header, if any, and `result.protocolVersion`. A session ID that isn't visible ASCII, as the transport requires, can't be sent back, so it is `protocol` and nothing more is sent.
2. `POST` `{"jsonrpc": "2.0", "method": "notifications/initialized"}`, a notification with no `id`.
3. `POST` `{"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": <tool>, "arguments": {<argument>: <question>}}}`.
4. `DELETE` the session, in a `finally` block, when the server gave one. Its errors are ignored, and it has its own short timeout (2 seconds), outside the main cap.

The headers:
- Every request carries the caller's `Authorization` and the request's `x-correlation-id`. A correlation ID that isn't printable ASCII can't be sent as a header, so the call fails as `protocol` before any request.
- Every `POST` carries `Content-Type: application/json`, `Accept: application/json, text/event-stream` and `Accept-Encoding: identity`.
- Every request after `initialize` (steps 2 to 4) carries `Mcp-Session-Id`, when the server issued one, and `MCP-Protocol-Version` with the negotiated version.

The responses:
- **Handshake:** the `initialize` result must name a `protocolVersion` the client handles (`2025-03-26`, `2025-06-18` or `2025-11-25`). A missing or unknown version is `protocol`, and nothing more is sent.
- **Envelope:** a response counts only with `"jsonrpc": "2.0"` and the request's integer `id`.
- **Status:** `initialize` and `tools/call` must answer 200, and `notifications/initialized` 200 or 202. Any other status, including a 3xx redirect, which `httpx` returns as is because redirects are off, raises `http_<status>`.
- **Body:** for `initialize` and `tools/call`, `application/json` or `text/event-stream`. The answer to `notifications/initialized` is not read, so an empty 202 with no `Content-Type` is fine. For a stream, the client parses each event's `data:` as JSON and stops at the first JSON-RPC response whose `id` matches the request. The SSE `id:` line is a resumability marker, not the JSON-RPC ID, so it is ignored. Server requests and notifications on the stream are skipped. Lines may end in CRLF, LF or CR, as the SSE format allows, and an event the stream cuts off before its blank line is dropped. Any other content type is `protocol`.
- **Result:** the `text` items of the result's `content`, joined with blank lines. A result with no text item, or only blank ones (empty, or only images or resources), is `protocol`, because the agent would get nothing to read. So is text that isn't valid Unicode (JSON can carry an unpaired surrogate), which would otherwise fail later, when the result is hashed.
- **Size:** a response body over 1 MiB is `protocol`. The body is read in chunks and the read stops at the cap, so a misbehaving server can't exhaust memory. The client asks for `Accept-Encoding: identity` and refuses a compressed answer as `protocol` before reading it, because a small compressed body could expand far past the cap before the check runs. `max_result_chars` then cuts the text.
- **Time:** steps 1 to 3 together run under one `asyncio.timeout(timeout_seconds)`, so three slow requests can't add up past the cap. The `httpx` client's own per-request timeout is set to `timeout_seconds` too, not its 5-second default, which would cut a slow text-to-SQL answer short. Both `TimeoutError` and `httpx.TimeoutException` are `timeout`.

`isError: true` raises `tool_error`, a JSON-RPC `error` `rpc_error`, an `httpx` connection error `transport`, and a missing or malformed response `protocol`. Each raises `StructuredCallError(reason)`.

*Alternative:* the official `mcp` Python SDK. Rejected for the pipeline image: it brings `anyio` task groups, `sse-starlette`, `pydantic-settings`, `jsonschema` and more into the request path, for a fixed sequence of three requests. The benchmark harness keeps using the SDK in its own project. The fake server in the tests speaks the protocol from the specification, with both JSON and SSE responses and a session ID, so the client is tested against both response styles.

### D8. The forwarded result

`routing.result` holds the server's text answer, cut to `max_result_chars` (default 8,000), with `truncated: true` when it was cut. It is another system's output, so the note labels it as the server's answer, not a document fragment. openCG doesn't add it to `fragments`, doesn't count it in the token budget, and doesn't include it in `final_context_hash`, which still describes the fragments.

### D9. Audited before it leaves

For a forward, the order is:
1. OPA decides `route.structured` (D4).
2. The credential checks pass (D6).
3. An `access_audit_log` row is written (`action = "route.structured"`, `resource = <name>`, `decision = "allow"`, the request's correlation ID) through the guard's `write_access_row`.
4. Only then is the question sent.

If step 3 fails, nothing is sent: `routing.status` is `failed`, counted `failed`, and the retrieval still returns its fragments. No unaudited forward can happen, and failing the whole retrieval for advice that was never sent would gain nothing.

A hint writes no allow row: nothing leaves and nothing changes, like the guard's read actions. A deny always attempts its row, and a failed deny write is handled as D4 says.

The retrieval `audit_log` row records the outcome in `intent_plan`, which is already JSONB and today holds `{"mvp": "hybrid_only"}`. When routing triggered, `intent_plan.routing` is `{"mode", "outcome"}`, plus `server` for an allowed outcome and `result_sha256` (the SHA-256 of the full text the server returned) for a forward. A `denied` or `policy_unavailable` row leaves out the server name, because `reader` holds `audit.read` and `GET /audit/{id}` returns `intent_plan`. A denied caller sees no `routing` in the response, so the audit route mustn't show them the name either. No route reads `access_audit_log`, so the access row keeps the name as its `resource`. When routing didn't trigger or is off, the key is absent, so the row stays byte for byte as today. No migration is needed, and the access row and the retrieval row share the correlation ID.

### D10. Observability, with no token accounting because there is no model call

- **Span** `pipeline.routing`, with `server`, `mode`, `outcome` and, for a forward, `latency_ms` and on failure `error.reason`. It never carries the question, the token or the result.
- **Stage latency:** `opencg_stage_latency_seconds{stage="routing"}`.
- **Usage:** a `routing` entry in `usage.by_stage` with no model, no provider and zero tokens.
- **Counter:** `opencg_structured_routing_total{tenant,outcome}`, defined in `opencg_shared/metrics.py`, where `outcome` is `suggested`, `forwarded`, `no_credential`, `failed`, `denied` or `policy_unavailable`.

The span, the usage entry and the counter appear only when routing triggered. A retrieval that doesn't trigger routing emits none of them, so its response, usage and audit row are the same as with routing off.

openCG makes no model call here. The external server may call models, and it accounts for those itself. AGENTS.md's token-accounting rule covers openCG's model calls, and this change adds none.

### D11. In the MCP result's text content

`toolResult` adds `routing` to the text JSON when the pipeline returns a non-null value, after `coverage`. With routing `null`, the text is the same as `add-answerability-check` leaves it. The tool's description and input schema don't change, so `tools/list` is the same with routing on or off. The pipeline's HTTP response always has the `routing` key, `null` when off.

### D12. No benchmark row, and no arm changes

The roadmap item calls this a joint demo, not a contest, so it adds no row and no harness change. With the default configuration, routing is off, the `routing` key is `null` in the HTTP response and absent from the MCP text, and every arm sees today's output. The joint demo with auto-ontology is an owner-run live task (tasks, phase 8).

The benchmark's configuration hash (`bench/src/opencg_bench/manifest.py`) covers:
- the git trees of `services/`, `packages/`, `infra/` and `opencg.yaml`;
- the rendered `docker compose config`, which includes `.env`;
- the embedding model digest;
- the OPA revision.

So the hash moves when this change merges, as it does for any code change: the code trees change, `opencg.yaml` gains the switched-off block, and the new `route.structured` action changes the OPA revision. What stays the same while the switch is off is the arms' tool list and every tool result's text, so later rows remain comparable with earlier ones.

The demo's settings go in `.env`, never in the committed `opencg.yaml`. Compose passes `.env` to the services through `env_file`, and whether those values appear in the rendered configuration depends on how `docker compose config` resolves `env_file`. So the hash can't be relied on to tell a run with routing left on from one without, as `add-answerability-check` D8 also notes for `.env` toggles. Before any benchmark run, the operator unsets the settings, recreates the pipeline (`make up-d` doesn't recreate a container whose `env_file` alone changed), and checks that a cued question returns `routing: null` (tasks 8.2 and 8.3).

### D13. Overlap with in-flight work

- **`add-answerability-check` (PR #38, this branch's base):** routing reads its `Coverage` object and adds one block after it in `_retrieve`. It modifies the mcp-server requirement that change modifies, so it archives after it.
- **`add-answer-sandbox` (PR #29):** adds `sandbox.chat` to the same `actions` map in `infra/opa/data/opencg.json`, a one-line merge, and both change the policy revision, which `make opa-revision` recomputes. Its agent loop runs `retrieve_for_context` in the pipeline as the caller, so with routing on it would show `routing` the way it shows `coverage`. Neither change touches the other's model-provider or MCP tool definitions.
- **`add-rerank-and-compression`, `add-supersession-aware-retrieval`:** they change stages before assembly; routing runs after coverage, so they change only its input.

## Risks / Trade-offs

- **Token replay by the external server.** The server holds a token whose audience includes `opencg`, so a compromised server could call openCG as the caller. → Forward only to a server the token names (D6), only over `https` outside dev and test (D2), and document that the server must sit inside the same trust boundary as openCG. Token exchange removes this (open question 1).
- **Prompt injection from the external server's answer.** `routing.result` reaches the model. → It's labelled as the server's answer, kept apart from fragments and capped in length. Choosing to trust the server is the operator's configuration.
- **False triggers.** A weak document question containing "total" or "top" gets a hint. → The default levels leave out `partial`, the cues are configurable, and only callers holding `route.structured` see hints. Forward mode costs only the external call, and its answer is labelled.
- **Missed triggers.** A data question without a cue ("Which branch opened the most accounts?" contains "most", which isn't a default cue) gets no hint. → Operators add `terms` naming their data. `add-intent-classifier` can replace the cue match.
- **Latency.** A forward adds the server's time (text-to-SQL can take seconds) to `retrieve_for_context`. → It happens only on triggered retrievals, is capped by `timeout_seconds`, and is shown on the span.
- **Audit noise.** Every triggered retrieval by a caller without the role writes a deny row. → It happens only when routing is on and triggered. The rows are what the access log is for, and they share the retrieval's correlation ID.

## Migration Plan

None. The switch defaults off. To try hint mode:
1. Enable coverage (`OPENCG__RETRIEVAL__COVERAGE__ENABLED=true`).
2. Set `OPENCG__ROUTING__STRUCTURED__ENABLED=true`, plus `NAME`, `TOOL` and `DESCRIPTION`.
3. Restart the pipeline.

For forward mode, also set `MODE=forward`, `URL` and `AUDIENCE`, add the audience mapper in the IdP, and grant `route.structured` to the roles that should use it. To roll back, unset `OPENCG__ROUTING__STRUCTURED__ENABLED`.

## Open Questions

1. **Token exchange.** Should forward mode exchange the caller's token for one with only the server's audience (RFC 8693), so the external server never holds a token openCG accepts? The conservative default taken here forwards the caller's token only when it already names the server's audience, and documents the trust boundary. Exchange needs a pipeline client secret at the IdP.
2. **Default roles.** `route.structured` defaults to `admin` only. Should `reader` hold it by default? The default taken here is the narrowest, since an operator turns routing on deliberately and can widen it in one line.
3. **Several servers.** One server meets the Scope. A list (`routing.structured.servers`) with per-server cues could come later, and the single block would read as a list of one.
4. **Audit of the forwarded text.** The retrieval audit row records only the result's SHA-256, not its text, so the forwarded answer can't be shown from the audit row. `add-audit-replay` may want the text; it can add it then.
