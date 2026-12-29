## 0. Before starting

- [x] 0.1 Confirm `add-answer-sandbox` sections 9 to 11 (retrieval explanation, `graph_context`, the Test section) have merged into `development`, and rebase on them; note any difference from design.md's Context here before writing code (Overtaken: built on the same branch stack directly on top of `add-answer-sandbox`'s sections 9 to 13 (PR #84) rather than after its merge.)

## 1. Tools and graph context

- [x] 1.1 Add a `lookup_graph` handler to the sandbox executor with the MCP server's action, and add it to `TOOL_ACTIONS`; verify with a unit test that it runs as the caller and that both loops offer it (`lookup_graph` joins `TOOL_ACTIONS` under `graph.read`; `test_sandbox_agent_route.py` covers running as the caller, the deny audit row, argument checks and both loops offering it, `test_sandbox_tools.py` the offered list)
- [x] 1.2 Label graph nodes `N1`… in first-reached order, and add each node's first-reached step and the `path` (ordered visits with their tool calls) to `graph_context`; verify with a unit test of a lookup, traverse, retrieve sequence (`GraphContext` labels `N1`… and records `first_step` and `path`; `test_nodes_are_labelled_in_first_reached_order_with_the_step_and_a_path` (lookup, traverse, retrieve) and the chat variant in `test_sandbox_trace.py`)
- [x] 1.3 Check that Chat's events and page still pass their tests with `lookup_graph` and the path fields added (the chat, trace and route suites pass unchanged except the offered-tools lists and the added `graph_context` fields; the chat page's own tests are the UI agent's)
## 2. Agent loop and route

- [x] 2.1 Add the agent prompt (plan, `PLAN:` and `INTENT:` markers, the input data block, the report rule) beside the chat prompt, with its version shown in `start` (`sandbox/agent_prompt.py` with `AGENT_PROMPT_VERSION = "sandbox-agent-prompt/v1"` shown in `start`; prompt and data-block tests in `test_sandbox_agent.py`)
- [x] 2.2 Build the agent loop in `sandbox/agent.py` on the shared executor: parse plans and intents into `plan` and `step` events, mark dead ends and repeats, and offer `submit_report` to the agent only; verify with a scripted fake chat client (`sandbox/agent.py` on the shared `engine.Session`; `test_a_run_plans_acts_with_intents_and_reports`, revision, no-intent, dead-end, repeat and shared-intent tests with a scripted fake chat client)
- [x] 2.3 Enforce the tool-call and time budgets and the final report-only call, with the "no report submitted" fallback; verify with budget and missing-report tests (`test_the_tool_budget_refuses_extra_calls_then_makes_the_report_call`, `test_the_time_budget_stops_tool_calls`, `test_no_report_after_the_final_call_is_cannot_complete` and the report-only-call tests)
- [x] 2.4 Resolve report citations against the run's `F` and `N` labels, listing unknown ones; verify with unit tests (`test_unknown_citations_are_listed_and_known_ones_resolved` and the lookup/retrieval run test resolving `F1` and `N1`)
- [x] 2.5 Add `POST /sandbox/agent` with the goal and input limits, `sandbox.agent` in `ROUTE_ACTIONS`, the hourly run limit and the shared in-flight key; verify with route tests for 403, 422, 429 and 409 (`POST /sandbox/agent` in `sandbox/routes.py`, `sandbox.agent` in `ROUTE_ACTIONS`; route tests for 403, 422, 429, 409 (shared in-flight key), 503 and the lock lifetime)
- [x] 2.6 Test prompt injection: an input asking for confidential documents yields no fragment the caller can't read, and the input appears in no audit row (`test_input_is_data_confidential_fragments_stay_hidden_and_the_input_is_not_audited`)
- [x] 2.7 Count tokens under stage `sandbox_agent` with a span attribute, add `opencg_sandbox_agent_runs_total{outcome}` to `opencg_shared/metrics.py` and a panel on the retrieval dashboard; verify with unit tests and `make check-dashboards` (stage `sandbox_agent` through `record_stage_tokens` plus a `pipeline.sandbox_agent` span with token attributes; `opencg_sandbox_agent_runs_total{outcome}` and the dashboard panels were already in the worktree and are checked by `test_tokens_are_counted_under_the_agent_stage_and_the_run_by_outcome` and `make check-dashboards`)
- [x] 2.8 Add `SandboxCfg` fields and their environment overrides, and pass them to the pipeline in compose; verify with config tests and `make check-service-env` (`SandboxCfg` fields, `opencg.yaml`, `.env.example` and compose were already in the worktree; `test_agent_sandbox_defaults_env_overrides_and_bounds` and `make check-service-env`)
## 3. Policy

- [x] 3.1 Add `sandbox.agent` for `reader` and `admin` to `infra/opa/data/opencg.json` and the demo data, with policy tests; run `make opa-revision && make opa-test` (`sandbox.agent` in `infra/opa/data/opencg.json` with policy tests and a new revision were already in the worktree; `make opa-test` passes (61/61, revision current))
## 4. Shared types and smoke

- [x] 4.1 Add `SandboxPlan`, `SandboxStep`, `SandboxReport` and the path fields to `packages/shared` and `opencg_shared/types.py`; verify with the type parity tests (written by the parent (`opencg_shared/types.py` and `packages/shared/src/index.ts`); the type parity tests pass)
- [x] 4.2 Teach the smoke chat stub a scripted agent run (plan, intent, lookup, retrieve, report) and add the agent smoke check; verify with `make smoke` (`tests/smoke/chat_stub/server.py` scripts the agent run (`agent_message`) and `tests/smoke/run.sh` checks plan, steps, report, the resolved citation and the `sandbox-agent` audit rows; the check's Python was run against a real trace, `bash -n` and the stub's unit tests pass, `make smoke` pending the live stack)
## 5. Agent page

- [x] 5.1 Add the streaming route handler under `src/app/api/proxy/sandbox/agent/`; verify with a route test that it streams without buffering (`route.test.ts` streams the first event before upstream ends, forwards the abort signal and `Retry-After`, maps 403 and 502)
- [x] 5.2 Add `/agent` with the Test group's second link (`goKey: "a"`), the palette entry "Run an agent", and the route lists for e2e and hydration stress; verify with the nav, shortcut and command tests (Agent is the Test group's second link, `G A`, palette "Run an agent"; `Sidebar.test.tsx`, nav, shortcut and command tests pass; routes added to `e2e/routes.ts` and hydration stress, which are pending `make e2e` and `make hydration-stress`; `shortcuts-docs.test.ts` fails until `docs/ADMIN_UI.md` lists `G A`)
- [x] 5.3 Build `AgentRunForm` (goal, input, examples, Run, Stop, the input-handling note) and `AgentReport` (outcome, findings with chips, gaps, next actions) with stories for each state (stories build for each state; `AgentRunner.test.tsx` covers the examples, the input note and literal markup)
- [x] 5.4 Build `StepTimeline` (plan revisions, steps, intents or "No intent stated", dead ends, repeats, over-budget calls) and `NavigationPath` (the Chat page's graph with the numbered path and the ordered visit list) with stories (stories build; `agent.test.ts` and `AgentRunner.test.tsx` cover markers, "No intent stated" and the five numbered visits in order)
- [x] 5.5 Assemble the inspector tabs (Plan and steps, Navigation, Sources, Context window), the labels ("The agent's own account; not verified", "Computed by openCG"), the states and the footer; verify with component tests including citation-to-source and citation-to-node highlighting (`AgentRunner.test.tsx`: tabs, labels, states, footer, F# opens Sources highlighted, N# opens Navigation highlighted; `e2e/agent.spec.ts` written for alice and bob, pending `make e2e`)
- [x] 5.6 Run `make storybook-a11y` and check `/agent` has no accessibility exception (`build-storybook` and the storybook a11y gate pass, 254 stories; no `/agent` entry in `e2e/a11y-exceptions.ts`; the route's axe and layout gates run in `make e2e`, pending the live stack)

## 6. Documentation

- [x] 6.1 `docs/ADMIN_UI.md` (the Agent page and how to read a run), `docs/API.md` (the route and its events), `docs/OPERATIONS.md` (limits and the cost of a typical run); verify with `make check-docs` (passes, as does the `shortcuts-docs` vitest)
- [x] 6.2 Update the README's admin UI line and the "Admin UI pages" line in `AGENTS.md`, `CLAUDE.md`, `.cursor/rules/opencg.mdc` and `.github/copilot-instructions.md`; verify with `make check-agent-guides` (passes)
- [x] 6.3 Add a CHANGELOG entry

## 7. Verify

- [x] 7.1 e2e as `alice` and `bob` with a scripted goal: plan, steps, path, report and a resolved citation, with no confidential-only fragment or concept for `bob`; verify with `make e2e` (Done with the chat stub's scripted orchestrator run: Done 2026-12-14 on an isolated stack built from add-agent-sandbox (compose project opencg-agentsb): `make ci-static` green; `make smoke` passed in oidc and none modes, including the sandbox chat and agent checks; `make e2e` 136 passed, 2 skipped (oidc) and 121 passed, 17 skipped (none); full `make hydration-stress` passed, 2,520 loads including /chat and /agent, no hydration or console errors.)
- [x] 7.2 `make ci-static`, pipeline and admin UI tests, `make smoke` in both auth modes and the full `make hydration-stress` pass (Done 2026-12-14 on an isolated stack built from add-agent-sandbox (compose project opencg-agentsb): `make ci-static` green; `make smoke` passed in oidc and none modes, including the sandbox chat and agent checks; `make e2e` 136 passed, 2 skipped (oidc) and 121 passed, 17 skipped (none); full `make hydration-stress` passed, 2,520 loads including /chat and /agent, no hydration or console errors.)
- [ ] 7.3 Acceptance (D10) on the demo stack: 10 goals as `alice` and `bob`; record how often gemma4:31b states a plan and intents, the citation results, and the Ollama Cloud spend here
- [ ] 7.4 The owner walks through the Agent page in both themes and at phone width and accepts it, or the findings are fixed or moved to a roadmap item
- [x] 7.5 `openspec validate add-agent-sandbox --strict` and `make check-roadmap` pass; open the pull request (Done: #86 merged into `development`; `openspec-validate` and `check-roadmap` passed in CI run 49646261738.)

## 8. Orchestrator simulation (owner direction, 2026-12-13; design D11)

- [x] 8.1 Wire types: `SandboxAgentSpec` and `SandboxAgentRequest.agents`, `SandboxStepEvent.simulated` and `agent`, `SandboxWorkItem` and `SandboxReportEvent.work_items` (written by the parent agent)
- [x] 8.2 `simulate_action` tool offered to the agent only: never executed, no audit row, fixed "Simulated, not executed" result, counted against the budget, `step` marked simulated with the agent; verify with unit tests that nothing outbound is called (`simulate_action` in `sandbox/agent.py`, offered only in agent runs; `test_simulate_action_*` in `test_sandbox_agent.py` and `test_simulate_action_makes_no_opa_call_no_audit_row_and_no_outbound_request` in the route tests assert the fixed result, the simulated step, the budget, repeats, no OPA call beyond the guard's, no audit row, and chat never offering it)
- [x] 8.3 Downstream agents in the request (at most 20, name and description limits) given to the model in a data block; prompt reframed as an orchestrator that retrieves context first and plans work for those agents; verify with a prompt test and a 422 test for too many agents (`agents` on the request, `max_agents` in `SandboxCfg` (env, `opencg.yaml`, compose; `make check-service-env` passes) and `start.agent_limits`; prompt `sandbox-agent-prompt/v2`; `test_downstream_agents_are_data_in_their_own_fenced_block`, `test_the_agents_list_reaches_the_model_as_data`, `test_too_many_downstream_agents_is_422_before_any_model_call`)
- [x] 8.4 `submit_report` gains work items; resolve their context labels and list unknown ones; verify with unit tests (`submit_report` schema and parsing of `work_items`; `test_work_items_are_read_leniently`, `test_work_item_context_is_resolved_with_the_findings_and_unknown_labels_listed`)
- [x] 8.5 Smoke stub's scripted agent run includes a `simulate_action` and a work item; the smoke check asserts the simulated step and the resolved work item (stub's scripted run adds `simulate_action` and a work item; the smoke check asserts the simulated step, the resolved work item and one audit row per real call; the check's Python ran against a real trace, `bash -n` and the stub's unit tests pass, `make smoke` pending the live stack)
- [x] 8.6 Page: the simulation notice, an editable downstream-agents list with examples, the report as an orchestration plan of work items, simulated steps marked "Simulated, not executed", and the Context gathered tab (replacing Sources) with reasons, the work items using each piece and unused context; stories and tests; the storybook a11y gate passes (simulation notice, editable agents list sent as `agents`, work-item plan, "Simulated, not executed" steps, Context gathered tab first with reasons, relied-on-by and unused marks; component and unit tests pass, storybook build and a11y gate pass; `e2e/agent.spec.ts` updated, pending `make e2e` and a chat stub that scripts `simulate_action` and a work item)
- [x] 8.7 Docs: the simulation, the downstream agents, work items and Context gathered in `docs/ADMIN_UI.md`, `docs/API.md` and `docs/OPERATIONS.md`; `make check-docs` (passes)

## Workflow follow-up

- Archive after `add-answer-sandbox` is archived, because this change adds to its `answer-sandbox` and `admin-ui` requirements.
- Run `openspec archive add-agent-sandbox` and delete its `ROADMAP.md` item in the same pull request.

## Disposition at archive (2026-12-15)

| Task | Disposition |
|---|---|
| 7.3 Acceptance: 10 goals as `alice` and `bob` | Carried to roadmap `run-live-stack-checks` |
| 7.4 Owner walkthrough | Carried to roadmap `run-live-stack-checks` |
| 7.5 Validate and open the pull request | #86 merged into `development`; `openspec-validate` and `check-roadmap` passed in CI run 49646261738 |
| Archive | Done (no task listed it) |
