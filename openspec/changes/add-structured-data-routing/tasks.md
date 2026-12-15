## 0. Roadmap

- [x] 0.1 Set `add-structured-data-routing` in `ROADMAP.md` to `proposed`, with `Owner`
- [x] 0.2 On approval, set it to `in-progress`

## 1. Configuration, wire types, metrics and audiences (D2, D6, D10)

- [x] 1.1 `opencg_shared/config.py`: `StructuredRoutingCfg` under `routing.structured` with the keys and defaults in design D2. `levels`, `cues` and `terms` accept a comma-separated string. Field bounds: `timeout_seconds` above 0, `max_result_chars` at least 1. A model validator on `openCGConfig` enforces the shape checks in D2: coverage on, `name`, `tool` and `argument` set, `levels` non-empty and within `none`, `weak` and `partial`, and in forward mode `url` (http or https, with a host) and `audience` set. Each error names its setting. Add the same block, switched off, to `opencg.yaml`. Tests for the defaults, the environment overrides (including the comma-separated lists), each refusal, and that the repository's `opencg.yaml` matches the defaults
- [x] 1.2 `opencg_shared/types.py`: `Routing` (`server`, `tool`, `description`, `status` a literal of `suggested`, `forwarded`, `failed`; `note`; `result`; `truncated`) and `RetrievalResponse.routing: Routing | None = None`, exported from `opencg_shared`. The TypeScript mirrors in `packages/shared/src/index.ts`
- [x] 1.3 `opencg_shared/metrics.py`: `opencg_structured_routing_total{tenant,outcome}` and `record_structured_routing(tenant, outcome)`. A test that the family is registered and counts
- [x] 1.4 `opencg_shared/auth.py`: `AuthenticatedIdentity.audiences: tuple[str, ...] = ()`, filled from the verified `aud` claim (a string or a list) in OIDC mode, and empty for API keys and `none`. Tests for both claim shapes and for API keys

## 2. Policy (D4)

- [x] 2.1 `infra/opa/data/opencg.json`: `"route.structured": ["admin"]`. In `admin_test.rego`, a test that `reader` is denied with `insufficient_role` and `admin` allowed, and `route.structured` added to the configured-action list check
- [x] 2.2 `make opa-revision && make opa-test`

## 3. MCP client and fake server (D7)

- [x] 3.1 `services/pipeline/tests/fake_mcp.py`: a fake Streamable HTTP MCP server (an ASGI app driven through `httpx.ASGITransport`). It records each request's method, headers and JSON-RPC body; answers in JSON or as an event stream; can issue a session ID; and can be told to return a JSON-RPC error, a tool error, a redirect, an HTTP error or a slow answer
- [x] 3.2 `structured_client.py`: `call_tool(url, tool, arguments, authorization, correlation_id, timeout, transport=None) -> str`, following D7: the four steps with the headers listed there, the status rules (any 3xx is `http_<status>`), JSON or event-stream bodies, the 1 MiB body cap, one `asyncio.timeout` over steps 1 to 3, the bounded closing `DELETE` in `finally`, and `StructuredCallError(reason)` for each failure. Tests against the fake server: JSON and stream answers; the session ID and protocol version on steps 2 to 4; `Accept` on every `POST`; the caller's `Authorization` and correlation ID on every request; and each failure reason, including a redirect that is never followed, a result with no text, an oversized body, and three slow steps that together pass the cap

## 4. Routing stage (D3–D6, D8–D10)

- [x] 4.1 `stages/routing.py`: `has_cue(question, cues, terms)` with the word rules in D3 (cues and terms split by the same rule; entries with no words ignored), and table tests (case, plurals, multi-word and hyphenated cues, a cue inside a word, configured terms, an empty or punctuation-only entry)
- [x] 4.2 `stages/routing.py`: `note_for(status, cfg)` with the fixed texts in D5, and tests that the note quotes only configuration strings
- [x] 4.3 `stages/routing.py` `stage(...)`: decide whether routing triggers; ask OPA for `route.structured` with the server's name and the identity `_retrieve` resolved (`ident`), taking `auth_method`, the bearer and the audiences from `request.state.auth` (D4); on a deny, write the deny row (a failed write is logged and counted, not raised) and return `None`; on a policy failure, return `None`. In hint mode, return the hint. In forward mode, check the OIDC token and its audience (otherwise return the hint as `no_credential`), write the allow row (on failure return `failed` and send nothing), call the server, and cut the result. Emit the span, the stage latency, the usage entry and the counter. Return the audit summary for `intent_plan` (no `server` for `denied` or `policy_unavailable`). Unit tests for each outcome with `FakeOpa`, `FakeAuditPool` and the fake server, including that the allow row precedes the first request, and that the log and the span never hold the question or the token
- [x] 4.4 Pipeline startup: refuse forward mode with `OPENCG__AUTH__MODE=none`, with a plain `http` URL outside `dev` and `test`, and with `routing.structured.audience` equal to `OPENCG__AUTH__OIDC__AUDIENCE` (D2). Tests for each, and that hint mode starts under each
- [x] 4.5 `app.py`: after the coverage block, run the stage when routing is enabled; append its usage entry only when routing triggered; pass `routing=` to the response; add `intent_plan.routing` to the audit row when routing triggered. Endpoint tests: off gives `routing: null`, no OPA call and an unchanged audit row; a hint for an entitled caller; `null` for a denied caller, with a deny row; the same routing whether nothing matched or everything was denied; a forward as an OIDC caller with the right audience; the hint for an API key caller and for a token without the audience; a failing forward still returns 200; and one embedding call in every case

## 5. MCP server (D11)

- [x] 5.1 `server.ts` `toolResult`: add `routing` to the text JSON when the pipeline returns a non-null one, and leave it out otherwise. Tests for both, that `_meta` is unchanged, and that the listed description and input schema mention neither coverage nor routing
- [x] 5.2 Check that the harness's A3 parser (`bench/src/opencg_bench/arms.py`), `tests/smoke` and `demo/scripts` tolerate the extra key, and record what each reads. All pick out named keys, so an extra `routing` key changes nothing:
  - the harness's `parse_retrieval_result` reads `correlation_id` and `fragments` with `dict.get`;
  - `tests/smoke/run.sh` reads `fragments` from `/retrieve`, and only `correlation_id` from the MCP result (`mcp_retrieve`);
  - `demo/scripts/smoke.sh` and `demo/scripts/corpus.py` read `fragments` from `/retrieve`;
  - nothing in the admin UI reads the audit row's `intent_plan`, so its new `routing` key changes no page

## 6. Documentation

- [x] 6.1 `docs/OPERATIONS.md`: configuring the structured-data server (hint and forward), the IdP audience mapper, granting `route.structured`, the trust boundary, the counter, and rollback. `docs/MCP.md`: `routing` in `retrieve_for_context`'s result. `docs/API.md`: `/retrieve`'s `routing`. `docs/ARCHITECTURE.md`: the routing stage. Run `make check-docs`
- [x] 6.2 `CHANGELOG.md` entry under Unreleased, Added

## 7. Offline checks

- [x] 7.1 `make lint typecheck test test-bench opa-test check-agent-guides check-docs check-dashboards check-roadmap check-bench-workflows openspec-validate` (`test` covers the MCP server, shared, pipeline, ingestion, admin UI and scripts suites, since the shared packages and the OPA data feed all of them). All pass (2026-12-10): MCP 97, shared 132, pipeline 261, ingestion 141, UI 277, scripts 410, bench 780, OPA 40/40, and 21 of 21 OpenSpec items. `make secrets-scan` can't read a worktree's history from its container, so the same gitleaks image scanned the branch's diff through `stdin`: no leaks

## 8. Live stack and joint demo (owner)

- [ ] 8.1 Rebuild the images that bake in the changed code or `opencg.yaml` from this branch (`docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev build pipeline ingestion mcp-server`), then `make up-d`, `make smoke` and `make e2e` with routing off. Both must pass, and a `retrieve_for_context` text has no `routing` key
- [ ] 8.2 Hint mode on the live stack, in `oidc` mode so each caller has their own identity: in `.env`, set the bundled-Keycloak settings from `docs/OPERATIONS.md` ("Using the bundled Keycloak"): `OPENCG__AUTH__MODE=oidc`, `OPENCG__AUTH__OIDC__ISSUER=http://localhost:8380/realms/opencg` and `OPENCG__AUTH__OIDC__INTERNAL_URL=http://keycloak:8080/realms/opencg`. Restore the previous auth settings afterwards. Also set `OPENCG__RETRIEVAL__COVERAGE__ENABLED=true`, `OPENCG__ROUTING__STRUCTURED__ENABLED=true`, `OPENCG__ROUTING__STRUCTURED__NAME=auto-ontology`, `OPENCG__ROUTING__STRUCTURED__TOOL=<tool>` and `OPENCG__ROUTING__STRUCTURED__DESCRIPTION=<one line>` in `.env`, and run `make up-d`. Ask "How many accounts were opened last quarter?" through MCP with an admin token (the smoke admin service account or `alice`). First check that the result's `coverage.level` is `none` or `weak`; if the catalogue gives `partial` or `strong`, pick a cued question it covers less well. The result then shows `routing.status: suggested`. Ask it with a reader token (the smoke reader service account or `bob`): the result has no `routing`, and a `route.structured` deny row appears in `access_audit_log`. `opencg_structured_routing_total` increments on the pipeline's `/metrics`. Afterwards, and before any benchmark run (design D12): unset the settings, recreate the pipeline (`docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev up -d --no-deps --force-recreate pipeline`), and confirm the same question returns `routing: null`. Each routing settings change above also needs that recreate, not only `make up-d`
- [ ] 8.3 Joint demo with auto-ontology (owner): run auto-ontology's MCP server against its demo database, trusting the same Keycloak issuer; add an audience mapper for its audience to the demo client; set forward mode with its `URL` and `AUDIENCE`; grant `route.structured` to the demo personas in `infra/opa/data/opencg.json` on a local branch; and record a session where an agent asks a document question (answered from fragments) and a data question (forwarded, answered by auto-ontology as the same persona). Confirm the `access_audit_log` allow row and `intent_plan.routing` for the forward, and that the agent answered from `routing.result` rather than abstaining on coverage's note. Afterwards, unset the demo settings, recreate the pipeline with the demo stack's overlays (`docker compose -f infra/compose/docker-compose.yml -f infra/compose/docker-compose.oidc.yml -f infra/compose/docker-compose.demo.yml --env-file .env --profile dev --profile idp up -d --no-deps --force-recreate pipeline`, the files `DEMO_COMPOSE` in the Makefile uses), and confirm a cued question returns `routing: null` before any benchmark run (design D12)

## 9. Archive

- [ ] 9.1 Archive only after `improve-retrieval-basics` and `add-answerability-check` are archived, because this change modifies a requirement both of them change
- [ ] 9.2 `openspec archive add-structured-data-routing`, and delete its item from `ROADMAP.md` in the same pull request
