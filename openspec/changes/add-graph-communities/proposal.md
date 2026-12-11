## Why

Roadmap item `add-graph-communities` (Next band; from `add-foundation` task 7.5). The knowledge graph is a flat set of concepts and relationships. A reviewer on `/graph` can walk one concept's neighbourhood at a time, but can't see which concepts form a topic, which topics a corpus covers, or where a concept sits among them. The baseline spec defers clustering outright ("Concept clustering for review": the system SHALL NOT compute or expose concept clusters).

The roadmap item asks for a scheduled community-detection job over confirmed edges, with stored assignments shown in the graph map. The item's Problem also names summarising, and the owner's brief for this proposal asks for community summaries. This change therefore adds optional model-written summaries, off by default, and widens the item's Scope in the same pull request (see "Scope change" below).

The hard constraint is entitlement. `add-graph-entitlement` (draft PR #25) makes every `/graph` read a projection of the caller's entitled contributions: a concept, edge, name or description that exists only because of a document the caller can't read never reaches them. A community is derived from the whole graph, so a naive read would leak in three ways: its member list (hidden concepts), its label or summary (hidden names and text), and its grouping (two visible concepts grouped only because a confidential document links them). This change closes all three.

This item is outside the Now band's benchmark programme. It changes no retrieval result, so it isn't a benchmark row; it is judged by its tests, its leak checks and the job's run time (design D12). It sits in Next because the roadmap's Next band is queued for execution after Now, and nothing in Now depends on it or is pre-empted by it.

## What Changes

- **A community-detection job.** A new job in the ingestion service builds an undirected graph from confirmed, non-tombstoned concepts and the confirmed edges between them that still have current evidence (#25's revision binding). It runs Louvain modularity optimisation (`networkx`, already in the lock file through `graphifyy`) with a fixed seed, so the same graph always gives the same partition. Communities above a size cap are split again, so every community stays small enough to read in one request.
- **Scheduled and on demand.** The ingestion service runs the job every `graph.communities.every_minutes` (default 360; 0 turns the schedule off), and a new `detect-communities` CLI subcommand runs it once. A Postgres advisory lock keeps one run per tenant at a time. A run whose input graph is unchanged since the last successful run records itself as `skipped` and changes nothing.
- **Stored assignments with stable IDs.** New tables (`infra/postgres/init/140_graph_communities.sql`) hold runs, communities and memberships. A new run reuses a previous community's ID when the two overlap enough, so colours and links stay put between runs. The current run is swapped in atomically; older runs are pruned.
- **Reads projected per caller.** Two new routes, `GET /graph/communities` and `GET /graph/concepts/{id}/community` (action `graph.read`), and a `community_id` on traversal nodes and concept detail. Every read goes through #25's single entitlement decision. The caller sees only visible members joined by visible edges: a stored community splits into the connected pieces of the caller's view, and a visible concept with no visible link to its community shows no community. View IDs are derived so a caller can't tell that two pieces came from one stored community. The label is built from the caller's projected names, and nothing says that members were withheld.
- **Optional summaries, off by default.** With `graph.communities.summaries.enabled`, the job asks the chat model for a short summary of each changed community, within a per-run budget. Each summary records every entity whose text went into its prompt, bound to that entity's revision. A caller sees a summary only when their view is the whole community and every recorded entity is current and entitled to them; otherwise `summary` is null. Summary calls are token-accounted (`stage="graph_community_summary"`) and best-effort: an error is logged and counted, and the run carries on.
- **Communities on the map.** The admin UI's Map colours each node by its community, adds a legend for the communities in view (label and visible size), and lets the detail panel show the selected concept's community and its summary when one is visible. A "Show community" control renders the whole community on the map.
- **Run status without totals.** `GET /graph/communities` reports when the last run finished, never graph-wide counts, because a count of communities or members would reveal how much of the graph is hidden.

### Scope change

The roadmap item gains "with optional, entitlement-safe model summaries" in its Scope, and its `Depends on` becomes `add-graph-entitlement`, because every read is built on that change's projection. Summaries ship off by default; design Open question 1 asks whether to split them into a follow-up instead.

## Capabilities

### New Capabilities

None. Communities extend the existing knowledge graph.

### Modified Capabilities

- `knowledge-graph`: the deferred "Concept clustering for review" requirement is replaced by community detection, stable community IDs, run records, entitlement-projected community reads, labels, optional summaries, their token accounting and best-effort behaviour, and `/readyz` coverage of the new schema.
- `ingestion`: the scheduled community job and the `detect-communities` subcommand.
- `admin-ui`: community colouring, a legend, community details in the map's detail panel, and the "Show community" view. "Interactive graph exploration view" is modified to allow the map to read community fields, and "Map detail panel content and navigation" is modified to allow `community_id`, `community` and the Community section.

## Impact

- **Database:** new `infra/postgres/init/140_graph_communities.sql` adds `opencg.community_run`, `opencg.community`, `opencg.community_member`, `opencg.community_summary` and `opencg.community_summary_source`. It is idempotent and runs after #25's `085_concept_source.sql`. Existing stacks apply it with `make db-apply SQL=140_graph_communities.sql`; `/readyz` names it until they do.
- **Ingestion:** new `communities/` module (graph build, Louvain wrapper, ID matching, summaries, the job), `server.py` (the schedule in the lifespan), `cli.py` (`detect-communities`), and `networkx` as a direct dependency (`>=3.4,<4`; 3.6.1 is already locked).
- **Pipeline:** new `graph/communities.py` (projection and view IDs) and `graph/community_routes.py`; `graph/routes.py` (traverse and concept detail gain `community_id`), `graph/entitlement.py` (community members in the one decision), `security.py` (`ROUTE_ACTIONS`), `storage/schema.py`.
- **Shared:** wire types in `packages/shared` and `packages/shared-py`, the `graph.communities` config block, and two counters in `metrics.py`: `opencg_community_runs_total{tenant,outcome}` and `opencg_community_summaries_total{tenant,outcome}`.
- **Admin UI:** `GraphExplorer.tsx` and `graph-model.ts` (colour and legend), a new `CommunityLegend` component with stories, and the detail panel; the existing graph proxy carries the new routes.
- **OPA:** `infra/opa/` route-action entries for the two routes, then `make opa-revision && make opa-test`. No change to the entitlement policy or data.
- **Cost:** detection makes no model call. Summaries, when enabled, make at most `summaries.max_per_run` chat calls per run (default 50) and reuse a summary whose community and inputs haven't changed.
- **Docs:** `docs/API.md`, `docs/ARCHITECTURE.md`, `docs/OPERATIONS.md` (schedule, CLI, migration, summaries), `CHANGELOG.md`.
- **No change** to `/retrieve`, the MCP tool surface, the extractors or the entitlement policy.
- **Neighbouring changes:**
  - `add-graph-entitlement` (#25): a hard dependency. This change reuses its helper, its current-source rule and its projected names, and adds `tool="graph.communities"` to its one decision.
  - `add-domain-ontology` (#27) and `add-document-links` (#57): communities use only concept-to-concept `relationship_edge` rows, including #27's `implemented_by`. #27's `concept_link` (concept to entity) and #57's `document_link` (document to document) join different kinds of node and are left out (design D1, Open question 3).
  - `redesign-admin-graph-and-vectors` (#35) also modifies "Interactive graph exploration view" and the map's detail panel. Whichever merges second carries both deltas; this change's map additions are self-contained (a node colour, a legend, a panel section) so they fit either layout.
  - `add-connector-framework` (#46) adds a scheduler for ingestion sources. This change uses a small loop of its own so it doesn't depend on #46; moving onto that scheduler later is Open question 2.
  - `add-graph-enriched-retrieval` could later use summaries as context. That is not part of this change.
