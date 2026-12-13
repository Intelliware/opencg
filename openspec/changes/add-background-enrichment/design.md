## Context

`add-foundation` sketched background enrichment as four workers on arq and Valkey: change-driven, freshness, relationship inference (nightly recent, weekly global) and usage feedback. None was built. Since then:

- ingestion re-upserts every document on every run, setting `freshness_state = 'fresh'` and `last_verified_at = now()` (`CatalogStore.insert_entity`, an `INSERT … ON CONFLICT DO UPDATE`), and re-embeds and re-extracts each chunk inline;
- the text extractor (`opencg_pipeline.graph.extract.extract_for_chunk`, written by `text_graph_writer.write_text_graph`) is best-effort and token-accounted, and `reextract.py` can re-run it over stored chunks from the CLI;
- `IngestEvent` exists as a wire type in `opencg_shared.types` and `packages/shared` but nothing publishes it;
- Valkey runs in the default stack and only the admin UI uses it (sessions);
- open PRs add an ingest-run scheduler (#46), durable ingest runs (proposal only), and two ingest-time per-document features (#37 deterministic descriptions, #48 model-written understandings).

## Goals / Non-Goals

**Goals:** a small, durable job runtime that later items can register work on; freshness that means something; relationships that span chunks; all model calls best-effort and token-accounted; no change to what retrieval returns.

**Non-Goals:** global (cross-document) inference, usage feedback, moving ingest-time work off the ingest path, an admin UI for the worker, multi-tenant scheduling beyond the configured tenant.

## Decisions

### D1. Ship the L item as a first slice

The roadmap Scope has four parts. This change builds three of them in full (runtime, change-driven worker, freshness sweep) and the fourth (scheduled relationship inference) for **recently changed documents only**. Inference across the whole graph on a slower cadence is a different algorithm (candidate concept pairs across documents, a much larger token budget, and a review-load question the owner should see measured first), so it becomes the Later item `add-global-relationship-inference`, depending on this one.

*Alternative:* build global inference here too. Rejected: it roughly doubles the change, and its cost and usefulness can't be judged until per-document inference has run on the corpus.

### D2. The worker lives in the ingestion package and image, as its own compose service

`opencg-ingest worker` starts the runtime. It runs in a new `enrichment-worker` service built from the ingestion Dockerfile, so it reuses the ingestion package's dependencies (pipeline storage, extractor, graph writer, providers) with no new image.

*Alternatives:* a new `services/enrichment` package (a fourth Python service, its own Dockerfile and CI wiring, for code that imports ingestion modules anyway); running the worker inside the ingestion HTTP process (ingestion runs Prometheus multiprocess mode and uvicorn workers, so a long-lived consumer would run once per process and ingest load would starve it). Rejected for size and isolation.

The worker is a single process with its own Prometheus registry (no multiprocess mode), serving `/healthz` and `/metrics` on port 8190 inside the network. Neither is authenticated, so the host mapping binds loopback only, as OPA and Prometheus do: `127.0.0.1:${OPENCG__ENRICHMENT__HOST_PORT:-8190}:8190`. The service is in the `dev` profile, gets `OPENCG__POSTGRES__URL`, `OPENCG__VALKEY__URL` and the chat-provider settings, and depends on healthy `postgres`, `valkey` and `otel-collector`.

### D3. Valkey Streams with consumer groups, not arq

Ingestion `XADD`s events to `opencg:enrichment:ingest-events` (approximate `MAXLEN` 100,000). The worker reads with `XREADGROUP` in group `enrichment`, acks after the handler finishes, and reclaims entries idle longer than `visibility_timeout_seconds` (default 300) with `XAUTOCLAIM`. An entry delivered `max_attempts` times (default 3) without success is acked and passed to the consumer's dead-letter callback; Postgres is the dead-letter record, not another stream.

**Who records a failure.** The runtime is generic: it knows a stream entry, not a document, so it cannot write `opencg.enrichment_job_state` itself. `Runtime.consume(stream, group, handler, on_dead_letter)` takes a callback that receives the entry's fields, the last error and the attempt count, and each consumer records its own failure. The runtime only counts `opencg_enrichment_jobs_total{job,outcome}` per delivery (`ok`, `skipped`, `retry`, `dead_letter`).

Failures are recorded and counted in one place, `state.record_failure(job, tenant, entity_id, content_hash, job_version, attempts, error, reason)`: it writes `status = 'failed'` with the truncated error and increments `opencg_enrichment_errors_total{job,reason}` once. Two paths call it:

- the ingest-events consumer's dead-letter callback, after the runtime gives up on an entry;
- the scheduled inference loop, which catches each document's error, records it with `attempts = 1` and continues.

The job function itself (`relationship_inference`) never catches model errors: it raises, so the stream can retry and the loop can catch. A per-attempt error is logged by the runtime but not counted as an error until it is final.

*Alternative:* arq, as `add-foundation` named. It brings its own job serialisation, a cron layer and a second retry model, and it is in maintenance mode. Streams give at-least-once delivery, ordering and inspection (`XPENDING`) with only `redis-py`. Handlers are idempotent (D6), so at-least-once is enough.

### D4. Schedules: interval, Valkey lock, state in Postgres

A schedule is `(name, interval, handler)`. Each worker loop checks `opencg.enrichment_schedule.last_started_at + interval <= now()`, takes the Valkey lock `opencg:enrichment:lock:<name>` with `SET NX PX` (lease = interval or 15 minutes, whichever is shorter, renewed while running), records the start, runs, records the finish and status, and releases the lock. Because due-ness is read from Postgres, a restart neither re-runs a schedule early nor skips one; because of the lock, two worker replicas never run the same schedule at once.

*Alternative:* reuse the connector scheduler from `add-connector-framework` (#46). That scheduler starts ingest runs inside the ingestion service with source-specific retry and backoff, and it isn't merged. Coupling an enrichment job to an unmerged ingest-run scheduler would make this change wait on #46 for about forty lines of shared logic. If both land, folding them into one helper is a refactor, not a spec change.

Cron expressions are not supported; intervals are enough for "hourly" and "nightly".

### D5. Publish only real changes, from one place

`CatalogStore.insert_entity` (already an upsert) returned a bool, `changed`, once `add-graph-entitlement` made it read the previous row under a lock. It now returns an `EntityWrite(previous_hash, changed)` instead: `previous_hash` is the stored hash (null for a new row) from that same locked read, and `bool(write)` is still `changed`, so no caller loses what it had. Its two callers are both in `pipeline_runner.py` (the parent document and each chunk), and the chunk call ignores the value. `pipeline_runner` publishes after a **parent** document and all its chunks are written:

- previous hash null → `document_created`;
- previous hash differs → `document_updated`;
- same hash → nothing.

Chunks publish nothing; jobs work per document. A full re-ingest of an unchanged corpus therefore publishes zero events. Publishing goes through one `EventPublisher` so the tombstone paths in #40 and #46 can publish `document_tombstoned` later without new plumbing.

Publishing is best-effort: an exception is logged with the entity ID, counted in `opencg_enrichment_events_total{event, outcome="error"}` and swallowed. The scheduled inference (D7) picks the document up from Postgres within a day, so a lost event delays enrichment but never loses it.

### D6. Bookkeeping makes every job idempotent

`opencg.enrichment_job_state (tenant, entity_id, job)` holds the `content_hash` and `job_version` last processed, `status` (`ok`, `skipped`, `failed`), `attempts`, `last_error` (truncated to 500 characters) and `updated_at`. A handler first compares the document's current hash and the job's version with the row and returns `skipped` when both match. A redelivered event, a duplicate event and the nightly schedule finding an already-processed document all cost one indexed read.

This table is operational state, not an audit log: rows are updated in place. Graph changes the job makes are audited in `opencg.graph_audit_log` as today.

### D7. Relationship inference works within one document, over existing concepts

For a document, the job collects the live (non-tombstoned) concepts linked to its live chunks, through `relationship_evidence.entity_id` and `concept.source_entity_id`, with the chunk(s) each came from. It skips the document (`skipped`, reason `too_few_concepts`) unless at least two concepts come from different chunks. It sends the model:

- the document title;
- up to `max_concepts` (default 40) concepts, each with its name, description and a snippet of up to 300 characters around its first mention;
- the relationship vocabulary;

and asks for JSON relations whose two ends are both in the list and come from different chunks. The reply is parsed and filtered like the extractor's: unknown concepts, unknown relation types, self-loops, same-chunk pairs and anything under `min_confidence` (the extractor's setting, default 0.6) are dropped.

**It creates no concepts.** A new writer, `text_graph_writer.write_inferred_edges`, inserts each edge with `ON CONFLICT (tenant, from_concept_id, type, to_concept_id) DO NOTHING RETURNING edge_id`. Only when a row comes back (a new edge) does it write the AGE reflection (`reflect_edge`) and a graph audit row with actor `enrichment-worker`, through the audit insert in `opencg_pipeline.storage.graph`. It then adds evidence rows for the chunks of both ends, with `extractor_version = relationship-inference/v1/<model>`, to new and existing edges alike. An existing edge in any state keeps its state, confidence and `extractor_version`: a `confirmed` edge is not downgraded and a `tombstoned` one is not revived.

It does not reuse `write_text_graph`'s edge upsert, which writes no audit row and overwrites `extractor_version` and confidence on conflict.

**Re-extraction is unaffected.** `reextract._list_chunks` decides from `entity_graph_state.extractor_version`, which only the per-chunk writers set. `write_inferred_edges` never writes `entity_graph_state`, so inferred evidence cannot make a chunk look unextracted. (An earlier draft read the newest `relationship_evidence` row; the code reads the graph-state record instead, so no `reextract` change is needed.) When a chunk changes, `delete_graph_contributions` already removes its evidence, inferred rows included, and the job re-runs at the new document hash.

*Alternatives:* re-run the per-chunk extractor on a schedule (already possible with `reextract.py`, and it can't see across chunks); let inference create concepts (doubles the review load with concepts nobody has seen in text). Rejected.

The scheduled run selects live parent documents with `updated_at` in the last `recent_hours` (default 48) and no `ok` or `skipped` row at the current hash and version, oldest first, at most `max_documents_per_run` (default 200). Leftovers wait for the next run.

### D8. The seam for usage feedback

The runtime takes registrations: `runtime.consume(stream, group, handler, on_dead_letter)` and `runtime.every(name, interval, handler)`, listed in `enrichment/worker.py`. `add-usage-feedback` registers only a schedule (a usage-score aggregation through `runtime.every`, with no stream and no stream consumer), using the same locking and metrics, with no runtime change. `runtime.consume` stays available for any later item that does need a stream. This change registers nothing for it and adds no table or route for it.

### D9. Configuration

```yaml
enrichment:
  enabled: true                 # the worker runs its jobs; false = idle worker
  stream:
    visibility_timeout_seconds: 300
    max_attempts: 3
  freshness:
    interval_minutes: 60
    stale_after_days: 30
    per_source: {}              # e.g. { git: 14 }
  inference:
    enabled: false              # spends tokens: off until the owner turns it on
    interval_hours: 24
    recent_hours: 48
    max_documents_per_run: 200
    max_concepts: 40
    timeout_seconds: 60
```

Events are published whenever Valkey is reachable, regardless of `inference.enabled`. The worker therefore always registers the ingest-events consumer; with inference off it acks each event without a model call or job-state write, so the stream doesn't fill up to `MAXLEN`. Turning inference on later finds the stream flowing, and the schedule covers the backlog within `recent_hours`.

## Risks / Trade-offs

- **Token cost.** One call per changed document. On the 1,524-document corpus a first nightly run is capped at 200 documents; at the extractor's prompt sizes that is comparable to re-extracting a few hundred chunks. Off by default; every call lands in `opencg_tokens_total{stage="relationship_inference"}`.
- **Review load.** Inferred edges join the candidate queue. They carry a distinct `extractor_version`, so a reviewer can filter or bulk-reject them.
- **Stream growth if the worker is down.** `MAXLEN ~100000` trims the oldest entries; the scheduled run recovers trimmed documents from Postgres.
- **Freshness meaning.** `stale` here means "not re-verified by its source within the threshold", not "wrong". Docs say so. Nothing reads it for ranking yet.
- **Clock and lock edge cases.** A worker that dies holding a lock blocks that schedule only until the lease expires.

## Migration Plan

1. Apply `150_enrichment.sql` to existing volumes with `make db-apply SQL=150_enrichment.sql`; new volumes get it from init. The script is idempotent (`CREATE TABLE IF NOT EXISTS`).
2. `make up-d` starts `enrichment-worker`. With `inference.enabled: false` it runs only the freshness sweep.
3. The first sweep marks rows older than 30 days `stale`. On a stack ingested recently, nothing changes.
4. Rollback: stop the service and set `enrichment.enabled: false`. The tables are unused by every other path; `freshness_state` values stay as the last sweep left them and the next ingest resets ingested rows to `fresh`.

## Open Questions

1. **Inference default.** Off by default (conservative, it spends tokens). Should the demo overlay turn it on?
2. **Freshness threshold.** 30 days for every source. Does the owner want a different default for git, or `unknown` for sources that can't re-verify?
3. **Worker status in the admin UI.** A card on `/ingestion` with the last run of each schedule and the pending count would help operators. Left out to keep the change small; a follow-up or part of `redesign-admin-data-pages`?
4. **Moving the understanding backfill (#48) onto the worker.** Its batching and resume logic is what the runtime provides. Not done here, because #48 is unmerged and owner-led.
5. **Grafana panels** for the five new families: added to an existing dashboard in this change, or left for a dashboards follow-up? Default: no panel; `make check-dashboards` is unaffected.
