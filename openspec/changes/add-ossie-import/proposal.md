Roadmap item: [`add-ossie-import`](../../../ROADMAP.md#add-ossie-import)

Status: approved for implementation under the owner's instruction (2026-12-08) to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-ossie-import` (Next band). Organisations that already model their business terms, for example with NVIDIA Auto Ontology or a BI semantic layer, have no way to bring those terms into openCG. The graph has to re-derive them from documents with a chat model, and the two graphs drift: the semantic layer says `customers` joins `orders` on `customer_id`, while openCG holds a candidate concept "Customer" with whatever relations the extractor guessed.

Apache Ossie (formerly Open Semantic Interchange) is the vendor-neutral YAML format for semantic models: datasets, their fields, the relationships between them and the metrics computed over them, each with descriptions and AI synonyms. Auto Ontology, dbt, Snowflake and others export it. Importing it gives openCG a confirmed, authoritative backbone of business terms that extraction and retrieval can build on.

This item is in Next, not Now. The Now band's benchmark programme doesn't measure graph import, and nothing in Now depends on it. It is being built now because the owner asked for the whole roadmap to be executed (2026-12-08). It is not a benchmark row; design D13 says how it is judged instead.

## What Changes

- **Import route.** `POST /graph/import/ossie` takes one Ossie semantic-model document (YAML or JSON text) and a required classification. It parses the document without YAML aliases or custom tags, checks its structure and references, and writes the result in one transaction. A new OPA action, `graph.import` (admin only), guards it, with a `ROUTE_ACTIONS` entry.
- **Supported versions.** Ossie core `0.1.1` (the released version, with the `semantic_model` array) and `0.3.0.dev0` as of `apache/ossie@b8040d4` (the flat document). Any other version is rejected with `422`.
- **The document becomes a catalogue entity.** Each model is stored as one entity with source `ossie`, URI `ossie://<model name>` (percent-encoded), the document text as its body, the caller's classification, a SHA-256 content hash and a revision. Every concept, edge, kind assignment and link the import writes cites that entity, so `add-graph-entitlement`'s rules decide who sees them. Nobody sees an imported term unless they may read the model's classification. The entity has no chunks or vectors, so retrieval doesn't return it.
- **Mapping onto the domain ontology** (`add-domain-ontology`):
  - each dataset, field and metric becomes a **confirmed concept**, named by its Ossie reference name (`orders`, `orders.order_date`, `orders.total_amount`, `revenue_per_customer`), with its description and its display name and synonyms as aliases;
  - each concept gets one of three **built-in kinds**, `Semantic dataset`, `Semantic field` or `Semantic metric`, under a parent `Semantic model` kind, created on first import and kept out of extraction and induction;
  - fields and dataset-scoped metrics get a **`defined_in` edge** to their dataset, each Ossie relationship becomes a **`references` edge** (a new relationship type) from the many side to the one side, and each metric gets a **`uses` edge** to every field its expression names;
  - each concept gets a confirmed **`defined_in` link** to the model's entity;
  - every write gets an **`import` lineage row** citing the entity, and a **graph audit row**.
- **Existing concepts are reused, never resurrected.** An imported term whose name matches an existing concept joins it as a new source, and a candidate is promoted to confirmed. A tombstoned concept or edge is left alone, and so is a concept's kind set by anyone other than the importer.
- **Re-importing is idempotent.** The same document with the same classification and revision writes nothing and answers `unchanged`. A changed document replaces the model's whole contribution, appends lineage and reports what was removed.
- **Fail-safe classification.** The classification has no default. The caller must be entitled to it, and to the model's current entity if one exists; otherwise the import is refused with `403` and an access-audit deny row.
- **Schema.** A new init script, `120_ossie_import.sql`, adds the `references` relationship type and its graph label, and allows the `import` lineage activity, the `import` link origin and the `ossie` kind origin. `/readyz` names the script until it is applied.

Out of scope: export, Ossie's separate ontology and mapping documents, an admin UI upload page, a CLI, and a dry-run preview. Those can follow.

## Capabilities

### New Capabilities

None. The import extends the knowledge graph.

### Modified Capabilities

- `knowledge-graph`: Ossie semantic-model import, its mapping, its classification rule, idempotent re-import, the `references` relationship type, the Ossie kinds and the import's schema readiness.
- `retrieval-pipeline`: `graph.import` joins the list of route actions.
- `entitlement-audit`: `graph.import` joins the state-changing actions whose allow rows are recorded.

## Impact

- **Roadmap:** the item's `Depends on` changes from `none` to `add-domain-ontology`, because the import maps onto that change's kinds, links and lineage. `add-ontology-turtle-io` said it would provide a mapping this item reuses; this item now ships first and imports a different format, so that item's Scope is reworded to follow this item's pattern (the document as a catalogue entity, `import` lineage and audit) instead.
- **Database:** new `infra/postgres/init/120_ossie_import.sql` (re-runnable). Existing stacks apply it with `make db-apply SQL=120_ossie_import.sql`.
- **Ingestion:** `text_graph_writer.load_vocabulary` leaves out `references`, so the text extractor's prompt and allowlist don't change.
- **Pipeline:** declares `pyyaml` (already locked through `opencg-shared`); new `graph/ossie.py` (parse, validate and map), `storage/ossie.py` (the transactional writer) and `graph/ossie_routes.py`; `app.py`, `security.py` (route action, state-changing set), `storage/schema.py` (readiness), `graph/lineage.py` (the `import` activity), and `graph/kinds.py` (keep the Ossie kinds and the Ossie entity out of the text extraction paths, as code kinds are).
- **Policy:** `graph.import` in `infra/opa/data/opencg.json`, a policy test, and a new revision.
- **Shared:** an `OssieImportResult` wire type in `packages/shared` and `packages/shared-py`; the `ossie` kind origin, `import` link origin and `import` lineage activity; a counter `opencg_ossie_imports_total{outcome}` in `metrics.py`.
- **Cost:** none. The import makes no model calls, so there is nothing to token-account.
- **Docs:** `docs/API.md` (the route), `docs/ARCHITECTURE.md` (the mapping), `docs/OPERATIONS.md` (the script and how to import), the README status list and the CHANGELOG.
- **Depends on:** `add-domain-ontology` (#27) and, through it, `add-graph-entitlement` (#25). This change can't merge before them.
