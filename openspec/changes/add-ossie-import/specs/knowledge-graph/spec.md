## ADDED Requirements

### Requirement: Ossie import route

The pipeline SHALL expose `POST /graph/import/ossie`, mapped to a new OPA action `graph.import` that SHALL be granted to the `admin` role only and SHALL be state-changing. The body SHALL hold `document` (YAML or JSON text), a required `classification` and an optional `source_revision` of at most 200 characters. The import SHALL make no model call.

#### Scenario: A valid document imports

- **WHEN** an admin posts a valid `0.3.0.dev0` document with `classification: "internal"`
- **THEN** the response is `200` with `status: "imported"`, the entity id, `source_uri` `ossie://<model name>`, the content hash, the revision and the document's dataset, field, metric and relationship counts

#### Scenario: A reader can't import

- **WHEN** a caller holding only the `reader` role posts a document
- **THEN** OPA denies `graph.import`, the response is `403 forbidden`, and an `access_audit_log` deny row is written

### Requirement: Supported Ossie versions

The importer SHALL accept Ossie core version `0.1.1`, whose `semantic_model` array MUST hold exactly one model, and version `0.3.0.dev0` as of `apache/ossie@b8040d4`, a flat document. It SHALL reject every other version with `422 unsupported_version` naming the two it accepts, and SHALL ignore properties it doesn't map.

#### Scenario: The released version imports

- **WHEN** an admin posts a `0.1.1` document whose `semantic_model` array holds one model
- **THEN** it imports with the same mapping as a `0.3.0.dev0` document with the same content

#### Scenario: Several models in one document are refused

- **WHEN** a `0.1.1` document's `semantic_model` array holds two models
- **THEN** the response is `422 invalid_ossie_document` saying to split the document, and nothing is written

#### Scenario: An unsupported version is refused

- **WHEN** the document declares `version: 0.2.0.dev0`
- **THEN** the response is `422 unsupported_version` naming `0.1.1` and `0.3.0.dev0`, and nothing is written

### Requirement: Ossie document validation

The importer MUST parse with a safe loader that refuses YAML aliases. It MUST reject a document over 2 MiB with `413 document_too_large`, and a document with more than 10,000 elements, a structural error, a metric with no readable primary expression, nesting too deep to parse or a value YAML can't construct with `422 invalid_ossie_document` listing each error with its path. A `0.1.1` document's dataset-scoped `metrics` SHALL be ignored. It MUST write nothing for an invalid document.

#### Scenario: Structural errors are reported with their paths

- **WHEN** a dataset has no `source`, a relationship's `to` names no declared dataset, and another relationship has `cardinality: ManyToMany`
- **THEN** the response is `422 invalid_ossie_document` with one error per problem, each with its path, and nothing is written

#### Scenario: YAML aliases are refused

- **WHEN** the document uses a YAML anchor and alias
- **THEN** the response is `422 invalid_ossie_document` and nothing is written

#### Scenario: Oversized documents are refused

- **WHEN** the document is larger than 2 MiB
- **THEN** the response is `413 document_too_large` and nothing is written

#### Scenario: A name clash inside a document is refused

- **WHEN** a model declares dataset `revenue` and model-scoped metric `revenue`
- **THEN** the response is `422` naming both elements, and nothing is written

### Requirement: Ossie import classification is required

The import's `classification` MUST be supplied; there SHALL be no default. A missing value SHALL be `422`, and a value that is not `public`, `internal` or `confidential:<domain>` SHALL be `400 invalid_classification`.

#### Scenario: A missing classification is refused

- **WHEN** the body has no `classification`
- **THEN** the response is `422` and nothing is written

#### Scenario: An invalid classification is refused

- **WHEN** the body has `classification: "secret"`
- **THEN** the response is `400 invalid_classification` and nothing is written

### Requirement: Ossie importers must be entitled to the model

Before writing, the route SHALL ask `opencg.entitlement` in one call, under distinct candidate ids, whether the caller may read the model as it would be stored and, when the model exists (tombstoned or not), as it is stored now. Unless both are allowed, it MUST write nothing but an `access_audit_log` deny row (action `graph.import`, reason `classification_not_entitled`, with the decision's policy package and revision) and SHALL answer `403` with reason `not_entitled`, alike in both cases.

#### Scenario: An importer can't write a level they can't read

- **WHEN** an admin without the `legal` role imports with `classification: "confidential:legal"`
- **THEN** the response is `403` with reason `not_entitled`, a deny row is written, and nothing else is

#### Scenario: An importer can't lower another importer's level

- **WHEN** a model is stored as `confidential:legal` and an admin without the `legal` role re-imports it as `public`
- **THEN** the response is the same `403` body as for an unentitled level, and the stored model is unchanged

#### Scenario: A tombstoned model can't be republished at a lower level

- **WHEN** a `confidential:legal` model was tombstoned and an admin without the `legal` role re-imports it as `public`
- **THEN** the response is the same `403` body, and the entity stays tombstoned and unchanged

#### Scenario: The stored level changes during the import

- **WHEN** the stored model's classification changes between the entitlement check and the write, or a model that didn't exist at the check exists at the write
- **THEN** the response is `409 import_conflict` and nothing is written

### Requirement: The Ossie model is a catalogue entity

The import SHALL store each model as one catalogue entity with source `ossie`, URI `ossie://` followed by the percent-encoded model name, the document text as body, its SHA-256 as content hash, the request's classification, and the request's revision or else `sha256:<first 12 hex characters>`. The entity SHALL have no chunks or vectors.

#### Scenario: The model is recorded with its revision

- **WHEN** a model imports with `source_revision: "abc123"`
- **THEN** one entity with source `ossie` holds the document text, its SHA-256 and revision `abc123`

#### Scenario: The model stays out of retrieval

- **WHEN** a model is imported and a caller entitled to it calls `/retrieve` with the default `retrieval.basics.lexical_chunks_only: true`
- **THEN** no fragment comes from the model's entity

### Requirement: Ossie elements become concepts

The import SHALL map each dataset to a concept named by its name, of kind `Semantic dataset`; each field to `<dataset>.<field>`, of kind `Semantic field`; each dataset-scoped metric to `<dataset>.<metric>` and each model-scoped metric to its name, of kind `Semantic metric`. A concept's description SHALL be the element's `description`, and its aliases its `display_name`, when different, and its `ai_context.synonyms`, deduplicated and capped at 50.

#### Scenario: Datasets, fields and metrics become concepts

- **WHEN** a model declares dataset `orders` with field `order_date` (display name "Order date", synonym "purchase date") and dataset-scoped metric `total_amount`
- **THEN** concepts `orders`, `orders.order_date` and `orders.total_amount` exist with their kinds, and `orders.order_date` has aliases "Order date" and "purchase date"

### Requirement: Ossie structure becomes edges

The import SHALL write a `defined_in` edge from each field and dataset-scoped metric to its dataset. Each relationship SHALL become a `references` edge from the many side to the one side: `from` to `to` for `ManyToOne`, `OneToOne` or no cardinality, `to` to `from` for `OneToMany`.

#### Scenario: Fields belong to their dataset

- **WHEN** dataset `orders` declares field `order_date` and metric `total_amount`
- **THEN** both concepts have a `defined_in` edge to `orders`

#### Scenario: Relationship direction follows cardinality

- **WHEN** relationship `orders_to_customers` runs from `orders` to `customers` with no cardinality, and `customers_to_orders` from `customers` to `orders` with `cardinality: OneToMany`
- **THEN** both produce the one `references` edge from `orders` to `customers`, with two evidence rows whose spans name the two relationships

### Requirement: Ossie metrics use the fields they name

Each metric SHALL get a `uses` edge to every declared field its primary expression names, as `dataset.field` in any metric or as a bare field name in a dataset-scoped metric. Nothing else in the expression (quoted text, comments, function names) SHALL create an edge.

#### Scenario: Metrics use the fields they name

- **WHEN** model-scoped metric `revenue_per_customer` has `sql: SUM(orders.amount) / COUNT(DISTINCT customers.id)`
- **THEN** it has `uses` edges to `orders.amount` and `customers.id`, and `SUM`, `COUNT` and `DISTINCT` create nothing

#### Scenario: Unresolved references create nothing

- **WHEN** a dataset-scoped metric's expression names `source.quantity` and an undeclared identifier
- **THEN** no `uses` edge is written for either

#### Scenario: Comments and function calls create nothing

- **WHEN** dataset `orders` declares fields `sum` and `amount`, and its metric's `sql` is `SUM(amount) -- orders.sum`
- **THEN** the metric has a `uses` edge to `orders.amount` only

#### Scenario: Keywords and quoted qualifiers create nothing

- **WHEN** dataset `orders` declares fields `end` and `amount`, and its metric's `sql` is `CASE WHEN "other".amount > 0 THEN 1 END`
- **THEN** the metric has no `uses` edge

### Requirement: The references type is import-only

The text extractor SHALL NOT be offered the `references` relationship type, and SHALL NOT write it.

#### Scenario: Extraction never sees references

- **WHEN** a chunk is extracted after `110_ossie_import.sql` is applied
- **THEN** the relationship types given to the extractor are those it had before, without `references`

#### Scenario: A conflicting references type stops the script

- **WHEN** an admin created a `references` type with another inverse before `110_ossie_import.sql` runs
- **THEN** the script fails with an error naming the type, and `/readyz` keeps naming the script

### Requirement: Owner edits never block an import

An owner's edit that moved another row onto an imported element's deterministic id (a rename, an edge edit or a link retarget) MUST NOT fail the import; the element SHALL be written under a fresh id.

#### Scenario: A renamed concept doesn't block the import

- **WHEN** an owner renamed the imported concept `orders.discount` to "Order discount" and a new version of the model still declares `orders.discount`
- **THEN** the import succeeds and writes a new concept `orders.discount` beside the renamed one

### Requirement: Ossie imports cite the model

Every `concept_source`, `relationship_evidence` and `concept_link_evidence` row the import writes SHALL cite the model's entity, bound to its content hash and classification. Unless an owner deprecated the `defined_in` link type, each imported concept SHALL get a confirmed `defined_in` link to the model's entity with `origin = import` and one evidence row; an existing `manual` link SHALL keep its origin and gain the row.

#### Scenario: Each concept links to the model

- **WHEN** a model imports
- **THEN** each imported concept has a confirmed `defined_in` link to the model's entity, with one evidence row citing it

#### Scenario: Imported terms follow the model's entitlement

- **WHEN** a model is imported as `confidential:legal` and a caller without the `legal` role lists concepts, reads one, or reads its links or lineage
- **THEN** no imported concept, edge, kind assignment, link or lineage row from the model is returned, and nothing says any was withheld

#### Scenario: An imported term joins an extracted concept

- **WHEN** an extracted concept `customers` exists from a public document, and a model imported as `internal` declares dataset `customers`
- **THEN** there is one concept `customers` with both sources; a caller entitled only to `public` sees the extracted text and edges, and a caller entitled to `internal` also sees the model's description, aliases, kind and edges

### Requirement: Ossie imports never undo an owner's decision

Imported concepts and edges SHALL be `confirmed`, and a matching `candidate` SHALL be promoted with a `graph_audit_log` row. The import MUST NOT change a `tombstoned` concept, edge or link (state, kind or text) or write a new row for it, though it replaces the model's own earlier rows on it. It MUST skip edges that touch a skipped concept or have a deprecated type.

#### Scenario: A candidate is promoted

- **WHEN** a candidate concept `customers` exists and a model declares dataset `customers`
- **THEN** the concept is `confirmed` and a `graph_audit_log` row records `candidate` to `confirmed`

#### Scenario: A tombstoned concept stays tombstoned

- **WHEN** an owner tombstoned concept `orders.legacy_flag` and a model declares that field
- **THEN** the concept stays `tombstoned` and gets no source, link or lineage row from the model

### Requirement: Ossie imports keep other writers' kinds

The import MUST set a kind only on a concept with no kind, or whose current kind this model's own import assigned (an `import` lineage row that assigned that kind and cites the model). A concept that drops out of the model SHALL hand that kind to another Ossie model that still sources it, else lose it.

#### Scenario: An owner's kind is kept

- **WHEN** concept `customers` has the confirmed kind `Party` and a model declares dataset `customers`
- **THEN** the concept keeps the kind `Party`

#### Scenario: An owner's choice of an Ossie kind is kept

- **WHEN** an owner set concept `orders` to the kind `Semantic metric` and a model declares dataset `orders`
- **THEN** the concept keeps `Semantic metric`

#### Scenario: Another model's kind is kept, then handed over

- **WHEN** model `sales` kinded concept `customers`, model `billing` also declares it, and then `sales` drops it
- **THEN** importing `billing` leaves the kind's lineage on `sales`, and the later `sales` import hands the kind to `billing` with an `import` lineage row citing `billing`

### Requirement: Ossie import responses describe only the document

The import's response MUST NOT say which elements were skipped, reused or merged into an existing concept. Its element counts SHALL be those the document declares, and its removed counts SHALL describe only the model's own earlier contribution.

#### Scenario: A hidden match changes nothing in the response

- **WHEN** the same document is imported into a graph that holds a tombstoned concept with one of its names, and into one that doesn't
- **THEN** both responses have the same counts

### Requirement: Unchanged Ossie re-import writes nothing

Re-importing a document to a live (not tombstoned) model with the same content hash, classification and revision, at the same mapping version, SHALL write no entity, graph, `graph_audit_log` or lineage row and SHALL answer `status: "unchanged"`; the request's `access_audit_log` allow row SHALL still be written. Concurrent imports in one tenant SHALL be serialised.

#### Scenario: The same document twice

- **WHEN** a document is imported, then imported again unchanged
- **THEN** the second response has `status: "unchanged"`, and it added no entity, concept, edge, link, evidence, `graph_audit_log` or lineage row, and one `access_audit_log` allow row

### Requirement: Changed Ossie re-import replaces the contribution

Importing a changed document SHALL replace the model's whole contribution in one transaction: delete the entity's source, evidence and link-evidence rows, write the new contribution, and write one `graph_audit_log` row per live concept, edge and link the model contributed before and no longer does. Their states SHALL be left alone, a removed concept's kind assigned by this model's import SHALL be cleared, even when that kind was tombstoned since, and the response SHALL report their counts.

#### Scenario: Re-importing a tombstoned model restores it

- **WHEN** a model's entity was tombstoned and an entitled admin imports the same document again
- **THEN** the response has `status: "imported"`, the tombstone is cleared, and the contribution is rewritten

#### Scenario: A new revision replaces the old one

- **WHEN** a model is re-imported with field `orders.discount` removed and field `orders.tax` added
- **THEN** `orders.tax` has a current source, `orders.discount` has no current source from the model, keeps its state and loses its `Semantic field` kind, the response reports one removed concept, and an audit row names it

#### Scenario: A new classification re-records everything

- **WHEN** an unchanged document is re-imported with another classification the importer may read
- **THEN** every row is re-bound to the new classification and lineage gains rows citing it

### Requirement: Ossie import audit

Every concept, edge, kind and link the import creates, promotes or re-records SHALL get one `graph_audit_log` row in the import's transaction, with the principal as actor and identifiers, not document text, in `after`. The writer SHALL insert the request's `access_audit_log` allow row in the same transaction, also when no graph audit row follows, and a failed import SHALL leave none of its rows.

#### Scenario: Everything lands or nothing does

- **WHEN** a write fails halfway through an import
- **THEN** no entity, concept, edge, link, evidence, audit, lineage or access-audit row from it remains

### Requirement: Ossie import lineage

Every concept, edge and link the import writes SHALL get one lineage row with activity `import`, agent `importer:<mapping version>` (`importer:ossie-import/v1`), the model's entity as its snapshotted input, and the element path and Ossie version in `detail`. When the import assigns a concept an Ossie kind, the concept's row SHALL carry that kind under `refs` and SHALL become its `kind_provenance_id`; otherwise the concept's `kind_provenance_id` MUST NOT change.

#### Scenario: Lineage reaches the model and its revision

- **WHEN** an entitled caller reads `GET /graph/lineage/concept/{id}` for an imported concept
- **THEN** an `import` row cites the model's entity with source `ossie`, its URI, its revision and its content hash

### Requirement: Built-in Ossie kinds

The importer SHALL create, on first use in a tenant and at fixed ids, four confirmed kinds with `origin = ossie` whose labels have no lineage inputs: `Semantic model`, and its children `Semantic dataset`, `Semantic field` and `Semantic metric`. It SHALL find them by id, using a renamed one and neither using nor recreating a tombstoned one. It SHALL assign no kind from a live kind of another origin with one of these names, and a child SHALL get no parent when `Semantic model` is unavailable.

#### Scenario: The kinds appear on first import

- **WHEN** a tenant's first model is imported
- **THEN** the four kinds exist, confirmed, and every caller with `graph.read` can see them

#### Scenario: A renamed or tombstoned Ossie kind

- **WHEN** an owner renamed `Semantic field` to "Measure", and tombstoned `Semantic metric`, before the next import
- **THEN** imported fields get the renamed kind, imported metrics get no kind, and neither kind is created again

#### Scenario: A clashing kind is not used

- **WHEN** an induced kind named "Semantic dataset" exists before the first import
- **THEN** imported datasets get no kind from it

### Requirement: Ossie kinds stay out of the text paths

Kinds with `origin = ossie` MUST NOT enter extraction, induction or classification prompts, or kind name and similarity matching, and their names MUST be rejected as induced or extracted kind names. Induction and classification MUST NOT read contributions from an entity whose last graph write was the Ossie importer.

#### Scenario: Extraction never offers an Ossie kind

- **WHEN** a tenant has the Ossie kinds and a chunk is extracted
- **THEN** none of them is in the prompt's kind subset, and a concept the model labels "Semantic metric" gets no kind from it

#### Scenario: Classification never reads the model

- **WHEN** `classify-concepts` runs with no source filter after a model was imported
- **THEN** no text from the model's entity is sent to the chat model


#### Scenario: A renamed Ossie kind stays out of extraction

- **WHEN** an owner renamed `Semantic field` to "Measure" and annotate-mode extraction labels a concept "Measure"
- **THEN** the concept gets no kind from it
### Requirement: Ossie import schema readiness

`110_ossie_import.sql` SHALL add the `references` relationship type (inverse `referenced_by`) and its AGE edge label, and allow the `import` lineage activity, the `import` link origin and the `ossie` kind and label origin, in one transaction. It SHALL be re-runnable. Pipeline and ingestion `/readyz` SHALL return `503` naming the script while the lineage activity check doesn't allow `import`.

#### Scenario: An existing volume without the script

- **WHEN** `graph_provenance_activity_check` doesn't allow `import`, even if an admin created a `references` type by hand
- **THEN** `/readyz` returns `503` naming `110_ossie_import.sql` and `make db-apply SQL=110_ossie_import.sql`

#### Scenario: The script runs twice

- **WHEN** `make db-apply SQL=110_ossie_import.sql` runs twice
- **THEN** the second run succeeds and changes nothing
