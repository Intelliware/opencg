## 1. Roadmap and prerequisites

- [x] 1.1 Add the `add-answer-sandbox` roadmap item to the Next band with Status `proposed` and Owner `emphilip`, in this pull request; `make check-roadmap` passes.
- [x] 1.2 Once the owner approves, set the item to `in-progress`; `make check-roadmap` passes. Approved 2026-12-11 (owner: "approved on all"); each open question in design.md takes the default the design states.
- [x] 1.3 Probe the configured chat model's `/api/show` capabilities on Ollama Cloud and record whether `gemma4:31b` reports `thinking` (design D7, open question). (Done 2026-12-14: Ollama Cloud `/api/show` for `gemma4:31b` reports capabilities `completion`, `thinking`, `tools` and `vision`, context length 262,144. A live sandbox question on the verification stack requested reasoning (`reasoning_requested: true`), got reasoning text on both turns, and the model called `retrieve_for_context`.)
- [x] 1.4 Before phase 6, confirm `redesign-admin-ui` (PR #19) is merged: `PageHeader`, `src/lib/nav.ts`, `src/lib/commands.ts` and the accessibility gates exist on the base. If #19 was abandoned, stop and revise this change through OpenSpec (D12).

## 2. One tool list

- [x] 2.1 Export the MCP server's `TOOL_DEFINITIONS` and its implemented-tool list to `packages/shared/mcp-tools.json` with a generator script (`pnpm --filter mcp-server gen:tools`).
- [x] 2.2 Add a vitest that regenerates the file in memory and fails when the committed copy differs (D2).
- [x] 2.3 Load the file in the pipeline at start-up; a unit test asserts the sandbox offers exactly `retrieve_for_context` and `traverse_graph` with the MCP descriptions and schemas.

## 3. Chat client

- [x] 3.1 Add `OllamaChat.turn(messages, tools, think)` returning text, tool calls, reasoning text, stop reason, tokens and latency; unparseable arguments come back marked, not raised. Unit tests with `httpx.MockTransport` for a tool call, malformed arguments, a reasoning field and a timeout.
- [x] 3.2 Read capabilities from `/api/show` at start-up; a failed read logs a warning and means no `thinking`. Tests for both.
- [x] 3.3 Build the pipeline's chat client from `providers.chat` when set; leave it unset otherwise.

## 4. Sandbox route and loop

- [x] 4.1 Add `SandboxCfg` (`enabled`, `turns_per_hour`, `max_tool_calls`, `max_history_turns`, `max_question_chars`, `max_history_chars`) to the config loader, with defaults and `.env.example` lines.
- [x] 4.2 Add wire types for the request and every event (D6) in `opencg_shared/types.py` and `packages/shared`.
- [x] 4.3 Add the `sandbox/` package: the system prompt `sandbox-prompt/v1` (D4), fragment labelling and tool-result text (D5), the loop (D3), citation parsing, and the event stream (D6).
- [x] 4.4 Run `retrieve_for_context` through `_retrieve` with tool `sandbox` and the question's correlation ID, and `traverse_graph` through the graph handler, both with the caller's auth (D2).
- [x] 4.5 Add `("POST", "/sandbox/chat"): "sandbox.chat"` to `ROUTE_ACTIONS`; add `sandbox.chat` for `reader` and `admin` to `infra/opa/data/opencg.json` and the demo data; policy tests; `make opa-revision && make opa-test`. The demo overlay (`infra/opa/demo/`) carries only confidential domains, so the base data's grant covers the demo stack; both revisions were recomputed.
- [x] 4.6 Limits (D8): 422 for size, 429 `sandbox_rate_limited` with `Retry-After` from a Valkey hourly counter, 409 `sandbox_busy` from a Valkey lock, 503 `sandbox_unavailable`.
- [x] 4.7 Accounting: `record_stage_tokens(stage="sandbox_answer", ...)` on every model call, `opencg_sandbox_turns_total{outcome}` in `metrics.py`, and a panel on the retrieval dashboard; `make check-dashboards` passes. There is no retrieval dashboard; the panels are an "Answer sandbox" row on `opencg-requests.json`.
- [x] 4.8 Unit tests with a scripted fake chat client: a tool call then an answer; the tool-call limit; a tool error; a provider timeout; citations, unknown citations and unused fragments; context events in order; no question or answer text in logs (caplog).

## 5. Smoke

- [x] 5.1 Teach `tests/smoke/chat_stub/server.py` a scripted sandbox exchange: when tools are offered and no tool result is present, call `retrieve_for_context` with the question; otherwise answer citing `[F1]`.
- [x] 5.2 Add a smoke check: one question, the stream ends in `answer`, `F1` resolves, and the audit row has tool `sandbox`. Also check 503 with the sandbox disabled, through a pipeline unit test rather than a second stack. The check is written in `tests/smoke/run.sh` and the 503 unit test passes. Run 2026-12-11 on a fresh-volume stack, oidc mode: smoke passed (35 checks), the sandbox answered citing [F1] and its retrieval was audited with tool `sandbox`; `make e2e` 23 passed, 1 skipped.

## 6. Admin UI

- [x] 6.1 Add the streaming route handler under `src/app/api/proxy/sandbox/chat/route.ts` (no buffering, `Cache-Control: no-store`, abort forwarded upstream).
- [x] 6.2 Add components with stories: `SandboxChat`, `SandboxAnswer` (with citation chips), `SandboxTimeline`, `ContextWindowView`, `SourceFragmentCard` and `SandboxStates`.
- [x] 6.3 Add `src/app/sandbox/page.tsx` with the layout and states in D11; plain-text rendering only; "Copy trace".
- [x] 6.4 Add "Ask" to `nav.ts`, "Ask a question" to `commands.ts`, and `G A` to `shortcuts.ts`.
- [x] 6.5 Vitest for the event parser and the citation-to-fragment mapping; a test that markup in an answer renders literally. The event parser and citation mapping (`src/lib/sandbox.ts`) have vitest, and `SandboxChat.test.tsx` checks that markup in an answer renders literally.
- [x] 6.6 Add `e2e/sandbox.spec.ts` as `alice` and `bob` against the chat stub, and `/sandbox` to the accessibility, layout and hydration-stress route lists. Typechecked only; run with `make e2e` (8.1).

## 7. Documentation

- [x] 7.1 `docs/ADMIN_UI.md`: the Ask page and what each tab shows.
- [x] 7.2 `docs/API.md`: `POST /sandbox/chat`, its request, its events and its error codes.
- [x] 7.3 `docs/OPERATIONS.md`: enabling and narrowing the sandbox, limits, and cost.
- [x] 7.4 The README's admin UI line, and the "Admin UI pages" line in `AGENTS.md`, `CLAUDE.md`, `.cursor/rules/opencg.mdc` and `.github/copilot-instructions.md`; `make check-agent-guides` and `make check-docs` pass.

## 8. Verification and acceptance

- [x] 8.1 `make ci-static`, `make smoke` and `make e2e` pass. (Done 2026-12-14 on an isolated stack built from add-agent-sandbox (compose project opencg-agentsb): `make ci-static` green; `make smoke` passed in oidc and none modes, including the sandbox chat and agent checks; `make e2e` 136 passed, 2 skipped (oidc) and 121 passed, 17 skipped (none); full `make hydration-stress` passed, 2,520 loads including /chat and /agent, no hydration or console errors.)
- [ ] 8.2 Fidelity (D13): for 10 demo questions, Sources equals `/retrieve`'s fragments for the same query and identity, and the audit rows match.
- [ ] 8.3 Entitlement (D13): 10 questions as `demo-reader` near confidential topics; no confidential fragment in any event.
- [ ] 8.4 Grounding display: every `[Fn]` across the runs resolves or is listed as unknown.
- [ ] 8.5 Owner usability check on the demo stack: "which document did this answer come from?" is answerable from the page alone.
- [ ] 8.6 Record the acceptance run's Ollama Cloud spend here.

## Folded in from `add-test-chat` (2026-12-13)

Sections 9 to 15 are the Test section, the Graph tab and the selection reasons, merged into this change at the owner's direction. They build on the route and page from sections 2 to 7.

## 9. Retrieval explanation

- [x] 9.1 Record each candidate's dense and keyword rank and score during fusion, and the rerank score when rerank runs; verify with a unit test on a fixed candidate set that the recorded ranks equal the legs' orders (`test_retrieve_explanation.py::test_candidates_record_each_legs_rank_and_score`)
- [x] 9.2 Add the in-process `explain` option to the retrieval function returning per-fragment explanations and the request funnel (legs, fused, superseded, budget cuts with titles, returned); verify with unit tests for both-legs, one-leg-only and budget-cut cases (`test_both_legs_and_one_leg_only`, `test_budget_cuts_are_counted_and_named`, rerank, beyond-top-k and supersession cases)
- [x] 9.3 Compute every rank and count over entitled candidates, and add the entitlement count only for callers allowed `audit.search`; verify with reader and admin tests modelled on the hidden-rows tests (a hidden dense rank-1 hit leaves the first visible hit at rank 1; reader funnel counts equal those of a catalogue without the hidden chunk) (`test_a_hidden_first_dense_hit_leaves_the_first_visible_hit_at_rank_one`, `test_only_a_caller_allowed_audit_read_gets_the_entitlement_count`; the check is `OpaClient.decide(action="audit.read")`, as the `/audit` routes' guard asks)
- [x] 9.4 Test that explaining never changes the result: same fragments, order and scores with and without `explain`, across rerank on and off (`test_explaining_never_changes_the_result`, rerank on and off)
- [x] 9.5 Test that `POST /retrieve` and the MCP `retrieve_for_context` result carry no explanation field (`test_post_retrieve_has_no_explanation_and_does_not_ask_for_one` and a `toolResult` vitest in `services/mcp-server`)
## 10. Trace additions: explanations and graph context

- [x] 10.1 Add `RetrievalExplanation` and `GraphContext` wire types to `packages/shared` and `opencg_shared/types.py`; verify with the existing type parity tests (Done by the parent agent: the types in both packages, with the shared build and Python import checked.)
- [x] 10.2 Have the sandbox tool runner request the explanation, attach it to the `tool_result` event by fragment label, and keep it out of the model's tool result and the `context` event; verify with a scripted fake chat client test (`test_sandbox_trace.py`: scripted chat, explanation keyed by label in `tool_result` only, absent from `content`, `context` events and the model's messages)
- [x] 10.3 Build `graph_context` after each tool call: `used` from `traverse_graph` results (call ID, start, depth), `linked` from concepts with evidence in the fragments' entities plus confirmed edges between included nodes, all through `graph/entitlement.py`; verify with unit tests for each role (`concepts_by_evidence` store query plus `entitle_graph`; `test_graph_context_follows_each_tool_result_and_is_cumulative` and the route tests)
- [x] 10.4 Cap the event at 40 nodes and 80 edges in role order with a left-out count; verify with a 120-concept fixture (`test_120_linked_concepts_are_capped_at_40_with_the_rest_counted`, `test_used_nodes_come_first_and_edges_are_capped_at_80`)
- [x] 10.5 Test that a reader never receives a concept or edge whose only evidence is confidential, and that no node has role `retrieval` while retrieval adds no graph context (`test_a_reader_never_gets_a_concept_or_edge_whose_only_evidence_is_confidential`, `test_no_node_has_the_retrieval_role_and_a_node_has_one_role`)
- [x] 10.6 Test that the chat model call count for a question is unchanged with explanations on (`test_two_tool_calls_and_an_answer_are_three_model_calls` and the route-level three-call assertion)
- [x] 10.7 Extend the smoke check for the sandbox to assert the `tool_result` explanation and a `graph_context` event; verify with `make smoke` (`tests/smoke/run.sh` sandbox check asserts the `tool_result` explanation and the `graph_context` event; `bash -n` and the chat-stub unit tests pass, `make smoke` pending the live stack)
## 11. Test section and Chat page

- [x] 11.1 Move the page from `src/app/sandbox/` to `src/app/chat/` with the title "Chat"; add a permanent redirect from `/sandbox` to `/chat`; verify with a route test (`next.config.mjs` permanent redirect; `src/app/chat/redirect.test.ts` asserts it; `next build` lists `/chat` and no `/sandbox` page)
- [x] 11.2 Add the Test group after Operate in `nav.ts` with Chat (`/chat`, `goKey: "t"`), remove the sandbox entry from Explore, and point the "Ask a question" palette command at `/chat`; verify with the nav, shortcut and command tests (nav, command and shortcut vitests plus `Sidebar.test.tsx` updated and passing; the `shortcuts-docs` test still fails until `docs/ADMIN_UI.md`'s shortcut table lists `G T` Chat, which is task 14.1)
- [x] 11.3 Update `e2e/routes.ts` and the hydration-stress route list for `/chat`; verify with `make e2e` (routes and hydration-stress list updated, `e2e/chat.spec.ts` written, e2e typechecks; `make e2e` and `make hydration-stress` are pending the live stack) (`make e2e` and `make hydration-stress` since passed: Done 2026-12-14 on an isolated stack built from add-agent-sandbox (compose project opencg-agentsb): `make ci-static` green; `make smoke` passed in oidc and none modes, including the sandbox chat and agent checks; `make e2e` 136 passed, 2 skipped (oidc) and 121 passed, 17 skipped (none); full `make hydration-stress` passed, 2,520 loads including /chat and /agent, no hydration or console errors.)

## 12. Graph tab

- [x] 12.1 Build `ContextGraph` (force-directed view with role colours, patterns and legend, the left-out count, the empty-retrieval-role message) with stories for typical, empty-retrieval-role and capped states; verify with `build-storybook` and `make storybook-a11y` (`build-storybook` succeeds with the typical, empty-retrieval-role, all-roles, capped and empty stories; `make storybook-a11y` not run here)
- [x] 12.2 Add the grouped node list with each node's reason and a link to `/graph?concept=<id>`; verify keyboard reachability with a component test (`ContextGraph.test.tsx`: grouped list, reasons, `/graph?concept=` links, buttons and links reachable and named by role)
- [x] 12.3 Add the Graph tab to the inspector and wire node-to-fragment and fragment-to-node highlighting; verify with component tests (`SandboxChat.test.tsx`: node selection highlights its fragments in Sources, fragment selection highlights its nodes; Graph tab is the fourth tab)

## 13. Selection reasons

- [x] 13.1 Build `SelectionReason` (one sentence from an explanation, details on demand) with stories for both-legs, one-leg, reranked and superseded cases; verify with unit tests of the sentence builder (`sandbox.test.ts` sentence-builder cases for both legs, one leg, rerank and superseded; `SelectionReason.test.tsx`; stories build)
- [x] 13.2 Build `ContextFunnel` (stages with counts, budget cuts by title, entitlement step only when present) with stories for admin and reader traces (`SelectionReason.test.tsx` funnel cases: titles listed, entitlement only when present; admin and reader stories build)
- [x] 13.3 Show `SelectionReason` under each fragment in Sources and `ContextFunnel` at the top of Context window, labelled "Computed by openCG"; verify with component tests (`SandboxChat.test.tsx`: a reason under each source and the funnel heading at the top of Context window, both labelled "Computed by openCG")

## 14. Documentation for the Chat additions

- [x] 14.1 `docs/ADMIN_UI.md`: the Test section, the Chat page and how to read the Graph tab's roles and the reasons; `docs/API.md`: the `tool_result` explanation and the `graph_context` event; verify with `make check-docs` (passes, as does the `shortcuts-docs` vitest)
- [x] 14.2 Update the README's admin UI line and the "Admin UI pages" line in `AGENTS.md`, `CLAUDE.md`, `.cursor/rules/opencg.mdc` and `.github/copilot-instructions.md`; verify with `make check-agent-guides` (passes)
- [x] 14.3 Add a CHANGELOG entry (added under Unreleased)

## 15. Verify the Chat additions

- [x] 15.1 e2e as `alice` and `bob` on the demo packs: the Test section, the Graph tab's roles and list, a reason under each source, the funnel, no entitlement step for `bob`, and no confidential-only concept in `bob`'s graph; verify with `make e2e` (Done against the smoke fixture rather than the demo packs, which the e2e suite seeds: Done 2026-12-14 on an isolated stack built from add-agent-sandbox (compose project opencg-agentsb): `make ci-static` green; `make smoke` passed in oidc and none modes, including the sandbox chat and agent checks; `make e2e` 136 passed, 2 skipped (oidc) and 121 passed, 17 skipped (none); full `make hydration-stress` passed, 2,520 loads including /chat and /agent, no hydration or console errors.)
- [x] 15.2 `make ci-static`, pipeline and admin UI tests, `make smoke` in both auth modes and the full `make hydration-stress` pass (Done 2026-12-14 on an isolated stack built from add-agent-sandbox (compose project opencg-agentsb): `make ci-static` green; `make smoke` passed in oidc and none modes, including the sandbox chat and agent checks; `make e2e` 136 passed, 2 skipped (oidc) and 121 passed, 17 skipped (none); full `make hydration-stress` passed, 2,520 loads including /chat and /agent, no hydration or console errors.)
- [ ] 15.3 The owner walks through the Chat page in both themes and at phone width and accepts it, or the findings are fixed or moved to a roadmap item

## 16. Archive

- [x] 16.1 `openspec archive add-answer-sandbox` and delete its roadmap item in the same pull request. (Done: archived on 2026-12-15.)

## Disposition at archive (2026-12-15)

| Task | Disposition |
|---|---|
| 8.2 Fidelity: Sources equal `/retrieve` for 10 questions | Carried to roadmap `run-live-stack-checks` |
| 8.3 Entitlement: 10 questions as `demo-reader` | Carried to roadmap `run-live-stack-checks` |
| 8.4 Grounding display | Carried to roadmap `run-live-stack-checks` |
| 8.5 Owner usability check | Carried to roadmap `run-live-stack-checks` |
| 8.6 Acceptance run's Ollama Cloud spend | Carried to roadmap `run-live-stack-checks` |
| 15.3 Owner walkthrough | Carried to roadmap `run-live-stack-checks` |
| 16.1 Archive | Done |
