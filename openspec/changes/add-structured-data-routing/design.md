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
    terms: []             # words naming this server's data, e.g. deposits, branch
    timeout_seconds: 20
    max_result_chars: 8000
```

`OPENCG__ROUTING__STRUCTURED__*` overrides each key. `levels`, `cues` and `terms` also accept a comma-separated string, because environment values are strings.

When `enabled` is true, startup fails, naming the setting, if:
- `retrieval.coverage.enabled` is false, because routing reads the coverage level;
- `name` or `tool` is empty;
- `levels` holds anything other than `none`, `weak` or `partial`;
- in forward mode, `url` or `audience` is empty, or `url` is not `http` or `https`;
- in forward mode, `url` is plain `http` and `OPENCG__ENVIRONMENT` is not `dev` or `test`, because the caller's token would cross the network in clear;
- in forward mode, `OPENCG__AUTH__MODE` is `none`, because no caller would have a token to forward (D6).

The first four checks are a Pydantic validator on the configuration model, so loading `opencg.yaml` fails in every service that reads it. The last two need the auth settings, so they run in the pipeline's startup, beside `startup_checks`. Both fail before anything is served.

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

The question is split into words, which are runs of letters and digits, compared case-insensitively. So "year-over-year" is the three words "year", "over" and "year". A single-word cue matches a whole word, so "total" doesn't match "totally". A multi-word cue matches the same words consecutively. A cue or term also matches a word with a trailing `s` or `es` (`deposit` matches `deposits`). The match uses the caller's question only. "mean" is left out of the defaults, because "What does NSF mean?" is a document question.

`partial` is left out by default. It means most of the question's words are supported, which usually points to a document question with one missing word, the case coverage's note already handles. An operator can add it.

*Alternatives:*
- **A model call** to classify the question. Rejected for this change: it adds cost, latency and token accounting to every weak retrieval. `add-intent-classifier` brings a model-based plan, and the cue list is one function it can replace.
- **Route on weak coverage alone.** Rejected: an unanswerable document question ("What is the Kestrel fee?") would be sent to a database server. The benchmark's unanswerable set is built from exactly those.
- **Postgres stemming**, as coverage uses. Rejected: it costs a round trip for a short configured list, and the plural rule covers the cases operators write.

### D4. Authorization: `route.structured`, decided before anything else

When routing triggers, the stage asks OPA's `opencg.admin` policy for action `route.structured`, with the server's `name` as the resource, through the same `OpaClient.decide` the guard uses. The decision comes before the hint is built and before anything is sent.

- **Allow:** continue to the hint (D5) or the forward (D6).
- **Deny:** `routing` is `null`, the same response as when routing doesn't trigger. An `access_audit_log` row records the deny, as for every deny (entitlement-audit, "What the access audit log records").
- **Policy unavailable:** `routing` is `null` (fail closed), counted as `policy_unavailable`. The retrieval still returns 200, because routing is advice and the retrieval's own entitlement already succeeded.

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
- `forwarded`: `openCG asked the structured-data server "<name>" this question as you; its answer is in "result". It comes from that server, not from a document fragment: cite it as "<name>".`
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

The request goes only to the configured `url`, with redirects off (`httpx`'s default, set explicitly), so a redirect can't carry the token elsewhere. The token is never logged and never put on a span.

*Alternatives:*
- **Token exchange (RFC 8693):** the pipeline swaps the caller's token for one issued to the server's audience. This is cleaner, because the server never holds a token openCG accepts. But it needs a client secret for the pipeline at the IdP, and IdP support varies. Deferred (open question 1). The audience test gives the same guarantee on the receiving side when the operator issues tokens for both audiences.
- **A shared service credential.** Rejected (above).

### D7. A small MCP client over Streamable HTTP

`structured_client.py` calls one tool with `httpx`, in four steps:
1. `POST initialize`, with `protocolVersion: "2025-06-18"`, client info `opencg-pipeline`, and `Accept: application/json, text/event-stream`. It keeps the `Mcp-Session-Id` response header, if any, and the version the server returns.
2. `POST notifications/initialized`, accepting 202 or 200.
3. `POST tools/call` with `{"name": <tool>, "arguments": {<argument>: <question>}}`, sending the session ID and `MCP-Protocol-Version` headers.
4. `DELETE` the session when the server gave one; errors are ignored.

A response is either `application/json` or `text/event-stream`. For a stream, the client reads `data:` events until the one whose `id` matches the request. The result's `text` content items are joined with blank lines. `isError: true`, a JSON-RPC `error`, an HTTP status of 400 or more, a missing match, or a timeout raises `StructuredCallError(reason)`, where the reason is one of `http_<status>`, `rpc_error`, `tool_error`, `timeout`, `protocol` or `transport`. Every request carries the caller's `Authorization` and the request's `x-correlation-id`, and the total time is capped at `timeout_seconds`.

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

A hint writes no allow row: nothing leaves and nothing changes, like the guard's read actions. A deny always writes its row.

The retrieval `audit_log` row records the outcome in `intent_plan`, which is already JSONB and today holds `{"mvp": "hybrid_only"}`. When routing triggered, `intent_plan.routing` is `{"server", "mode", "outcome"}`, plus `result_sha256` (the SHA-256 of the full text the server returned) for a forward. When routing didn't trigger or is off, the key is absent, so the row stays byte for byte as today. No migration is needed, and the access row and the retrieval row share the correlation ID.

### D10. Observability, with no token accounting because there is no model call

- **Span** `pipeline.routing`, with `server`, `mode`, `outcome` and, for a forward, `latency_ms` and on failure `error.reason`. It never carries the question, the token or the result.
- **Stage latency:** `opencg_stage_latency_seconds{stage="routing"}`.
- **Usage:** a `routing` entry in `usage.by_stage` with no model, no provider and zero tokens.
- **Counter:** `opencg_structured_routing_total{tenant,outcome}`, defined in `opencg_shared/metrics.py`, where `outcome` is `suggested`, `forwarded`, `no_credential`, `failed`, `denied` or `policy_unavailable`.

The span, the usage entry and the counter appear only when routing triggered. A retrieval that doesn't trigger routing is unchanged.

openCG makes no model call here. The external server may call models, and it accounts for those itself. AGENTS.md's token-accounting rule covers openCG's model calls, and this change adds none.

### D11. In the MCP result's text content

`toolResult` adds `routing` to the text JSON when the pipeline returns a non-null value, after `coverage`. With routing `null`, the text is the same as `add-answerability-check` leaves it. The tool's description and input schema don't change, so `tools/list` is the same with routing on or off. The pipeline's HTTP response always has the `routing` key, `null` when off.

### D12. No benchmark row, and no arm changes

The roadmap item calls this a joint demo, not a contest, so it adds no row and no harness change. With the default configuration, routing is off, the `routing` key is `null` in the HTTP response and absent from the MCP text, and every arm sees today's output. The joint demo with auto-ontology is an owner-run live task (tasks, phase 8). Its configuration lives in the operator's environment, not in `opencg.yaml`, so the benchmark's configuration hash, which covers `opencg.yaml`, doesn't move.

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
