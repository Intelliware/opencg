## Context

The graph has four tables:

- `concept`: name, dedupe key, aliases, state, and the first entity the concept was seen in;
- `relationship_vocab`: the named relation types;
- `relationship_edge`: the edges, with state and confidence;
- `relationship_evidence`: one row per chunk that supports an edge.

Every state change writes to the append-only `graph_audit_log`. Text chunks go through an LLM extractor (`graph/extract.py`), whose output lands as `candidate` rows. Code files go through graphifyy, whose output lands as `confirmed` rows. Apache AGE mirrors concepts and edges for traversal.

Two facts about the catalogue shape this design. The catalogue upsert (`storage/catalog.py`) overwrites an entity's `body`, `title`, `content_hash`, `classification` and `source_revision` in place when a document is re-ingested, so an entity row describes only the latest revision. And `infra/postgres/init/*` runs only on a new volume, so `storage/schema.py REQUIRED` makes `/readyz` name any later script an existing stack hasn't applied.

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
- Every concept, kind, edge and link answers "where did this come from?" back to a document and the revision it was derived from, even after the document changes.
- Concepts link to the documents, code and services that realise them.
- No kind name, definition, alias, kind assignment, link, edge or lineage row reaches a caller who isn't entitled to the content it was derived from.
- The tables map cleanly onto SKOS, OWL and PROV-O, so Turtle import and export is a mapping exercise.

**Non-Goals:**

- Turtle import and export, the admin UI and a FIBO seed, which are the three follow-up items.
- Changing retrieval. `add-graph-enriched-retrieval` uses the result.
- OWL reasoning or inference. Kinds form a simple hierarchy, and nothing derives new facts from it.
- Relation-type induction. The relationship vocabulary stays curated; only `implemented_by` is added.

## Decisions

### D1. Kinds are rows with their own lifecycle, not a column of free text

`opencg.concept_kind` has these columns:

- `kind_id`, `tenant`, `dedupe_key` (unique per tenant, from the kind's name);
- `parent_kind_id`, for the hierarchy;
- `iri`, nullable, for Turtle to fill later;
- `origin`: `induced`, `code`, `manual` or `imported`;
- `state`: `candidate`, `confirmed` or `tombstoned`;
- `kind_embedding REAL[]` (D4);
- timestamps.

A kind's name, definition and aliases are `kind_label` rows, each with its own provenance and review state (D14), not columns on the kind. A kind has exactly one live `name` label and at most one live `definition` label.

`concept.kind_id` is a nullable foreign key; a concept has at most one kind. `concept.kind_provenance_id` points at the lineage row that made the assignment, which is how reads decide who may see it (D14). Kinds get the same promote, demote, tombstone, edit and merge operations as concepts, with the same audit rows. The concept-kind relationship maps to `rdf:type` against an `owl:Class`, and the parent to `rdfs:subClassOf`.

*Alternatives:* a free-text `concept.kind` column can't hold a definition, a parent or a lifecycle, and renaming a kind would mean rewriting every concept. Allowing several kinds per concept matches OWL, but it makes the browse-by-kind list ambiguous, and induction rarely produces a clean multi-label output. One kind, with a parent hierarchy, covers what was asked. If several kinds turn out to be needed, a join table can replace the column later.

### D2. Code-graph kinds are built in and confirmed

Migration `100_ontology.sql` seeds one `Code` kind with four children: `Module`, `Class`, `Function` and `Method`. All have `origin = code` and `state = confirmed`, and their labels have no source inputs, so they are visible to every caller with `graph.read`. `graph_writer.py` sets each code concept's kind from the `symbol_kind` it already derives (`class`, `function`, `method`); a code node without one, such as a file or module node, gets `Module`. The assignment's lineage row cites the code file entity. The migration backfills existing code concepts the same way. Code output is deterministic and already auto-confirmed (the "Auto-confirmation policy" requirement), so its kinds follow the same rule. External targets that graphifyy creates get no kind.

### D3. Induction runs per source and classification, after the run, from a sample

Induction is a post-run hook in `pipeline_runner.py`. When a run finishes with text extraction on, the hook groups the concepts first created by that run by the `classification` of the chunks they were extracted from. Each group with at least `min_new_concepts` (default 20) gets one induction pass for the run's source (its URI prefix). A concept extracted from chunks of several classifications joins each of those groups, using only the description and aliases each chunk contributed (`add-graph-entitlement`'s per-source rows).

1. **Sample.** Draw up to `sample_chunks` chunks (default 40) of the group's classification from the run, stratified by parent document so one long file can't dominate. Add the names and descriptions those chunks contributed to the concepts extracted from them, up to a budget of `sample_tokens` (default 8,000).
2. **Propose.** Send the sample to the chat model with the names and definitions of the existing kinds eligible for this classification (D5's eligibility rule), asking for at most `max_kinds_per_run` new kinds (default 15). Each proposed kind has a name, a one-sentence definition, an optional parent (existing or proposed) and three example concept names from the sample. The JSON schema follows the extractor's pattern.
3. **Consolidate** (D4). The pass writes one `kind_induction` lineage row citing every sampled chunk; each label it creates points at that row (D14).
4. **Assign, obeying the grounding mode** (D5). In `annotate` mode, every concept the model gave as an example gets the proposed or matched kind. In `strict` mode, an example is assigned only when its kind is already confirmed; a new candidate kind gets no assignments, and its example concept IDs are kept in the lineage row's `detail` for `classify-concepts` to use once an owner confirms the kind. The rest of the group's unkinded concepts go through classification (D6), which obeys the same mode.

Every chat call records `opencg_tokens_total` under stage `kind_induction` and an OTel span attribute. A failure at any step logs a structured warning, increments `opencg_kind_induction_total{outcome="error"}` and returns. The run's status is unaffected; this follows the best-effort extraction rule.

*Alternatives:*

- Inducing from every chunk costs a chat call per chunk, and the result would be a long tail of one-off kinds.
- Clustering concept embeddings (BERTopic-style) and naming the clusters is cheaper per concept and stable. However, it needs enough concepts to cluster, and it produces topics rather than kinds ("payments stuff" rather than "Payment rail").
- Making the domain owner write kinds by hand is the thing the owner asked not to do.
- One pass over a mixed sample (the earlier draft) is cheaper, but under D14's rule a kind's text is visible only to callers entitled to every sampled chunk, so a source with one confidential document would produce kinds most readers never see. Grouping by classification keeps each kind's inputs in one entitlement class, at the cost of one call per classification present.
- Assigning examples directly in strict mode (the earlier draft) bypassed the grounding mode the owner chose.

The sampled-taxonomy approach is GraphRAG's. Embedding clustering stays an option for D4's consolidation if the stability measure (D10) misses.

### D4. Consolidation keeps kinds stable across runs

Each proposed kind is matched against the tenant's existing kinds, tombstoned ones excluded:

1. by dedupe key on the kind's name or confirmed aliases, using the concept dedupe rule;
2. by cosine similarity of the embedded `name: definition` string, at or above `kind_similarity` (default 0.85).

A match reuses the existing kind. If the proposed name differs from the kind's name and aliases, it is added as a *candidate* alias label, citing the induction pass's lineage row, and it isn't published until an owner reviews it (D15). A proposal without a match becomes a `candidate` kind with `origin = induced`, whose name and definition labels cite the same row. A proposal whose parent doesn't resolve gets no parent.

Kind embeddings live in the `kind_embedding` column on `concept_kind`, not in Qdrant. A tenant has tens to low hundreds of kinds, so an in-process scan is cheap. It also keeps kinds out of the retrieval collection. The embedding is internal: no route returns it, and it only steers matching and D5's subset.

*Alternative:* asking the model to do the merging, by giving it all existing kinds and having it reuse names, works for small kind sets. Prompt size then grows with every run, and stability would rest on the model. The model does see existing kinds (D3, step 2), and D4 is the deterministic safety net.

### D5. Extraction sees a per-chunk kind subset, and grounding is per tenant

`build_prompt` gains a `kinds` argument: the `kinds_per_chunk` kinds (default 8) whose embeddings are closest to the chunk's embedding, chosen among kinds *eligible* for the chunk. Confirmed kinds are preferred, then candidates. The chunk's embedding already exists from the vector upsert, so this costs no extra model call (`re-extract` reads it back, D19). The response schema adds an optional `kind` string per concept. The kind list is a few hundred tokens and is token-accounted with the extraction call.

A kind is eligible for a chunk when its name label, and its definition label if any, either have no source inputs (code, manual) or cite only chunks with the chunk's classification. The model can copy kind text into the concepts it extracts, so a public chunk's prompt must not carry text induced from confidential chunks. Candidate aliases (D15) never enter a prompt.

`graph.ontology.grounding` takes one of two values:

- **`annotate`** (default): a kind name that matches an eligible kind is assigned. An unknown name goes through D4 and may become a new candidate kind, whose labels cite the chunk. This lets new domains grow kinds between induction runs.
- **`strict`**: only confirmed kinds are assigned. An unknown or candidate name leaves the concept unkinded and increments `opencg_kind_assignments_total{outcome="rejected"}`. The concept is still written; dropping it would lose information that has nothing to do with its kind.

Each assignment writes a lineage row citing the chunk, and `concept.kind_provenance_id` points at it (D14).

*Alternatives:* putting every kind in every prompt (Cognee's approach) costs tokens linearly with ontology size. Classifying after extraction in a separate call doubles the calls. TrustGraph's subset keeps the prompt bounded. Deciding eligibility through OPA would be exact, but extraction runs without a caller; matching classification is a conservative stand-in, and reads still filter by the real policy.

### D6. Classification for concepts without a kind

`opencg-ingest classify-concepts [--source <uri-prefix>] [--limit N]` assigns kinds to unkinded concepts in batches of 25. Batches are grouped by source classification, like D3: the model gets each concept's name and the descriptions contributed by chunks of that classification, plus the eligible kind subset for the batch (D5's selection, by concept embedding). It obeys the grounding mode. Each assignment writes a `classification` lineage row citing the chunks whose text the model saw. Induction uses it for leftover concepts (D3, step 4). Owners run it after confirming kinds, or after switching to strict. It records tokens under stage `concept_classify`.

`opencg-ingest induce-kinds --source <uri-prefix>` runs D3 by hand on already-ingested content. That's how existing stacks, and the Juniper Bay corpus seeded with extraction off, get kinds.

### D7. Lineage is a PROV-O-shaped, append-only table

`opencg.graph_provenance` has one row per activity on one graph element:

| Column | Meaning | PROV-O |
|---|---|---|
| `provenance_id` | row ID | |
| `tenant` | tenant | |
| `target_kind`, `target_id` | the concept, kind, kind label, edge or link | `prov:Entity` |
| `activity` | `extraction`, `code_extraction`, `kind_induction`, `classification`, `name_match`, `merge`, `edit`, `backfill` | `prov:Activity` type |
| `activity_id` | groups the rows written by one activity, such as one chunk's extraction or one induction pass | `prov:Activity` |
| `agent` | `model:<provider>/<model>@<prompt_version>`, `extractor:graphifyy@<version>`, `matcher:implemented_by@<version>` or `principal:<subject>` | `prov:wasAssociatedWith` |
| `detail` | JSONB: confidence, span offsets, sample size, and typed references to graph elements | |
| `at` | time | `prov:endedAtTime` |

What a row was derived from is in a child table, `opencg.graph_provenance_input`, one row per input (D16). An input is either a catalogue entity, with a snapshot of its source metadata, or another graph element (a merged concept, for example). Both map to `prov:wasDerivedFrom` (or `prov:used` for an activity's sample).

A trigger on each table forbids `UPDATE` and `DELETE`, as on the audit logs. `detail` holds no text taken from a source other than the row's own inputs, and edit rows hold references (old and new IDs) rather than old or new text, which stays in `graph_audit_log`.

Writers add rows in the same transaction as the graph write they describe:

- the text writer: one row per concept and edge it creates or reinforces, and per kind assignment (re-seeing a concept in another chunk adds a row, so a concept's lineage lists every chunk that mentions it);
- the code writer, and the name-match pass (D18);
- induction and classification;
- the merge route: one row per absorbed element, citing it and the source entities it had at merge time;
- every human edit through the API: activity `edit`, agent the principal.

`relationship_evidence` stays as it is, since retrieval and the "Evidence linkage" requirement use it. Edge lineage rows sit alongside it.

*Alternatives:*

- Extending `graph_audit_log` would mix "who changed the state" with "what it was derived from". The audit log is also keyed on state transitions, but most lineage rows (a concept seen again in a new chunk) don't change state.
- A generic `prov` triple table is exactly what Turtle export wants, but it is miserable to query and index for the lineage API. The typed tables map one row to a small fixed set of PROV-O triples, which `add-ontology-turtle-io` can emit.
- Single `derived_from_entity_id` and `derived_from_target_id` columns (the earlier draft) can't hold an induction pass's sample, which is several chunks.

### D8. Backfill lineage in the migration

`100_ontology.sql` writes `backfill` rows:

- for every existing concept, from `concept.source_entity_id`;
- for every existing edge, one per `relationship_evidence` row, with the stored `extractor_version` as agent.

Each input snapshots the entity's metadata as it stands at migration time, which may be a later revision than the one the element was extracted from. Concepts first seen in one chunk and mentioned in others before this change will show only the first chunk until they are re-extracted. The lineage API marks backfilled rows so the admin UI can say both things.

### D9. Concept links target an entity or an external IRI

`opencg.concept_link` has these columns:

- `link_id`, `tenant`, `concept_id`;
- `link_type`, a foreign key to `concept_link_vocab`;
- exactly one of `entity_id` (a catalogue entity) or `target_iri` (an external resource, such as a service in OpenMetadata or DataHub, or a team page), enforced by a CHECK;
- `label`, `state`, `confidence`, timestamps.

A link is unique per concept, type and target. `opencg.concept_link_evidence` holds one row per entity that supports an automatic link, like `relationship_evidence` for edges; links made by hand have none.

`concept_link_vocab` is seeded with five types and extended under `vocab.write`, like the relationship vocabulary:

- `implemented_by`;
- `documented_in`;
- `defined_in`, the authoritative definition;
- `owned_by`;
- `mentioned_in`.

Code symbols are concepts, so a link from a domain concept to a function is an edge, not a concept link. `implemented_by` and `implements` join `relationship_vocab` for that. Two automatic sources propose links and edges, both as `candidate`:

- the text writer proposes `mentioned_in` from each concept to the parent document of the chunk it was extracted from, with the chunk as evidence;
- after code extraction, a deterministic pass proposes an `implemented_by` edge when a domain concept's name or alias exactly matches a code symbol's name in the same tenant (D18).

Everything else is manual through the API, including editing a link's type, label or target (`PATCH /graph/links/{link_id}`, D12).

*Alternatives:* putting entities in AGE as nodes, so links are just edges, would make traversal uniform. However, it would duplicate thousands of catalogue rows into the graph and entangle the graph's lifecycle with the catalogue's. Links stay relational, and traversal can join them when `add-graph-enriched-retrieval` needs them. An LLM-proposed `implemented_by` needs code and prose in one prompt, and that is a later improvement.

### D10. How this change is judged

This change isn't a benchmark row, and retrieval stays unchanged. It is judged on a fixed sample: three Juniper Bay divisions with extraction on, estimated at under US$5 with the default model. The proposal is accepted when all five hold:

- **Coverage:** at least 80% of the sample's text concepts have a kind after induction and classification.
- **Precision:** the owner judges at least 80% of 50 randomly drawn kind assignments correct.
- **Stability:** re-running `induce-kinds` on the same sample adds at most 20% new kinds.
- **Lineage:** every one of the 50 sampled concepts has a lineage trail reaching a document with its source URI and revision.
- **No leak:** as `demo-reader`, no kind name, alias, definition, kind assignment, link or lineage row in the sample derives only from `confidential:*` chunks.

The numbers and the sample go in `tasks.md`'s verification phase.

### D11. Entitlement builds on `add-graph-entitlement`

`add-graph-entitlement` decides which concepts and edges a caller can see, from the entitlement of the entities that contributed to them, through one `opencg.entitlement` decision per request. This change depends on that rule and its helper, and adds no Rego or data. Where that change settles a detail (how sources are tied to revisions, how a concept with mixed sources is shown, what list totals count), this change follows it rather than restating it. Two of its principles shape everything below:

- no response carries a count, flag or gap that tells a caller material was withheld;
- confirmation is a review of quality, not a grant of visibility, so a confirmed element is still filtered by its sources.

On that base, this change adds rules for what it creates:

- **Kind labels and assignments** follow D14: model-written text is visible only to callers entitled to every input the model read.
- **A kind** is visible when its name label, or one of its confirmed alias labels, is visible to the caller. Its parent is shown only when the parent kind is visible too.
- **A link** is visible when its concept is visible, its target entity (if any) is entitled, and it has no evidence rows or at least one entitled live evidence row.
- **A name-match edge** follows D18.
- **A lineage row** follows D17.
- **Hidden targets** of reads and writes look missing (`404` with the same body), as `add-graph-entitlement` does for concepts.

*Alternatives:*

- Sampling only non-confidential chunks for induction would mean a division with only confidential content never gets kinds.
- Showing a kind to everyone once it is confirmed (the earlier draft) let a kind induced from confidential text reach every reader after one click, and conflicts with `add-graph-entitlement`.

### D12. Routes and actions

| Route | Action |
|---|---|
| `GET /graph/kinds`, `GET /graph/kinds/{kind_id}` | `graph.read` |
| `POST /graph/kinds`, `PATCH /graph/kinds/{kind_id}`, `POST .../promote`, `POST .../demote`, `DELETE /graph/kinds/{kind_id}`, `POST /graph/kinds/merge` | `graph.write` |
| `POST /graph/kinds/{kind_id}/aliases/{label_id}/promote`, `DELETE /graph/kinds/{kind_id}/aliases/{label_id}` (D15) | `graph.write` |
| `POST /graph/kinds/induce` (body: source prefix; forwarded to ingestion, which runs D3 in the background; returns 202; see I16) | `graph.write` |
| `GET /graph/concepts/{concept_id}/links` | `graph.read` |
| `POST /graph/concepts/{concept_id}/links`, `PATCH /graph/links/{link_id}`, `POST /graph/links/{link_id}/promote`, `POST .../demote`, `DELETE /graph/links/{link_id}` | `graph.write` |
| `GET /graph/lineage/{target_kind}/{target_id}` | `graph.read` |
| `GET /graph/link-vocab` | `graph.read` |
| `POST /graph/link-vocab` | `vocab.write` |

`PATCH /graph/links/{link_id}` changes `link_type`, `label`, or the target (`entity_id` or `target_iri`, still exactly one, else `422`). A new target entity the caller isn't entitled to is rejected as if it didn't exist, and a change that collides with an existing link returns `409`.

`GET /graph/concepts` gains `kind_id` and `unkinded` filters, applied to the kind each caller can see (D14), so a hidden assignment counts as unkinded. `PATCH /graph/concepts/{id}` accepts `kind_id`. All state-changing routes write `graph_audit_log` rows with `target_kind` `kind` or `link`, plus an `edit` lineage row.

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

Each key is settable through `OPENCG__GRAPH__ONTOLOGY__*`. Induction also needs `providers.extraction.enabled`. `min_new_concepts` and `max_kinds_per_run` apply per classification group (D3).

### D14. Kind text and kind assignments carry their own provenance

`opencg.kind_label` holds a kind's text:

- `label_id`, `tenant`, `kind_id`;
- `field`: `name`, `alias` or `definition`;
- `value`, and `dedupe_key` for names and aliases;
- `state`: `candidate`, `confirmed` or `rejected`;
- `origin`: `induced`, `code`, `manual` or `imported`;
- `provenance_id`, the lineage row that produced it (null for code and manual labels);
- timestamps.

A label written by a model (induction, or an annotate-mode extraction naming a new kind) is visible only to callers entitled to every entity input of its lineage row, evaluated as D17 does. The model's text can't be attributed to one input, so the any-of rule `add-graph-entitlement` uses for concepts would be unsafe here. Labels written by an owner (`manual`) or seeded with code kinds have no inputs and are visible with the kind, as owner-set text is with a concept.

A kind assignment is shown (`concept.kind_id` in responses, and the `kind_id` filter) only when the kind is visible and the caller is entitled to every input of the row `concept.kind_provenance_id` names. Otherwise the concept reads as unkinded. A manual assignment has no inputs.

A kind's displayed name is its name label if visible, else its oldest visible confirmed alias. Its definition is shown only if the definition label is visible. Merging kind `B` into `A` moves `B`'s labels onto `A` as confirmed aliases, keeping their `provenance_id`, so merging reviews the text but doesn't widen who sees it. Renaming a kind writes a new manual name label and turns the old one into an alias.

*Alternatives:*

- Text columns on `concept_kind` with one kind-level source list can't tell an alias induced from a public sample from a definition induced from a confidential one, which is the leak the review found.
- Deriving a kind's visibility from its concepts (the earlier draft) showed confidential kind text as soon as one public concept was assigned to it.
- Hiding kinds from everyone but admins is safe but makes the browse-by-kind list useless to readers.

### D15. Induced aliases need review before they are published

An alias proposed by consolidation (D4) lands as a `candidate` label, on candidate and confirmed kinds alike. Until an owner promotes it (`POST /graph/kinds/{kind_id}/aliases/{label_id}/promote`), it isn't in the kind's `aliases`, isn't used for dedupe matching or name matching (D18), and never enters a prompt (D5). `GET /graph/kinds/{kind_id}` lists candidate aliases under `candidate_aliases` only to callers with `graph.write`, filtered by D14. Rejecting one (`DELETE .../aliases/{label_id}`) sets it `rejected`, and consolidation won't propose the same alias for that kind again. Promoting and rejecting write `graph_audit_log` rows with `target_kind = "kind"` and an `edit` lineage row on the label.

Promoting a kind promotes its own name and definition labels, but not its candidate aliases, which are reviewed one by one.

*Alternative:* appending induced names to `aliases` directly (the earlier draft) lets one induction run rewrite the vocabulary of a confirmed kind without anyone looking, and those aliases then steer matching and extraction.

### D16. Lineage snapshots its source metadata

Each entity input in `graph_provenance_input` copies, at write time, the entity's `entity_id`, `source`, `source_uri`, `source_revision`, `content_hash`, `classification`, `title` and parent document ID. The `entity_id` has no foreign key, so lineage outlives a purged entity. Graph-element inputs record `element_kind` and `element_id`.

Because the catalogue upsert overwrites an entity's revision, hash, title and classification in place, joining through to the live row would report the latest revision for every row, including those derived from an older one, and would judge entitlement on today's classification rather than the one the text had when the model read it.

*Alternative:* referencing the entity row and joining through (the earlier draft) is smaller and always current, but "current" is wrong for history. An entity-revision history table would serve the same purpose for the whole catalogue; that's a bigger change than lineage needs, and the snapshot can point at it if one lands.

### D17. Lineage reads authorise the target and every reference

`GET /graph/lineage/{target_kind}/{target_id}` returns `404`, as for a missing element, unless the caller can see the target (D11). It then returns only rows where:

- the caller is entitled to every entity input, judged on both the snapshot (`classification`, `source`, `source_uri`) and, if the entity still exists, its current row; both must allow;
- every graph element the row references, as an input or in `detail` (a merged concept, an old or new kind), is visible to the caller. A tombstoned absorbed concept is judged by the source entities its merge row snapshotted.

Following a merge to the absorbed element's earlier rows applies the same test to each of them. All of these go into the request's one entitlement decision. The response carries only the visible rows: no withheld count, no flag and no gaps in numbering. A `total`, if any, counts visible rows.

*Alternatives:*

- Filtering only rows that cite a catalogue entity (the earlier draft) passed edit and merge rows, which cite none, and those can name hidden elements and merge IDs.
- Counting withheld rows tells a reader that confidential material corroborates a concept, which `add-graph-entitlement` rules out.

### D18. Name-match `implemented_by` edges carry evidence for both sides

The name-match pass compares a code symbol's name with each domain concept's name, its owner-set aliases and the aliases contributed by each of its sources (from `add-graph-entitlement`'s per-source rows); candidate kind aliases and code-kinded concepts are ignored. A match needs an exact normalised dedupe key of at least 4 characters. For each match the pass writes:

- a candidate `implemented_by` edge, as before;
- `relationship_evidence` rows with a new nullable `role` column: one `symbol` row citing the symbol's code file entity, and one `concept` row per source entity whose contributed name or alias matched;
- a `name_match` lineage row citing the same entities.

The edge is visible when both concepts are visible and it has at least one entitled live evidence row in each role. A match through the concept's name, or through an owner-set alias, satisfies the concept side for anyone who can see the concept, because that text is shown with the concept; its lineage row records the match without a `concept` entity. Re-running the pass adds no duplicate evidence.

*Alternatives:*

- An edge with no evidence (the earlier draft) breaks the baseline rule that every candidate edge has evidence, and under `add-graph-entitlement` an edge without evidence is treated as owner-made and shown to everyone who sees both concepts, even when it matched only a confidential alias.
- Matching only on the concept's name is safe without roles but misses the codename and synonym cases the pass exists for.
- One evidence pool with `add-graph-entitlement`'s any-of rule lets the public code file alone make the edge visible.

### D19. Schema readiness and re-extraction

`storage/schema.py REQUIRED` gains every object `100_ontology.sql` adds that a write depends on: the tables `concept_kind`, `kind_label`, `graph_provenance`, `graph_provenance_input`, `concept_link`, `concept_link_vocab` and `concept_link_evidence`, and the columns `concept.kind_id`, `concept.kind_provenance_id` and `relationship_evidence.role`. A stack that hasn't applied the script reports `/readyz` 503 naming it, instead of failing on its first graph write. The knowledge-graph spec states this as its own requirement, so it doesn't collide with `add-graph-entitlement`, which adds its script to the same map.

`re-extract` must give the extractor the chunk embedding D5 needs. It reads each chunk's vector from Qdrant by its point ID, and when the point is missing (a rebuilt collection, say) it embeds the chunk with the configured embedder, token-accounted as ingestion's embeddings are. It writes the same lineage, kind assignment and link rows as the connector hook. Bumping the extractor's prompt version (tasks 5.4) makes `re-extract` revisit every chunk, so `docs/OPERATIONS.md` gives the cost estimate before operators run it.

*Alternative:* re-extracting without a kind subset is cheaper but leaves re-extracted concepts unkinded and inconsistent with freshly ingested ones.

## Risks / Trade-offs

- **Induced kinds are noisy, or too generic ("Concept", "Thing").** Mitigations: the prompt bans a short list of generic names, kinds start as candidates, and D10 measures precision. If precision misses, the fallback is to seed kinds from FIBO (`add-fibo-seed`) and run strict.
- **Kind sprawl across sources and classifications** (`Payment system` from one division, `Payment platform` from another). D4's similarity threshold catches close pairs, D15's review and merge handle the rest, and D10 measures stability. The threshold is configurable and is tuned on the sample.
- **A small mixed source gets no induction.** A run with 15 public and 15 confidential concepts has no group at the threshold. Its concepts still go through classification against existing kinds, and `induce-kinds` can be run later when the source has grown.
- **Classification is a proxy for entitlement at write time.** D3, D5 and D6 group by the `classification` value, but a custom policy may also decide on `source_uri`. Reads still apply the real policy to each label's inputs (D14), so the worst case is a kind hidden from more readers than necessary, never shown too widely.
- **Readers see fewer kinds than admins.** That is the point of D14, and D10's no-leak check guards it. Owners who want a kind visible to everyone can write its name and definition by hand.
- **Lineage table growth.** One row per concept mention means about one row per extracted concept per chunk: roughly 50,000 rows for the corpus with extraction on, plus a snapshot input per row, which is small. Indexes on `(target_kind, target_id)` and on the input's `entity_id` keep lookups cheap. Partitioning can follow `add-audit-partitions`.
- **Extra cost.** Induction is one capped call per source, classification group and run. The kind subset adds a few hundred tokens per extraction call. Both show under their own stages in the token dashboard.
- **Name-match `implemented_by` proposals are wrong on common words.** The 4-character minimum, exact normalised match and candidate state limit the damage. Owners reject them like any candidate.
- **Depends on `add-graph-entitlement`, which isn't built yet.** Until it ships, this change can't be released to non-admin readers. The change stays behind it rather than inventing its own concept rule.

## Migration Plan

1. New stacks get `100_ontology.sql` from the init directory, after `add-graph-entitlement`'s script, whose per-source rows D3, D6 and D18 read.
2. Existing stacks run `make db-apply SQL=100_ontology.sql`; until they do, `/readyz` names it (D19). The script is idempotent (`IF NOT EXISTS`, `ON CONFLICT DO NOTHING`), so running it twice is safe.
3. To give existing content kinds, run `opencg-ingest induce-kinds --source <uri-prefix>` per source, then `opencg-ingest classify-concepts`. `re-extract` refreshes lineage and kind assignments with full per-chunk rows.
4. Rollback: the new tables and columns are additive and unused by retrieval. Reverting the code leaves them in place, harmlessly.

## Open Questions

- **Should strict mode become the default once a tenant has confirmed kinds?** For now it stays a manual switch; D10's precision result informs the answer.
- **Is one kind per concept enough for banks,** where "Interac e-Transfer" is both a product and a payment rail? D1 picks one; the admin UI review in `add-ontology-admin-ui` will show whether owners fight it.

## Implementation record

Deviations and details settled while implementing; the decisions above still hold.

- **I1. Lineage snapshots join the request's one OPA call (D11, D17).** Each cited entity is decided twice in the same `opencg.entitlement` call: as the catalogue row it is now, and as its snapshot under a synthetic candidate ID, `snapshot:` followed by the first 32 hex characters of the SHA-256 of `classification|source|source_uri`. The policy keys decisions by candidate ID and decides on classification alone, so no Rego change was needed; an OPA test pins that a snapshot is decided on its own classification. `GRAPH_TOOLS` gains `graph.kinds`, `graph.links` and `graph.lineage`. `entitle_graph` gains keyword arguments (`kind_ids`, `links`, `provenance_ids`, `entity_ids`, `merged_concept_ids`) and loads ontology inputs only when one is given, so `add-graph-entitlement`'s callers are unchanged.
- **I2. Kind merge moves labels, keeps their provenance (D4, D14).** Merging moves each absorbed kind's name and confirmed aliases onto the target as confirmed aliases, with their original `provenance_id`, so a moved label stays visible to exactly the readers it was visible to before. Definitions stay on the absorbed, tombstoned kind. The merge row's `detail.moved_label_ids` lets the entitlement loader find moved labels; lineage responses strip it.
- **I3. A tombstoned kind leaves `concept.kind_id` in place (D1).** Concepts of a tombstoned kind read as unkinded (`kind_id: null`, and they match `unkinded=true`), so tombstoning is reversible without rewriting concepts.
- **I4. Rename and redefinition keep history (D14, D15).** A rename keeps the old name as a confirmed alias; a new definition marks the old definition label `rejected`. Promoting a kind also confirms its name and definition labels.
- **I5. Candidate aliases go to writers only (D15).** `GET /graph/kinds/{id}` returns `candidate_aliases` only when an extra OPA `decide` for `graph.write` allows; readers get `null`. This is one admin decision on top of the one entitlement call.
- **I6. Name-match details (D18).** `relationship_edge.confidence` is not null, so proposed edges carry `0.5`. A match through owner-set text writes the `concept` evidence row citing the symbol's code file (span `matched:owner`), so the concept side never narrows visibility below the symbol side; a match through a document's contributed name or alias cites that document (span `matched:source`). A `name_match` lineage row is written only when the pass adds new evidence, so re-runs add nothing, and an owner-tombstoned edge is never touched. Owner and contributed aliases count; candidate kind aliases are not involved.
- **I7. Annotate-mode extraction reuses kinds through D4.** An unknown kind name from extraction goes through D4 against all live domain kinds: a similar kind is reused with the name as a candidate alias citing the chunk, otherwise a new candidate kind is created citing the chunk. Generic names are rejected. Exposure is handled at read time (D14): an assignment citing a confidential chunk shows only to readers of that chunk.
- **I8. Code kinds stay out of text paths (D2).** Name and similarity matching, the prompt subset and induction exclude kinds with `origin = code`; induction also skips entities whose last extraction was by the code writer. `class`, `code`, `function`, `method` and `module` join the generic-name ban list. `graph_writer.py` sets a code kind only on an unkinded concept or one that already has a code kind, so an owner's domain kind is never overwritten.
- **I9. Agent strings.** Code extraction records `extractor:graphifyy/<version>` (a slash, matching how the existing `extractor_version` column spells it), not `@<version>`. The others are as D7 lists. The text extractor's prompt version is `text-extractor/v2`, and `re-extract`'s current version is `text-extractor/v2/<model>`.
- **I10. "Concepts the run created" is a timestamp (D3).** The runner reads the database's `now()` before the first document and induces over concepts whose `created_at` is at or after it, under the run's source prefix (`git://<repo>/`, derived from the first document's URI and path). The name-match pass runs once after the documents, then induction. Both are best-effort: a failure is logged and counted, and the run still succeeds.
- **I11. Re-extraction reads stored vectors (D19).** `re-extract` reads each chunk's vector from Qdrant by point ID (`VectorIndex.vector_of`) and embeds the chunk only when the point is missing, token-accounted under `ingest_embed`.
- **I12. Link evidence is revision-bound like edge evidence (D9).** Re-ingesting a document with new text or classification also deletes its `concept_link_evidence` rows, with its concept sources and edge evidence, and extraction proposes fresh ones.
- **I13. Merged-away concepts in lineage (D17).** Lineage follows merges up to three levels and marks rows from an absorbed concept with `via: {element_kind, element_id}`; such rows show only when the absorbed concept was visible through its merge rows' inputs.
- **I14. Smoke's chat stub names kinds.** The deterministic stub gives the public fixture's concepts the kind "Context catalogue" and the `confidential:legal` copy's concepts "Privileged settlement matter". Names close in meaning are consolidated (I7), so the legal kind needs a distinct name to derive only from legal chunks.
- **I15. `broader` and `narrower` join the relationship vocabulary.** `add-ontology-admin-ui` (D6) needs a relationship to place a concept under a more general one; its owner approved that ask on 2026-12-10. The migration seeds both, each the other's inverse, and creates their AGE edge labels beside `implemented_by` and `implements`. Nothing proposes them automatically yet.
- **I16. On-demand induction runs in the ingestion service.** `isolate-service-env` gives the chat model's key to ingestion only (its scenario "Chat key reaches only ingestion"), so the pipeline can't call the chat model. `POST /graph/kinds/induce` stays the public route and is still authorised as `graph.write` by the pipeline, which then forwards it, with the caller's credentials, to ingestion's `POST /ontology/induce` through the same proxy as the ingestion routes. Ingestion authorises it again as `graph.write`, answers `409 extraction_disabled` when extraction is off or no chat model is configured, and otherwise runs D3 in the background with the registry-built chat client and returns `202`. The pipeline reads no chat setting. Owner decision, 2026-12-12, when `add-domain-ontology` merged into `development` after `isolate-service-env`.
