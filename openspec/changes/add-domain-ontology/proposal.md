## Why

Roadmap item `add-domain-ontology` (Next band). The knowledge graph today is a flat list of names the extractor found, joined by generic relations. A reviewer who opens `/graph` sees a force-directed map and can't answer the questions a domain owner asks:

- What are the systems, products, controls and policies in this domain?
- Which code, documents or services implement or describe this concept?
- Where did this concept come from, and on what evidence?

Concepts have no kind, edges are the only rows with evidence, and nothing ties a concept to the catalogue entity or code that realises it. The owner asked for a domain-specific ontology. Its kinds should be generated automatically when domain content is connected, every element should trace back to its source, and owners should be able to edit it and later load or export it as Turtle.

This item is outside the Now band's benchmark programme, which is deliberate. The benchmark's synonym and codename questions need concepts that know what they are and what they are called. `add-graph-enriched-retrieval` in Now depends on a graph worth retrieving from, and this item gives it that structure. Retrieval changes stay in that item; this change measures only the ontology's own quality (see design D10).

## What Changes

- **Concept kinds.** A new `opencg.concept_kind` table holds kinds such as `System`, `Payment rail`, `Regulatory control`. Each kind has a definition, an optional parent kind and its own lifecycle (`candidate`, `confirmed`, `tombstoned`). Concepts gain a nullable `kind_id`. Code-graph concepts get built-in kinds (`Module`, `Class`, `Function`, `Method`) that are confirmed from the start.
- **Kind induction when content is connected.** After an ingestion run finishes, a best-effort induction pass samples the source's new chunks and the concepts extracted from them, then asks the chat model for a small taxonomy (after GraphRAG's entity-type discovery). Proposed kinds are consolidated against existing kinds by name and by embedding similarity, so a re-run reuses kinds instead of duplicating them. New kinds land as `candidate` for an owner to confirm. The pass never fails the ingest; it is skipped when the run added too few concepts.
- **Kind-aware extraction.** The text extractor's prompt gains the few kinds most relevant to each chunk (after TrustGraph's per-chunk ontology subset), and each extracted concept may name a kind. Grounding mode is per tenant:
  - `annotate` (the default) accepts an unknown kind name as a new candidate kind;
  - `strict` accepts only confirmed kinds and leaves the concept unkinded otherwise.

  Both modes are after Cognee. A `classify-concepts` subcommand assigns kinds to concepts extracted before their kinds existed.
- **Lineage for every graph element.** A new append-only `opencg.graph_provenance` table, shaped after W3C PROV-O, records each activity that created or changed a concept, kind, edge or link. An activity is extraction, code extraction, kind induction, classification, merge, edit or backfill. Each row names its agent (model and prompt version, or the principal) and the catalogue entity it was derived from, which carries the source URI, revision and content hash. `GET /graph/lineage/{target_kind}/{target_id}` returns the trail, back through merges to the original documents. A migration backfills lineage for existing concepts and edges.
- **Typed links from concepts to the things that realise them.** A new `opencg.concept_link` table links a concept to a catalogue entity (document, chunk or code file) or to an external service IRI, with a type from a small seeded vocabulary: `implemented_by`, `documented_in`, `defined_in`, `owned_by`, `mentioned_in`. Code symbols are already concepts, so `implemented_by` also joins the relationship vocabulary for concept-to-symbol edges. Extraction evidence proposes `mentioned_in` links, and an exact alias-to-symbol match proposes `implemented_by` edges, all as candidates.
- **API.** New routes under `/graph/kinds`, `/graph/concepts/{id}/links`, `/graph/links/{id}` and `/graph/lineage`. `PATCH /graph/concepts/{id}` accepts `kind_id`, and `GET /graph/concepts` filters by kind. Every route has a `ROUTE_ACTIONS` entry and OPA coverage. Kinds, links and lineage follow the entitlement rule `add-graph-entitlement` sets for concepts.
- **Audit.** `graph_audit_log.target_kind` gains `kind` and `link`; every state change on them writes a row.
- **Configuration.** A new `graph.ontology` block in `opencg.yaml` sets induction sampling, kind limits, the similarity threshold, the per-chunk kind count and the grounding mode.

No Turtle import or export, admin UI or seed ontology. Those are `add-ontology-turtle-io`, `add-ontology-admin-ui` and `add-fibo-seed`, which this change's roadmap pull request adds. The schema keeps a nullable `iri` on kinds and concepts for Turtle to fill, and nothing else in this change uses it.

## Capabilities

### New Capabilities

None. Kinds, links and lineage extend the existing knowledge graph.

### Modified Capabilities

- `knowledge-graph`:
  - concept kinds and their induction;
  - kind-aware extraction with two grounding modes;
  - lineage records and the lineage API;
  - concept links;
  - entitlement for kinds, links and lineage;
  - `kind` and `link` added to the graph audit's `target_kind`.
- `ingestion`: kind induction after a run, and the `induce-kinds` and `classify-concepts` subcommands.

## Impact

- **Database:** new `infra/postgres/init/100_ontology.sql` adds `concept_kind`, `concept_link`, `concept_link_vocab` and `graph_provenance`, with an append-only trigger on `graph_provenance`. It also adds `concept.kind_id`, `concept.iri`, the widened `graph_audit_log.target_kind` check and the lineage backfill. Existing stacks apply it with `make db-apply SQL=100_ontology.sql`.
- **Pipeline:** `graph/extract.py` (prompt and response schema), new `graph/kinds.py` (induction, consolidation, classification), `graph/routes.py`, `storage/graph.py`, `security.py` and `infra/opa/` (route actions).
- **Ingestion:** `pipeline_runner.py` (the post-run induction hook), `text_graph_writer.py` and `graph_writer.py` (lineage rows, kind assignment), and `cli.py` (two subcommands).
- **Shared:** wire types in `packages/shared` and `packages/shared-py`, new counters in `metrics.py`, the `graph.ontology` config block.
- **Cost:** induction makes one chat call per source per run, capped by a sample budget. Kind-aware extraction adds a few hundred prompt tokens per chunk. Both are token-accounted under their own stages.
- **Docs:** `docs/API.md` (new routes), `docs/ARCHITECTURE.md` (the ontology model), `docs/OPERATIONS.md` (the migration and the two subcommands), README feature status.
- **Out of scope:** the admin UI, so the change is visible through the API only until `add-ontology-admin-ui` lands. MCP tools are also out; `add-document-links` owns lookup.
