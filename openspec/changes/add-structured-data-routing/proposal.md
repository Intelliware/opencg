Roadmap item: [`add-structured-data-routing`](../../../ROADMAP.md#add-structured-data-routing)

Status: approved for implementation under the owner's instruction (2026-12-08) to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-structured-data-routing` (Now band), which depends on `add-answerability-check`. openCG covers documents and code. A question about figures held in a database (such as "how many accounts opened in Q3, by branch?") needs a text-to-SQL layer such as NVIDIA's auto-ontology. Today an agent has to work out for itself that openCG's fragments don't answer the question and that another MCP server might. When the agent gets this wrong, it quotes a nearby figure from a policy document.

`add-answerability-check` gives every `retrieve_for_context` result a coverage signal: which of the question's words the returned fragments contain, and how strongly they match. This change uses that signal to point the agent at a configured structured-data server, or to ask that server on the caller's behalf. Either way it happens only when coverage is weak and the question reads as a data question.

The Now band's programme is the gemma4:31b benchmark. The roadmap item places this change outside it: "Shown as a joint demo with auto-ontology, not a contest: SQL accuracy is its lane." So this change adds no benchmark row. It is off by default, so no benchmark arm changes (design D12).

## What Changes

- **One structured-data server, configured under `routing.structured`** in `opencg.yaml` (environment `OPENCG__ROUTING__STRUCTURED__*`), and off by default. The settings are its name, a one-line description, its MCP tool and that tool's question argument, and a mode: `hint` or `forward`. Forward mode also needs the server's Streamable HTTP URL and the token audience it accepts. With the switch off, the pipeline makes no policy call and contacts no server, and the response's `routing` is `null`.
- **Trigger, with no model call:** routing is considered only when the coverage level is one of the configured levels (default `none` and `weak`) and the question reads as a data question. That means it contains an aggregate cue such as "how many", "total" or "average", or one of the server's configured terms. Routing needs coverage, so the pipeline refuses to start with routing on and coverage off. It also refuses forward mode when the server's audience is openCG's own, because the audience test would then pass for every token.
- **Authorization first:** a new OPA action, `route.structured`, with the server's name as the resource, is decided for the caller before any hint is returned and before anything is sent. By default only `admin` holds it. A denied caller gets `routing: null`, exactly as if routing had not triggered. A policy outage also gives `routing: null`, and the retrieval itself still succeeds.
- **Hint mode:** the response carries `routing` with the server's name, tool and description, and a fixed note telling the agent the fragments don't answer the question and that this server may. The hint is built only from configuration, the caller's own question and the coverage level. Coverage is already computed from what the caller receives, so the hint reveals nothing about data the caller can't read.
- **Forward mode:** the pipeline calls the server's tool with the question, as the caller, and returns the server's text answer in `routing.result`, capped in length. Identity is propagated by sending the caller's own validated OIDC access token, and only when that token names the server's configured audience in its `aud` claim. The pipeline never sends an API key, the stub identity or any shared service credential. When the caller has no such token, the pipeline falls back to the hint. The request goes only to the configured URL and follows no redirects.
- **Audited before it leaves:** an `access_audit_log` row records each forward's `allow` decision before the question is sent. If that row can't be written, nothing is sent. Every `deny` is recorded too. The retrieval audit row records the routing outcome under `intent_plan.routing`, a JSONB key, so no migration is needed.
- **Best effort:** a forward that fails (timeout, HTTP error, JSON-RPC error, tool error) returns the fragments as usual. `routing.status` is then `failed`, with a note naming the server.
- **MCP result:** `retrieve_for_context`'s text content gains `routing` when the pipeline returns one. The tool's description and input schema are unchanged, and no tool is added.
- **Observability:** a `pipeline.routing` span, a `routing` entry in `usage.by_stage` with zero tokens (openCG calls no model), the stage latency histogram, and a counter `opencg_structured_routing_total{tenant,outcome}`.

## Capabilities

### New Capabilities

None. This proposal adds `entitlement-audit` to the roadmap item's Capabilities, because a forward writes an access audit row. The item's Scope is unchanged.

### Modified Capabilities

- `retrieval-pipeline`: new requirements for routing configuration, the trigger, authorization, the hint, forwarding with the caller's identity, audit, best effort and observability. "Default action permissions" names `route.structured` as an admin-only default.
- `entitlement-audit`: "What the access audit log records" adds the forward's `allow` row, written before the question is sent. "Fail-closed policy evaluation" says that a failed `route.structured` decision denies only routing, not the retrieval whose own decisions already succeeded.
- `mcp-server`: "Retrieval result keeps usage out of the model's context" allows `routing` in the text content. `add-answerability-check` modifies that requirement first, and `improve-retrieval-basics` adds it, so this delta archives after both. "Caller identity propagation" names the one place the caller's token may leave openCG: the forward to the configured structured-data server.

## Impact

- **New modules:**
  - `services/pipeline/src/opencg_pipeline/stages/routing.py` (the trigger, the decision, the notes and the stage);
  - `services/pipeline/src/opencg_pipeline/structured_client.py` (a small MCP client over Streamable HTTP: initialize, then one `tools/call`);
  - a fake MCP server fixture for the tests.
- **Small edits to shared files:**
  - `app.py`: one guarded call after the coverage block, `routing=` on the response, and `intent_plan.routing` in the audit row;
  - `opencg_shared/config.py` and `opencg.yaml`: `routing.structured.*`;
  - `opencg_shared/types.py` and `packages/shared/src/index.ts`: the `Routing` type and `RetrievalResponse.routing`;
  - `opencg_shared/metrics.py`: one counter;
  - `opencg_shared/auth.py`: `AuthenticatedIdentity` carries the verified token's audiences;
  - `services/mcp-server/src/server.ts`: `routing` in the text content;
  - `infra/opa/data/opencg.json` and its tests: the `route.structured` action.
- **No new dependency:** the client uses `httpx`, which the pipeline already has.
- **Data:** no migration and no re-ingest.
- **Benchmark:** no row, and no change to any arm while the switch is off (design D12).
- **Overlap:** PR #29 (`add-answer-sandbox`) adds an OPA action to the same `actions` map, a one-line merge. Its agent loop reads `retrieve_for_context`'s result, so it would show `routing` like `coverage` (design D13).
- **Docs:** `docs/OPERATIONS.md`, `docs/MCP.md`, `docs/API.md`, `docs/ARCHITECTURE.md` and `CHANGELOG.md`.
- **Rollback:** unset `OPENCG__ROUTING__STRUCTURED__ENABLED`, or set it to `false`, and restart the pipeline.
