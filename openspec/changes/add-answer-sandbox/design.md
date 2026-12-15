## Context

openCG retrieves context; an AI tool outside openCG writes the answer. The pieces needed to show the whole path already exist, but not together:

- The pipeline's `/retrieve` route (`app.py` `_retrieve`) runs hybrid retrieval, entitlement and assembly as the caller, writes an audit row and returns fragments (`ContextFragment`: entity, source, URI, title, text, score, tokens, classification) with per-stage usage.
- The MCP server advertises five tools and implements two: `retrieve_for_context` (calls `/retrieve`) and `traverse_graph` (calls `/graph/traverse`). The other three throw `not_implemented_in_mvp`.
- The pipeline has a chat client, `OllamaChat`, used by graph extraction. It sends one system and one user message and has no tool calling.
- The benchmark (`bench/`) runs gemma4:31b on Ollama Cloud with tools in an agent loop. That proves the model calls openCG's tools reliably, but the code is built for offline scoring and is not a service.
- The admin UI shows an audit record at `/queries/<id>` with raw entity IDs and no fragment text.
- Smoke and e2e run a deterministic Ollama-compatible chat stub (`tests/smoke/chat_stub/server.py`).

## Goals / Non-Goals

**Goals:**

- A user asks a question in the admin UI and gets an answer written by the configured chat model from openCG's context.
- The user sees every step: the model's turns, its tool calls and their results, the exact context window, and which fragments each claim rests on, with links to the sources.
- The sandbox behaves exactly like an MCP client: the same tools, the same identity, entitlement and audit.
- Cost and abuse are bounded and accounted for.

**Non-Goals:**

- A production chat product. The sandbox is for understanding and diagnosis; it has no saved conversations, sharing or feedback.
- Impersonation. An admin can't ask "as" another persona; signing in as that persona is the way to compare, and it keeps every audit row honest.
- Explaining the model's internals. The sandbox shows inputs, outputs and the model's own reasoning text; it doesn't claim to show why the model chose them.
- Scoring answers. That is the benchmark's job.
- Changing retrieval, assembly or the MCP tools.

## Decisions

### D1. The loop runs in the pipeline

`POST /sandbox/chat` lives in the pipeline, next to `/retrieve`. The chat key stays in the pipeline's environment (it is already there for extraction), tools run in-process as the caller, and the existing security middleware, OPA client and audit store apply unchanged.

Alternatives: the admin UI calling the chat model directly (puts a provider key in the UI's environment and re-implements tool execution over HTTP); the MCP server (it serves MCP clients and owns no chat model); a separate service (another container for one route).

### D2. The sandbox offers the MCP server's implemented tools, from one definition

The model gets the tools an MCP client can use successfully and the sandbox can execute (the `TOOL_ACTIONS` names; `lookup_graph` is implemented in MCP but not offered here until it has a handler): today `retrieve_for_context` and `traverse_graph`, with the MCP server's names (without the `opencg/` prefix, which some providers reject), descriptions and input schemas. The MCP server exports `TOOL_DEFINITIONS` and the list of implemented tools to `packages/shared/mcp-tools.json`. A vitest regenerates it in memory and fails when the committed file differs, and the pipeline loads the file at start-up. When `search` or `get_entity` are implemented, the sandbox offers them with no change here beyond a handler.

The pipeline runs each tool in-process: `retrieve_for_context` through `_retrieve` with `tool = "sandbox"` and the question's correlation ID; `traverse_graph` through the graph route's handler. Both see the caller's `AuthContext`, so entitlement and audit rows are the ones an MCP client would produce.

Alternative: a sandbox-specific tool set (for example "retrieve then answer" with no tool choice). Simpler, but it would show a pipeline no real client runs.

### D3. The agent loop

For each question:

1. Build the messages: the system prompt (D4), up to six earlier turns as question and answer text only (not their tool results, which keeps the window small and makes each question re-retrieve), and the new question.
2. Call the model with the tools. Run every tool call it makes, in order, and append the results. Repeat while the model calls tools and the question's count is under `max_tool_calls` (default 4).
3. When the model answers in text, or the limit is reached, make one final call with no tools and the instruction to answer from what it has.
4. Parse citations (D5) and finish.

A tool error (validation, a 404 concept, a policy outage) goes back to the model as the tool's result text, as MCP returns it, and appears in the trace. A model or provider error ends the question with an `error` event carrying a code (`provider_timeout`, `provider_error`, `rate_limited`) and no partial answer.

### D4. The system prompt is fixed, short and shown

The prompt tells the model it answers staff questions from openCG's tools; to call `retrieve_for_context` before answering any question about the organisation; to cite each claim with the fragment labels it was given; and to say it can't find the answer rather than guess. It names no tenant data. The prompt is a constant in the sandbox package, versioned (`sandbox-prompt/v1`) and shown first in the context window tab, so nothing the model saw is hidden.

### D5. Fragment labels and citations

Each fragment returned by any tool call in a question gets a label, `F1`, `F2` and onward, in the order the model first receives them. The tool result text sent to the model shows the label, title, source URI and text of each fragment. The answer cites labels in square brackets. After the answer, the pipeline matches every `[Fn]` to its fragment. A label that matches none is reported as an unknown citation in the trace, not silently dropped. Fragments never cited are marked unused.

Alternatives: asking for structured JSON citations (gemma4:31b follows bracket labels more reliably in prose, and JSON answers read badly in a chat); citing entity IDs (long, and the model mistypes them).

### D6. The trace is a stream of server-sent events

The route answers `text/event-stream`. Events, in order of occurrence:

| Event | Payload |
|---|---|
| `start` | correlation ID, model, provider, prompt version, limits |
| `model_turn` | turn number, the model's text, its reasoning text if any, tokens in and out, latency |
| `tool_call` | call ID, tool name, arguments |
| `tool_result` | call ID, outcome (`ok` or `error`), the result as the model saw it, and for retrieval the fragments with labels, the audit ID and the stage usage |
| `context` | the context window of the next model call: each block with its role, kind (`system`, `history`, `question`, `tool_result`, `assistant`), token count and text |
| `answer` | the answer text, citations (label to fragment), unknown citations, `abstained` |
| `usage` | per-stage tokens and estimated cost for the question, including retrieval's embedding tokens |
| `error` | a code and a message safe to show |

The admin UI forwards the stream through a route handler under `src/app/api/proxy/sandbox/`. Tokens are not streamed one by one in this change. Each event arrives when its step finishes, which is enough to watch the steps happen and keeps the client simple.

Alternative: one JSON response at the end. Simpler, but a question with four tool calls takes 10–30 seconds and the user would watch a spinner.

### D7. What "how the answer was reasoned" means

The sandbox shows three things and labels each:

1. **Steps:** the model's tool calls and their arguments, in order: what it searched for and what it got.
2. **The model's reasoning text**, when the provider returns one. At start-up the pipeline reads the model's capabilities from Ollama's `/api/show`; when they include `thinking`, sandbox calls set `think: true` and the `thinking` field is shown, labelled "The model's own account; not verified". When the model doesn't support it, the Reasoning tab shows steps only and says so.
3. **Grounding:** each sentence with a citation is linked to its fragment; uncited sentences are shown without a link, so the user can see which claims rest on nothing retrieved.

The sandbox never asks a second model to explain the first, and never writes a summary of "why" that the model didn't produce.

### D8. Access, limits and cost

- **Action.** `sandbox.chat`, granted to `reader` and `admin` in `infra/opa/data/opencg.json` and the demo data. Operators can narrow it in OPA data.
- **Rate.** `turns_per_hour` per principal (default 30), counted in Valkey with a one-hour window. Over the limit, the route returns 429 `sandbox_rate_limited` with `Retry-After`. One question in flight per principal (a Valkey lock with a 120-second expiry); a second returns 409 `sandbox_busy`.
- **Size.** Questions over `max_question_chars` (default 2,000) or more than `max_history_turns` (default 6) turns or `max_history_chars` (default 20,000) characters of history are refused with 422 before any model call.
- **Availability.** With `sandbox.enabled = false` or no chat provider configured, the route returns 503 `sandbox_unavailable` and the page explains how to configure one.
- **Cost.** Every model call records `opencg_tokens_total{stage="sandbox_answer"}` and the span attributes, through the same helper extraction uses. `opencg_sandbox_turns_total{outcome}` counts questions by outcome (`answered`, `abstained`, `error`, `rate_limited`). A gemma4:31b question with four retrievals of 4,000 tokens is about 20,000 input tokens, a few US cents on Ollama Cloud.

### D9. Nothing is stored except the existing audit rows

The conversation exists only in the browser tab's memory, so a reload clears it. The pipeline keeps no transcript and logs no question or answer text. What persists is what an MCP client would leave behind: one audit row per retrieval (tool `sandbox`, a shared correlation ID per question), deny rows in the access audit log, and metrics. A user who wants a record can copy the trace as JSON from the page.

Alternative: saved sessions in Postgres. Useful later, but they would store answers built from confidential fragments, with their own retention and access rules. Not in this change.

### D10. Untrusted content

Fragments can carry text written to steer a model. The design limits what that text can do: every tool is read-only and runs as the caller, so a steered model can only read what the caller can already read. The answer and trace go only to the caller. The page renders model text and fragment text as plain text with line breaks and citation links, never as HTML or Markdown links. A visible note on the page says answers come from a model and may be wrong.

### D11. The page

`/chat`, titled "Chat", is in the sidebar's Test group (D14), with the command palette entry "Ask a question" and the shortcut `G T`. It was first built at `/sandbox` as "Ask" in the Explore group; that address now redirects.

- **Left, the chat:** questions and answers. Answers show citation chips (`F3`); a chip opens the Sources tab with that fragment highlighted. A Stop button aborts the stream. "New conversation" clears the tab's history.
- **Right, the inspector,** for the selected answer, with four tabs:
  - **Reasoning:** a vertical timeline of `model_turn`, `tool_call` and `tool_result` events, each expandable.
  - **Context window:** the blocks of the final model call in order, with a stacked bar of tokens by kind and the model's context size when known.
  - **Graph:** the nodes and edges involved in the answer (D15, D16).
  - **Sources:** fragments grouped by tool call, each with its label, title, source, URI, classification badge, score, tokens and a cited or unused marker, linking to `/entities/<id>` and to `/queries/<audit_id>`.
- **Footer of each answer:** model, tokens, estimated cost, latency, and "Copy trace" (the events as JSON).
- **States:** not configured (503), rate limited (with the time to retry), busy, provider error, a policy outage during a tool call (shown in the timeline as the tool's error), and an empty first visit with three example questions taken from the demo packs when they're seeded, or generic ones otherwise.
- At phone width the inspector becomes a full-screen sheet opened from each answer.

### D12. Sequencing with the redesign

This proposal can be approved now. Implementation starts when `redesign-admin-ui` (PR #19) is merged, because the page uses its `PageHeader`, `nav.ts`, command registry, shortcuts and accessibility gates. The pipeline phases (D1–D10) don't depend on #19 and can be built first.

### D13. How this change is judged

- **Fidelity:** for 10 demo questions, the fragments in the sandbox's Sources tab equal the fragments `/retrieve` returns for the same query and identity, and the audit rows match.
- **Entitlement:** asked as `demo-reader`, no confidential fragment appears in any event, matching the existing leak check.
- **Grounding display:** every `[Fn]` in an answer resolves to a fragment shown in Sources, or is listed as unknown.
- **Usability:** a first-time user can answer "which document did this answer come from?" from the page alone. The owner checks this on the demo stack.
- **Cost:** spend for the acceptance run is recorded in `tasks.md`.

### Folded in: the Test section, the graph and the reasons (2026-12-13)

The owner asked on 2026-12-13 for a Test section with a Chat page that also shows how the graph is used and why each source was chosen, first proposed as a follow-up change and then merged into this one at the owner's direction ("they're one and the same"). D14 to D19 cover it. The agent test page, a goal-driven run on the same engine, is the separate change `add-agent-sandbox`.

### D14. The Test section and the Chat page

The sidebar gains a **Test** group after Operate with one link, **Chat**, at `/chat`. The page keeps the sandbox's layout and gets the title "Chat". `/sandbox` answers with a permanent redirect to `/chat`, so links from the sandbox era keep working. The shortcut is `G T` (T for Test; `G C` is Connect). The palette entry stays "Ask a question", now pointing at `/chat`. The pipeline route keeps its name, `POST /sandbox/chat`; only the page moves.

Test is a group rather than a single link: the Agent page (`add-agent-sandbox`) joins it next, and `add-comparison-demo`'s side-by-side view can join it later. Placing it last keeps the everyday Explore and Operate pages where people already find them.

Alternative: Chat inside Explore, as the sandbox planned. Rejected because the owner asked for a separate Test section, and it marks the page as a place to try openCG rather than to browse the catalogue.

### D15. How the graph is used, stated honestly

The Graph tab shows three roles, and never blurs them:

1. **Used by the model:** the concepts and edges in the results of the model's own `traverse_graph` calls. This is the only way the graph reaches an answer today.
2. **Added by retrieval:** concepts retrieval brings in through the graph. Retrieval adds none today, so the role is empty and the tab says so. `add-graph-enriched-retrieval` fills it by reporting the concepts it adds, with no change to this page.
3. **Linked to your sources:** concepts whose evidence is the entity of a fragment in the context, with the confirmed edges between them. They show what the graph knows about the sources, labelled "not used to build this answer".

The pipeline builds this as a `graph_context` event after each tool call. After a retrieval it queries concepts by evidence entity for the returned fragments; after a traversal it takes the result's nodes and edges. Both go through `graph/entitlement.py` for the caller, so the view matches what the caller would see on `/graph`. The event is cumulative for the question and capped at 40 nodes and 80 edges, ordered used, then retrieval, then linked, with a count of what was left out.

Alternatives considered:

- The browser fetches each fragment's concepts from `/graph`. No route filters concepts by evidence entity, and it would be one call per fragment.
- A new public route such as `GET /graph/evidence`. It would need an OPA action, a `ROUTE_ACTIONS` entry and its own tests, for a view only the sandbox needs. It can be added later if another page wants it.

### D16. Drawing the graph

The Graph tab draws the event with `react-force-graph-2d`, already a dependency through `/graph`, in a small `ContextGraph` component. Node colour comes from the design tokens by role, with a legend; the pattern also differs by role so colour isn't the only cue. Beside it, a list of the same nodes grouped by role is the keyboard and screen-reader path. Each item gives the reason ("The model asked for neighbours of Fee schedule, depth 1"; "Supported by F2 and F5") and links to `/graph?concept=<id>`. Selecting a node highlights its fragments in Sources, and selecting a fragment highlights its nodes.

### D17. Selection reasons come from retrieval

Retrieval gains an explanation that only in-process callers can request: a keyword argument on the retrieval function, not a field of `RetrievalRequest`. The sandbox's tool runner asks for it, removes it from what the model sees and puts it in the trace. `POST /retrieve` and the MCP tool are unchanged.

The leg ranks and scores are recorded while fusion runs, so the explanation describes the ranking that actually happened. For each fragment it gives:

- dense rank and similarity, or "not found by meaning";
- keyword rank and score, or "no keyword match";
- fused score and final rank;
- rerank score when rerank is on;
- the supersession note when a newer version replaced an older one;
- tokens counted against the budget.

For the request it gives a funnel: candidates per leg, after fusion, removed as superseded, cut for budget (with titles), and returned. It also gives the entitlement step's count, for admins only (D18). `add-answerability-check`'s coverage signal can join the funnel when it ships.

The page turns each fragment's explanation into one sentence, such as "2nd by meaning (0.81), 1st by keywords; kept within the budget", with the numbers on demand. A row of stages titled "How this context was built" heads the Context window tab. These are labelled "Computed by openCG", separate from the model's own reasoning text, which D7 shows only when the provider returns it.

Alternatives considered:

- Ask the model why it chose each source. Rejected: the model didn't choose the sources, retrieval did, and a model-written reason is unverified (D7).
- Put the leg scores on every `ContextFragment`. Rejected: it widens the public contract and the model's context for every MCP client.

### D18. Explanations follow "Entitled reads reveal nothing about hidden rows"

Ranks and counts are computed over the candidates the caller may read: a hidden chunk at dense rank 1 makes the first visible hit rank 1, not 2, and leg counts exclude hidden candidates. The funnel's entitlement step, the number of candidates removed because the caller can't read them, appears only when the caller is allowed `audit.search`, which is admin-only by default. `audit.read` was not used because readers hold it by default. The fused and rerank scores are the values `/retrieve` already returns for each fragment, so the explanation adds nothing a client couldn't see; only ranks and counts are renumbered. Budget-cut titles are safe to show because entitlement runs before the cut, so every cut candidate is one the caller may read. This answers the open question about dropped candidates, for budget cuts.

### D19. Cost of the explanations

No extra model calls. The explanation reuses ranks retrieval already computes. The graph context adds one entitled query per tool call, bounded by the fragment count and the node cap. No new metric family: the work is inside the sandbox turn, which the sandbox already counts.

## Risks / Trade-offs

- **[The model doesn't call a tool and answers from memory]** → the system prompt requires retrieval first, the trace makes a tool-less answer obvious, and the answer is shown as having no citations. The sandbox is for seeing this, not hiding it.
- **[The model's reasoning text is mistaken for the truth]** → it is labelled as the model's own unverified account, shown only when the provider returns it, and never generated separately.
- **[Ollama Cloud spend grows with users]** → a per-principal hourly limit, one question in flight, a tool-call cap, token accounting and a dashboard panel. Operators can switch it off or narrow the role in OPA.
- **[Tool definitions drift between TypeScript and Python]** → one generated JSON file and a failing test.
- **[Readers learn more than they could through MCP]** → they can't: the same tools, identity and entitlement, and no more fragments than `/retrieve` returns.
- **[Long questions with many tool calls hit the model's context size]** → history excludes earlier tool results, each retrieval is bounded by its token budget (4,000 by default), and the context tab shows the total against the model's size.
- **[Server-sent events through the Next route handler buffer or time out]** → the handler streams the body through without buffering and sets `Cache-Control: no-store`; the e2e test asserts events arrive before the answer.
- **[A reader takes "linked" nodes for nodes the answer used]** → separate colour and pattern, a legend, the "not used to build this answer" label, and an explicit empty "Added by retrieval" section.
- **[The explanation drifts from the real ranking]** → recorded inside fusion, not recomputed, with a unit test that its final ranks equal the result order with and without explaining.
- **[Counts or ranks leak hidden rows]** → computed over entitled candidates only (D18), with reader tests modelled on the existing hidden-rows tests.
- **[Large graph neighbourhoods]** → the 40-node and 80-edge cap, used nodes first, and "N more" with a link to `/graph`.

## Migration Plan

Additive. No schema change. A new OPA action and a new policy revision; a new optional config block whose defaults turn the sandbox on when a chat provider is configured. Rolling back removes the route and page; audit rows tagged `sandbox` stay and remain readable.

## Open Questions

- Does gemma4:31b on Ollama Cloud report a `thinking` capability? If not, the Reasoning tab shows steps only until a model that does is configured. Checked in task 1.3.
