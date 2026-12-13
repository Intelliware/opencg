Roadmap item: [`add-test-chat`](../../../ROADMAP.md#add-test-chat)

## Why

Roadmap item `add-test-chat` (Now band), added in this pull request at the owner's request (2026-12-13): "add the ability to view the benefits of openCG right in the tool". A new user should be able to open the admin UI, ask a question, and see what openCG does that a model alone can't: which sources it found and why, how the context window was put together, which parts of the knowledge graph were involved, and how the answer rests on all of it.

`add-answer-sandbox` (PR #29, being implemented) builds most of the engine: a pipeline route that runs the configured chat model with openCG's tools as the signed-in user, and a page that streams the tool calls, the context window and the cited sources. Three things the owner asked for are not in it:

- **A place of its own.** The owner wants a **Test** section in the sidebar with a **Chat** page, not an "Ask" link among the Explore pages.
- **The graph, shown as a graph.** The sandbox shows `traverse_graph` results only as raw tool output. Nothing shows the actual nodes and edges involved in an answer, or says honestly that retrieval doesn't use the graph yet (that is `add-graph-enriched-retrieval`).
- **The reasons for each choice.** The sandbox shows each fragment's single fused score. Nothing says why a fragment was chosen (found by meaning, by keywords, or both; kept within the token budget) or what retrieval considered and left out.

This sits in Now outside the benchmark programme: it neither blocks the programme nor waits for it. It is where the programme's results become visible in the product, and its Test section is the natural home for `add-comparison-demo` later.

## What Changes

- **A Test section with a Chat page.** The sidebar gains a **Test** group, after Operate, holding **Chat** at `/chat` (shortcut `G T`, palette entry "Ask a question"). The sandbox page moves there and is titled "Chat"; `/sandbox` redirects to `/chat`.
- **A Graph tab in the inspector.** For the selected answer it draws the nodes and edges involved, in three labelled roles:
  - **Used by the model:** concepts and edges returned by the model's own `traverse_graph` calls.
  - **Added by retrieval:** concepts retrieval brought in through the graph. Empty until `add-graph-enriched-retrieval` ships, and the tab says so.
  - **Linked to your sources:** concepts whose evidence is a fragment in the context, with the confirmed edges between them, shown for orientation and marked as not used to build the answer.
  
  It has a keyboard-reachable list of the same nodes, each with the reason it is shown and a link to it on `/graph`.
- **Selection reasons ("why").** Retrieval can explain its result to in-process callers: for each fragment, its rank and score by meaning and by keywords, its fused score, its rerank score when rerank is on, and the budget it fits in; for the request, a funnel of candidates through each stage. The sandbox adds this to its trace. The page shows one plain sentence per source ("2nd by meaning, 1st by keywords; kept within the budget") and a "How this context was built" funnel above the context window. The model never sees the explanation, and no model writes it.
- **Nothing reveals hidden rows.** Every count and rank shown is computed over what the caller may read; graph nodes go through the same entitlement as `/graph`. Only admins see how many candidates entitlement removed.
- **No extra model calls.** The explanation comes from data retrieval already computes, and the graph view from one bounded, entitled query per tool call.

## Capabilities

### New Capabilities

None. The trace additions extend `answer-sandbox`, which `add-answer-sandbox` introduces.

### Modified Capabilities

- `answer-sandbox`: retrieval explanations in the trace, and a `graph_context` event.
- `retrieval-pipeline`: an explanation of the result for in-process callers, never returned to MCP clients or put in the model's context.
- `admin-ui`: the Test section and Chat page, the Graph tab, and the selection reasons.

## Impact

- **Pipeline:** retrieval records each candidate's leg ranks and scores during fusion and returns an explanation when an in-process caller asks; the sandbox's tool runner asks for it, strips it from the model's view and emits it; a graph-context builder reads concepts and edges for the fragments' entities through `graph/entitlement.py`. No new HTTP route, so no new `ROUTE_ACTIONS` entry.
- **Shared:** `SANDBOX_*` wire types gain `RetrievalExplanation` and `GraphContext` (TypeScript and Python).
- **Admin UI:** `src/app/chat/` (moved from `src/app/sandbox/`), a `/sandbox` redirect, `nav.ts`, `commands.ts` and shortcut entries; new components `ContextGraph`, `ContextFunnel` and `SelectionReason`, each with a story; the Sources and Context window tabs gain the reasons and the funnel.
- **Tests:** pipeline unit tests that the explanation matches the final order and hides nothing; smoke checks for the new trace fields; e2e as `alice` (admin) and `bob` (reader).
- **Docs:** `docs/ADMIN_UI.md` (the Chat page and how to read it), `docs/API.md` (the trace additions), the README's admin UI line, and the "Admin UI pages" line in `AGENTS.md` and its three copies.
- **Dependencies:** none added; the graph view reuses `react-force-graph-2d`, which `/graph` already uses.
- **Depends on:** `add-answer-sandbox` (PR #29), whose route, trace and page this extends, and `redesign-admin-ui` for the shell and page frame. `add-answer-sandbox` isn't on this branch's roadmap yet (PR #29 adds it), so `Depends on` names `redesign-admin-ui` only; design D8 sets the order.
- **Neighbouring items:** `add-graph-enriched-retrieval` fills the "Added by retrieval" role with no change here; `add-answerability-check`'s coverage signal can join the funnel when it ships; `add-comparison-demo` can live in the Test section.
