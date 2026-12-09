## Context

See proposal.md for why. The current state that shapes the approach:

- **Concepts.** `opencg.concept` has one `source_entity_id`, the entity the concept was first seen in. The text writer's upsert sets `description = COALESCE(new, old)` and unions `aliases`, so later chunks overwrite the description and add aliases with no record of which chunk wrote them. Relation-only endpoints (`_ensure_concept`) and code-graph external targets also set `source_entity_id`.
- **Edges.** `opencg.relationship_evidence` already has one row per supporting entity. Every text and code edge has at least one; only owner actions (patch, merge) can leave an edge without one.
- **Entity entitlement.** `admin_routes._allowed_ids` sends every candidate entity to `opencg.entitlement` in one OPA call with `{entity_id, classification, source, source_uri}` and the caller's principal, and raises `503 policy_unavailable` when OPA fails. `/entities`, `/entities/{id}` and `/search/vector` use it. Admins get no bypass: the default data gives `admin` the same classifications as `reader`, and `confidential:<domain>` needs the `<domain>` role.
- **Traversal.** `storage/graph.py traverse` asks Apache AGE for up to `limit × 10` reachable peers, hydrates them from `opencg.concept`, loads the edges among them, and computes the reachable set in Python (`_reachable_ids`). Filtering can slot in before that last step.
- **Lists.** `GET /entities` filters each page after the SQL query and subtracts the hidden rows on that page from `total`, because OPA decides per row and can't be pushed into SQL.
- **Callers.** The admin UI's graph pages and the MCP `traverse_graph` tool both forward the caller's own token, so filtering in the pipeline covers both.
- **Schema delivery.** `infra/postgres/init/*` runs only on a new volume. `storage/schema.py REQUIRED` makes `/readyz` name a missing script, which operators apply with `make db-apply SQL=…`. `080_` is taken by `improve-retrieval-basics` and `100_` by `add-domain-ontology`.

## Goals / Non-Goals

**Goals:**

- No `/graph` read returns a concept name, description, alias, edge or entity ID that exists only because of an entity the caller isn't entitled to.
- One OPA call per request, through the existing `opencg.entitlement` package and data.
- Callers entitled to everything see exactly what they see today.

**Non-Goals:**

- Hiding vocabulary. Relationship types are owner-defined and not derived from content.
- Hiding the AGE projection or `graph_audit_log` from database users.
- Per-tenant isolation (`add-multi-tenancy`).
- Changing extraction. Extracted text still lands in the same tables; only reads change.
- Exact `total` counts on filtered list pages (D7).

## Decisions

### D1. Record every contributing entity in `opencg.concept_source`

```sql
CREATE TABLE IF NOT EXISTS opencg.concept_source (
  tenant            TEXT NOT NULL,
  concept_id        UUID NOT NULL REFERENCES opencg.concept(concept_id) ON DELETE CASCADE,
  entity_id         UUID NOT NULL REFERENCES opencg.entity(entity_id),
  description       TEXT,
  aliases           TEXT[] NOT NULL DEFAULT '{}',
  extractor_version TEXT,
  first_seen_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (concept_id, entity_id)
);
CREATE INDEX IF NOT EXISTS concept_source_entity_ix ON opencg.concept_source (entity_id);
```

The text writer upserts a row for every concept a chunk yields, with the description and aliases that chunk produced, and a row with no description for each relation-only endpoint. The code writer upserts a row for each symbol concept and each external target against the file entity. On conflict the row's description, aliases and `last_seen_at` are replaced, so a re-ingested chunk's contribution stays current. A concept merge moves the merged concepts' rows onto the target and unions their aliases.

The writers keep updating `concept.description` and `concept.aliases` as they do today. Those merged columns are what a fully entitled caller sees (D4).

*Alternatives:* deriving sources from `source_entity_id` plus edge evidence alone misses concepts a chunk mentions without an edge, and still can't attribute descriptions. Waiting for `add-domain-ontology`'s `graph_provenance` table puts this change behind the one that depends on it; that table records activities (an append-only history), whereas this one holds the current contribution of each source, which is what a read needs.

### D2. One entitlement decision per request, over entities

A new `graph/entitlement.py` helper, used by every `/graph` read:

1. Collect the candidate concepts (and edges) the route would return before filtering.
2. Load their sources from `concept_source` and their evidence entity IDs in one query each.
3. Load those entities' `classification`, `source`, `source_uri` and `tombstoned_at` from the catalogue.
4. Send them to `opencg.entitlement` in one call, with `request.tool` set to `graph.concepts`, `graph.concept`, `graph.edges` or `graph.traverse`.
5. Apply D3 to D6 and return the filtered rows.

The helper shares `_allowed_ids`'s OPA call (moved to a common module) so the input shape, fail-closed behaviour and `503 policy_unavailable` match the entity routes exactly. No Rego or data changes, so `make opa-revision` is not needed. Decisions are not cached across requests, as the existing requirement says.

*Alternative:* a new `opencg.graph` package that decides on concepts. It would duplicate the classification rules, and operators would have two places to change them.

### D3. A concept is visible when one live source is entitled

A source is *live* when its entity isn't tombstoned. A concept is visible when at least one live source is allowed. A concept with no live sources (all its entities tombstoned, or created by hand) is visible only when `confirmed`, because confirmation is an owner's statement that the concept stands on its own.

Showing a concept that a public document mentions also shows its name. The name is the first surface form seen, which may have come from a confidential chunk, but every source's surface form normalises to the same `dedupe_key`, so a public document contains the same words up to case, spacing and accents.

*Alternatives:* visible only when every source is entitled hides "Payments API" from all readers the moment one confidential runbook mentions it, which makes the graph useless for mixed corpora. Majority rules have no security meaning.

### D4. Mixed-source fields: full view or partial view, with no trace

- **Full view**, when every source (live or tombstoned) is allowed: the concept exactly as stored, including the merged `description` and `aliases` and `source_entity_id`.
- **Partial view**, otherwise:
  - `description` is `owner_description` if set, else the description of the most recently seen allowed live source that has one, else null;
  - `aliases` are `owner_aliases` plus the aliases of allowed live sources;
  - `source_entity_id` is shown only if that entity is allowed, else null.

Tombstoned sources count against the full view because their text may still be in the merged columns.

The response carries no withheld count or flag. A count of withheld sources tells a reader that confidential material mentions a concept, which can itself be sensitive (a codename, a counterparty). `add-domain-ontology`'s design D11 counts withheld lineage rows; it must drop that count when it rebases onto this change, and #20's pull request will say so.

`PATCH /graph/concepts/{id}` writes `owner_description` and `owner_aliases` as well as the merged columns, so text an owner sets reaches every caller who can see the concept. The migration leaves both null for existing concepts, so their legacy merged text is only ever shown in the full view.

*Alternative:* hide description and aliases entirely in the partial view. Simpler, but readers lose the public description of every widely mentioned concept.

### D5. Edges follow their concepts and their evidence

An edge is visible when both concepts are visible (D3) and either at least one live evidence entity is allowed, or it has no evidence rows at all (owner-made). `evidence_entity_ids` lists only allowed entities. This applies to `GET /graph/edges`, the neighbour lists in `GET /graph/concepts/{id}` (where the peer must also be visible), and traversal.

### D6. Traversal walks only what the caller can see

The AGE query and hydration stay as they are. Before `_reachable_ids`, the helper drops hidden concepts and hidden edges, and the reachable set is computed from the start over visible edges only. A hidden concept therefore never joins two visible ones: a path through it is not a path for this caller. If the start concept is hidden the route returns `404 concept_not_found`, exactly as for a missing concept, so the response doesn't reveal that it exists.

Filtering happens after the AGE candidate cap, so a caller with little access may get fewer than `limit` nodes even when more visible ones exist further out. That is today's behaviour for any dense graph, now more likely; the e2e and smoke fixtures are far below the cap.

### D7. Concept and edge lists filter the page

`GET /graph/concepts` and `GET /graph/edges` filter each page and subtract the hidden rows on that page from `total`, as `GET /entities` does. `total` can therefore overcount hidden rows on other pages. The admin UI uses `total` only to label the list.

*Alternative:* scanning ahead until the page is full gives exact pages but unbounded work for a caller who can see little. Consistency with `/entities` wins for now; `add-ontology-admin-ui` can revisit it if pagination becomes a problem.

### D8. Writes on hidden items look like missing items

Every `graph.write` route first loads the target through the helper. If the concept or edge is hidden, the route returns `404` with the same body as a missing one, changes nothing and writes no `graph_audit_log` row. The pipeline writes an `access_audit_log` row with `decision = "deny"`, `reason = "item_not_entitled"`, the action and the target ID, so an auditor can see the attempt even though the caller can't tell the item exists.

- `POST /graph/concepts/merge` needs `into_id` and every `from_ids` entry to be visible.
- `PATCH /graph/edges/{id}` that re-points an edge needs the new concept to be visible.
- A partial view is enough to edit. An owner who sets a description from a partial view writes `owner_description`, which then shows to everyone who can see the concept, which is the point of owner-set text.

*Alternative:* `403`. It confirms the item exists, which is the leak this change closes.

### D9. No bypass for admins

`admin` reviews candidates but doesn't see confidential concepts without the matching domain role, as with `/entities`. An operator who wants admins to see everything adds the domain roles to them in the identity provider or changes `infra/opa/data/opencg.json`.

### D10. Migration `085_concept_source.sql`

Idempotent (`IF NOT EXISTS`, `ON CONFLICT DO NOTHING`):

1. Create `concept_source` and its index.
2. Add `concept.owner_description TEXT` and `concept.owner_aliases TEXT[] NOT NULL DEFAULT '{}'`.
3. Backfill one row per concept from `source_entity_id`, and one per distinct evidence entity of every edge that touches the concept, all with null description and empty aliases.

`storage/schema.py REQUIRED` gains `concept_source` and `concept.owner_description`, so `/readyz` names the script on a stack that hasn't applied it. `re-extract` (`python -m opencg_ingestion.cli re-extract`) refills per-source descriptions for operators who want partial views to have text; until then a backfilled concept's partial view has no description.

### D11. Performance

A request adds two indexed queries and widens the OPA input. The worst case is traversal, with up to 2,000 candidate concepts; on the demo corpus that is a few thousand entities in one OPA call. `opencg_stage_latency_seconds{stage="graph_traverse"}` already measures the route, and the pipeline's `pipeline.graph_entitle` span will carry the entity count.

### D12. How this change is judged

It is not a benchmark row; it changes no retrieval result. It is kept when all of these hold:

- the unit tests in tasks section 4;
- `make smoke` and `make e2e` in `oidc` mode, with the new per-role assertions;
- on the three showcase packs, seeded with extraction on, `demo-reader` sees zero concepts whose live sources are all `confidential:*`, and each domain persona sees that domain's concepts;
- p95 of `GET /graph/traverse?depth=2&limit=50` on the seeded packs rises by no more than 50 ms over `main`.

## Risks / Trade-offs

- **[Name from a confidential surface form]** → D3: the name always shares its normalised form with an entitled source's text. Owners can rename a concept.
- **[Legacy merged text stays hidden from partial viewers until re-extraction]** → documented in `docs/OPERATIONS.md` with the `re-extract` command; the full view is unchanged.
- **[OPA input size on large traversals]** → measured in D12; if it becomes a problem, decide per distinct `(classification, source, source_uri)` instead of per entity, with no behaviour change.
- **[Lists overcount `total`]** → same trade-off as `/entities`, documented in `docs/API.md`.
- **[`concept_source` growth]** → one row per concept per chunk that mentions it, about the size of `relationship_evidence`, and indexed by entity for tombstone joins.
- **[A writer forgets `concept_source`]** → the concept has fewer sources, so it is hidden rather than shown. Unit tests cover both writers and merge.

## Migration Plan

1. Merge with `085_concept_source.sql` in `infra/postgres/init/`; new volumes get it automatically.
2. Existing stacks: `make db-apply SQL=085_concept_source.sql`, then optionally `re-extract` (`python -m opencg_ingestion.cli re-extract`) to refill per-source descriptions.
3. Rollback: revert the pipeline image. The new table and columns are unused by the old code and can stay.
