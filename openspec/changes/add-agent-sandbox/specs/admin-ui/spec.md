## ADDED Requirements

### Requirement: Agent page

The admin UI SHALL serve `/agent`, titled "Agent", as the second link of the sidebar's Test group after Chat, with the palette entry "Run an agent" and the shortcut `G A`. It MUST show the report as an orchestration plan of work items, and reach the pipeline only through a route handler under `src/app/api/proxy/sandbox/agent/` that streams events without buffering.

#### Scenario: Agent is in the Test section

- **WHEN** a signed-in user opens any page
- **THEN** the sidebar's Test group lists Chat, then Agent

#### Scenario: Running from the page

- **WHEN** `bob` enters a goal and an input and selects Run
- **THEN** the plan appears, then steps one by one, then the orchestration plan

#### Scenario: Stopping a run

- **WHEN** a user selects Stop during a run
- **THEN** the stream is closed and the page shows the steps so far and that the run was stopped

### Requirement: Agent run form

The page SHALL say that it simulates an orchestrator: openCG lookups run for real and actions are simulated, never executed. The form MUST offer a goal field, an input field, an editable list of downstream agents (each a name and a description) prefilled with examples, example goals, and Run and Stop buttons.

#### Scenario: Simulation is stated

- **WHEN** a user opens `/agent`
- **THEN** the page says that openCG lookups are real and actions are simulated, not executed

#### Scenario: Downstream agents are editable

- **WHEN** a user removes an example agent and adds `kyc-agent` with a description
- **THEN** the next run sends the edited list

### Requirement: Agent inspector

The page SHALL show an inspector with four tabs: Context gathered, Plan and steps, Navigation and Context window. Plan and steps MUST show each plan revision and each step with its intent, tool call, result and dead-end marker, and show simulated actions as "Simulated, not executed" with the downstream agent. Navigation MUST draw the run's graph with the path numbered over it and list the visits in order by keyboard. Context window MUST show the blocks of the model call the user selects.

#### Scenario: Simulated action is marked

- **WHEN** a step is a simulated action for `payments-agent`
- **THEN** Plan and steps shows it as "Simulated, not executed" with `payments-agent`

#### Scenario: Path on the graph

- **WHEN** a run's path has five visits
- **THEN** the Navigation tab numbers them 1 to 5 on the graph and lists them in that order

#### Scenario: Citation opens its source or node

- **WHEN** a user selects `F2` or `N4` in the report
- **THEN** Context gathered highlights `F2`, or the Navigation tab highlights `N4`

### Requirement: Agent context gathered

The Context gathered tab SHALL list every fragment and graph node the run retrieved, grouped by the step that retrieved it, each with its selection reason and the work items that rely on it, and mark context that no work item or finding uses.

#### Scenario: Context gathered for the goal

- **WHEN** a run retrieved `F1` to `F4` and its work items rely on `F1` and `F3`
- **THEN** Context gathered lists all four with reasons, shows which work items use `F1` and `F3`, and marks `F2` and `F4` as unused

### Requirement: Agent words are labelled

The page SHALL label the agent's plan, intents and report as "The agent's own account; not verified", and show what openCG computed (sources, selection reasons, graph roles, the path) under "Computed by openCG". Goal, input, model and fragment text MUST be rendered as plain text, never as HTML.

#### Scenario: Labels

- **WHEN** a run completes
- **THEN** the plan, each intent and the report carry the "not verified" label, and the path and selection reasons carry "Computed by openCG"

#### Scenario: Markup in the input

- **WHEN** the input contains `<img src=x onerror=alert(1)>`
- **THEN** the text is shown literally and no element is created from it

### Requirement: Agent states

The page SHALL show distinct states for not configured, rate limited (with the time to retry), busy, provider error, a run stopped by its budget, and a first visit with example goals taken from the demo packs when they are seeded.

#### Scenario: Budget reached

- **WHEN** a run stops at its tool-call budget
- **THEN** the page says the budget was reached and shows the report the agent submitted

### Requirement: Agent page coverage

`AgentRunForm`, `AgentReport`, `StepTimeline` and `NavigationPath` SHALL each have a story with the states they render. The page MUST pass the accessibility and layout gates with no exception for `/agent`. An e2e spec MUST run a scripted goal as `alice` and as `bob` against the chat stub and check the plan, the steps, the path, the report and a resolved citation.

#### Scenario: e2e

- **WHEN** `make e2e` runs
- **THEN** the Agent spec passes for `alice` and `bob`, and `bob`'s run contains no fragment or concept that has only confidential evidence
