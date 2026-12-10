## Why

Roadmap item `add-graph-entitlement` (Now band). `/graph/*` applies no entitlement: any caller with `graph.read` (the `reader` role) sees concepts, model-written descriptions and relationships extracted from confidential entities, and the IDs of those entities. The MCP tool `traverse_graph` forwards the caller's token to the same route, so an agent acting for a reader gets the same leak.

The leak is wider than the item says. A concept stores only the entity it was first seen in (`concept.source_entity_id`), and each later chunk that mentions it overwrites `concept.description` and adds to `concept.aliases`. A concept first seen in a public README can carry a description the extractor wrote from a confidential document. Re-ingesting a document also overwrites its classification in place, while the graph rows extracted from the old content stay attached to the same entity ID. So the rule can't be "check the concept's source"; the graph first has to record every entity that contributed, and which revision of it.

This change is a prerequisite rather than a benchmark row. `add-document-links`, `add-graph-enriched-retrieval` and `add-domain-ontology` all depend on it, and the programme's target of zero leaks can't hold once retrieval starts reading the graph. It is judged by per-role smoke and e2e checks and a leak count on the demo packs (design D14).

## What Changes

- **Every contribution is recorded.** A new `opencg.concept_source` table holds one row per concept and per entity that mentioned it, with the name, description, aliases and code symbol that entity contributed. The text and code graph writers replace an entity's rows on every extraction, and concept merges carry them over.
- **Contributions are bound to the entity's revision.** Each source and evidence row stores the entity's content hash and classification. A row counts only while both still match, and a re-ingest that changes either deletes the entity's rows before extraction runs.
- **Graph reads are filtered by entity entitlement.** Each `/graph` route collects the entities behind the concepts and edges it would return and asks the existing `opencg.entitlement` OPA package about them in one call. No new Rego. If OPA is unavailable the route fails closed with a generic `503 policy_unavailable` that names no entity.
- **Concept visibility.** A concept is visible when at least one of its current sources is entitled to the caller. Tombstoned sources are judged by their classification, and confirmation never makes a concept visible.
- **Projection, not a stored view.** Every caller gets each concept and edge built from their entitled contributions plus owner-set text: name, description, aliases, symbol, evidence IDs and confidence. This applies to lists, detail, neighbours, traversal and write responses. The response gives no sign that anything was withheld.
- **Edges and traversal.** An edge is visible when both concepts are visible and at least one current evidence entity is entitled. Traversal walks only visible concepts and edges. A hidden item always gets the same status and body as a missing one, including traversal with an invalid relationship type.
- **Lists count only what the caller sees.** Concept and edge lists page over visible rows in a bounded window; `total` counts visible rows only and a new `has_more` field replaces paging by `total`.
- **Writes on hidden items.** `graph.write` actions on a hidden concept or edge get the missing-item response and change nothing. An `access_audit_log` deny row records each hidden ID, the policy package and its revision.
- **Legacy graphs.** The migration backfills sources by name only. `re-extract` now skips a chunk only when it has a current extraction record, so a plain run refills every legacy chunk; `--force` re-extracts everything.
- **Admin UI.** The graph pages show a policy outage as such rather than as an empty result.
- **Coverage.** Smoke and e2e check, for each role, that the `confidential:legal` fixture copy's concepts and edges are hidden from readers and admins without the `legal` role, including by detail and map URL, and shown to a caller with it.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `knowledge-graph`: concept sources and extraction records; revision binding and invalidation; entitlement on every concept and edge route; visibility, projection and the lists' visible-only counts; owner-set fields; missing-equals-hidden responses for reads and writes; evidence linkage.
- `ingestion`: `re-extract` skips by extraction record and gains `--force`.
- `entitlement-audit`: graph routes use the `opencg.entitlement` decision; a write on a hidden graph item writes a deny row per hidden ID with the policy revision.
- `smoke-testing`: graph entitlement assertions for the legal fixture copy.
- `admin-ui`: hidden concepts by detail and map URL, the policy-outage state, and e2e coverage for a reader and a `legal` user.

## Impact

- **Database:** new `infra/postgres/init/085_concept_source.sql` adds `opencg.concept_source`, `opencg.entity_graph_state`, the concept owner fields and two revision columns on `relationship_evidence`, and backfills them. It is idempotent; existing stacks run `make db-apply SQL=085_concept_source.sql`, and `/readyz` names the script until they do.
- **Pipeline:** new `graph/entitlement.py` (visibility and projection), `graph/routes.py`, `storage/graph.py`, `storage/catalog.py` (invalidation on upsert), `storage/schema.py`, the shared OPA helper (generic `503` body, also for the entity routes), and a `graph.list_scan_limit` setting.
- **Ingestion:** `text_graph_writer.py` and `graph_writer.py` replace an entity's rows and record extraction; `reextract.py` changes its skip rule and gains `--force`.
- **Admin UI:** `lib/api.ts` and the graph page handle `503 policy_unavailable`.
- **Shared:** graph list responses gain `has_more`. Projection needs no other wire-type change: `description`, `symbol_id`, `symbol_kind` and `source_entity_id` are already nullable.
- **Tests:** pipeline, ingestion and admin UI unit tests, `tests/smoke/run.sh`, `services/admin-ui/e2e/` (a `carol` storage state and a legal fixture copy in global setup).
- **Docs:** `docs/API.md`, `docs/ARCHITECTURE.md`, `docs/OPERATIONS.md` (the migration, `re-extract` and code re-ingest), `SECURITY.md`, README feature status.
- **Operators:** after the migration, legacy concepts show names only until `re-extract` runs and code repositories are re-ingested, which costs one chat-model call per text chunk.
- **No change** to OPA policies, the MCP server or `/retrieve`.
- **Neighbouring items:** unblocks `add-document-links` (its lookup tool reuses the helper), `add-graph-enriched-retrieval` (one-hop context through the same rule) and `add-domain-ontology` (#20). #20's design D11 counts withheld lineage rows; this change shows no trace of withheld material, so #20 must drop that count when it rebases (design D4). `add-ontology-admin-ui` and `add-graph-communities` inherit the rule; an explicit publication flag, if wanted, belongs to `add-ontology-admin-ui` (design D3).
