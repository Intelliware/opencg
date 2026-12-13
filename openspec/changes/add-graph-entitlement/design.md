## Context

See proposal.md for why. The current state that shapes the approach:

- **Concepts.** `opencg.concept` has one `source_entity_id`, the entity the concept was first seen in. The text writer's upsert sets `description = COALESCE(new, old)` and unions `aliases`, so later chunks overwrite the description and add aliases with no record of which chunk wrote them. The code writer does the same with `symbol_id` and `symbol_kind`, and auto-confirms every code concept. Relation-only endpoints (`_ensure_concept`) and code-graph external targets also set `source_entity_id`.
- **Edges.** `opencg.relationship_evidence` has one row per supporting chunk per extraction. Rows are only ever appended, so a re-extracted chunk adds a second row. `relationship_edge.confidence` is the highest confidence any chunk gave. No route creates an edge without evidence; patch and merge move evidence rows with the edge.
- **Catalogue upserts.** `CatalogStore.insert_entity` upserts on `(tenant, source, source_uri)`, so a re-ingested chunk keeps its entity ID while `body`, `content_hash`, `classification` and `source_revision` are overwritten in place. Extraction runs afterwards and may fail or yield nothing. Concepts and evidence written for the old content stay attached to the same ID.
- **Re-extraction.** `re-extract` skips a chunk whose latest evidence row has the current extractor version. A chunk that yielded concepts but no edges has no evidence, and a chunk extracted once is never revisited.
- **Entity entitlement.** `admin_routes._allowed_ids` sends every candidate entity to `opencg.entitlement` in one OPA call with `{entity_id, classification, source, source_uri}` and the caller's principal. On failure it raises `503 policy_unavailable` with the exception text as the message, and that text can name an entity ID (`OPA gave no decision for candidate <id>`). Admins get no bypass: the default data gives `admin` the same classifications as `reader`, and `confidential:<domain>` needs the `<domain>` role.
- **Traversal.** `storage/graph.py traverse` checks that the start exists, then validates `types`, then asks Apache AGE for up to `limit × 10` reachable peers, hydrates them, loads the edges among them and computes the reachable set in Python (`_reachable_ids`).
- **Lists and writes.** `GET /entities` filters each page after the SQL query and subtracts that page's hidden rows from `total`. The admin UI's graph page doesn't show `total` for concepts or edges. Concept and edge transitions, patch and merge return the raw stored row.
- **Callers.** The admin UI's graph pages and the MCP `traverse_graph` tool both forward the caller's own token, so filtering in the pipeline covers both. The admin UI's `listGraphConcepts` and `getGraphConcept` turn any non-2xx response into an empty list or `null`.
- **Schema delivery.** `infra/postgres/init/*` runs only on a new volume. `storage/schema.py REQUIRED` makes `/readyz` name a missing script, which operators apply with `make db-apply SQL=…`. `080_` is taken by `improve-retrieval-basics` and `100_` by `add-domain-ontology`.

## Goals / Non-Goals

**Goals:**

- No `/graph` response, read or write, returns a concept name, description, alias, symbol, edge, confidence or entity ID that exists only because of an entity the caller isn't entitled to.
- No contribution survives a change to its entity's content or classification.
- Responses, counts and error bodies don't let a caller tell a hidden item from a missing one.
- One OPA call per request, through the existing `opencg.entitlement` package and data.

**Non-Goals:**

- Hiding vocabulary. Relationship types are owner-defined and not derived from content.
- Hiding the AGE projection or `graph_audit_log` from database users.
- Hiding `created_at`, `updated_at` and `state` on visible items. They say that something changed, not what.
- Removing tombstoned material from the graph. That is a freshness question; this change only decides who may see it.
- Explicit publication of a concept to callers without an entitled source (D3).
- Per-tenant isolation (`add-multi-tenancy`).
- Exact `total` counts for every caller (D7).

## Decisions

### D1. Record every contribution in `opencg.concept_source`

```sql
CREATE TABLE IF NOT EXISTS opencg.concept_source (
  tenant                TEXT NOT NULL,
  concept_id            UUID NOT NULL REFERENCES opencg.concept(concept_id) ON DELETE CASCADE,
  entity_id             UUID NOT NULL REFERENCES opencg.entity(entity_id),
  name                  TEXT,
  description           TEXT,
  aliases               TEXT[] NOT NULL DEFAULT '{}',
  symbol_id             TEXT,
  symbol_kind           TEXT,
  extractor_version     TEXT,
  entity_content_hash   TEXT,
  entity_classification TEXT,
  first_seen_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (concept_id, entity_id)
);
CREATE INDEX IF NOT EXISTS concept_source_entity_ix ON opencg.concept_source (entity_id);
```

Each row is one entity's contribution: the surface name it used, its description, aliases and code symbol, and the entity revision it was extracted from (D10).

A writer replaces an entity's whole contribution in one transaction. The text writer deletes the chunk's `concept_source` and `relationship_evidence` rows, then inserts a row per concept the chunk yields (relation-only endpoints get a name but no description) and its evidence rows. The code writer does the same for the file entity, with symbol concepts and external targets. A concept the entity no longer yields therefore loses that source, and re-extraction no longer duplicates evidence.

Each writer also upserts `opencg.entity_graph_state (entity_id, content_hash, classification, writer, extractor_version, recorded_at)` in the same transaction, including when extraction yields nothing. A failed extraction writes nothing. D11 uses this table to find entities that still need extraction.

A merge moves the merged concepts' rows onto the target. When the target already has a row for the same entity, the rows combine: aliases are unioned and the most recent description is kept.

The writers keep updating `concept.description`, `aliases`, `symbol_id` and `symbol_kind` as today, but no `/graph` route returns them any more (D4).

*Alternatives:* deriving sources from `source_entity_id` plus edge evidence alone misses concepts a chunk mentions without an edge, and can't attribute descriptions. `add-domain-ontology`'s `graph_provenance` table records activities as append-only history; a read needs the current contribution of each source, and waiting for it puts this change behind the one that depends on it.

### D2. One entitlement decision per request, over entities

A new `graph/entitlement.py` helper, used by every `/graph` route that returns a concept or edge:

1. Collect the candidate concepts and edges the route would return before filtering.
2. Load their `concept_source` rows and evidence rows in one query each.
3. Load those entities' `classification`, `content_hash`, `source`, `source_uri` and `tombstoned_at`.
4. Send the entities to `opencg.entitlement` in one call, with `request.tool` set to `graph.concepts`, `graph.concept`, `graph.edges`, `graph.traverse` or `graph.write`.
5. Apply D3 to D5 and return projected rows.

The helper shares `_allowed_ids`'s OPA call, moved to a common module, so the input shape and fail-closed behaviour match the entity routes. No Rego or data changes, so `make opa-revision` is not needed. Decisions are not cached across requests.

When OPA fails or leaves a candidate undecided, the response is `503` with `{"code": "policy_unavailable", "message": "access policy unavailable"}`. The exception text goes to the log and the span, never to the body, because it can name an entity the caller may not see. The shared module gives the entity routes the same generic body.

*Alternative:* a new `opencg.graph` package that decides on concepts. It would duplicate the classification rules, and operators would have two places to change them.

### D3. A concept is visible when one current source is entitled

A source is *current* when its row matches its entity's current revision (D10). A concept is visible when at least one current source is entitled. Tombstoned entities are judged by their classification like any other: tombstoning neither hides a source from a caller entitled to it nor shows it to anyone else.

Confirmation never grants visibility. Code concepts are confirmed automatically, so "confirmed" says nothing about who may see a name. A concept with no current source, whether every contribution was invalidated or none was ever recorded, is hidden from every caller.

*Alternatives:* treating a confirmed concept with no live source as public (the first draft of this design) turns tombstoning a confidential file into publication of its symbol names. An explicit `published` flag that owners set would be safe, but no current caller needs it; `add-ontology-admin-ui` can propose one. Visible only when every source is entitled hides "Payments API" from all readers the moment one confidential runbook mentions it, which makes the graph useless for mixed corpora.

### D4. Every view is built from the caller's entitled contributions

There is no "as stored" view. For every caller, a visible concept is projected from its current entitled sources and owner-set fields:

- `name`: `owner_name` if set; else the stored name when an entitled source's name has the concept's `dedupe_key`; else the name of the most recently seen entitled source that has one. A concept with no such name is hidden.
- `description`: `owner_description` if set, else the description of the most recently seen entitled source that has one, else null.
- `aliases`: `owner_aliases` plus the aliases of entitled sources.
- `symbol_id`, `symbol_kind`: from the most recently seen entitled source that has one, else null.
- `source_entity_id`: shown only if that entity is an entitled current source, else null.
- `extractor_version`: from the most recently seen entitled source.

A caller entitled to every source sees every current contribution, which equals today's stored values except for text written by content that has since changed. Merged columns are never returned, so text from an invalidated or unattributed contribution reaches nobody.

The name rule closes two gaps. A merge keeps the target's name, so without it a public reader of a merged concept would see a name only a confidential document used. With it, that reader sees the name their own source used.

The response carries no withheld count or flag. A count of withheld sources tells a reader that confidential material mentions a concept, which can itself be sensitive (a codename, a counterparty). `add-domain-ontology`'s design D11 counts withheld lineage rows; it must drop that count when it rebases onto this change, and #20's pull request will say so.

`PATCH /graph/concepts/{id}` writes `owner_name`, `owner_description` and `owner_aliases` as well as the stored columns. Owner-set text is a deliberate act and reaches everyone who can see the concept.

*Alternatives:* a full view of the stored columns for callers entitled to every source, with a per-concept `sources_verified` flag to withhold it from legacy concepts. That keeps legacy text for some callers, but every later invalidation would have to clear the flag too, and a stale contribution would still be visible until it did. Hiding description and aliases entirely in a partial view is simpler, but readers lose the public description of every widely mentioned concept.

### D5. Edges follow their concepts and their evidence

An edge is visible when both concepts are visible (D3) and at least one current evidence row's entity is entitled. An edge with no current evidence is hidden from everyone: no route creates one, and evidence only disappears through invalidation (D10).

A visible edge is projected the same way as a concept. `evidence_entity_ids` lists entitled current evidence entities, `confidence` is the highest confidence among those rows, and `extractor_version` comes from the most recent of them. This applies to `GET /graph/edges`, the neighbour lists in `GET /graph/concepts/{id}` (whose peers are projected as in D4, including `peer_aliases` and the peer's symbol), traversal edges, and write responses.

### D6. Traversal walks only what the caller can see

The route validates `types` against the vocabulary first, for every caller, so an unknown type gives `400` whether or not the start exists or is visible. It then loads the start and applies D3; a hidden start gives the same `404` body as a missing one, `{"code": "concept_not_found", "concept_id": <id>}`.

The AGE query and hydration stay as they are. Before `_reachable_ids`, the helper drops hidden concepts and hidden edges, and reachability is computed from the start over visible edges only. A hidden concept therefore never joins two visible ones. Nodes are projected as in D4 and edges as in D5.

Filtering happens after the AGE candidate cap, so a caller with little access may get fewer than `limit` nodes even when more visible ones exist further out. That is today's behaviour for any dense graph, now more likely; the e2e and smoke fixtures are far below the cap.

### D7. Lists page over visible rows in a bounded window

`GET /graph/concepts` and `GET /graph/edges` read up to `graph.list_scan_limit` matching rows (default 1,000, `OPENCG__GRAPH__LIST_SCAN_LIMIT`) in list order, starting from the first, and make one entitlement decision over them. The page is the visible rows from `offset` to `offset + limit`. The response gains `has_more`, true when visible rows remain in the window after the page. `total` counts visible rows in the window.

Every count therefore comes from rows the caller may see. The response never says whether the window was cut short, because that would reveal that hidden rows matched. A caller who can see more than the window holds can't page past it and should narrow the search; for a fully entitled caller `total` is at most the scan limit.

The admin UI's graph page shows neither `total` nor pages for these lists, so it needs no change for this. `docs/API.md` describes `total` and `has_more`.

*Alternatives:* subtracting the current page's hidden rows from `total`, as `GET /entities` does, leaves hidden matches on other pages in the count, so `?search=<codename>` reveals whether confidential concepts exist. An exact count over every match costs one OPA call over the whole graph per request. Dropping `total` for filtered callers needs a way to know who is filtered, which is itself a decision over every match. `GET /entities` has the same overcount; `add-ontology-admin-ui` or a follow-up can apply this pattern there.

### D8. Writes on hidden items look like missing items

Every `graph.write` route validates its body and any vocabulary names first, then loads its targets through the helper. A hidden target gets exactly the response a missing one gets for the same request: status and body. The route changes nothing and writes no `graph_audit_log` row.

- `POST /graph/concepts/merge` needs `into_id` and every `from_ids` entry to be visible. A hidden member gets the same response as a missing member in the same position (`404` for `into_id`, `400` for a `from_ids` entry, as today).
- `PATCH /graph/edges/{id}` that re-points an edge needs the new concept to be visible.
- A partial view is enough to edit. Owner-set fields then show to everyone who can see the concept (D4).
- A successful write returns the item projected for the caller, as a read would, never the stored row.

For each hidden ID the pipeline writes an `access_audit_log` row with `decision = "deny"`, `reason = "item_not_entitled"`, `action = "graph.write"`, `resource` set to the hidden ID itself (a merge member or new endpoint, not just the route's path ID), `policy_package = "opencg.entitlement"` and the `policy_revision` that decision returned.

Merging a public concept into one whose sources are all confidential doesn't expose the target's name: a reader entitled only to the public source sees that source's name (D4). The merging owner sees both concepts, so the merge needs no extra entitlement.

*Alternatives:* `403`, which confirms the item exists. Requiring the merging caller to be entitled to every source of every member: it doesn't protect other readers, and refusing a merge between two visible concepts tells the caller that hidden sources exist.

### D9. No bypass for admins

`admin` reviews candidates but doesn't see confidential concepts without the matching domain role, as with `/entities`. An operator who wants admins to see everything adds the domain roles to them in the identity provider or changes `infra/opa/data/opencg.json`.

### D10. Contributions are bound to their entity's revision

Each `concept_source` and `relationship_evidence` row stores the entity's `content_hash` and `classification` when it was written (`entity_content_hash`, `entity_classification`). A row is current only when both still match the entity. The helper ignores rows that aren't current, so a confidential contribution never counts against a row that is now public, even if a later step fails.

Re-ingest also removes stale rows. `insert_entity` reports whether the upsert changed `content_hash` or `classification`; when it did, the same transaction deletes the entity's `concept_source` and `relationship_evidence` rows and its `entity_graph_state` row. Extraction then writes fresh rows (D1). If extraction fails or yields nothing, the entity contributes nothing until a later run.

Chunks carry their document's `content_hash`, so any change to a document's text invalidates every chunk's contributions. Re-ingesting unchanged content with the same classification keeps them.

*Alternatives:* binding to `source_revision` misses classification overrides and isn't set by every connector. Binding to `updated_at` invalidates on every re-ingest, even of unchanged content. Deletion alone leaves a window if a writer forgets it; binding alone keeps dead confidential text in the table. Both together cost two columns.

### D11. Legacy rows and re-extraction

The migration can't attribute merged text, so backfilled rows carry no description, aliases or symbol:

- One row per concept for `source_entity_id`, with `name` set to the stored name, which the writers set on first sight and never change.
- One row per distinct evidence entity of each edge touching the concept, with `name` set to the stored name unless the concept was the target of a merge (recorded in `graph_audit_log`), when it is null.
- A backfilled row is bound to its entity's current revision only when the row's own timestamp is at or after the entity's `updated_at`. For evidence rows that is `created_at`; for the `source_entity_id` row it is `concept.created_at`. Otherwise both binding columns stay null and the row is not current.
- Evidence rows are bound by the same rule.

A legacy concept therefore shows its name to callers entitled to a current source, and no description, aliases or symbol, until its entities are re-extracted. Contributions written before a re-ingest stay unbound and hidden, so a reclassification before the migration can't leak.

`re-extract` changes its skip rule: it skips a chunk only when `entity_graph_state` holds a record for the chunk's current `content_hash` and `classification` with the current or a newer extractor version. Legacy chunks have no record, so a plain `re-extract` processes all of them, including chunks with concepts but no edges. A new `--force` option re-extracts every selected chunk regardless. Code-file entities are recorded again by re-ingesting their repository.

*Alternatives:* a `sources_verified` flag per concept, set when every contributing chunk has been re-extracted. Under D4 there is no full view for it to guard, and no table lists every chunk that ever contributed, so the flag could only be set by re-extracting the whole tenant anyway. Binding every backfilled row to the current revision keeps more of the legacy graph visible but trusts contributions from content that may have changed since.

### D12. Migration `085_concept_source.sql`

Idempotent (`IF NOT EXISTS`, `ON CONFLICT DO NOTHING`):

1. Create `concept_source`, its index, and `entity_graph_state`.
2. Add `concept.owner_name TEXT`, `concept.owner_description TEXT` and `concept.owner_aliases TEXT[] NOT NULL DEFAULT '{}'`.
3. Add `relationship_evidence.entity_content_hash TEXT` and `relationship_evidence.entity_classification TEXT`.
4. Backfill and bind as in D11.

`storage/schema.py REQUIRED` gains `concept_source`, `entity_graph_state`, `concept.owner_name` and `relationship_evidence.entity_content_hash`, so `/readyz` names the script on a stack that hasn't applied it.

### D13. Performance

A request adds two indexed queries and widens the OPA input. The worst cases are traversal, with up to 2,000 candidate concepts, and a list window of 1,000 rows; on the demo corpus each is a few thousand entities in one OPA call. `opencg_stage_latency_seconds{stage="graph_traverse"}` already measures traversal, and the `pipeline.graph_entitle` span carries the entity count.

### D14. How this change is judged

It is not a benchmark row; it changes no retrieval result. It is kept when all of these hold:

- the unit tests in tasks sections 3 and 4;
- `make smoke` and `make e2e` in `oidc` mode, with the new per-role assertions;
- on the three showcase packs, seeded with extraction on, `demo-reader` sees zero concepts whose current sources are all `confidential:*`, and each domain persona sees that domain's concepts;
- p95 of `GET /graph/traverse?depth=2&limit=50` and `GET /graph/concepts?limit=50` on the seeded packs rises by no more than 50 ms over `main`.

## Risks / Trade-offs

- **[Legacy graph shows names only until re-extracted]** → D11. `docs/OPERATIONS.md` tells operators to run `re-extract` and re-ingest code repositories after applying the migration.
- **[Re-extraction costs chat-model tokens]** → one call per chunk, counted under `opencg_tokens_total{stage="ingest_extract"}`; operators can scope it with `--source` and `--since`.
- **[A failed extraction after a content change empties that entity's contribution]** → the graph loses concepts rather than showing stale ones. Best-effort extraction already logs and counts the failure; the next run or `re-extract` refills it.
- **[Lists stop at the scan window]** → D7. Callers narrow the search; the limit is configurable.
- **[OPA input size on large requests]** → measured in D14; if it becomes a problem, decide per distinct `(classification, source, source_uri)` instead of per entity, with no behaviour change.
- **[`concept_source` growth]** → one row per concept per chunk that mentions it, about the size of `relationship_evidence`, and indexed by entity for invalidation.
- **[A writer forgets `concept_source` or the binding]** → the concept has fewer current sources, so it is hidden rather than shown. Unit tests cover both writers, merge and invalidation.

## Migration Plan

1. Merge with `085_concept_source.sql` in `infra/postgres/init/`; new volumes get it automatically.
2. Existing stacks: `make db-apply SQL=085_concept_source.sql`, then `python -m opencg_ingestion.cli re-extract` and re-ingest code repositories to restore descriptions and symbols.
3. Rollback: revert the pipeline and ingestion images. The new table and columns are unused by the old code and can stay; contributions written meanwhile remain in the merged columns as today.

## Implementation record

Deviations and details settled while implementing; the decisions above still hold.

- **I1. One generic `503` body, also at the guard (D2).** The action guard in `security.py` used to put the OPA client's exception text in its `503`. It now raises the same `{"code": "policy_unavailable", "message": "access policy unavailable"}` as the entitlement call, so "OPA down" gives one body whichever check fails first. FastAPI wraps it as `{"detail": {...}}`, as every other pipeline error; the knowledge-graph spec says so. The shared call lives in `opencg_pipeline/policy.py` (`entitle_entities`), used by `/entities` and the graph helper.
- **I2. `entitle_graph` always asks OPA (D2).** Even with no candidate entities, the graph helper makes its single call, so a request never succeeds while OPA is down and the "one call per request" rule has no exception. `/entities` keeps skipping the call for an empty page.
- **I3. Search matches every name a caller might see (D7).** `?search=` matches the stored name, `owner_name` or any `concept_source.name` in SQL, then the route re-checks the term against the projected name and aliases. A term that only matches text the caller can't see therefore gives the same response as no match, and a concept whose projected name differs from the stored one is still found by that name.
- **I4. Edge lists sort by projected confidence (D5).** `GET /graph/edges` re-sorts the visible page by the confidence computed from the caller's evidence, so the order doesn't reveal hidden evidence.
- **I5. Re-pointing an edge at a missing concept is a `400` (D8).** `PATCH /graph/edges/{id}` with an unknown `from_concept_id` or `to_concept_id` used to fail on the foreign key with a `500`. It now returns `400 "<field> not found"`, which a hidden new endpoint also gets, with its deny row. Vocabulary is checked before any lookup, and an empty patch body is a `400` before the target is loaded, for concepts and edges.
- **I6. Write responses are the projected wire models (D8).** Concept writes return `Concept`; edge writes return the edge with the caller's `evidence_entity_ids`, as the detail and list reads do. A write makes one entitlement decision, taken before the change; a merge projects the target with the moved sources included.
- **I7. Writers record each edge's evidence once per write (D1).** A chunk that states the same relation twice gets one evidence row, so re-extraction never duplicates evidence.
- **I8. Backfill is safe to re-run after new writes (D11, D12).** Each backfill step skips entities that already have an `entity_graph_state` record, so re-applying the script never rebinds rows that the writers have since replaced. Merge targets are found by the `graph_audit_log` "merge target updated" row, or a tombstone row with the same timestamp and actor for older merges.
- **I9. Non-UUID IDs are missing.** Graph routes treat a malformed concept or edge ID as a missing item (`404`), instead of passing it to Postgres.
- **I10. Every admin UI graph read handles the outage.** Beyond the concepts tab and the map, the overview's "Candidate edges" card shows "Access policy unavailable" instead of a count, and the map's concept search says the same instead of "No matches". Server reads throw `PolicyUnavailableError` (`lib/policy.ts`); any other failure still renders as empty, as before.
