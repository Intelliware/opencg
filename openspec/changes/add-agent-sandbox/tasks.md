## 0. Before starting

- [ ] 0.1 Confirm `add-answer-sandbox` sections 9 to 11 (retrieval explanation, `graph_context`, the Test section) have merged into `development`, and rebase on them; note any difference from design.md's Context here before writing code

## 1. Tools and graph context

- [ ] 1.1 Add a `lookup_graph` handler to the sandbox executor with the MCP server's action, and add it to `TOOL_ACTIONS`; verify with a unit test that it runs as the caller and that both loops offer it
- [ ] 1.2 Label graph nodes `N1`… in first-reached order, and add each node's first-reached step and the `path` (ordered visits with their tool calls) to `graph_context`; verify with a unit test of a lookup, traverse, retrieve sequence
- [ ] 1.3 Check that Chat's events and page still pass their tests with `lookup_graph` and the path fields added

## 2. Agent loop and route

- [ ] 2.1 Add the agent prompt (plan, `PLAN:` and `INTENT:` markers, the input data block, the report rule) beside the chat prompt, with its version shown in `start`
- [ ] 2.2 Build the agent loop in `sandbox/agent.py` on the shared executor: parse plans and intents into `plan` and `step` events, mark dead ends and repeats, and offer `submit_report` to the agent only; verify with a scripted fake chat client
- [ ] 2.3 Enforce the tool-call and time budgets and the final report-only call, with the "no report submitted" fallback; verify with budget and missing-report tests
- [ ] 2.4 Resolve report citations against the run's `F` and `N` labels, listing unknown ones; verify with unit tests
- [ ] 2.5 Add `POST /sandbox/agent` with the goal and input limits, `sandbox.agent` in `ROUTE_ACTIONS`, the hourly run limit and the shared in-flight key; verify with route tests for 403, 422, 429 and 409
- [ ] 2.6 Test prompt injection: an input asking for confidential documents yields no fragment the caller can't read, and the input appears in no audit row
- [ ] 2.7 Count tokens under stage `sandbox_agent` with a span attribute, add `opencg_sandbox_agent_runs_total{outcome}` to `opencg_shared/metrics.py` and a panel on the retrieval dashboard; verify with unit tests and `make check-dashboards`
- [ ] 2.8 Add `SandboxCfg` fields and their environment overrides, and pass them to the pipeline in compose; verify with config tests and `make check-service-env`

## 3. Policy

- [ ] 3.1 Add `sandbox.agent` for `reader` and `admin` to `infra/opa/data/opencg.json` and the demo data, with policy tests; run `make opa-revision && make opa-test`

## 4. Shared types and smoke

- [ ] 4.1 Add `SandboxPlan`, `SandboxStep`, `SandboxReport` and the path fields to `packages/shared` and `opencg_shared/types.py`; verify with the type parity tests
- [ ] 4.2 Teach the smoke chat stub a scripted agent run (plan, intent, lookup, retrieve, report) and add the agent smoke check; verify with `make smoke`

## 5. Agent page

- [ ] 5.1 Add the streaming route handler under `src/app/api/proxy/sandbox/agent/`; verify with a route test that it streams without buffering
- [ ] 5.2 Add `/agent` with the Test group's second link (`goKey: "a"`), the palette entry "Run an agent", and the route lists for e2e and hydration stress; verify with the nav, shortcut and command tests
- [ ] 5.3 Build `AgentRunForm` (goal, input, examples, Run, Stop, the input-handling note) and `AgentReport` (outcome, findings with chips, gaps, next actions) with stories for each state
- [ ] 5.4 Build `StepTimeline` (plan revisions, steps, intents or "No intent stated", dead ends, repeats, over-budget calls) and `NavigationPath` (the Chat page's graph with the numbered path and the ordered visit list) with stories
- [ ] 5.5 Assemble the inspector tabs (Plan and steps, Navigation, Sources, Context window), the labels ("The agent's own account; not verified", "Computed by openCG"), the states and the footer; verify with component tests including citation-to-source and citation-to-node highlighting
- [ ] 5.6 Run `make storybook-a11y` and check `/agent` has no accessibility exception

## 6. Documentation

- [ ] 6.1 `docs/ADMIN_UI.md` (the Agent page and how to read a run), `docs/API.md` (the route and its events), `docs/OPERATIONS.md` (limits and the cost of a typical run); verify with `make check-docs`
- [ ] 6.2 Update the README's admin UI line and the "Admin UI pages" line in `AGENTS.md`, `CLAUDE.md`, `.cursor/rules/opencg.mdc` and `.github/copilot-instructions.md`; verify with `make check-agent-guides`
- [ ] 6.3 Add a CHANGELOG entry

## 7. Verify

- [ ] 7.1 e2e as `alice` and `bob` with a scripted goal: plan, steps, path, report and a resolved citation, with no confidential-only fragment or concept for `bob`; verify with `make e2e`
- [ ] 7.2 `make ci-static`, pipeline and admin UI tests, `make smoke` in both auth modes and the full `make hydration-stress` pass
- [ ] 7.3 Acceptance (D10) on the demo stack: 10 goals as `alice` and `bob`; record how often gemma4:31b states a plan and intents, the citation results, and the Ollama Cloud spend here
- [ ] 7.4 The owner walks through the Agent page in both themes and at phone width and accepts it, or the findings are fixed or moved to a roadmap item
- [ ] 7.5 `openspec validate add-agent-sandbox --strict` and `make check-roadmap` pass; open the pull request

## Workflow follow-up

- Archive after `add-answer-sandbox` is archived, because this change adds to its `answer-sandbox` and `admin-ui` requirements.
- Run `openspec archive add-agent-sandbox` and delete its `ROADMAP.md` item in the same pull request.
