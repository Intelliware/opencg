## Context

The graph has four tables:

- `concept`: name, dedupe key, aliases, state, and the first entity the concept was seen in;
- `relationship_vocab`: the named relation types;
- `relationship_edge`: the edges, with state and confidence;
- `relationship_evidence`: one row per chunk that supports an edge.

Every state change writes to the append-only `graph_audit_log`. Text chunks go through an LLM extractor (`graph/extract.py`), whose output lands as `candidate` rows. Code files go through graphifyy, whose output lands as `confirmed` rows. Apache AGE mirrors concepts and edges for traversal.

What is missing is what makes a graph an ontology: what kind of thing each concept is, what realises it, and where it came from. The owner's direction (2026-12-08) is that kinds are generated automatically when domain content is connected, every element traces back to its source, and the ontology can later be loaded and exported as Turtle. The open-source landscape review the same day chose the vocabulary and the techniques this design uses:

- SKOS for concepts, labels and hierarchy;
- OWL classes for kinds;
- PROV-O for lineage;
- GraphRAG's entity-type discovery, Cognee's annotate and strict grounding modes, and TrustGraph's per-chunk ontology subsets;
- PostgreSQL with AGE stays the system of record, with no separate triple store.

## Goals / Non-Goals

**Goals:**

- Each newly connected source yields a small set of candidate kinds without anyone writing them by hand.
- Re-running induction on the same or similar content reuses kinds instead of piling up near-duplicates.
- Every concept, kind, edge and link answers "where did this come from?" back to a document and its revision.
- Concepts link to the documents, code and services that realise them.
- The tables map cleanly onto SKOS, OWL and PROV-O, so Turtle import and export is a mapping exercise.

**Non-Goals:**

- Turtle import and export, the admin UI and a FIBO seed, which are the three follow-up items.
- Changing retrieval. `add-graph-enriched-retrieval` uses the result.
- OWL reasoning or inference. Kinds form a simple hierarchy, and nothing derives new facts from it.
- Relation-type induction. The relationship vocabulary stays curated; only `implemented_by` is added.

## Decisions

### D1. Kinds are rows with their own lifecycle, not a column of free text

`opencg.concept_kind` has these columns:

- `kind_id`, `tenant`, `name`, `dedupe_key` (unique per tenant), `definition`, `aliases`;
- `parent_kind_id`, for the hierarchy;
- `iri`, nullable, for Turtle to fill later;
- `origin`: `induced`, `code`, `manual` or `imported`;
- `state`: `candidate`, `confirmed` or `tombstoned`;
- timestamps.

`concept.kind_id` is a nullable foreign key; a concept has at most one kind. Kinds get the same promote, demote, tombstone, edit and merge operations as concepts, with the same audit rows. The concept-kind relationship maps to `rdf:type` against an `owl:Class`, and the parent to `rdfs:subClassOf`.

*Alternatives:* a free-text `concept.kind` column can't hold a definition, a parent or a lifecycle, and renaming a kind would mean rewriting every concept. Allowing several kinds per concept matches OWL, but it makes the browse-by-kind list ambiguous, and induction rarely produces a clean multi-label output. One kind, with a parent hierarchy, covers what was asked. If several kinds turn out to be needed, a join table can replace the column later.

### D2. Code-graph kinds are built in and confirmed

Migration `100_ontology.sql` seeds one `Code` kind with four children: `Module`, `Class`, `Function` and `Method`. All have `origin = code` and `state = confirmed`. `graph_writer.py` sets each code concept's kind from the `symbol_kind` it already derives (`class`, `function`, `method`); a code node without one, such as a file or module node, gets `Module`. The migration backfills existing code concepts the same way. Code output is deterministic and already auto-confirmed (the "Auto-confirmation policy" requirement), so its kinds follow the same rule. External targets that graphifyy creates get no kind.

### D3. Induction runs once per source per run, after the run, from a sample

Induction is a post-run hook in `pipeline_runner.py`. When a run finishes with text extraction on, the hook counts the concepts first created by that run. If there are at least `min_new_concepts` (default 20), it runs induction for the run's source (its URI prefix).

1. **Sample.** Draw up to `sample_chunks` chunks (default 40) from the run, stratified by parent document so one long file can't dominate. Add the names and descriptions of the concepts extracted from them, up to a budget of `sample_tokens` (default 8,000).
2. **Propose.** Send the sample to the chat model with the existing kinds' names and definitions, asking for at most `max_kinds_per_run` new kinds (default 15). Each proposed kind has a name, a one-sentence definition, an optional parent (existing or proposed) and three example concept names from the sample. The JSON schema follows the extractor's pattern.
3. **Consolidate** (D4).
4. **Assign.** Every concept the model gave as an example gets that kind. The rest of the run's unkinded concepts go through classification (D6).

Every chat call records `opencg_tokens_total` under stage `kind_induction` and an OTel span attribute. A failure at any step logs a structured warning, increments `opencg_kind_induction_total{outcome="error"}` and returns. The run's status is unaffected; this follows the best-effort extraction rule.

*Alternatives:*

- Inducing from every chunk costs a chat call per chunk, and the result would be a long tail of one-off kinds.
- Clustering concept embeddings (BERTopic-style) and naming the clusters is cheaper per concept and stable. However, it needs enough concepts to cluster, and it produces topics rather than kinds ("payments stuff" rather than "Payment rail").
- Making the domain owner write kinds by hand is the thing the owner asked not to do.

The sampled-taxonomy approach is GraphRAG's. Embedding clustering stays an option for D4's consolidation if the stability measure (D10) misses.

### D4. Consolidation keeps kinds stable across runs

Each proposed kind is matched against the tenant's existing kinds, tombstoned ones excluded:

1. by dedupe key on name, using the concept dedupe rule;
2. by cosine similarity of the embedded `name: definition` string, at or above `kind_similarity` (default 0.85).

A match reuses the existing kind and adds the proposed name to the kind's `aliases`. A proposal without a match becomes a `candidate` kind with `origin = induced`. A proposal whose parent doesn't resolve gets no parent.

Kind embeddings live in a `kind_embedding REAL[]` column on `concept_kind`, not in Qdrant. A tenant has tens to low hundreds of kinds, so an in-process scan is cheap. It also keeps kinds out of the retrieval collection.

*Alternative:* asking the model to do the merging, by giving it all existing kinds and having it reuse names, works for small kind sets. Prompt size then grows with every run, and stability would rest on the model. The model does see existing kinds (D3, step 2), and D4 is the deterministic safety net.

### D5. Extraction sees a per-chunk kind subset, and grounding is per tenant

`build_prompt` gains a `kinds` argument: the `kinds_per_chunk` kinds (default 8) whose embeddings are closest to the chunk's embedding. Confirmed kinds are preferred, then candidates. The chunk's embedding already exists from the vector upsert, so this costs no extra model call. The response schema adds an optional `kind` string per concept. The kind list is a few hundred tokens and is token-accounted with the extraction call.

`graph.ontology.grounding` takes one of two values:

- **`annotate`** (default): a kind name that matches an existing kind is assigned. An unknown name goes through D4 and may become a new candidate kind. This lets new domains grow kinds between induction runs.
- **`strict`**: only confirmed kinds are assigned. An unknown name leaves the concept unkinded and increments `opencg_kind_assignments_total{outcome="rejected"}`. The concept is still written; dropping it would lose information that has nothing to do with its kind.

*Alternatives:* putting every kind in every prompt (Cognee's approach) costs tokens linearly with ontology size. Classifying after extraction in a separate call doubles the calls. TrustGraph's subset keeps the prompt bounded.

### D6. Classification for concepts without a kind

`opencg-ingest classify-concepts [--source <uri-prefix>] [--limit N]` assigns kinds to unkinded concepts in batches of 25. It gives the model each concept's name, description and the kind subset for the batch (D5's selection, by concept embedding), and it obeys the grounding mode. Induction uses it for the run's leftover concepts (D3, step 4). Owners run it after confirming kinds, or after switching to strict. It records tokens under stage `concept_classify` and lineage rows with activity `classification`.

`opencg-ingest induce-kinds --source <uri-prefix>` runs D3 by hand on already-ingested content. That's how existing stacks, and the Juniper Bay corpus seeded with extraction off, get kinds.

### D7. Lineage is a PROV-O-shaped, append-only table

`opencg.graph_provenance` has these columns:

| Column | Meaning | PROV-O |
|---|---|---|
| `provenance_id` | row ID | |
| `tenant` | tenant | |
| `target_kind`, `target_id` | the concept, kind, edge or link | `prov:Entity` |
| `activity` | `extraction`, `code_extraction`, `kind_induction`, `classification`, `merge`, `edit`, `backfill` | `prov:Activity` type |
| `activity_id` | groups the rows written by one activity, such as one chunk's extraction or one induction pass | `prov:Activity` |
| `agent` | `model:<provider>/<model>@<prompt_version>`, `extractor:graphifyy@<version>` or `principal:<subject>` | `prov:wasAssociatedWith` |
| `derived_from_entity_id` | the catalogue entity (chunk) it came from, nullable | `prov:wasDerivedFrom` |
| `derived_from_target_id` | the graph element it came from (a merged concept, for example), nullable | `prov:wasDerivedFrom` |
| `detail` | JSONB: confidence, span, sample size, and so on | |
| `at` | time | `prov:endedAtTime` |

A trigger forbids `UPDATE` and `DELETE`, as on the audit logs. The source document, URI, revision and content hash aren't copied: the entity row and its parent already hold them. The lineage API joins through, so lineage stays correct when an entity is re-ingested at a new revision and keeps its old row in history.

Writers add rows in the same transaction as the graph write they describe:

- the text writer: one row per concept and edge it creates or reinforces (re-seeing a concept in another chunk adds a row, so a concept's lineage lists every chunk that mentions it);
- the code writer;
- induction and classification;
- the merge route: one row per absorbed concept, with `derived_from_target_id`;
- every human edit through the API: activity `edit`, agent the principal.

`relationship_evidence` stays as it is, since retrieval and the "Evidence linkage" requirement use it. Edge lineage rows sit alongside it.

*Alternatives:*

- Extending `graph_audit_log` would mix "who changed the state" with "what it was derived from". The audit log is also keyed on state transitions, but most lineage rows (a concept seen again in a new chunk) don't change state.
- A generic `prov` triple table is exactly what Turtle export wants, but it is miserable to query and index for the lineage API. The typed table maps one row to a small fixed set of PROV-O triples, which `add-ontology-turtle-io` can emit.

### D8. Backfill lineage in the migration

`100_ontology.sql` writes `backfill` rows:

- for every existing concept, from `concept.source_entity_id`;
- for every existing edge, one per `relationship_evidence` row, with the stored `extractor_version` as agent.

Concepts first seen in one chunk and mentioned in others before this change will show only the first chunk until they are re-extracted. The lineage API marks backfilled rows so the admin UI can say so.

### D9. Concept links target an entity or an external IRI

`opencg.concept_link` has these columns:

- `link_id`, `tenant`, `concept_id`;
- `link_type`, a foreign key to `concept_link_vocab`;
- exactly one of `entity_id` (a catalogue entity) or `target_iri` (an external resource, such as a service in OpenMetadata or DataHub, or a team page), enforced by a CHECK;
- `label`, `state`, `confidence`, timestamps.

A link is unique per concept, type and target.

`concept_link_vocab` is seeded with five types and extended under `vocab.write`, like the relationship vocabulary:

- `implemented_by`;
- `documented_in`;
- `defined_in`, the authoritative definition;
- `owned_by`;
- `mentioned_in`.

Code symbols are concepts, so a link from a domain concept to a function is an edge, not a concept link. `implemented_by` and `implements` join `relationship_vocab` for that. Two automatic sources propose links, both as `candidate`:

- the text writer proposes `mentioned_in` from each concept to the parent document of the chunk it was extracted from;
- after code extraction, a deterministic pass proposes an `implemented_by` edge when a domain concept's name or alias exactly matches a code symbol's name in the same tenant (normalised dedupe key, at least 4 characters, ignoring code-kinded concepts).

Everything else is manual through the API.

*Alternatives:* putting entities in AGE as nodes, so links are just edges, would make traversal uniform. However, it would duplicate thousands of catalogue rows into the graph and entangle the graph's lifecycle with the catalogue's. Links stay relational, and traversal can join them when `add-graph-enriched-retrieval` needs them. An LLM-proposed `implemented_by` needs code and prose in one prompt, and that is a later improvement.

### D10. How this change is judged

This change isn't a benchmark row, and retrieval stays unchanged. It is judged on a fixed sample: three Juniper Bay divisions with extraction on, estimated at under US$5 with the default model. The proposal is accepted when all four hold:

- **Coverage:** at least 80% of the sample's text concepts have a kind after induction and classification.
- **Precision:** the owner judges at least 80% of 50 randomly drawn kind assignments correct.
- **Stability:** re-running `induce-kinds` on the same sample adds at most 20% new kinds.
- **Lineage:** every one of the 50 sampled concepts has a lineage trail reaching a document with its source URI and revision.

The numbers and the sample go in `tasks.md`'s verification phase.

### D11. Entitlement follows the concept rule

`add-graph-entitlement` decides how a concept with mixed sources is shown, and this change depends on it. Kinds, links and lineage reuse its rule:

- **A link** is visible when its concept is visible and its target entity is entitled to the caller. External-IRI targets follow the concept.
- **A lineage row** that cites an unentitled entity is withheld, and the response counts the withheld rows.
- **A kind** is visible when any concept of that kind is visible, or when the kind is confirmed. The model writes candidate kind definitions from sampled text, and sampled text can be confidential. Confirmation is the owner's statement that the kind's name and definition are fit for every reader.

*Alternative:* sampling only non-confidential chunks for induction would mean a division with only confidential content never gets kinds.

### D12. Routes and actions

| Route | Action |
|---|---|
| `GET /graph/kinds`, `GET /graph/kinds/{kind_id}` | `graph.read` |
| `POST /graph/kinds`, `PATCH /graph/kinds/{kind_id}`, `POST .../promote`, `POST .../demote`, `DELETE /graph/kinds/{kind_id}`, `POST /graph/kinds/merge` | `graph.write` |
| `POST /graph/kinds/induce` (body: source prefix; runs D3 in the background and returns 202) | `graph.write` |
| `GET /graph/concepts/{concept_id}/links` | `graph.read` |
| `POST /graph/concepts/{concept_id}/links`, `POST /graph/links/{link_id}/promote`, `POST .../demote`, `DELETE /graph/links/{link_id}` | `graph.write` |
| `GET /graph/lineage/{target_kind}/{target_id}` | `graph.read` |
| `GET /graph/link-vocab` | `graph.read` |
| `POST /graph/link-vocab` | `vocab.write` |

`GET /graph/concepts` gains `kind_id` and `unkinded` filters, and `PATCH /graph/concepts/{id}` accepts `kind_id`. All state-changing routes write `graph_audit_log` rows with `target_kind` `kind` or `link`, plus an `edit` lineage row.

### D13. Configuration

```yaml
graph:
  ontology:
    induction_enabled: true
    min_new_concepts: 20
    sample_chunks: 40
    sample_tokens: 8000
    max_kinds_per_run: 15
    kind_similarity: 0.85
    kinds_per_chunk: 8
    grounding: annotate   # or strict
```

Each key is settable through `OPENCG__GRAPH__ONTOLOGY__*`. Induction also needs `providers.extraction.enabled`.

## Risks / Trade-offs

- **Induced kinds are noisy, or too generic ("Concept", "Thing").** Mitigations: the prompt bans a short list of generic names, kinds start as candidates, and D10 measures precision. If precision misses, the fallback is to seed kinds from FIBO (`add-fibo-seed`) and run strict.
- **Kind sprawl across sources** (`Payment system` from one division, `Payment platform` from another). D4's similarity threshold catches close pairs, merge handles the rest, and D10 measures stability. The threshold is configurable and is tuned on the sample.
- **Lineage table growth.** One row per concept mention means about one row per extracted concept per chunk: roughly 50,000 rows for the corpus with extraction on, which is small. Indexes on `(target_kind, target_id)` and `derived_from_entity_id` keep lookups cheap. Partitioning can follow `add-audit-partitions`.
- **Extra cost.** Induction is one capped call per source per run. The kind subset adds a few hundred tokens per extraction call. Both show under their own stages in the token dashboard.
- **Name-match `implemented_by` proposals are wrong on common words.** The 4-character minimum, exact normalised match and candidate state limit the damage. Owners reject them like any candidate.
- **Depends on `add-graph-entitlement`, which isn't built yet.** Until it ships, this change can't be released to non-admin readers without leaking kind definitions. The change stays behind it rather than inventing its own rule.

## Migration Plan

1. New stacks get `100_ontology.sql` from the init directory.
2. Existing stacks run `make db-apply SQL=100_ontology.sql`. The script is idempotent (`IF NOT EXISTS`, `ON CONFLICT DO NOTHING`), so running it twice is safe.
3. To give existing content kinds, run `opencg-ingest induce-kinds --source <uri-prefix>` per source, then `opencg-ingest classify-concepts`.
4. Rollback: the new tables and columns are additive and unused by retrieval. Reverting the code leaves them in place, harmlessly.

## Open Questions

- **Should strict mode become the default once a tenant has confirmed kinds?** For now it stays a manual switch; D10's precision result informs the answer.
- **Is one kind per concept enough for banks,** where "Interac e-Transfer" is both a product and a payment rail? D1 picks one; the admin UI review in `add-ontology-admin-ui` will show whether owners fight it.
