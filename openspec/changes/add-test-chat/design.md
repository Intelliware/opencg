## Context

`add-answer-sandbox` (PR #29) is being implemented on its own branch: a `POST /sandbox/chat` route that runs the chat model with the MCP server's tools in-process as the caller, streams a trace of server-sent events (`start`, `model_turn`, `tool_call`, `tool_result`, `context`, `answer`, `usage`, `error`), and a `/sandbox` page titled "Ask" with a chat column and an inspector (Reasoning, Context window, Sources). This change extends that route, trace and page. It doesn't replace the loop or add a second one.

What the pipeline has to work with:

- Retrieval runs a dense leg and a keyword leg, fuses them with reciprocal rank fusion (`util.reciprocal_rank_fusion`), applies entitlement before the top-k cut with backfill, leaves out superseded versions, optionally reranks and compresses, and assembles within the token budget. Each `ContextFragment` carries one `score`, the fused or reranked one. The leg ranks exist during fusion and are then dropped.
- The knowledge graph links concepts to the entities they were extracted from (evidence). `graph/entitlement.py` projects concepts and edges for a caller from that evidence, so `/graph` never shows a reader a concept whose only evidence they can't read.
- Retrieval does not use the graph yet; `add-graph-enriched-retrieval` will add one hop of confirmed graph context.
- The admin UI's `/graph` page draws the graph with `react-force-graph-2d`. `nav.ts` is the one list of sidebar pages, which the shortcut map and the command palette read.

## Goals / Non-Goals

**Goals:**

- Put the sandbox where the owner asked: a Test section, a page called Chat.
- Show the graph involved in an answer as a graph, without overstating its role.
- Explain each selection from data the pipeline computed, never from a model's account.

**Non-Goals:**

- Changing what retrieval returns or how it ranks. The explanation observes; it never alters.
- Graph-enriched retrieval itself (`add-graph-enriched-retrieval`).
- A second model explaining the first, or a summary of "why" that nothing computed.
- Storing conversations (the sandbox stores none; nor does this).
- Side-by-side arm comparison (`add-comparison-demo`).

## Decisions

### D1. A follow-up to the sandbox, not a rewrite of it

This change extends `add-answer-sandbox` after it merges. Folding the owner's three asks into PR #29 was considered: it would avoid one rename, but #29 is being implemented right now, and changing its spec under that work risks both. The rename costs one redirect (D2).

### D2. The Test section and the Chat page

The sidebar gains a **Test** group after Operate with one link, **Chat**, at `/chat`. The page keeps the sandbox's layout and gets the title "Chat". `/sandbox` answers with a permanent redirect to `/chat`, so links from the sandbox era keep working. The shortcut is `G T` (T for Test; `G C` is Connect). The palette entry stays "Ask a question", now pointing at `/chat`. The pipeline route keeps its name, `POST /sandbox/chat`; only the page moves.

Test is a group rather than a single link so `add-comparison-demo`'s side-by-side view can join it later. Placing it last keeps the everyday Explore and Operate pages where people already find them.

Alternative: Chat inside Explore, as the sandbox planned. Rejected because the owner asked for a separate Test section, and it marks the page as a place to try openCG rather than to browse the catalogue.

### D3. How the graph is used, stated honestly

The Graph tab shows three roles, and never blurs them:

1. **Used by the model:** the concepts and edges in the results of the model's own `traverse_graph` calls. This is the only way the graph reaches an answer today.
2. **Added by retrieval:** concepts retrieval brings in through the graph. Retrieval adds none today, so the role is empty and the tab says so. `add-graph-enriched-retrieval` fills it by reporting the concepts it adds, with no change to this page.
3. **Linked to your sources:** concepts whose evidence is the entity of a fragment in the context, with the confirmed edges between them. They show what the graph knows about the sources, labelled "not used to build this answer".

The pipeline builds this as a `graph_context` event after each tool call. After a retrieval it queries concepts by evidence entity for the returned fragments; after a traversal it takes the result's nodes and edges. Both go through `graph/entitlement.py` for the caller, so the view matches what the caller would see on `/graph`. The event is cumulative for the question and capped at 40 nodes and 80 edges, ordered used, then retrieval, then linked, with a count of what was left out.

Alternatives considered:

- The browser fetches each fragment's concepts from `/graph`. No route filters concepts by evidence entity, and it would be one call per fragment.
- A new public route such as `GET /graph/evidence`. It would need an OPA action, a `ROUTE_ACTIONS` entry and its own tests, for a view only the sandbox needs. It can be added later if another page wants it.

### D4. Drawing the graph

The Graph tab draws the event with `react-force-graph-2d`, already a dependency through `/graph`, in a small `ContextGraph` component. Node colour comes from the design tokens by role, with a legend; the pattern also differs by role so colour isn't the only cue. Beside it, a list of the same nodes grouped by role is the keyboard and screen-reader path. Each item gives the reason ("The model asked for neighbours of Fee schedule, depth 1"; "Supported by F2 and F5") and links to `/graph?concept=<id>`. Selecting a node highlights its fragments in Sources, and selecting a fragment highlights its nodes.

### D5. Selection reasons come from retrieval

Retrieval gains an explanation that only in-process callers can request: a keyword argument on the retrieval function, not a field of `RetrievalRequest`. The sandbox's tool runner asks for it, removes it from what the model sees and puts it in the trace. `POST /retrieve` and the MCP tool are unchanged.

The leg ranks and scores are recorded while fusion runs, so the explanation describes the ranking that actually happened. For each fragment it gives:

- dense rank and similarity, or "not found by meaning";
- keyword rank and score, or "no keyword match";
- fused score and final rank;
- rerank score when rerank is on;
- the supersession note when a newer version replaced an older one;
- tokens counted against the budget.

For the request it gives a funnel: candidates per leg, after fusion, removed as superseded, cut for budget (with titles), and returned. It also gives the entitlement step's count, for admins only (D6). `add-answerability-check`'s coverage signal can join the funnel when it ships.

The page turns each fragment's explanation into one sentence, such as "2nd by meaning (0.81), 1st by keywords; kept within the budget", with the numbers on demand. A row of stages titled "How this context was built" heads the Context window tab. These are labelled "Computed by openCG", separate from the model's own reasoning text, which the sandbox already shows only when the provider returns it.

Alternatives considered:

- Ask the model why it chose each source. Rejected: the model didn't choose the sources, retrieval did, and a model-written reason is unverified (sandbox D7).
- Put the leg scores on every `ContextFragment`. Rejected: it widens the public contract and the model's context for every MCP client.

### D6. Explanations follow "Entitled reads reveal nothing about hidden rows"

Ranks and counts are computed over the candidates the caller may read: a hidden chunk at dense rank 1 makes the first visible hit rank 1, not 2, and leg counts exclude hidden candidates. The funnel's entitlement step, the number of candidates removed because the caller can't read them, appears only when the caller is allowed `audit.read`. Today that means admins, who can already read audit rows. Budget-cut titles are safe to show because entitlement runs before the cut, so every cut candidate is one the caller may read. This also answers the sandbox's open question about dropped candidates, for budget cuts.

### D7. Cost

No extra model calls. The explanation reuses ranks retrieval already computes. The graph context adds one entitled query per tool call, bounded by the fragment count and the node cap. No new metric family: the work is inside the sandbox turn, which the sandbox already counts.

### D8. Order of work

Implementation starts after `add-answer-sandbox` merges into `development`. The pipeline phases (explanation, graph context) can start once its route exists; the page phases need its page. Archiving waits until `add-answer-sandbox` and `redesign-admin-ui` are archived. Then this change's "Test section with the Chat page" becomes MODIFIED deltas of the sandbox's "Sandbox page" and the redesign's sidebar requirement, as `add-mcp-connect-page` did for its navigation entry.

### D9. How this change is judged

The page is accepted when a new user can ask a demo question and, without help, say which sources were used and why, and which graph concepts were involved and in which role. Concretely: e2e as `alice` and `bob` on the demo packs, the reader leak checks, and the owner's walkthrough of the page in both themes and at phone width.

## Risks / Trade-offs

- [A reader takes "linked" nodes for nodes the answer used] → separate colour and pattern, a legend, the "not used to build this answer" label, and an explicit empty "Added by retrieval" section.
- [The explanation drifts from the real ranking] → recorded inside fusion, not recomputed, with a unit test that its final ranks equal the result order with and without explaining.
- [Counts or ranks leak hidden rows] → computed over entitled candidates only (D6), with reader tests modelled on the existing hidden-rows tests.
- [Large graph neighbourhoods] → the 40-node and 80-edge cap, used nodes first, and "N more" with a link to `/graph`.
- [PR #29 changes its trace or page before merging] → this change only adds to its events and page; tasks re-check its final event names before starting.
- [The rename breaks bookmarks or docs] → the `/sandbox` redirect, and docs updated in the same pull request.

## Migration Plan

No data migration. The `/sandbox` redirect covers old links. Rolling back removes the Test group and the redirect and leaves the sandbox working at `/sandbox`.
