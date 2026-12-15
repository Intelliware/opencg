## Context

`add-domain-ontology` (#27) gives the knowledge graph what an imported model needs: concept kinds with labels and an origin, typed concept links, and an append-only, PROV-O-shaped lineage table whose inputs snapshot the catalogue entity they cite. `add-graph-entitlement` (#25), under it, decides who sees a concept or edge from its `concept_source` and `relationship_evidence` rows. A row counts only while it is bound to its entity's current `content_hash` and `classification`, and only for callers entitled to that entity. Writers replace an entity's whole contribution in one transaction and record the revision in `entity_graph_state` (`services/ingestion/src/opencg_ingestion/graph_sources.py`).

Every graph writer today runs inside ingestion and starts from a catalogue entity: a chunk for the text extractor, a code file for graphifyy. Concepts are keyed by `uuid5(tenant:dedupe_key)`, where the dedupe key is the NFKC-folded, lower-cased, whitespace-squeezed name, so the same name from two writers lands on one concept (`text_graph_writer.py`, `graph_writer.py`).

Apache Ossie is an Apache Software Foundation incubating project, licensed Apache-2.0, formerly Open Semantic Interchange (OSI). Its core specification describes one semantic model per document: `datasets` (logical tables) with `fields` and dataset-scoped `metrics`, `relationships` between datasets (equality joins with an optional cardinality), and model-scoped `metrics`. Each element can carry a `description`, a `display_name` and an `ai_context` with `synonyms`. Ossie also publishes a separate ontology specification (concepts and multi-role relationships) and a mapping specification; NVIDIA Auto Ontology exports all three. The roadmap item asks for the semantic model only.

## Goals / Non-Goals

**Goals:**

- An Ossie semantic model lands as confirmed concepts, kinds, edges and links, each with lineage back to the document and its revision.
- Nobody sees an imported term unless they may read the model's classification, and the classification is never guessed.
- Importing the same document twice changes nothing; importing a new version replaces the old version's contribution.
- Imported terms meet extracted ones: a dataset named `customers` and an extracted concept "customers" are the same concept.

**Non-Goals:**

- Export, which the roadmap item leaves for later.
- Ossie's ontology and mapping documents. They are a different, richer model (multi-role relationships, value types) and deserve their own item.
- Parsing SQL. Expressions are read only to find which declared fields a metric names (D6).
- An admin UI page, a CLI command or a dry run. The route is enough for an operator with `curl`; `add-ontology-admin-ui` can add an upload page.
- Changing retrieval, extraction or induction behaviour for anything other than the imported rows (D7).

## Decisions

### D1. Supported Ossie versions, pinned

The importer accepts exactly two `version` values:

- **`0.1.1`**, the released version (2025-12-11, tag `osi-0.1.1-rc1`, commit `bfacc23`). Its document holds a `semantic_model` array, expressions use `expression.dialects[].expression`, and there are no dataset-scoped metrics (a `metrics` list on a `0.1.1` dataset is ignored). A `semantic_model` array with more than one model is rejected with `422`, with a message to split it, because Ossie's own migration guidance says never to pick the first model silently.
- **`0.3.0.dev0`**, the unreleased development version, as of `apache/ossie@b8040d4` (2026-12-10). Its document is flat (model properties at the root), expressions use `expression.sql` with optional `nonportable_dialects`, and datasets may carry their own `metrics`. Auto Ontology's current exports use this shape.

Any other version, including `0.2.0.dev0`, is `422 unsupported_version` naming the two supported values. The importer reads only the properties D2 maps, and ignores the rest (`nonportable_extensions`, `custom_extensions`, `extended_metadata`, `dimension`, `primary_key`, `unique_keys`); unknown properties are not an error, so additive changes to the dev version keep working.

*Alternatives:* vendoring Ossie's JSON Schema (`ossie-schema.json`) and validating with `jsonschema` is exact, but it pins a mutable draft byte for byte, adds a dependency, and would reject documents for properties the importer never reads. Supporting only `0.3.0.dev0` follows Auto Ontology but leaves the only released version out. Supporting only `0.1.1` would refuse what current tools export.

**Licence and status.** Ossie is Apache-2.0 and openCG is MIT. openCG implements a reader for the published format and copies no Ossie code, schema or example; the test fixtures are written by hand. The `0.3.0.dev0` specification says "do not depend on this version in production", so the docs call its support provisional and the pinned commit is named in `graph/ossie.py`.

### D2. The mapping

| Ossie element | openCG |
|---|---|
| The model | One catalogue entity: source `ossie`, URI `ossie://<model name>` (percent-encoded), title the model name, body the document text (D3) |
| Dataset | A concept named `<dataset>`, kind `Semantic dataset` |
| Field | A concept named `<dataset>.<field>`, kind `Semantic field`, and a `defined_in` edge to its dataset |
| Dataset-scoped metric | A concept named `<dataset>.<metric>`, kind `Semantic metric`, and a `defined_in` edge to its dataset |
| Model-scoped metric | A concept named `<metric>`, kind `Semantic metric` |
| Relationship | A `references` edge between the two datasets' concepts (D6) |
| A metric's expression | A `uses` edge from the metric to each declared field it names (D6) |
| Every concept above | A confirmed `defined_in` concept link to the model's entity (D8) |

Concept names are Ossie's own reference names (the "Referenced as" column of the core specification's metric-scoping table), because they are unique within a model and stable across exports. Each concept's description is the element's `description`. Its aliases are its `display_name`, when it differs from the name, then the strings in `ai_context.synonyms`, deduplicated and capped at 50. A plain-string `ai_context` is not split into synonyms, because its format is free text. Two elements that map to the same dedupe key (a dataset and a model-scoped metric both called `revenue`) are a `422`, naming both.

*Alternatives:* naming fields by their bare name (`order_date`) collapses `customers.id` and `orders.id` into one concept. Naming datasets by a humanised name ("Order line item") would meet more extracted concepts, but it is a guess, and a re-export that changed the casing rule would rename every concept. Exact names, with the display name as an alias, keep identity stable; owners can merge an imported concept with an extracted one through the existing merge route.

### D3. The document is a catalogue entity, and its classification decides visibility

The importer upserts one `opencg.entity` row per model, keyed by `(tenant, 'ossie', ossie://<name>)`:

- `body` is the document text exactly as received, and `content_hash` its SHA-256;
- `classification` is the request's (D4);
- `source_revision` is the request's `source_revision` (for example the commit of the repository that holds the model), else `sha256:<first 12 hex characters of the hash>`;
- `metadata` holds `{"ossie_version", "model", "imported_by"}`;
- `parent_entity_id` is null, and there are no chunks.

Every graph row the import writes cites this entity: `concept_source` rows and `relationship_evidence` rows bound to its hash and classification, `concept_link_evidence` rows, and lineage inputs that snapshot it. `add-graph-entitlement` and `add-domain-ontology` then decide visibility with no new rule. A caller entitled to the model's classification sees its terms; anyone else sees nothing of them, and a concept that also has an extracted source shows only what that caller may read.

The entity stays out of retrieval: the dense leg returns only chunks in Qdrant, and the keyword leg leaves out whole-document rows by default (`retrieval.basics.lexical_chunks_only`). With that ablation switch off, the keyword leg can return whole documents, this one included, under the same entitlement as any document; that is the switch's existing behaviour, and this change doesn't alter retrieval. The entity is listed by `GET /entities` under the same entitlement too.

*Alternatives:* storing the import in its own table, with no catalogue entity, would need its own entitlement rule in every graph read, which is the thing `add-graph-entitlement` exists to avoid. Treating imported concepts as owner-made (no sources) would show them to everyone with `graph.read`, whatever the model's classification.

### D4. The classification is required, and the importer must be entitled to it

The request's `classification` has no default. A missing value is `422`, and a value that `is_valid_classification` rejects is `400 invalid_classification`, as on `POST /run/git`. Before writing, the route asks `opencg.entitlement` (one call, tool `graph.import`) about two candidates with distinct ids, because the policy keys its decisions by candidate id: the model as it would be stored, under the synthetic id `ossie-import:requested` (`classification`, source `ossie`, its URI), and the model's current entity, if one exists, under its entity id. "Exists" includes a tombstoned entity: a re-import clears the tombstone (D9), so it must not let someone without access to the deleted model's classification publish it again at a lower one. Both must be allowed. Otherwise the route writes an `access_audit_log` deny row (action `graph.import`, reason `classification_not_entitled`, resource the URI, and the decision's `policy_package` and `policy_revision`, as `add-graph-entitlement`'s deny rows do) and answers `403 {"code": "forbidden", "reason": "not_entitled"}`. The two cases share one body, so a caller who asked for a level they can't read learns nothing about an existing model. One oracle remains: a caller who asks for a level they *can* read, such as `internal`, gets `200` for a new name and `403` for a name already held at a level they can't read. It reveals only that a model with that name exists, which an importer needs to know to avoid clobbering it; Risks records it.

This stops an importer from writing terms they couldn't then see, and from lowering the classification of a model someone else imported at a level they can't read. Inside the transaction the writer takes the tenant's import lock (D9) and re-reads the entity, tombstoned or not, `FOR NO KEY UPDATE` (so a concurrent concept merge's foreign-key checks on the entity don't wait on it). If the stored classification is not the one the check saw, including a model that didn't exist at the check and does now, it answers `409 import_conflict` and writes nothing.

*Alternatives:* defaulting to the most restrictive level has no clear meaning here: `confidential:<domain>` levels are not ordered against each other, and a default domain would hide the import from its own importer. Taking the classification from the document (an `ai_context` or vendor extension) trusts the document's author with access control.

### D5. Concepts and edges are confirmed, and the importer never undoes an owner's decision

For each concept the writer locks the row with the concept's dedupe key, then:

- **none:** inserts it as `confirmed`, with the model's entity as `source_entity_id`;
- **`candidate`:** promotes it to `confirmed`, writing a `graph_audit_log` row from `candidate` to `confirmed`;
- **`confirmed`:** leaves its state;
- **`tombstoned`:** skips the element entirely, with no source row. An owner removed that concept, and an import does not bring it back.

Then it records the model's `concept_source` row (name, description, aliases), reflects the concept into AGE, and writes an `import` lineage row. Edges follow the same rules on the `(from, type, to)` triple: new edges are `confirmed` with confidence `1.0`, candidates are promoted, tombstoned edges and edges touching a skipped concept are skipped. Each written edge gets one `relationship_evidence` row citing the model's entity, with the Ossie element path as its span (for example `relationships/orders_to_customers`). An edge whose relationship type is deprecated is skipped.

Promoting another writer's candidate is deliberate: the model is an authoritative glossary, and confirmation reviews quality, not visibility (`add-graph-entitlement`). The concept remains visible only through sources each caller is entitled to.

### D6. Edges: `defined_in`, `references` and `uses`

- **`defined_in`** (existing type): from each field and dataset-scoped metric to its dataset, as graphifyy does for a method in its class.
- **`references`** (new type, inverse `referenced_by`): one per Ossie relationship, from the dataset that holds the foreign key to the dataset it identifies. Ossie's `cardinality` sets the direction: `ManyToOne` (the default) and `OneToOne` run `from` → `to`; `OneToMany` runs `to` → `from`, because there the `to` side is the many side. Two relationships between the same pair are one edge with two evidence rows. A relationship whose `from` or `to` names no declared dataset, or whose `cardinality` is anything else (`ManyToMany`, a typo), is a `422 invalid_ossie_document`.
- **`uses`** (existing type): from a metric to each declared field its primary expression names. The primary expression is `expression.sql` in `0.3.0.dev0`, else the first `nonportable_dialects` entry; in `0.1.1` it is the `ANSI_SQL` entry of `expression.dialects`, else the first. After removing quoted strings and SQL comments, the importer finds identifier tokens, skipping any followed by `(` (a function call), any with a "quoted" part, and, as bare names, the SQL reserved words a column can't be without quotes (`END`, `CASE`, `AND` and so on). A two-part token `d.f` (case-insensitive, as Ossie resolves unquoted names) names field `f` of dataset `d`, in any metric. In a dataset-scoped metric, a one-part token names that dataset's field. Anything that doesn't resolve to a declared field is ignored, so SQL keywords, functions and `source.<column>` references create nothing. A metric whose expression has no readable primary text (not a mapping, an empty `sql`, or a dialect list that isn't a non-empty list of entries with an `expression` string) is a `422` with the path.

`references` is new because none of the existing types says "holds a key into": `depends_on` is semantic dependency, `mentions` is by name, and `related_to` is symmetric and would lose the direction. It is an import-only type: the text extractor's vocabulary leaves it out (`IMPORT_ONLY_TYPES` in `text_graph_writer.py`), so adding it changes no extraction prompt and a chat model can't emit it.

*Alternative:* edges from field to field for each key column pair are more precise, but they double the edge count and nothing reads them yet.

### D7. Built-in Ossie kinds stay out of the text paths

On first import in a tenant, the writer creates four kinds with `origin = ossie` and `state = confirmed`, at fixed ids `uuid5(tenant:<key>)` in their own namespace:

- `Semantic model` (the parent);
- `Semantic dataset`, `Semantic field` and `Semantic metric` (its children).

Their name and definition labels are fixed text with no lineage inputs, so they are visible to every caller with `graph.read`, like the code kinds. Each concept's kind is set only when the concept is unkinded, or when this model's own import assigned its current kind: its `kind_provenance_id` is an `import` lineage row that assigned that very kind and cites this model. So an owner's kind (set by an edit, or reached by a kind merge, which keeps the pointer), a kind another writer set, and a kind another model's import set are never overwritten. A concept holds one kind assignment (`add-domain-ontology`), so when two models of different classifications share a concept, the first model to kind it keeps the assignment, and a confidential model never takes over a public model's. The assignment's `kind_provenance_id` is the concept's `import` lineage row, so the assignment is shown only to callers entitled to the model. The writer finds its kinds by those fixed ids first, whatever their state or current name: an owner may rename one (it is still used) or tombstone one (it is neither used nor recreated, which would also collide on the id). Only when no row has the id does it check the name: a live kind of another origin holding it means the importer assigns no kind from it and logs the clash. A child kind gets no parent when `Semantic model` is tombstoned or clashes.

The Ossie kinds describe a semantic model's structure, which only the importer assigns, so they are handled like the code kinds (`add-domain-ontology` I8):

- `KindCatalogue._domain()` leaves out `origin = ossie`, so they never enter an extraction prompt, an induction prompt or name and similarity matching;
- `create_kind`'s unique-name fallback never hands a code or Ossie kind to induction or extraction, so an owner's rename ("Semantic field" to "Measure") doesn't open a path to it;
- the four names are reserved (a `RESERVED_KIND_NAMES` set that `is_generic` checks), so induction and annotate-mode extraction can't create a kind with the same name and so reach one by the unique-name fallback. They are kept out of `GENERIC_KIND_NAMES`, whose list is printed into the induction prompt, so the prompt doesn't change;
- the induction and classification contribution query skips entities whose last graph write was the Ossie importer, so the model's text never reaches a chat model.

The name-match pass is unchanged: an imported dataset `orders` may be proposed as `implemented_by` a code symbol `Orders`, which is what that pass is for.

*Alternatives:* reusing `origin = imported`, which `add-domain-ontology` reserved for Turtle, would put these structural kinds into every extraction prompt. Plain names (`Dataset`, `Field`, `Metric`) collide with kinds induction is likely to propose in a bank's corpus, and a clash in either direction would hand the wrong kind to the wrong concepts.

### D8. Each concept links to its definition

Each imported concept gets a `defined_in` concept link (the seeded link type "the target holds the concept's authoritative definition") to the model's entity, with `origin = import`, `state = confirmed` and one `concept_link_evidence` row citing the entity, bound to its revision. `GraphView.link_visible` already shows a non-manual link only with an entitled, current evidence row, so no entitlement change is needed.

A link is unique per concept, type and target, so the writer may meet an existing one. A `tombstoned` link is left alone, with no evidence or lineage. A `candidate` link is promoted to `confirmed`, with an audit row. A `manual` link keeps `origin = manual`, so its visibility rule doesn't change, and gets the evidence row like any other. The `defined_in` link type deprecated by an owner means no links are written.

### D9. Idempotent re-import

The import is **unchanged** when a live (not tombstoned) entity already exists at the URI with the same content hash, classification and revision, and its `entity_graph_state` row records the Ossie writer at the current mapping version, that hash and that classification. An unchanged import writes nothing: no entity update, no audit row, no lineage. It answers `200` with `status: "unchanged"`.

Otherwise, in one transaction:

1. upsert the entity with its own statement on the import's connection, clearing a tombstone as a re-ingest does. It doesn't call `CatalogStore.insert_entity`, which commits on its own connection and deletes the graph contribution before step 2 could note it;
2. note the concepts, edges and links the entity contributed before, then delete its `concept_source`, `relationship_evidence` and `concept_link_evidence` rows. Only the importer's own evidence counts: the name matcher also cites the model's entity for its `implemented_by` edges, and those rows (another `extractor_version`) are neither deleted nor reported;
3. write the new contribution (D5 to D8);
4. for each live concept, edge and link that was contributed before and is not now, write a `graph_audit_log` row (same state on both sides, reason `ossie import: removed from model`). Its state is left alone (a tombstoned element gets no row and no change at all, though step 2 has replaced the model's own old rows on it, which no longer matched its revision anyway): with no current source from the model it disappears for callers who could see it only through the model, and an owner decides whether to tombstone it. A removed concept whose kind this model's import assigned (judged by lineage, so a kind tombstoned since counts) has the assignment cleared, so a concept that still has an extracted source doesn't keep a stale `Semantic field` kind. Removed rows are locked before they are read;
5. record `entity_graph_state` with writer `ossie` and the mapping version.

A transaction-scoped advisory lock on the tenant serialises imports. A lock per model URI would let two models that share concepts lock them in opposite orders and deadlock; imports are rare admin actions, so one at a time per tenant costs nothing. After the entity upsert, the writer locks every concept it may touch (the model's previous contribution and the planned names) in id order, before deleting any source row, which is the order a concept merge takes them in.

The writer finds each concept, edge and link by its natural key (dedupe key, `(from, type, to)` triple, or concept, type and target) and inserts a missing one under its deterministic id. An owner's edit can move another row onto that id (a rename changes a concept's dedupe key but keeps its id; an edge or link edit keeps its id under a new triple or target), so a collision on the id inserts the row under a fresh id instead of failing the import. Lineage is append-only, so each import that writes adds rows and history survives.

The mapping version (`ossie-import/v1`) is part of the unchanged test, so a later mapping change makes the next import of an unchanged document rewrite it.

*Alternative:* comparing a canonical form of the parsed document would make a comment-only edit a no-op. It also means the stored body could differ from the latest document text. Hashing the bytes keeps the entity exactly what was imported, and a whitespace edit only costs a rewrite that produces the same graph.

### D10. Audit and lineage

Every concept, edge, kind and link the import creates, promotes or re-records gets one `graph_audit_log` row in the transaction, with the principal as actor and reason `ossie import`. The row's `after` holds identifiers only: the entity id, the revision and the element path. The writer inserts the request's pending `access_audit_log` allow row itself, first thing in the transaction, so it lands with the import even when every element is skipped and no graph audit row follows. An unchanged import writes no graph, entity or lineage row; the guard still writes its allow row after the handler, as `entitlement-audit` requires for every allowed state-changing action.

Every written concept, edge and link also gets one `import` lineage row (a new activity, added to the database check and to `graph/lineage.py`'s allowed activities), with agent `importer:ossie-import/v1`, the model's entity as its input, and `detail` holding the element path and Ossie version. When the import assigns an Ossie kind (D7), the concept's row holds that kind under `refs`, as the code writer's does, and becomes the concept's `kind_provenance_id`. When the concept keeps another kind, or no Ossie kind is available, the row holds no kind and `kind_provenance_id` is left as it was. All rows from one import share one `activity_id`.

### D11. The route

Parsing uses PyYAML, which the pipeline now declares itself (`pyyaml>=6.0`, already in the lock file through `opencg-shared`).


`POST /graph/import/ossie`, action `graph.import`:

```json
{
  "document": "<the YAML or JSON text>",
  "classification": "internal",
  "source_revision": "<optional, at most 200 characters>"
}
```

- `graph.import` is a new action, granted to `admin` only, and added to the state-changing set. It is separate from `graph.write` because an import also creates a catalogue entity and sets its classification, which `graph.write` never does.
- The document is at most 2 MiB (`413 document_too_large`), and a body with more distinct words than PostgreSQL's full-text vector holds (the catalogue indexes it) is the same `413` and at most 10,000 elements (`422`).
- Parsing uses PyYAML's safe loader with aliases refused, so a small document can't expand into a large one ("billion laughs"); JSON is valid YAML and parses the same way. A non-string where a name is required (YAML reads `2024-01-01` as a date) is a `422`.
- Validation errors are `422 {"code": "invalid_ossie_document", "errors": [{"path", "message"}]}`, at most 50. Text PostgreSQL can't store (a NUL character, an unpaired surrogate) is one of them, in a name, a description, a synonym, the document or `source_revision`.
- The route validates the request body itself, so a malformed body is a `422` counted as `rejected`; the guard's own `403` for a caller without `graph.import` is recorded by the guard, not the import counter.
- Parsing and planning run off the event loop (`asyncio.to_thread`), and the expression scan is one linear pass.
- On success the response is an `OssieImportResult`: `status` (`imported` or `unchanged`), `entity_id`, `source_uri`, `source_revision`, `content_hash`, `classification`, `model`, `ossie_version`, the document's element counts (`datasets`, `fields`, `metrics`, `relationships`), and `removed_concepts`, `removed_edges` and `removed_links`.

The counts describe the document, not what the graph did with each element. A "reused" or "skipped" count would tell the importer that a concept they can't see already holds a name in their model, which `add-graph-entitlement` rules out. Skips are logged, and their number is recorded on the import's span, instead. The removed counts describe the model's own earlier version, which D4 has already checked the importer may read.

### D12. Schema readiness

`120_ossie_import.sql`, re-runnable in one transaction:

- adds `references` (inverse `referenced_by`) to `relationship_vocab` and creates its AGE edge label. If an admin created a `references` type with another inverse or direction first, the script raises an error naming it, so the import never writes edges with the wrong meaning and `/readyz` keeps naming the script;
- widens the checks: `graph_provenance.activity` gains `import`; `concept_link.origin` gains `import`; `concept_kind.origin` and `kind_label.origin` gain `ossie`.

The script adds no table or column, so `storage/schema.py` gains a second, small check: `REQUIRED_CHECKS` maps a check constraint and a value its definition must contain to the script that widens it. `missing_schema` reads `pg_get_constraintdef` for the check constraint `graph_provenance_activity_check` on table `graph_provenance` and reports `opencg.graph_provenance_activity_check[import]` under `120_ossie_import.sql` when `'import'` is missing, and only when `graph_provenance` exists, so an older volume gets the earlier script's message first. Pipeline and ingestion `/readyz` then name the script, as they do for every other one. The widened check is a sound marker because the script is one transaction: if it is there, the other checks and the `references` type are too. The `references` row alone isn't, because an admin can create a type of that name through `POST /graph/vocab` before the script runs.

### D13. Observability, and how the change is judged

- Counter `opencg_ossie_imports_total{outcome}`, `outcome` one of `imported`, `unchanged`, `rejected` (`400`, `403`, `409`, `413`, `422`) or `error`; and the existing stage histogram under stage `ossie_import`.
- Span `pipeline.ossie_import` with the Ossie version, element counts, skips and status.
- No model call, so no token accounting.

This change isn't a benchmark row: it doesn't change retrieval, and the benchmark has no Ossie model. It is accepted when the unit tests show the mapping, idempotency and entitlement rules on hand-written fixtures, and the live checks in `tasks.md` (import a fixture model, re-import it, read it as an entitled and an unentitled caller) pass.

## Risks / Trade-offs

- **Ossie `0.3.0.dev0` is a moving draft.** A breaking change upstream (another rename) could make current exports fail validation or lose fields. Mitigations: the pin is explicit, unknown properties are ignored, and the `422` names the problem. Bumping the pin is a small change with its own fixture.
- **Exact names meet fewer extracted concepts than people expect.** `order_line_item` and "Order line item" stay separate concepts. Owners merge them, and the open question below asks whether a matching pass is wanted.
- **A model name is an existence oracle for importers.** An admin can learn that a model with a given name exists at a level they can't read (D4). They learn nothing of its content, and only holders of `graph.import` can ask. A per-importer namespace for model URIs would close it, at the cost of two importers no longer sharing a model.
- **Promoting a candidate the importer can't see.** A confidential candidate with the same name becomes confirmed. Confirmation never widens visibility, and the audit row records who did it.
- **One kind per concept across models.** When a confidential model kinds a shared concept first, a public model's readers don't see that kind. When the model that kinded it drops the concept, the kind is cleared, and another model that still declares the concept kinds it again on its next changed import.
- **Removed elements linger as confirmed concepts.** A term dropped from the model loses the model's source but keeps its state. It is invisible to callers who saw it only through the model, and the audit log names it for an owner.
- **A wide model writes many audit and lineage rows.** Each concept writes a source row, a link, its evidence, and an audit and a lineage row (with its input) for both the concept and the link; each edge writes evidence, an audit row and a lineage row with its input. A 500-element model writes roughly 6,000 rows each time it changes. Unchanged re-imports write none.
- **Rollback.** The script only adds a vocabulary row and widens checks. Reverting the code leaves them unused; imported rows stay as confirmed concepts that an owner can tombstone. Tombstoning the model's entity doesn't hide them, because `add-graph-entitlement` judges a tombstoned entity by its classification like any other.

## Migration Plan

1. New stacks get `120_ossie_import.sql` from the init directory, after `100_ontology.sql`.
2. Existing stacks run `make db-apply SQL=120_ossie_import.sql`; until then `/readyz` names it.
3. Grant `graph.import` to any role other than `admin` in the OPA data file, then run `make opa-revision`.

## Open Questions

Decided by the conservative default; the owner can change any of them at merge.

- **Multi-model `0.1.1` documents are rejected** rather than imported as several models. Split them first.
- **The source URI comes from the model name.** Two tools that export different models under the same name are treated as one model's versions. An optional `source_uri` in the request would let callers tell them apart.
- **Removed terms are not tombstoned.** Should a term the model no longer declares be tombstoned when the model was its only source?
- **No fuzzy matching between Ossie identifiers and extracted names.** Should the importer add the identifier with underscores replaced by spaces as an alias, or propose candidate merges?
- **A shared concept's kind is not handed over.** When the model that kinded a concept drops it, another model that still declares it doesn't inherit the kind until its own next changed import. Handing it over would need that model's own element type, which its unchanged import doesn't re-read.
- **`graph.import` is admin only.** Should a data-steward role get it without `graph.write`?
- **Ossie's ontology and mapping documents** are out of scope. If Auto Ontology users want them, that is a new roadmap item.
