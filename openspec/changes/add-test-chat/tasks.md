## 0. Before starting

- [ ] 0.1 Confirm `add-answer-sandbox` (PR #29) has merged into `development`, rebase this branch on it, and re-read its final trace event names and page structure; note any difference from design.md's Context here before writing code
- [ ] 0.2 Confirm `redesign-admin-ui` has merged (the page frame, `nav.ts`, command registry and shortcut map this change edits); verify with `git log` on the base

## 1. Retrieval explanation

- [ ] 1.1 Record each candidate's dense and keyword rank and score during fusion, and the rerank score when rerank runs; verify with a unit test on a fixed candidate set that the recorded ranks equal the legs' orders
- [ ] 1.2 Add the in-process `explain` option to the retrieval function returning per-fragment explanations and the request funnel (legs, fused, superseded, budget cuts with titles, returned); verify with unit tests for both-legs, one-leg-only and budget-cut cases
- [ ] 1.3 Compute every rank and count over entitled candidates, and add the entitlement count only for callers allowed `audit.read`; verify with reader and admin tests modelled on the hidden-rows tests (a hidden dense rank-1 hit leaves the first visible hit at rank 1; reader funnel counts equal those of a catalogue without the hidden chunk)
- [ ] 1.4 Test that explaining never changes the result: same fragments, order and scores with and without `explain`, across rerank on and off
- [ ] 1.5 Test that `POST /retrieve` and the MCP `retrieve_for_context` result carry no explanation field

## 2. Sandbox trace additions

- [ ] 2.1 Add `RetrievalExplanation` and `GraphContext` wire types to `packages/shared` and `opencg_shared/types.py`; verify with the existing type parity tests
- [ ] 2.2 Have the sandbox tool runner request the explanation, attach it to the `tool_result` event by fragment label, and keep it out of the model's tool result and the `context` event; verify with a scripted fake chat client test
- [ ] 2.3 Build `graph_context` after each tool call: `used` from `traverse_graph` results (call ID, start, depth), `linked` from concepts with evidence in the fragments' entities plus confirmed edges between included nodes, all through `graph/entitlement.py`; verify with unit tests for each role
- [ ] 2.4 Cap the event at 40 nodes and 80 edges in role order with a left-out count; verify with a 120-concept fixture
- [ ] 2.5 Test that a reader never receives a concept or edge whose only evidence is confidential, and that no node has role `retrieval` while retrieval adds no graph context
- [ ] 2.6 Test that the chat model call count for a question is unchanged with explanations on
- [ ] 2.7 Extend the smoke check for the sandbox to assert the `tool_result` explanation and a `graph_context` event; verify with `make smoke`

## 3. Test section and Chat page

- [ ] 3.1 Move the page from `src/app/sandbox/` to `src/app/chat/` with the title "Chat"; add a permanent redirect from `/sandbox` to `/chat`; verify with a route test
- [ ] 3.2 Add the Test group after Operate in `nav.ts` with Chat (`/chat`, `goKey: "t"`), remove the sandbox entry from Explore, and point the "Ask a question" palette command at `/chat`; verify with the nav, shortcut and command tests
- [ ] 3.3 Update `e2e/routes.ts` and the hydration-stress route list for `/chat`; verify with `make e2e`

## 4. Graph tab

- [ ] 4.1 Build `ContextGraph` (force-directed view with role colours, patterns and legend, the left-out count, the empty-retrieval-role message) with stories for typical, empty-retrieval-role and capped states; verify with `build-storybook` and `make storybook-a11y`
- [ ] 4.2 Add the grouped node list with each node's reason and a link to `/graph?concept=<id>`; verify keyboard reachability with a component test
- [ ] 4.3 Add the Graph tab to the inspector and wire node-to-fragment and fragment-to-node highlighting; verify with component tests

## 5. Selection reasons

- [ ] 5.1 Build `SelectionReason` (one sentence from an explanation, details on demand) with stories for both-legs, one-leg, reranked and superseded cases; verify with unit tests of the sentence builder
- [ ] 5.2 Build `ContextFunnel` (stages with counts, budget cuts by title, entitlement step only when present) with stories for admin and reader traces
- [ ] 5.3 Show `SelectionReason` under each fragment in Sources and `ContextFunnel` at the top of Context window, labelled "Computed by openCG"; verify with component tests

## 6. Docs

- [ ] 6.1 `docs/ADMIN_UI.md`: the Test section, the Chat page and how to read the Graph tab's roles and the reasons; `docs/API.md`: the `tool_result` explanation and the `graph_context` event; verify with `make check-docs`
- [ ] 6.2 Update the README's admin UI line and the "Admin UI pages" line in `AGENTS.md`, `CLAUDE.md`, `.cursor/rules/opencg.mdc` and `.github/copilot-instructions.md`; verify with `make check-agent-guides`
- [ ] 6.3 Add a CHANGELOG entry

## 7. Verify

- [ ] 7.1 e2e as `alice` and `bob` on the demo packs: the Test section, the Graph tab's roles and list, a reason under each source, the funnel, no entitlement step for `bob`, and no confidential-only concept in `bob`'s graph; verify with `make e2e`
- [ ] 7.2 `make ci-static`, pipeline and admin UI tests, `make smoke` in both auth modes and the full `make hydration-stress` pass
- [ ] 7.3 The owner walks through the Chat page in both themes and at phone width and accepts it, or the findings are fixed or moved to a roadmap item
- [ ] 7.4 `openspec validate add-test-chat --strict` and `make check-roadmap` pass; open the pull request

## Workflow follow-up

- After `add-answer-sandbox` and `redesign-admin-ui` are archived, turn "Test section with the Chat page" into MODIFIED deltas of the sandbox's "Sandbox page" and the redesign's sidebar requirement.
- Run `openspec archive add-test-chat` and delete its `ROADMAP.md` item in the same pull request.
