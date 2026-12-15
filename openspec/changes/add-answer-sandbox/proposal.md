Roadmap item: [`add-answer-sandbox`](../../../ROADMAP.md#add-answer-sandbox)

## Why

Roadmap item `add-answer-sandbox` (Now band since 2026-12-13; added at the owner's request on 2026-12-10). openCG's output is a context window that someone else's AI tool turns into an answer. Today nobody can see that happen inside openCG. To find out what an agent would be told, an operator must wire up an MCP client, ask a question, then open `/queries/<id>` and read raw entity IDs. Nothing shows which fragments the model used, which it ignored, or how it got from the question to the answer.

A sandbox where a user asks a question and watches the whole path closes that gap: the tool calls the model chose, the fragments retrieval returned and where they came from, the exact context window the model received, and the answer with each claim tied to a fragment. It is the fastest way for a new user to understand openCG and for an operator to explain a surprising answer. It also lets a curator check what a persona can learn before granting access.

This item is outside the Now band's benchmark programme. It changes no retrieval behaviour and no benchmark arm. It does help that programme: when the benchmark flips a question, the sandbox replays that question as the same identity and shows why. It reuses the benchmark's proven pattern (the same open model, gemma4:31b, calling openCG's tools), not its code.

On 2026-12-13 the owner asked to "view the benefits of openCG right in the tool": a **Test** section with a **Chat** page that also shows how the knowledge graph is used and why each source was chosen. That was first proposed as a follow-up (`add-test-chat`) and then merged into this change at the owner's direction, because it is the same page. The Chat page is the sandbox's page, moved and extended. A goal-driven agent test page on the same engine is the separate change `add-agent-sandbox`.

## What Changes

- **A sandbox route in the pipeline**, `POST /sandbox/chat`. It runs a short agent loop on the configured chat model (Ollama Cloud `gemma4:31b` by default). It offers the model the same tools the MCP server implements (today `retrieve_for_context` and `traverse_graph`) and runs them in-process **as the signed-in caller**, so entitlement, audit and token accounting are exactly what an MCP client gets. At most four tool calls per question, then a final turn with no tools. The answer cites fragments as `[F1]`, `[F2]`, and may abstain.
- **A streamed trace.** The route streams server-sent events: each model turn, the model's own reasoning text when the provider returns one, each tool call with its arguments and result, the context window as sent (system prompt, history, tool results) with token counts per block, the answer, its citations, and usage and cost. Nothing is invented after the fact: the sandbox shows what the model was given and what it returned, and labels the model's reasoning as its own unverified account.
- **A new admin UI page**, `/chat` ("Chat", the first page of a new **Test** group in the sidebar, after Operate; shortcut `G T`; first built at `/sandbox` as "Ask", which now redirects): a chat column and an inspector with four tabs.
  - **Reasoning:** the steps in order (model turn, tool call, result, answer).
  - **Context window:** every block the model received, in order, with its token count and share of the budget.
  - **Sources:** each retrieved fragment with its title, source, URI, classification, score and tokens, marked cited or unused, linking to its entity page and to the retrieval's audit record at `/queries/<id>`.
  
  - **Graph:** the nodes and edges involved in the answer, in three labelled roles: used by the model (its `traverse_graph` calls), added by retrieval (empty until `add-graph-enriched-retrieval`, and the tab says so), and linked to the answer's sources (marked as not used to build it). A keyboard-reachable list gives each node's reason and links to `/graph`.

  Clicking a citation in the answer highlights its fragment. Each source shows why it was chosen, in one sentence ("2nd by meaning, 1st by keywords; kept within the budget"), and the Context window tab opens with "How this context was built", the funnel of candidates through each retrieval stage.
- **Guard rails.** A new `sandbox.chat` action (readers and admins by default, in OPA data). A per-principal hourly turn limit and one question in flight per principal. A 2,000-character question limit and six turns of history. A clear "not configured" state when no chat provider is set. The model's output is rendered as text, never HTML.
- **No transcript storage.** Conversations live only in the browser tab. Each retrieval writes its normal audit row, tagged with tool `sandbox`, and every question shares one correlation ID. Answer tokens are counted under a new stage, `sandbox_answer`.
- **Selection reasons from retrieval.** Retrieval can explain its result to in-process callers: each fragment's ranks and scores by meaning and by keywords, its fused and rerank scores and its budget, and the request's funnel. The sandbox adds this, and a `graph_context` event, to its trace. The model never sees the explanation, no model writes it, and every count, rank and node is limited to what the caller may read; only admins see the entitlement step's count. No extra model calls.
- **One tool list.** The MCP server's tool definitions are exported to `packages/shared/mcp-tools.json`, which the pipeline reads, so the sandbox can't drift from what MCP clients see. A test fails on drift.

## Capabilities

### New Capabilities

- `answer-sandbox`: the sandbox route, its agent loop, its tools, the trace events, citations, limits, access and accounting.

### Modified Capabilities

- `admin-ui`: the Chat page in the Test section, its inspector (including the Graph tab, the source reasons and the funnel), navigation entry and coverage.
- `retrieval-pipeline`: an explanation of the result for in-process callers, never returned to MCP clients or put in the model's context.
- `model-providers`: the pipeline's chat client gains multi-turn messages and tool calling, and returns the provider's reasoning text when there is one.

## Impact

- **Pipeline:** a new `sandbox/` package (route, loop, tools, events); `providers.py` `OllamaChat` gains a `turn()` method for messages and tools; `security.py` adds `("POST", "/sandbox/chat"): "sandbox.chat"`; the app builds a chat client from `providers.chat` when it is set.
- **Retrieval:** fusion records each candidate's leg ranks and scores; an in-process `explain` option returns them and the funnel, computed over what the caller may read. A graph-context builder reads concepts for the fragments' entities through `graph/entitlement.py`. No new HTTP route for either.
- **Shared:** `packages/shared/mcp-tools.json` (generated from the MCP server's `TOOL_DEFINITIONS`); `SANDBOX_*` wire types in `packages/shared` and `opencg_shared/types.py`; a `SandboxCfg` in the config loader (`enabled`, `turns_per_hour`, `max_tool_calls`, `max_history_turns`, `max_question_chars`, `max_history_chars`).
- **Policy:** `sandbox.chat` in `infra/opa/data/opencg.json` and the demo data; OPA policy tests; a new revision.
- **Admin UI:** `src/app/chat/page.tsx` (moved from `src/app/sandbox/`, which redirects), `ContextGraph`, `ContextFunnel` and `SelectionReason` with stories, a streaming route handler under `src/app/api/proxy/sandbox/`, about six new components with stories, and entries in `nav.ts`, `commands.ts` and `shortcuts.ts`.
- **Metrics:** stage `sandbox_answer` on `opencg_tokens_total`, a `opencg_sandbox_turns_total{outcome}` counter, and a panel on the retrieval dashboard.
- **Tests:** pipeline unit tests with a scripted fake chat client; the smoke chat stub learns a scripted tool call; a smoke check; an e2e spec run as `alice` and `bob`.
- **Docs:** `docs/ADMIN_UI.md` (the page), `docs/API.md` (the route and its events), `docs/OPERATIONS.md` (limits and cost), the README's admin UI line, and the "Admin UI pages" line in `AGENTS.md` and its three copies.
- **Dependencies:** none added; the Graph tab reuses `react-force-graph-2d`, which `/graph` already uses.
- **Depends on:** `redesign-admin-ui` (PR #19) for the shell, page frame, palette and gates. It is approved but not merged and isn't on this branch's roadmap, so it isn't listed in `Depends on`; design D12 sets the order.
- **Neighbouring items:**
  - `add-comparison-demo` shows three arms side by side; the sandbox shows one arm in depth and its inspector can be reused there.
  - `add-graph-enriched-retrieval` and `add-answerability-check` change what retrieval returns; the sandbox shows their effect with no change here.
  - `add-usage-feedback` may add a thumbs-up on sandbox answers later; this change adds none.
