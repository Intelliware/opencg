Roadmap item: [`add-answer-sandbox`](../../../ROADMAP.md#add-answer-sandbox)

## Why

Roadmap item `add-answer-sandbox` (Next band), added in this pull request at the owner's request (2026-12-10). openCG's output is a context window that someone else's AI tool turns into an answer. Today nobody can see that happen inside openCG. To find out what an agent would be told, an operator must wire up an MCP client, ask a question, then open `/queries/<id>` and read raw entity IDs. Nothing shows which fragments the model used, which it ignored, or how it got from the question to the answer.

A sandbox where a user asks a question and watches the whole path closes that gap: the tool calls the model chose, the fragments retrieval returned and where they came from, the exact context window the model received, and the answer with each claim tied to a fragment. It is the fastest way for a new user to understand openCG and for an operator to explain a surprising answer. It also lets a curator check what a persona can learn before granting access.

This item is outside the Now band's benchmark programme. It changes no retrieval behaviour and no benchmark arm. It does help that programme: when the benchmark flips a question, the sandbox replays that question as the same identity and shows why. It reuses the benchmark's proven pattern (the same open model, gemma4:31b, calling openCG's tools), not its code.

## What Changes

- **A sandbox route in the pipeline**, `POST /sandbox/chat`. It runs a short agent loop on the configured chat model (Ollama Cloud `gemma4:31b` by default). It offers the model the same tools the MCP server implements (today `retrieve_for_context` and `traverse_graph`) and runs them in-process **as the signed-in caller**, so entitlement, audit and token accounting are exactly what an MCP client gets. At most four tool calls per question, then a final turn with no tools. The answer cites fragments as `[F1]`, `[F2]`, and may abstain.
- **A streamed trace.** The route streams server-sent events: each model turn, the model's own reasoning text when the provider returns one, each tool call with its arguments and result, the context window as sent (system prompt, history, tool results) with token counts per block, the answer, its citations, and usage and cost. Nothing is invented after the fact: the sandbox shows what the model was given and what it returned, and labels the model's reasoning as its own unverified account.
- **A new admin UI page**, `/sandbox` ("Ask" in the sidebar's Explore group, shortcut `G A`): a chat column and an inspector with three tabs.
  - **Reasoning:** the steps in order (model turn, tool call, result, answer).
  - **Context window:** every block the model received, in order, with its token count and share of the budget.
  - **Sources:** each retrieved fragment with its title, source, URI, classification, score and tokens, marked cited or unused, linking to its entity page and to the retrieval's audit record at `/queries/<id>`.
  
  Clicking a citation in the answer highlights its fragment.
- **Guard rails.** A new `sandbox.chat` action (readers and admins by default, in OPA data). A per-principal hourly turn limit and one question in flight per principal. A 2,000-character question limit and six turns of history. A clear "not configured" state when no chat provider is set. The model's output is rendered as text, never HTML.
- **No transcript storage.** Conversations live only in the browser tab. Each retrieval writes its normal audit row, tagged with tool `sandbox`, and every question shares one correlation ID. Answer tokens are counted under a new stage, `sandbox_answer`.
- **One tool list.** The MCP server's tool definitions are exported to `packages/shared/mcp-tools.json`, which the pipeline reads, so the sandbox can't drift from what MCP clients see. A test fails on drift.

## Capabilities

### New Capabilities

- `answer-sandbox`: the sandbox route, its agent loop, its tools, the trace events, citations, limits, access and accounting.

### Modified Capabilities

- `admin-ui`: the `/sandbox` page, its inspector, navigation entry and coverage.
- `model-providers`: the pipeline's chat client gains multi-turn messages and tool calling, and returns the provider's reasoning text when there is one.

## Impact

- **Pipeline:** a new `sandbox/` package (route, loop, tools, events); `providers.py` `OllamaChat` gains a `turn()` method for messages and tools; `security.py` adds `("POST", "/sandbox/chat"): "sandbox.chat"`; the app builds a chat client from `providers.chat` when it is set.
- **Shared:** `packages/shared/mcp-tools.json` (generated from the MCP server's `TOOL_DEFINITIONS`); `SANDBOX_*` wire types in `packages/shared` and `opencg_shared/types.py`; a `SandboxCfg` in the config loader (`enabled`, `turns_per_hour`, `max_tool_calls`, `max_history_turns`, `max_question_chars`, `max_history_chars`).
- **Policy:** `sandbox.chat` in `infra/opa/data/opencg.json` and the demo data; OPA policy tests; a new revision.
- **Admin UI:** `src/app/sandbox/page.tsx`, a streaming route handler under `src/app/api/proxy/sandbox/`, about six new components with stories, and entries in `nav.ts`, `commands.ts` and `shortcuts.ts`.
- **Metrics:** stage `sandbox_answer` on `opencg_tokens_total`, a `opencg_sandbox_turns_total{outcome}` counter, and a panel on the retrieval dashboard.
- **Tests:** pipeline unit tests with a scripted fake chat client; the smoke chat stub learns a scripted tool call; a smoke check; an e2e spec run as `alice` and `bob`.
- **Docs:** `docs/ADMIN_UI.md` (the page), `docs/API.md` (the route and its events), `docs/OPERATIONS.md` (limits and cost), the README's admin UI line, and the "Admin UI pages" line in `AGENTS.md` and its three copies.
- **Dependencies:** none added.
- **Depends on:** `redesign-admin-ui` (PR #19) for the shell, page frame, palette and gates. It is approved but not merged and isn't on this branch's roadmap, so it isn't listed in `Depends on`; design D12 sets the order.
- **Neighbouring items:**
  - `add-comparison-demo` shows three arms side by side; the sandbox shows one arm in depth and its inspector can be reused there.
  - `add-graph-enriched-retrieval` and `add-answerability-check` change what retrieval returns; the sandbox shows their effect with no change here.
  - `add-usage-feedback` may add a thumbs-up on sandbox answers later; this change adds none.
