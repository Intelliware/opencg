## Context

See proposal.md for why. The state this design builds on:

- **Graph rows.** `opencg.concept` and `opencg.relationship_edge` each have a lifecycle (`candidate`, `confirmed`, `tombstoned`). Edges carry a type from the owner-defined vocabulary and evidence rows in `opencg.relationship_evidence`. Code concepts and code edges are confirmed automatically.
- **Entitlement (#25, `add-graph-entitlement`).** `concept_source` records each entity's contribution to a concept; contributions and evidence are *current* only while they match their entity's `content_hash` and `classification` (its D10). A concept is visible when one current source is entitled (D3), and is projected from entitled contributions only (D4). An edge is visible when both ends are visible and one current evidence entity is entitled (D5). Each request makes one `opencg.entitlement` decision through `graph/entitlement.py`, whose `entitle_graph(request, tool=…, concept_ids=…, edges=…)` accepts only the tools in `GRAPH_TOOLS` and whose `GraphView` answers per concept and per edge, not per entity; OPA failure gives the generic `503 policy_unavailable` body. Responses never carry a withheld count or flag. List reads use a bounded scan window (D7) and return `total` as the number of visible rows in that window. `GET /graph/concepts/{id}` answers a hidden or missing concept with `404 {"detail": "concept not found"}`; traversal answers with `404 {"detail": {"code": "concept_not_found", …}}` and only learns its returned nodes after its decision (`_run_traverse`: `entitle_graph`, then `reachable_ids` over visible edges).
- **Edge vocabulary.** `relationship_edge` joins concept to concept. `add-domain-ontology` (#27) adds `implemented_by` to that vocabulary, plus `concept_link` rows from a concept to a catalogue entity. `add-document-links` (#57) adds `document_link` rows between documents.
- **Libraries.** `networkx` 3.6.1 is already in `uv.lock` through `graphifyy`. It provides `louvain_communities(seed=…)` and `modularity`. Its Leiden entry point needs a separate backend.
- **Scheduling.** The ingestion service has no scheduler today; `add-connector-framework` (#46) proposes one for sources.
- **Schema delivery.** Init scripts run only on a new volume; `storage/schema.py REQUIRED` makes `/readyz` name a missing script. Open branches use `110_connector_state`, `115_audit_search`, `120_ossie_import`, `125_ingestion_runs` and `130_audit_partitions`, so this change uses `140_`.

## Goals / Non-Goals

**Goals:**

- Group confirmed concepts into communities, on a schedule and on demand, deterministically.
- Show each concept's community on the map, with a label and, when enabled, a summary.
- No community read reveals a concept, name, description, summary text or grouping that exists only because of a document the caller can't read.
- Keep community IDs stable across runs when the communities barely change.

**Non-Goals:**

- Using communities or summaries in `/retrieve` or MCP tools (`add-graph-enriched-retrieval` or a later item).
- Hierarchical communities (GraphRAG-style levels). One level, with oversized communities split.
- Communities over candidate edges, `concept_link` or `document_link` (D1).
- Owner edits to communities (rename, merge, pin). Owners shape the graph through concepts and edges.
- Per-tenant isolation (`add-multi-tenancy`); rows carry `tenant` like the rest of the graph.

## Decisions

### D1. Input: confirmed concepts and their confirmed, evidenced edges

The job reads concepts in state `confirmed` and edges in state `confirmed` whose ends are both such concepts and which have at least one current evidence row. The graph is undirected and unweighted: parallel edges of different types between the same pair count once. Concepts with no such edge get no community.

Only `relationship_edge` rows count. `concept_link` joins a concept to a catalogue entity or an external IRI (`add-domain-ontology` D9) and `document_link` joins two documents; neither is a concept-to-concept relation, and mixing node kinds would group documents with the concepts they mention.

Weighting by evidence count was rejected: it would let the volume of confidential evidence shape communities more than it already does, and the extractor's confidence is nearly always 1.0.

*Alternatives:* including candidates (thousands of unreviewed edges, mostly noise) would make communities churn with every ingest.

### D2. Algorithm: seeded Louvain, with oversized communities split

`networkx.community.louvain_communities(G, resolution=r, seed=s)` with `graph.communities.resolution` (default 1.0) and `seed` (default 42). Nodes are added in sorted concept-ID order so the result depends only on the graph. A community larger than `max_members` (default 500) is partitioned again on its own subgraph, repeatedly, while that shrinks it. Louvain can keep a dense piece (a clique) whole, so a piece that repartitioning doesn't shrink and that is still above the cap is cut deterministically: its members sorted by concept ID, in consecutive chunks of `max_members`. This always terminates. A chunk may be internally disconnected; reads split it into connected pieces anyway (D5). Communities smaller than `min_size` (default 3) are not stored.

The size cap bounds every read: a community read never loads more than `max_members` concepts and their edges.

*Alternatives:* Leiden gives better-connected communities but needs `igraph` and `leidenalg`, native packages the images don't carry, or a `networkx` backend. Label propagation is cheaper but unstable between runs. Apache AGE has no community algorithms. Louvain's known defect, an occasional internally disconnected community, doesn't matter here because reads split communities into connected pieces anyway (D5).

### D3. Where it runs and when

A new `opencg_ingestion.communities` package holds the job. Two triggers:

- the ingestion service's lifespan starts a loop that runs the job every `every_minutes` (default 360; 0 disables it), with the first run one interval after start-up;
- `python -m opencg_ingestion.cli detect-communities [--force]` runs it once and prints the run record.

The job takes `pg_try_advisory_lock` on a key derived from the tenant; if another run holds it, the trigger logs and returns. A run computes a fingerprint of its input (the sorted concept IDs and edge pairs from D1). If it equals the last successful run's fingerprint and `--force` isn't given, the run is recorded as `skipped`. Each run writes `opencg_community_runs_total{tenant,outcome}` (`succeeded`, `skipped`, `failed`) and observes `opencg_stage_latency_seconds{stage="graph_communities"}`.

The job runs on the event loop with one dedicated asyncpg connection acquired from the service's `CatalogStore` pool (or, for the CLI, one direct connection). That connection takes the session-level advisory lock, does every read and write, and releases the lock with `pg_advisory_unlock` in a `finally` before it goes back to the pool, so no lock is stranded on a pooled connection. Only the CPU-bound step, building the `networkx` graph and calling Louvain and the split, runs in a worker thread (`asyncio.to_thread`) over plain Python data; the thread never touches the pool, which is bound to the event loop. A failed run records its error and leaves the current assignments in place.

*Alternatives:* running in the pipeline puts batch work in the request path. Waiting for #46's scheduler couples this change to a larger one; Open question 2.

### D4. Storage and stable IDs

`140_graph_communities.sql` (idempotent):

```sql
CREATE TABLE IF NOT EXISTS opencg.community_run (
  run_id          UUID PRIMARY KEY,
  tenant          TEXT NOT NULL,
  status          TEXT NOT NULL CHECK (status IN ('running','succeeded','skipped','failed')),
  trigger         TEXT NOT NULL CHECK (trigger IN ('schedule','cli')),
  algorithm       TEXT NOT NULL,
  parameters      JSONB NOT NULL,
  fingerprint     TEXT,
  concept_count   INT, edge_count INT, community_count INT, modularity DOUBLE PRECISION,
  is_current      BOOLEAN NOT NULL DEFAULT false,
  error           TEXT,
  started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at     TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS community_run_current_ix
  ON opencg.community_run (tenant) WHERE is_current;

CREATE TABLE IF NOT EXISTS opencg.community (
  run_id       UUID NOT NULL REFERENCES opencg.community_run(run_id) ON DELETE CASCADE,
  community_id UUID NOT NULL,
  tenant       TEXT NOT NULL,
  size         INT NOT NULL,
  PRIMARY KEY (run_id, community_id)
);

CREATE TABLE IF NOT EXISTS opencg.community_member (
  run_id       UUID NOT NULL,
  community_id UUID NOT NULL,
  concept_id   UUID NOT NULL REFERENCES opencg.concept(concept_id) ON DELETE CASCADE,
  PRIMARY KEY (run_id, concept_id),
  FOREIGN KEY (run_id, community_id) REFERENCES opencg.community(run_id, community_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS community_member_community_ix ON opencg.community_member (run_id, community_id);
```

Summary tables are in D7. A successful run writes its communities, members and summaries, then in one transaction clears `is_current` on the previous run and sets it on the new one, so a run's summaries become current with its membership and never before or after it. Runs other than the current one and the one before it are deleted at the end of each successful run.

**Stable IDs.** Each new community is matched to the previous current run's communities by Jaccard overlap of their members. Pairs are taken greedily from the highest overlap; a pair at or above 0.5 reuses the old `community_id`, and each old ID is used at most once. Other communities get a new random UUID.

The run columns `concept_count`, `edge_count`, `community_count` and `modularity` are for operators (the CLI and logs). No route returns them (D6).

*Alternatives:* a `community_id` column on `concept` loses history and makes a run's swap a mass update. Deterministic IDs derived from members change on any membership change, so colours and links would churn.

### D5. Every read is the caller's connected view

All community reads go through `graph/communities.py`:

1. Collect the stored communities the route touches (for a concept, its one community; for the list, a fixed window of communities, D6; for traversal, see below).
2. Load their members, the confirmed edges between members and, when summaries are enabled, each community's summary sources.
3. Put every member concept, edge and summary source entity into one #25 entitlement decision, and apply #25's concept rule (D3) and edge rule (D5) to them.
4. For each stored community, take the subgraph of visible members and visible confirmed edges between them, and split it into connected components. Each component of at least two concepts is a *view community*. A visible member left alone has no community in this caller's view.

**Which decision.** The list route (`tool = "graph.communities"`) and the concept-community route (`graph.communities`) make one decision. Concept detail adds its one community's members, edges and summary sources to its existing `graph.concept` decision: the community is known from stored rows before the decision, and only the requested concept chooses it. Traversal can't do that, because it learns which nodes it returns only after #25's decision and `reachable_ids`; choosing communities before then would let hidden candidates steer which ones load. So traversal makes **two** decisions: #25's unchanged `graph.traverse` decision, which yields the returned nodes, then one `graph.communities` decision over the communities of those returned nodes (D11 bounds how many). Both decisions are under the same request; either failing gives #25's `503`.

`entitle_graph` gains what this needs: `"graph.communities"` in `GRAPH_TOOLS`; an `entity_ids` parameter, whose entity rows (`content_hash`, `classification` and the fields OPA reads) join the decision's candidates (built: `entitle_graph` already had `entity_ids` from add-domain-ontology, loading entity rows through `load_ontology_inputs` on the same request; that query gained `content_hash`, so no second loader was added); and two `GraphView` lookups, `entity_allowed(entity_id)` and `entity_revision(entity_id) -> (content_hash, classification) | None`, used by summary gating (D7).

A caller therefore never sees two concepts grouped unless a path of edges they can see joins them, inside the community. A hidden concept never appears as a member, and a hidden edge never joins two pieces.

Membership also reflects the current graph: a member since tombstoned or demoted, or an edge since demoted, drops out of the view at once, without waiting for the next run. A concept confirmed after the last run has no community until the next run.

**Residual signal.** Community *boundaries* are still computed from the whole graph, so where Louvain drew a line between two visible concepts can depend on hidden edges. A caller sees no hidden concept, text or grouping, only that two visibly linked concepts fell into different communities. This is accepted and documented in `docs/ARCHITECTURE.md`; Open question 4 offers the stricter alternative.

*Alternatives:* show a community only when the caller sees every member and edge. That leaks nothing, but on a mixed corpus most readers would see no communities. Computing communities per caller on each request (Louvain over the caller's visible graph) leaks nothing either, but needs an entitlement decision over the whole graph per request, which #25's D7 rules out. Storing communities per classification assumes the policy decides by classification alone, and OPA also sees `source` and `source_uri`.

### D6. View IDs, labels and routes

**View IDs.** A view community's ID is `uuid5(COMMUNITY_VIEW_NAMESPACE, "<community_id>|<sorted visible member IDs>")`. The stored `community_id` is a random UUID never returned by any route, so a caller can't tell that two view communities came from one stored community, and can't recover the stored ID. A caller entitled to everything sees one view community per connected stored community, with an ID that stays put while its membership does.

**Label.** The projected names (#25 D4) of up to three members with the highest degree inside the view community, ties broken by name, joined by " · ". It is built from the caller's projection, so it never contains a name only a hidden source used.

**Routes** (both `graph.read`, both with `ROUTE_ACTIONS` entries):

- `GET /graph/communities?limit=&offset=` scans the first `graph.communities.list_scan_communities` (default 20) stored communities of the current run in `community_id` order (a random UUID, unrelated to size or membership), and makes one decision over all their members. The window is a fixed number of stored communities, never a member budget, so one community's hidden members can't push another out of it. It builds the view communities of that window and sorts them by visible size, largest first, ties by view ID; the page is those from `offset` to `offset + limit`, and `has_more` is true when visible view communities remain in the window after the page, as in #25's D7. Stored size never decides order, presence or `has_more`, so hidden members can't show through them. It returns `{items: [{id, label, size, member_ids, summary}], has_more, run: {finished_at}}`. `size` counts visible members of that view community. `total` is left out. #25's lists return `total` as the visible rows in their window; here `has_more` is enough for paging, and leaving the count out keeps the route from describing the window at all.
- `GET /graph/concepts/{id}/community` returns the view community containing the concept, with `nodes` and `edges` projected as `GET /graph/traverse` projects them, plus `id`, `label` and `summary`. A hidden or missing concept gives `404 {"detail": "concept not found"}`, byte for byte what `GET /graph/concepts/{id}` gives; a visible concept with no view community gives `200` with `community: null`.
- `GET /graph/traverse` nodes and `GET /graph/concepts/{id}` gain `community_id` (the view ID, or null). Concept detail also gains `community: {id, label, size} | null`. The traverse response gains `communities: [{id, label, size}]`, one entry per view community that a returned node references, so the map's legend has each label and visible size without another request.

`run.finished_at` tells a caller only that a run happened. `run` is null before the first successful run.

### D7. Optional summaries, bound to their sources

With `graph.communities.summaries.enabled` (default false), the job summarises up to `max_per_run` (default 50) of the new run's communities, largest first, after it writes their members and before the swap (D4):

- **Prompt.** For each member, up to `max_members_in_prompt` (default 30, highest degree first): its owner-set name and description if any, else the name and description from its most recently seen current source; and, as `<name> <type> <name>` lines, only the community's edges whose two ends are both among those prompt members. The prompt asks for at most 80 words, using only the given facts.
- **Sources.** Every current `concept_source` entity of every prompt member, including a member whose name and description are owner-set, and every current evidence entity of every edge whose line is in the prompt, is recorded with its `content_hash` and `classification` at that moment. This is stricter than #25, where owner text reaches everyone who sees the concept: a summary also says which concepts belong together, so it is gated on the material that put each member in the graph. An edge line carries only names and a type, but it still states a relationship that exists only because of its evidence, so a caller who sees every member's name but not an edge's evidence must not get a summary of that edge.
- **Reuse.** When the previous current run has a summary for the same community ID with the same input fingerprint (the sorted member IDs, contribution rows and edge rows the prompt would use), its text and sources are copied into the new run's rows with no model call.

```sql
CREATE TABLE IF NOT EXISTS opencg.community_summary (
  run_id            UUID NOT NULL,
  community_id      UUID NOT NULL,
  tenant            TEXT NOT NULL,
  summary           TEXT NOT NULL,
  input_fingerprint TEXT NOT NULL,
  source_count      INT NOT NULL CHECK (source_count > 0),
  model             TEXT NOT NULL,
  provider          TEXT NOT NULL,
  prompt_version    TEXT NOT NULL,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (run_id, community_id),
  FOREIGN KEY (run_id, community_id) REFERENCES opencg.community(run_id, community_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS opencg.community_summary_source (
  run_id                UUID NOT NULL,
  community_id          UUID NOT NULL,
  entity_id             UUID NOT NULL REFERENCES opencg.entity(entity_id) ON DELETE CASCADE,
  entity_content_hash   TEXT NOT NULL,
  entity_classification TEXT NOT NULL,
  PRIMARY KEY (run_id, community_id, entity_id),
  FOREIGN KEY (run_id, community_id) REFERENCES opencg.community_summary(run_id, community_id) ON DELETE CASCADE
);
```

Summaries are keyed by run, so a summary only ever describes the membership it was written for: a reused community ID in a later run has no summary until that run writes or copies one, and a run over `max_per_run` leaves the rest without one.

The entity foreign key keeps `ON DELETE CASCADE` so deleting an entity is never blocked by a summary, and `source_count` (the count of distinct `entity_id` rows inserted into `community_summary_source`, deduplicated across concept contributions and edge evidence) makes that fail closed: a read whose loaded source row count does not equal `source_count` treats the summary as gone.

**Who sees it.** A summary is returned only when all of these hold: `summaries.enabled` is true; the summary belongs to the current run; the caller's view of the stored community is one view community holding **every** stored member (so a member since tombstoned or demoted hides the summary from everyone until the next run); the loaded source rows number `source_count`; every recorded source entity is entitled to the caller (`GraphView.entity_allowed`, in the same decision); and every one is current (`GraphView.entity_revision` equals the recorded hash and classification). Otherwise `summary` is null, with no flag. (Built: the read also requires the loaded member rows to number the stored `community.size`, so a concept deleted since the run, whose member row cascaded away, fails closed like a deleted source.)

Requiring the whole community, as well as every source, matters: a summary of a community whose hidden members the caller can't see would describe them.

**Accounting and failure.** Each call records `opencg_tokens_total` through `record_stage_tokens(stage="graph_community_summary", …)` and sets `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.request.model` and `opencg.community_id` on a `ingestion.community_summary` span. An error or empty answer is logged, counted as `opencg_community_summaries_total{outcome="error"}`, leaves no summary for that community in the new run, and the run carries on. Other outcomes are `generated`, `reused` and `skipped` (over budget). A summary failure never fails the run. The chat model is the one the text extractor uses.

*Alternatives:* summarising at read time for each caller's view is always safe but makes a chat call per request. Showing summaries when only the visible members' sources are entitled would still describe hidden members. `ON DELETE RESTRICT` on the entity key would also fail closed, but it would block entity deletes owned by other code.

### D8. The map

On the Map tab:

- Each node is filled with one of eight community colours, chosen by hashing its `community_id`; nodes with no community keep today's neutral fill. Candidate styling (amber, dashed) stays on top. The colours come from eight token pairs (fill and its label/border colour) in both themes; a vitest asserts each pair's WCAG contrast ratio in light and dark, since the admin UI has no automated contrast gate at this commit.
- A `CommunityLegend` beside the canvas lists the communities in view with their label and visible size, read from the traverse response's `communities` list (or, in the "Show community" view, from that response); choosing one highlights its nodes.
- The detail panel gains a "Community" section: the label, the visible size, the summary when present, and a "Show community" button. That button loads `GET /graph/concepts/{id}/community` and renders its nodes and edges on the map, with `?community=<concept id>` in the URL so the view can be shared.

The client reads the new routes through the existing graph proxy. The baseline requirement "Map detail panel content and navigation" says the panel needs no new route or wire-type change; this change modifies it to allow `community_id`, `community` and the Community section.

### D9. Configuration

A `graph.communities` block in `opencg.yaml`, under the `graph` block #25 introduces (`OPENCG__GRAPH__COMMUNITIES__*`): `enabled` (true), `every_minutes` (360), `resolution` (1.0), `seed` (42), `min_size` (3), `max_members` (500), `traverse_community_cap` (4), `list_scan_communities` (20), `summaries.enabled` (false), `summaries.max_per_run` (50), `summaries.max_members_in_prompt` (30). With `enabled` false, the schedule doesn't start, the CLI refuses with a clear message, and reads return no communities even when a run is stored: `GET /graph/communities` returns an empty `items` list with `run: null`, `GET /graph/concepts/{id}/community` returns `community: null` for a visible concept, `community_id` and `community` are null on traverse nodes and concept detail, traverse's `communities` is empty, and no summary is returned. Disabled reads still enforce visibility: `GET /graph/concepts/{id}/community` makes its decision over the concept, so a hidden or missing concept gives the same `404` and an OPA failure gives `503`.

### D10. Wire types

`packages/shared` and `packages/shared-py` gain `CommunitySummaryRef {id, label, size}`, `Community {id, label, size, member_ids, summary}`, `CommunityListResponse`, `ConceptCommunityResponse`, `community_id` on `ConceptListItem` (the type of `TraverseResponse.nodes`; list routes leave it null) and on `ConceptDetail`, `community: CommunitySummaryRef | null` on `ConceptDetail`, and `communities: list[CommunitySummaryRef]` on `TraverseResponse`.

### D11. Performance

A community read adds one indexed query for members and one for intra-community edges, and widens #25's single OPA call by the members of the distinct stored communities it touches, each at most `max_members`, plus their evidence entities. A concept read touches one community, so at most `max_members`. Traversal's second decision loads at most `graph.communities.traverse_community_cap` (default 4) stored communities, so at most 4 × 500 members. It picks them from the returned nodes only, by how many returned nodes each holds, ties by stored `community_id`, and loads each one whole whatever its stored size; nodes whose communities aren't picked get `community_id: null`, with no flag. Because the cap counts communities, not stored members, hidden members of one community can't push another out. The list route loads at most `list_scan_communities` × `max_members` (20 × 500) members; real communities are usually far smaller. `opencg_stage_latency_seconds{stage="graph_traverse"}` measures the change, including traversal's second decision.

On the demo corpus, detection should take seconds: Louvain on a few thousand nodes is well under a second, and most of the run is the two reads and the writes.

### D12. How this change is judged

It isn't a benchmark row. It is kept when all of these hold:

- the unit tests in tasks 2 to 6;
- `make smoke` and `make e2e` in `oidc` mode with the new per-role checks;
- on the three showcase packs, seeded with extraction on and the job run: `demo-reader` sees no community member, label or summary whose sources are all `confidential:*`; and in a fixture where two internal concepts are joined only through a confidential concept, the reader sees them in no shared community;
- the same input gives the same partition and the same IDs on two runs;
- p95 of `GET /graph/traverse?depth=2&limit=50` rises by no more than 50 ms over #25's result.

## Risks / Trade-offs

- **[Boundaries depend on hidden edges]** → D5's residual signal. No concept, text or grouping leaks; Open question 4 is the stricter option.
- **[Stale assignments between runs]** → reads drop tombstoned members and demoted edges at once; new concepts wait for the next run. The default interval is six hours, and the CLI runs it now.
- **[Summary cost]** → off by default, a per-run cap, and reuse when inputs are unchanged. Every call is token-accounted.
- **[Summaries hidden from most readers on mixed corpora]** → D7 requires every source to be entitled. Readers still get the label, which is built from their own view.
- **[Louvain resolution limit merges small topics]** → `resolution` is configurable; the size cap splits large communities.
- **[Merge conflicts with #35]** → both modify the map requirement; the additions here are a colour, a legend and a panel section.
- **[#25 not merged]** → this change can't be built before it. The roadmap item now depends on it.

## Migration Plan

1. Merge with `140_graph_communities.sql`; new volumes get it automatically.
2. Existing stacks: `make db-apply SQL=140_graph_communities.sql`, then `python -m opencg_ingestion.cli detect-communities` for a first run, or wait for the schedule.
3. Rollback: revert the images. The tables are unused by older code and can stay or be dropped.

## Open Questions

1. **Summaries in this change or a follow-up?** The roadmap Scope didn't mention them; the owner's brief did. This proposal includes them, off by default. Splitting them out would remove D7, the summary tables and two task phases.
2. **Own loop or #46's scheduler?** This change runs its own interval loop so it doesn't wait for `add-connector-framework`. Once #46 lands, the job could become a scheduled task there.
3. **Should declared document links count?** Communities use only concept-to-concept edges. `document_link` rows could join the concepts their documents contribute, but that mixes "documents cite each other" with "concepts relate". Default: no.
4. **Is the boundary signal acceptable?** The conservative alternative shows a community only to callers who see every member and edge. Default: the connected-view rule of D5, documented.
5. **Expose communities to agents?** An MCP tool or retrieval use is out of scope; `add-graph-enriched-retrieval` can decide whether summaries help the benchmark.
6. **Scope cuts from review round 2, accepted for strictness.** (a) Traversal shows communities for at most `traverse_community_cap` communities, not every returned node; a shared member budget was dropped because hidden members could evict visible nodes. (b) The list route shows only the first `list_scan_communities` stored communities; paging beyond that window would reveal how many stored communities exist. (c) A summary is hidden from everyone once any stored member is tombstoned or demoted, and is gated on the sources of owner-set members too, so summaries are rarer than #25's projection alone would allow. Each can be loosened later by its own proposal.
