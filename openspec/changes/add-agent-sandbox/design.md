## Context

`add-answer-sandbox` gives the pipeline the engine this change reuses:

- `POST /sandbox/chat` runs a bounded tool loop on the configured chat model (`gemma4:31b` on Ollama Cloud by default), with the MCP server's implemented tools loaded from `packages/shared/mcp-tools.json`, run in-process as the caller.
- The route streams a trace of server-sent events (`start`, `model_turn`, `tool_call`, `tool_result`, `graph_context`, `context`, `answer`, `usage`, `error`).
- `sandbox/limits.py` enforces per-principal rate limits and one request in flight in Valkey.
- Its Chat page, in the admin UI's Test section, has the Graph tab, selection reasons and context funnel this page reuses.

The MCP server implements three tools: `retrieve_for_context`, `traverse_graph` and `lookup_graph`. The sandbox runs the first two.

The benchmark learned that gemma4:31b ignores a requested output `format`, so a structured answer has to come through a tool call (its `submit_answer`). That lesson shapes the report here.

## Goals / Non-Goals

**Goals:**

- Show how an agent, given a goal and input, navigates openCG: what it planned, why it took each step, where it went in the catalogue and the graph, and what it concluded.
- Reuse the Chat engine and views; add only what a goal-driven run needs.
- Keep the agent's words and openCG's computed facts visibly apart.

**Non-Goals:**

- Executing actions. Actions are simulated (D11); the only tools that execute are openCG's read tools.
- Running as another person. Every run is the signed-in caller; impersonating a persona is a separate, security-reviewed item if wanted.
- Saving, sharing or replaying runs on the server. "Copy trace" gives the JSON.
- Multi-agent orchestration, or choosing a different model per run.
- Uploading files as input (`add-document-upload` covers ingestion; here the input is pasted text).

## Decisions

### D1. One engine, two loops

The agent loop lives beside the chat loop in `sandbox/` and shares its pieces:

- the tool executor (as the caller, with audit and entitlement);
- fragment and node labelling;
- the `context` and `graph_context` builders;
- the limits store;
- the event writer.

What differs is the prompt, the extra events, the budget and the ending. A separate service or a generic "agent framework" dependency was rejected: it would duplicate the identity and audit path the sandbox already gets right.

### D2. Plan, intent and revision come from the agent, at the time

The agent prompt asks for three things, in the agent's own words:

1. A short numbered plan before any tool call.
2. One sentence of intent in the same turn as each tool call ("The input names a wire over $10,000, so I'll look up the enhanced due diligence rule").
3. A revised plan with a reason whenever the plan changes.

The sandbox parses them from the model's turn text, using markers the prompt fixes (`PLAN:`, `INTENT:`), and emits `plan` and `step` events. A turn that calls a tool without an intent still runs. Its `step` shows "No intent stated", so the omission is visible rather than filled in.

This keeps the Chat page's rule (its D7): nothing is written after the fact, and no second model explains the first. These texts are the agent's account, shown as "The agent's own account; not verified". The computed facts (which tool ran, what it returned, which nodes were reached) sit beside them under "Computed by openCG", so a user can see when the stated intent and the actual step disagree.

Alternative: a separate "planner" call before the loop. Rejected: it adds a model call and a plan the acting turns may ignore; one model planning and acting in the same conversation is what real agents do.

### D3. The report is a tool call

The run ends when the agent calls `submit_report` with `outcome` (`done`, `partial`, `cannot_complete`), `findings` (text plus cited labels), `gaps` and `next_actions`. The tool is offered only by the sandbox and never reaches openCG. Citations resolve against labels the run produced (`F` for fragments, `N` for graph nodes); others are listed as unknown.

When the budget ends without a report, one last call offers only `submit_report`. If the model still answers in prose, the run ends with outcome `cannot_complete` and the reason "no report submitted". The prose is kept in the trace as a model turn, not passed off as a report.

Alternative: parse a JSON report from free text. Rejected because gemma doesn't follow `format` reliably (the benchmark's finding), and a tool call gives a schema the client can validate.

### D4. Budget

The defaults are 12 tool calls and 180 seconds, configurable up to 24 calls; `submit_report` is free. Chat allows 4 calls, because a question needs a lookup or two, while a goal often needs a lookup, a traversal and two or three retrievals. Once the budget is reached, further tool requests are recorded as over budget and not run, then the report call follows. Each step's context window grows; tool results stay in the conversation (unlike Chat's history between questions) because the agent must reason over what it found. Retrieval's token budget bounds each result.

### D5. Input is data

The goal is the user's instruction; the input is data. The input goes into the first user message inside a fenced block, labelled as data to work on and never as instructions to follow (the Chat page's D10 for fragments). Tools still run as the caller under entitlement, so an injected instruction can at most waste steps, never reach what the caller can't read.

The input is not stored, not ingested and not written to audit rows. Retrieval queries the agent writes may quote parts of it, and those queries are audited as any query is. The page shows this beside the input field. The input is limited to 20,000 characters and the goal to 1,000.

### D6. The navigation path

`graph_context` gains, per node, its label (`N1`…) and the step at which it was first reached. It also gains a `path`: the ordered visits to fragments and nodes, each with its tool call. The Navigation tab draws the graph with the path numbered over it, and dead ends (calls that found nothing) appear as marks on the timeline, not as nodes. The node list beside the drawing gives the keyboard path (the Chat page's D16).

The roles from the Chat page still apply. A node reached by `lookup_graph` or `traverse_graph` is `used`; `linked` nodes are shown faint and stay out of the path.

### D7. `lookup_graph` joins the sandbox

`lookup_graph` resolves a name or document to graph IDs, under entitlement. Without it, an agent can only reach the graph from IDs it already has, so it can't start from the input's words. Adding its handler to the sandbox's executor, with the same OPA action as the MCP server, also offers it on the Chat page. That is intended: both pages offer what an MCP client gets, with one exception. `submit_feedback` is implemented but never offered: it writes usage signals that feed ranking, so a model calling it on a test page would change what retrieval returns for everyone.

### D8. Access and limits

There is a new action, `sandbox.agent`, given to readers and admins by default, separate from `sandbox.chat` so an operator can allow one and not the other. The limits are:

- runs per hour per principal (default 10, because a run costs several questions' worth of tokens);
- one sandbox request in flight per principal across Chat and Agent, sharing the same Valkey key;
- the goal and input size limits.

### D9. The page

`/agent` ("Agent"), in the Test group after Chat, with shortcut `G A` and the palette entry "Run an agent".

- **Left, the run:**
  - a goal field and an input field;
  - three example goals from the demo packs when they're seeded, or generic ones otherwise;
  - Run and Stop;
  - once the run ends, the report: the outcome badge, findings with citation chips, gaps and next actions.
- **Right, the inspector:**
  - **Plan and steps:** revisions as cards, steps as a timeline, each step with its intent, tool, arguments, a result summary and a dead-end marker.
  - **Navigation:** the graph and the numbered path.
  - **Sources:** fragments with selection reasons.
  - **Context window:** for the step the user selects.
- **Footer:** steps used of the budget, tokens, estimated cost, time, and "Copy trace".

At phone width the inspector becomes a sheet.

### D10. How this change is judged

The acceptance runs use 10 demo goals with inputs, run as `alice` and as `bob`. They check that:

- every step has its tool call and either an intent or "No intent stated";
- the path matches the tool calls;
- every citation in a report resolves or is listed as unknown;
- `bob` sees no confidential-only fragment or concept;
- an injected instruction in the input gets nothing past entitlement.

Finally, the owner's walkthrough asks: "From the page alone, can you tell how the agent got from the input to its conclusion, and which documents and concepts it relied on?"

### D11. An orchestrator simulation (owner direction, 2026-12-13)

The page simulates the orchestrator agent that would sit outside openCG, plan the work and hand it to other agents. Its value is in showing how that orchestrator finds the right context for a goal in openCG and turns it into a plan, so:

- **openCG reads are real.** `retrieve_for_context`, `traverse_graph` and `lookup_graph` run as the caller, with entitlement and audit, exactly as an MCP client's would.
- **Actions are simulated.** A sandbox-only `simulate_action` tool takes a downstream agent, an action, inputs, a rationale and the context labels it relies on. The sandbox records it, executes nothing, calls no other system and writes no audit row. The result tells the model "Simulated, not executed: the orchestrator's harness would hand this to <agent> outside openCG." Simulated actions count against the tool-call budget, so a run stays bounded.
- **Downstream agents are data.** The request may list the agents available (a name and a description each; at most 20). The page prefills generic examples (a payments agent, a notifications agent, a case-management agent) that the user can edit. They reach the model in a data block, like the input. Without a list, the model may name agents, and the page marks those names as the agent's own.
- **The report is an orchestration plan.** Besides findings and gaps, `submit_report` carries work items: an ID, a downstream agent, an action, inputs, the context labels it relies on and the work items it depends on. The page draws them as an ordered plan, and the Context gathered tab shows which retrieved context each work item uses and which context went unused.

Alternatives considered:

- Execute actions against stub agents. Rejected: it implies openCG runs actions, and stubs would need their own design. The simulation shows the planning, which is the point.
- Hide actions entirely. Rejected: the owner wants to see how the orchestrator would use the context, and the delegated work is that use.

## Risks / Trade-offs

- **[The model skips the plan or the intents]** → the prompt asks for them and the page shows their absence plainly. Acceptance records how often gemma4:31b complies; if it rarely does, a follow-up can try a planning tool call like `submit_report`.
- **[A stated intent is mistaken for the real reason]** → the labels, and the computed step shown beside each intent.
- **[Runs are expensive]** → a lower hourly limit than Chat, the step and time budget, token accounting, a run counter and a dashboard panel. `docs/OPERATIONS.md` gives the cost of a typical run.
- **[Prompt injection through the input]** → data block, tools as the caller, entitlement, and a unit test with an injected instruction.
- **[Long runs hit the model's context size]** → each retrieval is bounded by its token budget, the step budget bounds the count, and the context window tab shows the size per step.
- **[A simulated action is mistaken for a real one]** → the tool result, the step marker and the page all say "Simulated, not executed", and nothing outside the pipeline is called.
- **[Agents loop on the same call]** → a repeated identical call is still run but marked "repeat" in its step, and counts against the budget.

## Migration Plan

Additive: a new route, OPA action, config fields with defaults, a page, a metric family and a token stage. No schema change. Rolling back removes the route, the page and the Test group's second link; the Chat page is unaffected.
