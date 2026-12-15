Roadmap item: [`add-agent-sandbox`](../../../ROADMAP.md#add-agent-sandbox)

## Why

Roadmap item `add-agent-sandbox` (Now band), added in this pull request at the owner's request (2026-12-13): "an agent test interface, where we can see how an agent, given a goal and input, uses opencg to reason through how to navigate."

The Chat page (`add-answer-sandbox`) shows one question answered. The agents openCG serves through MCP work differently. They get a goal and some input, such as a payment to check, a client request to route or an incident to triage. They must then decide what to look up, follow links between documents and concepts, notice what is missing and decide when they know enough. That navigation is where a knowledge graph and access control earn their keep, and today nobody can watch it. A test page that simulates the orchestrator agent, which would sit outside openCG, plan the work and hand it to other agents, makes that value visible. Its openCG lookups run for real; its actions are simulated, because the harness that would execute them is not openCG. It also lets an operator test what an agent acting for a given person can and can't reach.

This sits in Now outside the benchmark programme: it neither blocks the programme nor waits for it.

## What Changes

- **An agent route in the pipeline**, `POST /sandbox/agent`. It takes a goal and an optional input (plain text or JSON) and runs a goal-driven loop on the configured chat model. The loop uses the same engine, tools, identity, entitlement and audit as the Chat page, within a step budget (12 tool calls and 3 minutes by default). It streams the Chat page's events plus three of its own:
  - `plan`: the agent's numbered plan, written before its first tool call, and each revision with what changed;
  - `step`: the intent the agent states before each tool call, joined to that call and its result;
  - `report`: the final report, submitted through a `submit_report` tool, with an outcome (done, partial or can't complete), findings cited to sources (`[F2]`) and graph nodes (`[N4]`), gaps, and suggested next actions.
- **An orchestrator simulation.** The agent's openCG reads (`retrieve_for_context`, `traverse_graph`, `lookup_graph`) run for real as the caller. Anything it would do is a call to a sandbox-only `simulate_action` tool naming a downstream agent, an action, inputs, a rationale and the context it relies on; nothing executes, no other system is called, and the step is shown as "Simulated, not executed". The request may list the downstream agents available, which the model gets as data. The report becomes an orchestration plan: work items, each with an agent, an action, inputs, the context labels it relies on and its dependencies.
- **Context first.** The page's first inspector tab, Context gathered, lists everything the run retrieved for the goal, with why each piece was chosen, which work items rely on it and which went unused.
- **The agent's words are labelled as its own.** Plans, intents and reports are what the model wrote at the time, shown as "The agent's stated plan; not verified". What openCG computed (sources, selection reasons, graph roles, the path) is shown separately. No second model explains the first.
- **A navigation path.** The `graph_context` event gains, for each node, the step at which it was first reached, and a path: the ordered visits to documents and concepts with the tool call that reached each. A tool call that found nothing is recorded as a dead end.
- **`lookup_graph` in the sandbox.** The MCP server already implements it; the sandbox gains a handler, so both the Chat and Agent pages can resolve a name or document to graph nodes before traversing.
- **An Agent page**, `/agent` ("Agent" in the Test section after Chat, shortcut `G A`).
  - **Left:** a goal, an input, example goals from the demo packs, Run and Stop, and the report when the run ends.
  - **Right, an inspector:**
    - **Plan and steps:** a timeline of plan revisions and steps, each with its intent, tool call and result.
    - **Navigation:** the graph with the numbered path drawn over it and a keyboard-reachable list of visits.
    - **Sources:** with the Chat page's selection reasons.
    - **Context window:** for any step.
- **Guard rails.** A new `sandbox.agent` action (readers and admins by default). A per-principal hourly run limit (10 by default). One sandbox request in flight per principal, shared with Chat. Limits on goal and input size. The input is treated as data, never as instructions. Model and input text are rendered as plain text.
- **Nothing stored.** Runs live in the browser tab, with "Copy trace" for the events as JSON. Each tool call writes its normal audit row tagged `sandbox-agent`, and one correlation ID covers the run. Tokens are counted under a new stage, `sandbox_agent`, and runs by outcome on a new counter.

## Capabilities

### New Capabilities

- `agent-sandbox`: the agent route, its goal-driven loop, the plan, step and report events, the step budget, limits, access, input handling and accounting.

### Modified Capabilities

- `answer-sandbox`: the sandbox runs `lookup_graph`, and `graph_context` records when each node was reached and the path.
- `admin-ui`: the Agent page in the Test section, its inspector, navigation entry and coverage.

## Impact

- **Pipeline:** `sandbox/agent.py` (the loop and the `submit_report` tool), an agent prompt beside the chat prompt, a `lookup_graph` handler in `sandbox/tools.py`, the `/sandbox/agent` route, and `("POST", "/sandbox/agent"): "sandbox.agent"` in `security.py` `ROUTE_ACTIONS`.
- **Shared:** `SandboxPlan`, `SandboxStep`, `SandboxReport` and the path fields in the wire types (TypeScript and Python). `SandboxCfg` gains `agent_runs_per_hour`, `agent_max_tool_calls`, `agent_max_seconds`, `max_goal_chars` and `max_input_chars`.
- **Policy:** `sandbox.agent` in `infra/opa/data/opencg.json` and the demo data, OPA policy tests and a new revision.
- **Metrics:** stage `sandbox_agent` on `opencg_tokens_total`; `opencg_sandbox_agent_runs_total{outcome}` in `opencg_shared/metrics.py`; a panel on the retrieval dashboard.
- **Admin UI:** `src/app/agent/`, a streaming route handler under `src/app/api/proxy/sandbox/agent/`, the Test group's second link in `nav.ts`, a palette entry "Run an agent", and new components `AgentRunForm`, `AgentReport`, `StepTimeline` and `NavigationPath` with stories. The Graph and Sources views come from the Chat page.
- **Tests:** pipeline unit tests with a scripted fake chat client (plan, steps, revision, budget stop, report, a missing report, prompt injection in the input); the smoke chat stub learns a scripted agent run; a smoke check; an e2e spec as `alice` and `bob`.
- **Docs:** `docs/ADMIN_UI.md` (the Agent page and how to read a run), `docs/API.md` (the route and its events), `docs/OPERATIONS.md` (limits and cost), the README's admin UI line, and the "Admin UI pages" line in `AGENTS.md` and its three copies.
- **Dependencies:** none added.
- **Depends on:** `add-answer-sandbox`, including its Test section, `graph_context` event and selection reasons.
- **Neighbouring items:**
  - `add-graph-enriched-retrieval` adds the "added by retrieval" role to the path with no change here.
  - `add-answerability-check` gives the agent a coverage signal it can use to decide when it knows enough.
  - `add-structured-data-routing` adds a structured-data hint the agent may follow.
  - `add-comparison-demo` can use agent runs as scenes.
