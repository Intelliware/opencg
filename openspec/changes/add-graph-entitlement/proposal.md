## Why

Roadmap item `add-graph-entitlement` (Now band). `/graph/*` applies no entitlement: any caller with `graph.read` (the `reader` role) sees concepts, model-written descriptions and relationships extracted from confidential entities, and the IDs of those entities. The MCP tool `traverse_graph` forwards the caller's token to the same route, so an agent acting for a reader gets the same leak.

The leak is wider than the item says. A concept stores only the entity it was first seen in (`concept.source_entity_id`), and each later chunk that mentions it overwrites `concept.description` and adds to `concept.aliases`. A concept first seen in a public README can carry a description the extractor wrote from a confidential document. So the rule can't be "check the concept's source"; the graph first has to record every entity that contributed to a concept.

This change is a prerequisite rather than a benchmark row. `add-document-links`, `add-graph-enriched-retrieval` and `add-domain-ontology` all depend on it, and the programme's target of zero leaks can't hold once retrieval starts reading the graph. It is judged by per-role smoke and e2e checks and a leak count on the demo packs (design D12).

## What Changes

- **Every contributing entity is recorded.** A new `opencg.concept_source` table holds one row per concept and per entity that mentioned it, with the description and aliases that entity contributed. The text and code graph writers fill it, concept merges carry it over, and the migration backfills it from `source_entity_id` and edge evidence.
- **Graph reads are filtered by entity entitlement.** Each `/graph` read collects the entities behind the concepts and edges it would return and asks the existing `opencg.entitlement` OPA package about them in one call, the same decision `/entities` and `/search/vector` use. No new Rego. If OPA is unavailable the route fails closed with `503 policy_unavailable`.
- **Concepts with mixed sources.** A concept is visible when at least one of its live sources is entitled to the caller. A caller entitled to every source sees the concept as stored today. Anyone else sees a partial view: the description and aliases come only from the entitled sources (plus any an owner set by hand), and `source_entity_id` is withheld unless entitled. The response gives no sign that anything was withheld. A concept with no live sources is visible only once confirmed.
- **Edges and traversal.** An edge is visible when both its concepts are visible and at least one of its evidence entities is entitled; `evidence_entity_ids` lists only entitled entities. Traversal walks only visible concepts and edges, so a hidden concept never connects two visible ones. Traversing from a hidden concept returns `404 concept_not_found`, as for a missing one.
- **Writes on hidden items.** `graph.write` actions on a concept or edge the caller can't see return `404` and change nothing, and an `access_audit_log` deny row records `reason = "item_not_entitled"`. A merge needs every concept involved to be visible.
- **Owner-set text.** `PATCH /graph/concepts/{id}` also stores the new description and aliases as owner-set values, which every caller who can see the concept gets.
- **Coverage.** Smoke and e2e check, for each role, that the `confidential:legal` fixture copy's concepts and edges are hidden from readers and admins without the `legal` role and shown to a caller with it.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `knowledge-graph`: concept sources; entitlement on concept, edge, neighbour and traversal reads; the mixed-source rule; owner-set description and aliases; `404` for writes on hidden items.
- `entitlement-audit`: graph reads use the `opencg.entitlement` decision; a write on a hidden graph item writes a deny row.
- `smoke-testing`: graph entitlement assertions for the legal fixture copy.
- `admin-ui`: e2e coverage of graph entitlement for a reader and a `legal` user.

## Impact

- **Database:** new `infra/postgres/init/085_concept_source.sql` adds `opencg.concept_source`, `concept.owner_description` and `concept.owner_aliases`, and backfills sources. It is idempotent; existing stacks run `make db-apply SQL=085_concept_source.sql`, and `/readyz` names the script until they do.
- **Pipeline:** new `graph/entitlement.py` (the visibility helper), `graph/routes.py`, `storage/graph.py` (sources in reads, merge, owner fields), `storage/schema.py`.
- **Ingestion:** `text_graph_writer.py` and `graph_writer.py` write `concept_source` rows; `reextract.py` refills per-source descriptions through the existing `re-extract` command.
- **Shared:** no wire-type change. `description` and `source_entity_id` are already nullable, and a partial view only returns fewer aliases and evidence IDs.
- **Tests:** pipeline unit tests, `tests/smoke/run.sh`, `services/admin-ui/e2e/` (a `carol` storage state and a legal fixture copy in global setup).
- **Docs:** `docs/API.md` (what graph reads return per caller), `docs/ARCHITECTURE.md` (graph entitlement), `docs/OPERATIONS.md` (the migration), `SECURITY.md` (drop the "graph has no per-item entitlement" row), README feature status.
- **No change** to OPA policies, the MCP server, `/retrieve` or the admin UI's code.
- **Neighbouring items:** unblocks `add-document-links` (its lookup tool reuses the helper), `add-graph-enriched-retrieval` (one-hop context through the same rule) and `add-domain-ontology` (#20). #20's design D11 counts withheld lineage rows; this change shows no trace of withheld material, so #20 must drop that count when it rebases (design D4). `add-ontology-admin-ui` and `add-graph-communities` inherit the rule.
