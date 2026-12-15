Roadmap item: [`add-supersession-aware-retrieval`](../../../ROADMAP.md#add-supersession-aware-retrieval)

Status: approved for implementation under the owner's instruction (2026-12-08) to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-supersession-aware-retrieval` (Now band, the benchmark programme). When a document is replaced by a newer version, both versions stay live in the catalogue and both compete in retrieval. An agent can then quote a superseded value, such as an old fee or an old recovery rate, next to the current one, or instead of it.

The benchmark measures exactly this. `add-benchmark-harness` adds at least 40 supersession questions to the Juniper Bay corpus, each worded to ask for the value in force now. Each answering document has a superseded version loaded as a live document (design D13 there). Its scorer marks an answer `stale` when it gives only the superseded value and `mixed` when it gives both, and neither counts as right. Today openCG has no way to tell the two versions apart, so its only defence is the model's own reading of the text.

The corpus already says which version is which. A superseded document (`<id>-v<n>`) carries `superseded_by: <id>` in its YAML front matter, and the current document carries `supersedes: [<id>-v<n>]`. Both versions have the same classification and live in the same corpus folder, so they are ingested from the same repository. The showcase packs mention supersession only in prose ("replaces version 3 of this runbook") and have no superseded version loaded, so nothing changes for them.

## What Changes

- **Ingestion records declared versions.** For a Markdown document with YAML front matter, the git connector copies `id`, `supersedes`, `superseded_by`, `version` and `effective` into the document's catalogue metadata (`doc_id`, `supersedes`, `superseded_by`, `version`, `effective`). A single `superseded_by` value becomes a one-item list. Invalid or oversized values are left out, and the ingest never fails on them. Re-ingesting a source fills in the metadata for documents ingested before.
- **Retrieval resolves the links.** A new supersession stage runs between hybrid retrieval and entitle. In one catalogue query it finds which candidates belong to a document that a live document supersedes. A link counts only when both documents are live documents in the same tenant, source, repository and classification, and the two don't each claim to supersede the other. A link to a document that isn't in the catalogue is ignored, so the old version stays until its replacement is ingested.
- **Superseded versions are left out by default.** The stage moves superseded candidates after every current one, keeping the order within each group. Entitle still sends every candidate to OPA in one call and keeps the first `top_k` allowed, so current versions fill the places. Allowed superseded candidates are then removed and recorded in the audit row as `drop` with `reason = "superseded"` and the successor's entity ID.
- **History on request.** `/retrieve` and `retrieve_for_context` take an optional `include_superseded` boolean (default `false`). When it is `true`, superseded candidates are kept but stay ranked after every current one, so they rank below their replacement.
- **The fragment says which version answered.** A fragment from a document that declares a supersession link, or that openCG found superseded, carries a `version` object: the document's declared `document_id`, `version` and `effective` date, its declared `supersedes` and `superseded_by` lists, and a `status` of `current` or `superseded`. Other fragments are unchanged and carry no `version` key, so their text and token cost stay the same.
- **One switch.** `retrieval.supersession.enabled` (default `true`; `OPENCG__RETRIEVAL__SUPERSESSION__ENABLED`). Off, retrieval behaves exactly as before: no lookup, no reordering, no `version` key, and `include_superseded` has no effect. The audit row's `retriever_versions` records `supersession` as `exclude`, `history` or `off`.
- **An index for the lookup.** New init script `095_supersession_index.sql`: a GIN index over document rows' metadata, so the lookup stays an index scan as the catalogue grows. It only affects speed, so `/readyz` doesn't require it.
- **Telemetry.** A `pipeline.supersession` span with candidate counts, the stage latency histogram (`stage="supersession"`), a `supersession` entry in the usage envelope, and a counter `opencg_retrieval_superseded_total{tenant,action}`. The stage makes no model call.
- **Smoke and docs.** A smoke check ingests a two-version fixture and checks both modes. `docs/MCP.md`, `docs/API.md`, `docs/ARCHITECTURE.md`, `docs/OPERATIONS.md` and `CHANGELOG.md` are updated.

## Deviations from the roadmap

- **Declared links, not extracted graph edges.** The item's Scope says "honour `supersedes` edges and declared `superseded_by` metadata". The corpus's `supersedes` edges are the current document's front-matter list, and this change reads them. It does not read knowledge-graph `supersedes` edges. Those join concepts, and today a concept has no link to the document version it names: `concept.source_entity_id` is only the chunk where the name was first seen, often a third document that mentions both versions. Treating such an edge as a document link could hide an unrelated document. The item's Scope is edited to say "declared in front matter", and its Capabilities become `retrieval-pipeline, ingestion, mcp-server`, because the change records front matter at ingest, adds a tool argument and doesn't touch the graph (design D1, open question 1). Its `Depends on` gains `improve-retrieval-basics`, whose entitlement backfill and front-matter reading this change builds on.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `retrieval-pipeline`: a supersession stage, the default exclusion, the history option, the fragment's `version` object, the switch, the audit decision and the telemetry.
- `ingestion`: declared version front matter recorded in document metadata.
- `mcp-server`: `retrieve_for_context` declares and forwards `include_superseded`.

## Impact

- **Code:**
  - `packages/shared-py` (config switch; `RetrievalRequest.include_superseded`; `ContextFragment.version`; the new counter) and `packages/shared` (the TypeScript mirrors);
  - `services/ingestion` (`connectors/git.py`: front-matter fields);
  - `services/pipeline` (new `stages/supersession.py`; one new `CatalogStore` method; a few lines in `app.py`);
  - `services/mcp-server` (`tools.ts`: schema, validation, forwarding);
  - `infra/postgres/init/095_supersession_index.sql`;
  - `tests/smoke`.
- **API:** additive. `include_superseded` is optional, and the `version` key appears only on fragments from versioned documents. With the default switch on, a superseded version that used to be returned no longer is.
- **Operations:** apply `095_supersession_index.sql` to an existing volume (`make db-apply SQL=095_supersession_index.sql`), and re-ingest sources whose documents declare versions so their metadata is recorded. No new service, model or dependency.
- **Security:** no new route, so `ROUTE_ACTIONS` is unchanged. The OPA call, its input and the policy are unchanged; every candidate is still decided in one call. A link joins only documents of the same repository and classification, so one repository can't hide another repository's documents, and a fragment's `version` object holds only its own document's declared fields plus its status.
- **Benchmark:** measured as an A4-onward row against the reference row on the evaluation set, under the harness's keep rule. The keep target is entitled accuracy, because the harness offers no supersession target. The scorecard's supersession accuracy and its `stale` and `mixed` shares are this item's own measure (design D10, open question 2). The run needs corpus v1.1.0, which `add-benchmark-harness` publishes, and the owner's paid gemma4:31b run.
- **Neighbours:**
  - `add-rerank-and-compression` also reorders candidates. A rerank must run before this stage's post-entitle step, or it would undo the history ordering (design, Risks);
  - `add-answerability-check` reads retrieval scores, which this change doesn't alter;
  - `add-document-links` imports declared links as graph edges, and could later import these too (open question 1);
  - `add-comparison-demo` uses this change for its superseded-value scene.
