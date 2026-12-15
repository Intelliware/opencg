Roadmap item: [`add-background-enrichment`](../../../ROADMAP.md#add-background-enrichment)

## Why

Roadmap item `add-background-enrichment` (Next band, size L; from `add-foundation` tasks 8.3, 11.1–11.4 and 11.6).

Nothing happens to the catalogue after an ingest finishes:

- **Freshness is never updated.** `opencg.entity` has `freshness_state` and `last_verified_at`, the admin UI filters by `freshness_state`, and the `catalog-store` baseline promises the field, but every row says `fresh` forever. A document whose source stopped re-confirming it two years ago looks exactly like one verified this morning.
- **Relationships are extracted once, chunk by chunk.** The text extractor sees one chunk at a time, at ingest, and never again. A relation whose two ends sit in different chunks of the same document ("the Wire Release SOP depends on the Sanctions Screening Service", with each named in a different section) is never proposed.
- **There is nowhere to run work later.** Valkey runs in the stack but only holds admin UI sessions. Every later enrichment (usage feedback in `add-usage-feedback`, and anything that should not block an ingest) has no runtime to land on.

The item is in Next, not Now, and is not a benchmark row: it writes `freshness_state` and **candidate** edges, and retrieval reads neither today. Any retrieval use of either is measured by its own item (`add-graph-enriched-retrieval`, `add-supersession-aware-retrieval`). It depends on nothing.

**This change is the first slice of an L item** (see design D1). It builds the runtime, the ingest events, the freshness sweep and relationship inference over recently changed documents. Inference across the whole graph on a slower cadence moves to a new Later item, `add-global-relationship-inference`, added to `ROADMAP.md` in this pull request.

## What Changes

- **A background worker.** A new `enrichment-worker` compose service runs `opencg-ingest worker` from the ingestion image. It has a small job runtime on Valkey: named **stream consumers** (a Valkey stream, a consumer group, a handler) and named **schedules** (an interval, a handler), registered in one place. Stream delivery is at-least-once with a retry limit; a schedule runs on one worker at a time under a Valkey lock and keeps its last run in Postgres, so a restart neither skips nor repeats it. The worker serves `/healthz` and `/metrics` on port 8190, published to the host on `127.0.0.1` only.
- **Ingest events.** After a parent document's chunks are written, ingestion publishes an `IngestEvent` (the type already in `opencg_shared.types`) to the Valkey stream `opencg:enrichment:ingest-events`, but only when the document is new (`document_created`) or its `content_hash` changed (`document_updated`). An unchanged re-ingest publishes nothing. Publishing is best-effort: if Valkey is down, the ingest continues, the error is logged and counted, and the nightly inference schedule catches the document later.
- **A freshness sweep.** A schedule (default hourly) sets `freshness_state = 'stale'` on live rows whose `last_verified_at` is older than the source's threshold (`enrichment.freshness.stale_after_days`, default 30, overridable per source), and back to `fresh` when a later ingest has re-verified them. Ingest already sets `fresh` and `last_verified_at` on every upsert; the sweep never touches tombstoned rows, and `unknown` is left for sources that can't be re-verified (none today).
- **Relationship inference over a document.** A job, `relationship_inference`, takes one document, collects the live concepts its chunks already produced, and asks the configured chat model which vocabulary relations hold *between concepts from different chunks*. It runs:
  - on each `document_created` or `document_updated` event, and
  - on a schedule (default every 24 hours) over documents updated in the last 48 hours that have no inference at their current `content_hash` and inference version, capped at `max_documents_per_run` (default 200).

  It creates no concepts. New edges land as `candidate` with `extractor_version = relationship-inference/v1/<model>`, a confidence of at least `min_confidence`, evidence rows pointing at the chunks each end came from, AGE reflection and a graph audit row. They go through a new writer, `write_inferred_edges`, not the text extractor's path: that path writes no audit rows and its upsert overwrites an existing edge's `extractor_version` and confidence. The new writer inserts edges with `ON CONFLICT DO NOTHING`, so an existing edge gains evidence but never changes state, version or confidence. `reextract.py` learns to ignore inferred evidence when it decides whether a chunk needs re-extraction. Inference is **off by default** (`enrichment.inference.enabled: false`) because it spends tokens on every changed document.
- **Best-effort, token-accounted model calls.** A timeout, provider error or unparseable reply writes nothing and raises from the job. From the stream, the runtime retries it up to `max_attempts` and then hands the entry to the consumer's dead-letter callback; in the scheduled run, the loop catches the error per document and moves on. Either way one helper records the document as failed, increments `opencg_enrichment_errors_total{job,reason}` once and logs. Every call records span attributes (`tokens_in`, `tokens_out`, model, provider) and increments `opencg_tokens_total` under the stage `relationship_inference`, through the existing `record_stage_tokens`.
- **Job bookkeeping.** A new init script `infra/postgres/init/150_enrichment.sql` creates `opencg.enrichment_job_state` (per document and job: the content hash and version last processed, status, attempts, last error) and `opencg.enrichment_schedule` (per schedule: last start, finish, status and error). The pipeline's schema check names it.
- **Metrics** in `opencg_shared.metrics`: `opencg_enrichment_events_total{event,outcome}`, `opencg_enrichment_jobs_total{job,outcome}`, `opencg_enrichment_errors_total{job,reason}`, `opencg_enrichment_job_duration_seconds{job}` and `opencg_freshness_transitions_total{to_state}`. Prometheus (observability overlay only) scrapes the worker.
- **Docs:** `docs/ARCHITECTURE.md` (the worker and the event flow), `docs/OPERATIONS.md` (turning inference on, freshness thresholds, `make db-apply SQL=150_enrichment.sql`, reading the metrics), `docs/API.md` unchanged, and a CHANGELOG entry.

### Not in this change

- **Global relationship inference** on a weekly cadence: the new Later item `add-global-relationship-inference`.
- **Usage feedback** (`add-usage-feedback`): this change leaves it a seam (design D8), a stream consumer and a schedule it can register, but builds no `submit_feedback`, `usage_signals` or usage score.
- **Moving ingest-time work into the worker.** Per-chunk text extraction, embedding and the understanding from `add-document-understanding` (PR #48) stay where they are. Re-embedding on change, which `add-foundation` once listed, is not needed: ingest re-embeds changed chunks already.
- **Retrieval or MCP reading `freshness_state`** or candidate inferred edges.
- **Admin UI changes.** `/entities` already filters by `freshness_state`; inferred edges show in the existing review queue. A worker status card is an open question.
- **Tombstone events.** No ingest path tombstones today; `tombstone-deleted-git-files` (PR #40) and `add-connector-framework` (PR #46) can publish `document_tombstoned` through the same publisher when a job needs it.

## Capabilities

### New Capabilities

- `background-enrichment`: the worker runtime (stream consumers, schedules, locking, retries, health and metrics), the freshness sweep, relationship inference and its schedule, and job bookkeeping.

### Modified Capabilities

- `ingestion`: publishing ingest events after a parent document is written, best-effort; inference leaves re-extraction decisions alone.
- `catalog-store`: freshness transitions driven by the sweep; `insert_entity` (an upsert) reports whether a document is new or changed; the enrichment bookkeeping tables and their init script.
- `knowledge-graph`: inferred candidate edges between existing concepts of one document, with evidence and versioning.

## Impact

- **Code:**
  - `services/ingestion/src/opencg_ingestion/`: new `enrichment/` package (`runtime.py`, `events.py`, `freshness.py`, `inference.py`, `state.py`, `worker.py`); `cli.py` (`worker` subcommand); `pipeline_runner.py` (publish after a document is written); `text_graph_writer.py` (a writer for inferred edges that creates no concepts).
  - `services/pipeline/src/opencg_pipeline/storage/catalog.py` (`insert_entity` returns an `EntityWrite` carrying the previous `content_hash` (it returned a bool); freshness sweep queries); `graph/` (the inference prompt and parser beside `extract.py`); `storage/schema.py`.
  - `packages/shared-py`: `config.py` (`EnrichmentCfg`), `metrics.py` (five families). `IngestEvent` is unchanged.
  - New dependency: `redis` (redis-py, the Valkey client) in `services/ingestion`.
- **Infra:** `infra/postgres/init/150_enrichment.sql`; `infra/compose/docker-compose.yml` (the `enrichment-worker` service, `127.0.0.1:${OPENCG__ENRICHMENT__HOST_PORT:-8190}:8190` for its unauthenticated health and metrics port); `infra/prometheus/prometheus.yml` (one scrape job); `opencg.yaml` (the `enrichment` section).
- **Existing volumes** need `make db-apply SQL=150_enrichment.sql`.
- **Tests:** unit tests with fake pool/connection and a fake Valkey client; an integration test against the live stack's Valkey and Postgres in the smoke suite (change → event → inference → candidate edge visible, with a stubbed chat endpoint when no key is set).
- **Overlap with open PRs:**
  - `add-connector-framework` (#46) adds a scheduler for *ingest runs* inside the ingestion service. This change's schedules run *enrichment jobs* in the worker. They share no code; design D4 says why.
  - `add-durable-ingestion-runs` (proposal only) stores *ingest* runs in `opencg.ingestion_run`. Enrichment jobs keep their own bookkeeping and don't appear as ingestion runs.
  - `add-entity-descriptions` (#37) and `add-document-understanding` (#48) add columns to `opencg.entity` and work at ingest. This change adds no entity columns, so they don't conflict; #48's backfill could move to a worker job later (design, Open questions).
  - `isolate-service-env` (#41) lists each service's settings. Whichever lands second gives `enrichment-worker` its list: Postgres, Valkey, the chat provider and `enrichment`.
  - Init numbers up to 130 are taken across branches and `add-graph-communities` is using the 140s, so this change takes 150.
