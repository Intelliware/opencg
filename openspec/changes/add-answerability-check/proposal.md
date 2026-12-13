Roadmap item: [`add-answerability-check`](../../../ROADMAP.md#add-answerability-check)

Status: approved for implementation under the owner's instruction (2026-12-08) to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-answerability-check` (Now band, benchmark programme). It depends on `add-benchmark-harness` and, as this proposal adds to the roadmap item, on `improve-retrieval-basics`: it builds on that change's English text search and its `_meta` split of the MCP result, and modifies a requirement that change adds. Retrieval always returns its best fragments, even when nothing in the catalogue covers the question. An agent then answers from weak context instead of saying it can't. The benchmark's unanswerable set is built to expose this: about 100 questions sit near real topics and name a term the corpus never states (a fictional project, a fee that doesn't exist), so dense search finds plausible neighbours and the model quotes a nearby figure.

The programme's target is at least 90% abstention on those questions with no drop in accuracy on answerable ones (`ROADMAP.md`, Now summary). The harness scores abstention from the model's own `abstain: true` in its final answer (`bench/src/opencg_bench/scoring.py`, `outcome`), so the model has to see the evidence that the catalogue doesn't cover the question in the tool result it reads.

## What Changes

- **A coverage signal on `/retrieve` and `retrieve_for_context`**, behind a new switch `retrieval.coverage.enabled` (default off). When on, the response carries `coverage`:
  - `terms`: each content word of the question, as the caller typed it, with the number of returned fragments that contain it (always Postgres's `english` stemming, the keyword leg's default configuration);
  - `term_coverage`: the share of those words found in at least one fragment;
  - `top_dense_score`: the best dense (cosine) similarity among the returned fragments;
  - `level`: `strong`, `partial`, `weak` or `none`, from two configurable thresholds;
  - `note`: one or two plain sentences for the model when the level is not `strong`, naming the words no fragment contains and suggesting it say it can't find the answer rather than give a nearby value.
- **Computed only from what the caller receives:** the question and the fragments returned after entitlement and the token budget. Denied or trimmed candidates never count, so coverage reveals nothing the fragments don't.
- **No model call.** Coverage is one Postgres text-search query over the question and the returned fragment text (no table read), plus the cosine score the dense leg already computes. With the switch off, no query runs and the response's `coverage` is `null`.
- **MCP result:** `retrieve_for_context`'s text content gains `coverage` when the pipeline returns it, so the model reads it. With the switch off the text is unchanged, byte for byte. The tool's description and input schema are unchanged, and no tool is added.
- **Observability:** a `pipeline.coverage` span, a `coverage` entry in the usage envelope's `by_stage`, the stage latency histogram, and a new counter `opencg_retrieval_coverage_total{tenant,level}`.
- **Best effort:** if the coverage query fails, the request still succeeds with `coverage: null`, and the counter records `level="unavailable"`.

## Deviations from the roadmap

- **Graph matches move to `add-graph-enriched-retrieval`.** The Scope says the signal comes "from retrieval scores and graph matches". A graph match would add something over the text match only through concept aliases, and aliases are unsafe to use before `add-graph-entitlement`. Ingestion merges every document's aliases into one concept row, whatever the document's classification (`services/ingestion/src/opencg_ingestion/text_graph_writer.py`, the `ON CONFLICT ... aliases` update). A concept records only the first document it was seen in. A reader could learn a confidential codename from a public concept's alias list. `add-graph-entitlement` decides how a mixed-source concept is shown, and `add-graph-enriched-retrieval` already brings graph context into retrieval after it. This change edits both roadmap items in the same pull request: this item's Scope says graph matches join the signal in `add-graph-enriched-retrieval`, which gains that sentence and a dependency on this item (design D7).
- **No separate `check_answerable` tool.** The Scope says "possibly". It isn't needed, because the signal rides on the call the agent already makes (design D6).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `retrieval-pipeline`: new requirements for the coverage signal and its observability.
- `mcp-server`: the requirement "Retrieval result keeps usage out of the model's context" now allows `coverage` in the text content. `improve-retrieval-basics` adds that requirement and is merged but not yet archived. So this delta can be archived only after `improve-retrieval-basics`.

## Impact

- **Code, in its own modules:** a new `services/pipeline/src/opencg_pipeline/stages/coverage.py` (the stage, the level rules and the note), and one new query method on `CatalogStore`.
- **Small edits to shared files**, kept small because `add-rerank-and-compression` and `add-supersession-aware-retrieval` change the same retrieve path in parallel:
  - `stages/hybrid_retrieval.py`: `Candidate` gains `dense_score`, set by the dense leg;
  - `app.py`: one guarded call after assembly, and `coverage=` on the response;
  - `opencg_shared/types.py` and `packages/shared/src/index.ts`: the `Coverage` types and `RetrievalResponse.coverage`;
  - `opencg_shared/config.py` and `opencg.yaml`: `retrieval.coverage.*`;
  - `opencg_shared/metrics.py`: one counter;
  - `services/mcp-server/src/server.ts`: `coverage` in the text content.
- **Data:** none. There is no migration, the audit row is unchanged, and no re-ingest is needed.
- **Benchmark:** no harness change. A3 offers whatever the MCP server lists and passes the result text to the model, so the coverage row is `A4-coverage`: A3 against a stack with the switch on (tasks, phase 6).
- **Docs:** `docs/MCP.md`, `docs/API.md`, `docs/OPERATIONS.md`, `docs/ARCHITECTURE.md` and `CHANGELOG.md`.
- **Rollback:** turn the switch off (`OPENCG__RETRIEVAL__COVERAGE__ENABLED=false`) and restart the pipeline.
