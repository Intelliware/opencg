## 0. Roadmap

- [x] 0.1 Set `add-structured-data-routing` in `ROADMAP.md` to `proposed`, with `Owner`
- [ ] 0.2 On approval, set it to `in-progress`

## 1. Configuration, wire types, metrics and audiences (D2, D6, D10)

- [ ] 1.1 `opencg_shared/config.py`: `StructuredRoutingCfg` under `routing.structured` with the keys and defaults in design D2. `levels`, `cues` and `terms` accept a comma-separated string. A model validator on `openCGConfig` enforces the shape checks in D2: coverage on, `name` and `tool` set, `levels` within `none`, `weak` and `partial`, and in forward mode `url` (http or https) and `audience` set. Each error names its setting. Add the same block, switched off, to `opencg.yaml`. Tests for the defaults, the environment overrides (including the comma-separated lists), each refusal, and that the repository's `opencg.yaml` matches the defaults
- [ ] 1.2 `opencg_shared/types.py`: `Routing` (`server`, `tool`, `description`, `status` a literal of `suggested`, `forwarded`, `failed`; `note`; `result`; `truncated`) and `RetrievalResponse.routing: Routing | None = None`, exported from `opencg_shared`. The TypeScript mirrors in `packages/shared/src/index.ts`
- [ ] 1.3 `opencg_shared/metrics.py`: `opencg_structured_routing_total{tenant,outcome}` and `record_structured_routing(tenant, outcome)`. A test that the family is registered and counts
- [ ] 1.4 `opencg_shared/auth.py`: `AuthenticatedIdentity.audiences: tuple[str, ...] = ()`, filled from the verified `aud` claim (a string or a list) in OIDC mode, and empty for API keys and `none`. Tests for both claim shapes and for API keys

## 2. Policy (D4)

- [ ] 2.1 `infra/opa/data/opencg.json`: `"route.structured": ["admin"]`. In `admin_test.rego`, a test that `reader` is denied with `insufficient_role` and `admin` allowed, and `route.structured` added to the configured-action list check
- [ ] 2.2 `make opa-revision && make opa-test`

## 3. MCP client and fake server (D7)

- [ ] 3.1 `services/pipeline/tests/fake_mcp.py`: a fake Streamable HTTP MCP server (an ASGI app driven through `httpx.ASGITransport`). It records each request's method, headers and JSON-RPC body; answers in JSON or as an event stream; can issue a session ID; and can be told to return a JSON-RPC error, a tool error, a redirect, an HTTP error or a slow answer
- [ ] 3.2 `structured_client.py`: `call_tool(url, tool, arguments, authorization, correlation_id, timeout, transport=None) -> str`. It sends `initialize`, `notifications/initialized`, `tools/call` and a closing `DELETE`, with the `Mcp-Session-Id` and `MCP-Protocol-Version` headers. It reads JSON or event-stream responses, joins the result's text items, never follows redirects, and raises `StructuredCallError(reason)` for each failure in D7. Tests against the fake server: JSON and stream answers, the session ID echoed, the caller's `Authorization` and correlation ID on every request, and each failure reason, including a redirect that is never followed

## 4. Routing stage (D3–D6, D8–D10)

- [ ] 4.1 `stages/routing.py`: `has_cue(question, cues, terms)` with the word rules in D3, and table tests (case, plurals, multi-word and hyphenated cues, a cue inside a word, configured terms)
- [ ] 4.2 `stages/routing.py`: `note_for(status, cfg)` with the fixed texts in D5, and tests that the note quotes only configuration strings
- [ ] 4.3 `stages/routing.py` `stage(...)`: decide whether routing triggers; ask OPA for `route.structured` with the server's name; on a deny, write the deny row and return `None`; on a policy failure, return `None`. In hint mode, return the hint. In forward mode, check the OIDC token and its audience (otherwise return the hint as `no_credential`), write the allow row (on failure return `failed` and send nothing), call the server, and cut the result. Emit the span, the stage latency, the usage entry and the counter. Return the audit summary for `intent_plan`. Unit tests for each outcome with `FakeOpa`, `FakeAuditPool` and the fake server, including that the allow row precedes the first request, and that the log and the span never hold the question or the token
- [ ] 4.4 Pipeline startup: refuse forward mode with `OPENCG__AUTH__MODE=none`, and a plain `http` URL outside `dev` and `test` (D2). Tests for both, and that hint mode starts with either
- [ ] 4.5 `app.py`: after the coverage block, run the stage when routing is enabled; append its usage entry; pass `routing=` to the response; add `intent_plan.routing` to the audit row when routing triggered. Endpoint tests: off gives `routing: null`, no OPA call and an unchanged audit row; a hint for an entitled caller; `null` for a denied caller, with a deny row; the same routing whether nothing matched or everything was denied; a forward as an OIDC caller with the right audience; the hint for an API key caller and for a token without the audience; a failing forward still returns 200; and one embedding call in every case

## 5. MCP server (D11)

- [ ] 5.1 `server.ts` `toolResult`: add `routing` to the text JSON when the pipeline returns a non-null one, and leave it out otherwise. Tests for both, that `_meta` is unchanged, and that the listed description and input schema mention neither coverage nor routing
- [ ] 5.2 Check that the harness's A3 parser (`bench/src/opencg_bench/arms.py`), `tests/smoke` and `demo/scripts` tolerate the extra key, and record what each reads

## 6. Documentation

- [ ] 6.1 `docs/OPERATIONS.md`: configuring the structured-data server (hint and forward), the IdP audience mapper, granting `route.structured`, the trust boundary, the counter, and rollback. `docs/MCP.md`: `routing` in `retrieve_for_context`'s result. `docs/API.md`: `/retrieve`'s `routing`. `docs/ARCHITECTURE.md`: the routing stage. Run `make check-docs`
- [ ] 6.2 `CHANGELOG.md` entry under Unreleased, Added

## 7. Offline checks

- [ ] 7.1 `make lint typecheck test-pipeline test-shared test-mcp opa-test check-agent-guides check-docs check-dashboards check-roadmap check-bench-workflows`, and `openspec validate add-structured-data-routing --strict`

## 8. Live stack and joint demo (owner)

- [ ] 8.1 Rebuild the changed images from this branch (`docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev build pipeline mcp-server`), then `make up-d`, `make smoke` and `make e2e` with routing off. Both must pass, and a `retrieve_for_context` text has no `routing` key
- [ ] 8.2 Hint mode on the live stack: set `OPENCG__RETRIEVAL__COVERAGE__ENABLED=true`, `OPENCG__ROUTING__STRUCTURED__ENABLED=true`, `OPENCG__ROUTING__STRUCTURED__NAME=auto-ontology`, `OPENCG__ROUTING__STRUCTURED__TOOL=<tool>` and `OPENCG__ROUTING__STRUCTURED__DESCRIPTION=<one line>` in `.env`, run `make up-d`, and ask "How many accounts were opened last quarter?" as an admin through MCP. The result shows `routing.status: suggested`. Asked as a reader, it shows no `routing` and leaves a `route.structured` deny row in `access_audit_log`. `opencg_structured_routing_total` increments on the pipeline's `/metrics`. Unset the settings afterwards
- [ ] 8.3 Joint demo with auto-ontology (owner): run auto-ontology's MCP server against its demo database, trusting the same Keycloak issuer; add an audience mapper for its audience to the demo client; set forward mode with its `URL` and `AUDIENCE`; grant `route.structured` to the demo personas in `infra/opa/data/opencg.json` on a local branch; and record a session where an agent asks a document question (answered from fragments) and a data question (forwarded, answered by auto-ontology as the same persona). Confirm the `access_audit_log` allow row and `intent_plan.routing` for the forward

## 9. Archive

- [ ] 9.1 Archive only after `improve-retrieval-basics` and `add-answerability-check` are archived, because this change modifies a requirement both of them change
- [ ] 9.2 `openspec archive add-structured-data-routing`, and delete its item from `ROADMAP.md` in the same pull request
