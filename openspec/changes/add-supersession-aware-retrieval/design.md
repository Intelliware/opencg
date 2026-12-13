## Context

`add-benchmark-harness` puts superseded document versions into the Juniper Bay corpus as live documents. Corpus v1.1.0 (task 6.3 there) has at least 40 supersession questions. In the corpus's `benchmark-questions` branch today there are 25 superseded parameter schedules and 47 questions. Each pair looks like this:

```yaml
# corpus/retail/confidential/heloc-interest-and-limit-parameters-v1.md
id: heloc-interest-and-limit-parameters-v1
classification: confidential:retail
version: "1.3"
effective: 2025-11-03
superseded_by: heloc-interest-and-limit-parameters

# corpus/retail/confidential/heloc-interest-and-limit-parameters.md
id: heloc-interest-and-limit-parameters
classification: confidential:retail
version: "1.5"
effective: 2026-09-01
supersedes: [heloc-interest-and-limit-parameters-v1]
```

`make demo-seed` ingests each `corpus/<division>/<class>/` folder as its own git repository (`git://opencg-corpus-<division>-<class>/<id>.md`), with one classification per run. Both versions therefore share a repository and a classification. The harness's own cluster rule reads `superseded_by` the same way (`bench/src/opencg_bench/dataset.py`, `_superseded_by`).

Today:

- **Ingestion** reads front matter only for the title (`connectors/git.py`, `document_title`, YAML `BaseLoader`). A document's metadata is `{path, ext, size}`, and each chunk's metadata copies it (`pipeline_runner.py`, `meta = {**doc.metadata, **ch.metadata, ...}`).
- **Retrieval** (`app.py`, `_retrieve`) runs hybrid retrieval, then entitle, which makes one OPA call over every candidate (`stages/entitle.py`), then assemble, which applies the token budget. With `retrieval.basics.entitle_backfill` on (the default), hybrid retrieval overfetches and entitle keeps the first `top_k` allowed; with it off, hybrid retrieval returns `top_k` and entitle keeps every allowed candidate. The audit row lists every candidate's decision in retrieval order.
- **The knowledge graph** vocabulary seeds a `supersedes` relationship type (`040_graph.sql`); extracted edges of that type join concepts, not documents. Concepts come from the text extractor or graphifyy, and a concept records only `source_entity_id`, the chunk where it was first seen.

Two sibling items change the same retrieve path in parallel: `add-rerank-and-compression` and `add-answerability-check`. So this change keeps its logic in its own module, behind one switch, and makes small edits to `app.py` and the shared response models.

## Goals / Non-Goals

**Goals:**

- Leave superseded versions out of retrieval by default, while still filling `top_k` from current documents.
- Rank superseded versions below their replacement when the caller asks for history.
- Tell the agent which version a fragment comes from.
- Keep entitlement as it is: one OPA call, every candidate decided, fail closed.
- One switch, so the benchmark can compare the change on and off.

**Non-Goals:**

- Reading knowledge-graph `supersedes` edges (D1).
- Inferring versions from prose, titles or dates. Only declared links count.
- Fetching a successor that retrieval didn't return. The successor competes in retrieval like any document.
- Changing the benchmark, its scorer or its targets.
- Admin UI changes. `GET /audit/{id}` already returns every candidate's decision and reason; showing decisions on the `/queries` page is out of scope.

## Decisions

### D1. Declared front-matter links are the signal

A document says which versions it replaces (`supersedes`) or which document replaces it (`superseded_by`), by front-matter `id`. Either direction is enough, because the corpus writes both and other authors may write only one.

- **Why:** it is what the corpus declares, it is exact, and it needs no model call.
- **Alternative: knowledge-graph `supersedes` edges.** Rejected. An edge joins two concepts, and a concept has no link to the document version it names. Its `source_entity_id` is the chunk where the name was first seen, which is often a third document that mentions both versions. Mapping an edge to documents would guess, and a wrong guess hides an unrelated document. When `add-document-links` imports declared links as graph edges, they will come from the same front matter (open question 1).
- **Alternative: parse front matter at query time.** Rejected. Finding every document that claims to supersede a candidate needs a reverse lookup across the catalogue, which a per-request parse can't do.
- **Alternative: resolve links at ingest into a link table.** Rejected. The two versions may arrive in different runs, in either order, and a link table would need upkeep on re-ingest and tombstoning. Resolving at query time over stored declarations has no ordering problem and always reflects what is live.

References match a document's front-matter `id` only, not its file name. A path match would be ambiguous across folders, and every corpus document has an `id`.

### D2. Ingestion records the declarations in document metadata

For Markdown files (`.md`, `.markdown`) with YAML front matter, the git connector adds these keys to the document's metadata, read with `BaseLoader` like the title:

| Front matter | Metadata | Kept when |
|---|---|---|
| `id` | `doc_id` | a string of 1 to 200 characters after stripping whitespace |
| `supersedes` | `supersedes` | a string, or a list of 1 to 50 such strings; a single string becomes a one-item list |
| `superseded_by` | `superseded_by` | the same |
| `version` | `version` | a string of 1 to 200 characters after stripping whitespace |
| `effective` | `effective` | the same |

`BaseLoader` reads a YAML null as the string `null` or `~`, so those (and `Null`, `NULL`) count as absent, as an empty value does. A list that is empty, longer than 50 or holds any invalid item is left out whole, rather than trimmed: a partial list could retire the wrong documents. Anything else is left out too, and invalid YAML is ignored as it is for titles. Chunks inherit the keys through the existing metadata copy. The keys are recorded whatever the switch says, so turning the switch on later needs no re-ingest. They don't depend on `retrieval.basics.document_profile` either, which controls titles and embedded text.

- **Why metadata, not columns:** the catalogue already has a `metadata` JSONB column, and these keys only matter to this stage. A schema change would touch every store and `/readyz`.
- **Re-ingest:** `insert_entity` overwrites `metadata` on conflict, so re-ingesting a source fills the keys in for existing documents.

### D3. When a link counts

Document *S* supersedes document *D* when all of these hold:

1. *D* declares `superseded_by` containing *S*'s `doc_id`, or *S* declares `supersedes` containing *D*'s `doc_id`;
2. both are document rows (`parent_entity_id IS NULL`), live (`tombstoned_at IS NULL`), in the request's tenant, and *S* is not *D*;
3. they have the same `source` and the same repository, meaning the same non-empty authority of a `scheme://` source URI (`git://<repo>/…`);
4. they have the same `classification`;
5. they don't each claim to supersede the other.

A candidate is superseded when its document (its parent, or itself for a document row) has at least one such *S*. A chain (v1 to v2 to v3) leaves only v3 current.

- **Same repository:** a document can only retire documents from its own repository. A writer to one ingested repository can't hide another repository's documents by naming their IDs.
- **Same classification:** under the shipped policy, entitlement is decided by classification, so a caller who may read *D* may also read *S*. A link that changes classification is ignored, and the old version stays visible. The corpus never does this.
- **Live successor:** a reference to a document that isn't ingested, or is tombstoned, is ignored. The old version stays until its replacement arrives.
- **Mutual claims** are an authoring error. Ignoring the link keeps both documents visible rather than hiding both. A longer cycle (A to B to C to A) is not detected and hides every document in it; the audit row's `superseded` decisions show it (Risks).

### D4. Order before entitle, exclude after

The stage runs between hybrid retrieval and entitle:

1. **Look up** the candidates' links in one catalogue query (D8). With no candidates, it makes no query.
2. **Reorder** (default mode only): current candidates first, then superseded ones, each group in fused order. History mode (D5) keeps fused order here.
3. **Entitle** runs unchanged over the reordered list: one OPA call over every candidate, keeping the first `top_k` allowed. Because superseded candidates come last, current ones fill the places first.
4. **Exclude** (the default): remove every superseded candidate from the allowed list, and replace any `beyond_top_k` overflow entry for a superseded candidate. Each becomes a `drop` decision with `reason = "superseded"` and `superseded_by`, the successors' entity IDs. A denied superseded candidate keeps its `deny` decision, so policy decisions are never hidden.
5. **Assemble** applies the budget to what is left.

- **Backfill off:** with `retrieval.basics.entitle_backfill` off there is no overfetch and no cut, so removing superseded candidates leaves fewer than `top_k`. Backfill is on by default.
- **Why reorder rather than drop before entitle:** the baseline requirement "Entitlement enforcement at assembly" says entitle sends *all* candidates to OPA in one request. Reordering keeps that true and needs no change to `stages/entitle.py`. It still lets backfill replace superseded candidates with current ones.
- **Alternative: drop after entitle without reordering.** Rejected: superseded candidates would take `top_k` places and leave the caller short.
- **Alternative: a second OPA call for successors.** Rejected: the spec allows exactly one entitlement request per retrieval.
- The audit row's `candidate_ids` and the order of `candidate_decisions` stay in fused order, so the benchmark's recall from `candidate_ids` is unaffected.

### D5. History on request

`include_superseded: true` on `/retrieve` (and the MCP tool, D7) skips steps 2 and 4. The field is a strict boolean, so `"yes"` or `1` is a `422`, not a silent `true`. With `true`, entitle cuts to `top_k` in fused order, so a relevant old version keeps its place, and the kept candidates are then put current first, superseded last, before the budget. Superseded candidates count towards `top_k` and the budget like any candidate, so a tight budget drops them first.

**Implementation deviation (code review, round 1).** The approved design reordered before entitle in both modes. In history mode that put every superseded candidate behind all the overfetched current ones, so entitle's `top_k` cut dropped them on any catalogue with `top_k` readable current chunks, and history returned no old version. History mode now keeps fused order for the cut and reorders the kept candidates after it. That is "rank them below their replacement": every superseded fragment comes after every current fragment, including its replacement's. Scores are unchanged, so in this mode a later fragment may have a higher score than an earlier one.

- **Alternative: place each superseded fragment right after its own successor.** Rejected: the successor may not have been retrieved, and the simpler rule gives the same guarantee.
- **Alternative: a `filters` key.** Rejected: `filters` narrows the search and is validated as source and classification lists. History changes ranking, not the search.

### D6. The fragment's `version` object

A fragment gets a `version` object when its document declares `supersedes` or `superseded_by`, or when the stage found it superseded:

```json
"version": {
  "document_id": "heloc-interest-and-limit-parameters",
  "version": "1.5",
  "effective": "2026-09-01",
  "status": "current",
  "supersedes": ["heloc-interest-and-limit-parameters-v1"],
  "superseded_by": []
}
```

`status` is `superseded` when the stage found a live successor (D3), else `current`. Every other field is the document's own declaration, so it is text the caller may already read: the front matter is part of the document's body. The only fact from another document is the `superseded` status itself, and D3 limits it to a successor of the same repository and classification. A declared `superseded_by` whose target isn't live leaves the status `current`. The status is what openCG holds, not what the document claims.

When the stage runs, fragments from other documents carry no `version` key: a wrap serializer on `ContextFragment` (`@model_serializer(mode="wrap")`, which works with the `pydantic>=2.9` floor) drops the key when it is unset. Setting `response_model_exclude_none` on `/retrieve` instead would also drop meaningful nulls, such as an unpriced stage's `cost_usd`. That keeps the response shape and the tokens the model reads exactly as before. (`final_context_hash` hashes only `entity_id`, `score` and `text`, so `version` never changes it.)

- **Alternative: always send `"version": null`.** Rejected: about five tokens per fragment on every call, for nothing.
- **Alternative: the successor's title or URI on a superseded fragment.** Rejected: that is another document's data, which the caller may not be entitled to under a custom policy.

### D7. MCP argument

`retrieve_for_context` declares `include_superseded` (`boolean`, default `false`) and forwards it only when given. A non-boolean value is rejected as `invalid_arguments` before the pipeline is called, as `top_k` is. The description tells the agent when to use it: when the question asks about earlier versions or what changed.

The benchmark's plain-RAG arms read the live tool schema word for word (harness D3). They will advertise the argument and ignore it, as plain RAG has no notion of versions, the way they treat an open `filters` object. The harness needs no change.

### D8. The lookup query and its index

`CatalogStore.supersession_links(tenant, entity_ids)` runs two statements on one connection:

1. **Documents:** each candidate's document row (by `coalesce(parent_entity_id, entity_id)`), if live and declaring any of the D2 keys, with its metadata, source, source URI and classification.
2. **Links:** for those documents, every successor that passes D3. One branch matches each declared `superseded_by` reference against successors' `doc_id`. The other matches successors whose `supersedes` contains the document's `doc_id`. Both use JSONB containment (`@>`) on document rows.

The second statement runs only when the first finds a document with a `doc_id` or a `superseded_by`. The new init script adds:

```sql
CREATE INDEX IF NOT EXISTS entity_document_metadata_ix
  ON opencg.entity USING gin (metadata jsonb_path_ops)
  WHERE parent_entity_id IS NULL;
```

The repository is compared with `split_part(source_uri, '/', 3)`, which is the repository name for `git://<repo>/<path>` URIs, the only kind today. A URI that doesn't start with `<scheme>://` (`source_uri ~ '^[^/]+://'`), or has an empty authority, has no repository and never matches, so the third `/`-separated part is always the authority. Another connector with another URI shape would need its own scope rule (Risks).

- **Why an index:** the successor search scans document rows by metadata. On the corpus, about 1,600 document rows, a scan per candidate is a few milliseconds, but it grows with the catalogue. The partial GIN index covers both branches.
- **Why not in `/readyz`:** without the index the query is correct, only slower, so a missing index shouldn't make the service unready.

### D9. Switch, audit and telemetry

- **Switch:** `retrieval.supersession.enabled`, default `true`, in its own config block so sibling items' blocks don't conflict. Off: the stage is skipped entirely, with no query, reordering, `version` key or span, and `include_superseded` is accepted but has no effect.
- **Audit:** `retriever_versions.supersession` is `exclude`, `history` or `off`. Superseded drops are ordinary `drop` decisions, which the audit spec already allows, with `reason = "superseded"`.
- **Span** `pipeline.supersession`: `mode`, `candidates_in`, `superseded`, `demoted` and `latency_ms`. It ends before entitle, so it can't hold the exclusion count, which is only known after entitle; that goes on the enclosing `pipeline.retrieve` span as `superseded_excluded`. Keeping the stage span open across entitle would nest `pipeline.entitle` inside it and add OPA's latency to the stage's. Stage latency goes to `opencg_stage_latency_seconds{stage="supersession"}`, and `usage.by_stage` gets a `supersession` entry with zero tokens. There is no model call, so no token or cost counter moves.
- **Counter** `opencg_retrieval_superseded_total{tenant,action}`, defined in the shared metrics module, with no IDs in its labels. It moves only after entitle succeeds, so a `503 policy_unavailable` counts nothing. `excluded` counts the allowed superseded candidates removed after entitle, within `top_k` or beyond it. `demoted` counts, in history mode, the allowed superseded candidates kept within `top_k` and ranked last. Denied candidates are never counted: `/metrics` has no access control, and a count of denied confidential matches would tell a caller that one matched. The stage span's `superseded` and `demoted` (in history mode, the superseded candidates found) are pre-entitle counts; spans go only to the operator's collector.
- **Error audit rows** (`outcome = "error"`) record the mode too. It depends only on the switch and the request, so it is known even when the request fails before the stage runs.

A failed lookup query fails the request (HTTP 500, counted as an error), as a failed lexical search does. It never returns superseded documents silently.

### D10. Measurement

The item is measured as a benchmark row, under the harness's keep rule (harness D12, D16 S5):

1. The owner deploys this build with the switch on, applies the init script, and re-seeds the demo stack with the corpus release that contains the superseded versions (v1.1.0, from `add-benchmark-harness`), so the metadata is recorded.
2. `make bench ARMS=A4-supersession SLICE=eval` (gemma4:31b, three runs), then `make bench-report RUN=<run-id> BASELINE=<reference-run-id> KEEP=A4-supersession`.
3. The keep target is entitled accuracy, the default. The harness has no supersession target (`opencg_bench.hypotheses.METRICS`), and adding one is a benchmark change with its own pre-registration.
4. This item's own measure is reported beside it: the scorecard's `supersession` accuracy by kind and the entitled set's `stale` and `mixed` shares, against the reference row. The expectation is fewer `stale` and `mixed` answers with no new leaks.

An optional development-slice look first (`make bench ARMS=A4-supersession MODELS=gemma SLICE=dev RUNS=1`) checks for a clear harm before the evaluation run.

## Risks / Trade-offs

- **A successor that retrieval misses.** By default the old version is dropped even when its replacement wasn't retrieved, so the agent may find nothing and abstain. That is better than quoting a retired value, and the two versions usually share most of their text, so the successor tends to rank nearby. The caller can ask for history.
- **A custom policy that decides on more than classification.** Under such a policy, a caller allowed the old version but not the new one loses the old one and doesn't get the new one. They learn that the old version is missing, and the audit row's `superseded` decision names the successor's entity ID, which a tenant reader with `audit.read` can see. Audit rows already list every candidate's ID, denied ones included, so this adds no new kind of exposure. The shipped policy decides on classification, so this can't happen with it (open question 3).
- **Longer cycles** hide every document in them. Mutual claims are handled; a three-document cycle is an authoring error that the audit row shows as `superseded` drops.
- **Repository scope assumes git URIs.** `split_part(source_uri, '/', 3)` is the repository for `git://` URIs. `add-connector-framework` must give each connector a scope rule when it adds another URI shape; until then, every source is git.
- **A rerank stage could undo the ordering.** `add-rerank-and-compression` reorders candidates. If it reorders the allowed candidates after this change's post-entitle step, history mode loses its "below the replacement" ordering; the exclusion still holds. Its proposal should rerank before supersession, or reapply the partition. This is called out for the merge.
- **Not kept.** The 40 or so supersession questions are a small part of the entitled set, so the overall gain may not clear the keep rule's significance test even if `stale` answers fall. Then, before this change is archived, the switch's default goes to `false` in `opencg.yaml`, the config model, this design and the spec, and the result is reported (open question 2).
- **The entitlement requirement's wording.** The in-flight `improve-retrieval-basics` change words its "Entitlement enforcement at assembly" requirement as keeping the first `top_k` allowed candidates "in fused order", with allowed overflow recorded as `beyond_top_k`. This change's ADDED requirements say the cut follows the supersession order and superseded overflow is recorded as `superseded`. Whichever change is archived second reconciles the two (task 10.1): if `improve-retrieval-basics` goes first, this change rewrites its delta as a MODIFIED "Entitlement enforcement at assembly" that states both; if this change goes first, `improve-retrieval-basics` must edit its MODIFIED requirement to say that when the supersession stage runs, the cut follows the supersession order and superseded overflow is `superseded`. The pull request for this change says so, for that change's owner.
- **Stale metadata until re-ingest.** Documents ingested before this change have no `doc_id`, so nothing is superseded until their source is re-ingested. That fails safe: today's behaviour.

**Rollback:** set `OPENCG__RETRIEVAL__SUPERSESSION__ENABLED=false` and recreate the pipeline. The metadata keys and the index can stay; nothing else reads them.

## Migration Plan

1. Apply the index to an existing volume: `make db-apply SQL=095_supersession_index.sql`, which reads the host's copy of the script. A new volume gets it at first start only once the `postgres` image is rebuilt, because the image copies `infra/postgres/init/` at build time.
2. Build the images from this build (`docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev build postgres pipeline ingestion mcp-server`), then recreate the services: `make up-d`, or `make demo-up` for the demo stack, whose overlay mounts the packs and the corpus. `make up-d` alone doesn't rebuild, and on the demo stack it drops those mounts.
3. Re-ingest every source whose documents declare `supersedes` or `superseded_by`. For the demo, `make demo-seed CORPUS=juniper-bay@<version>`: re-ingest updates each document's metadata in place, so no reset is needed (`make demo-reset` only tombstones the showcase packs).

## Open Questions

Each was decided by the conservative default; the owner can change any of them at merge.

1. **Graph edges.** Should `add-document-links` import front-matter `supersedes` links as confirmed graph edges, and should retrieval then read them from the graph instead of from metadata? **Default:** no. Front matter stays the source of truth, and this change reads no graph edges. The roadmap item's Scope and Capabilities are edited to match.
2. **Keep target.** The harness's keep rule offers entitled accuracy, calculation accuracy, reader withholding and abstention, but no supersession measure, and 40 questions may be too few to move entitled accuracy significantly. **Default:** entitled accuracy, with the supersession accuracy and `stale` and `mixed` shares reported beside it. Adding a supersession target to the harness would be its own benchmark change, pre-registered before the run.
3. **A successor the caller can't read.** **Default:** the old version is still dropped (D3 makes this impossible under the shipped policy). The alternative, deciding successors in the same OPA call, would change the entitle stage and its audit decisions for a case the shipped policy can't produce.
4. **Default on.** **Default:** `retrieval.supersession.enabled` is on, as the item's Scope says ("leave superseded versions out by default") and as the `improve-retrieval-basics` switches are. If the change is not kept, the default goes off in this change before it is archived (Risks).
