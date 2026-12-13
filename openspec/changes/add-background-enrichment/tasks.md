## 1. Storage, config and metrics

- [x] 1.1 `infra/postgres/init/150_enrichment.sql`: `opencg.enrichment_job_state` (PK `tenant, entity_id, job`; `content_hash`, `job_version`, `status` CHECK in `ok|skipped|failed`, `attempts`, `last_error`, `updated_at`) and `opencg.enrichment_schedule` (PK `tenant, name`; `last_started_at`, `last_finished_at`, `last_status`, `last_error`), `IF NOT EXISTS`, grants as in `040_graph.sql`
- [x] 1.2 `services/pipeline/src/opencg_pipeline/storage/schema.py`: both tables in `REQUIRED` naming `150_enrichment.sql`; extend its test
- [x] 1.3 `storage/catalog.py`: `insert_entity` returns `EntityWrite(previous_hash, changed)` (from the locked read it already does) instead of a bool; its two callers in `pipeline_runner.py` (parent and chunk) and their tests; `sweep_freshness(tenant, thresholds, default_days) -> (to_stale, to_fresh)`; recent-document selection for scheduled inference; tests with the fake `_Pool`/`_Conn` pattern
- [x] 1.4 `packages/shared-py/src/opencg_shared/config.py`: `EnrichmentCfg` (D9) on `openCGConfig`; `opencg.yaml` gets the `enrichment` section with defaults
- [x] 1.5 `packages/shared-py/src/opencg_shared/metrics.py`: the five families (counters and one histogram only); update the module docstring

## 2. Worker runtime

- [x] 2.1 `services/ingestion/pyproject.toml`: add `redis` (redis-py); `uv lock`
- [x] 2.2 `services/ingestion/src/opencg_ingestion/enrichment/state.py`: job-state read/upsert, `record_failure` (writes `failed` and increments `opencg_enrichment_errors_total` once, the only place that counts it) and schedule start/finish helpers (asyncpg)
- [x] 2.3 `enrichment/runtime.py`: `Runtime.consume(stream, group, handler, on_dead_letter)` and `Runtime.every(name, interval, handler)`; `XREADGROUP`, ack, `XAUTOCLAIM` reclaim, attempt counting and the dead-letter callback (the runtime writes no job state); Valkey `SET NX PX` lock with renewal; per-job duration and outcome metrics; clean shutdown on SIGTERM
- [x] 2.4 Tests with a fake Valkey client: ack on success, redelivery on failure, `on_dead_letter` called once after `max_attempts`, reclaim after visibility timeout, one schedule run across two runtimes, no early re-run after restart

## 3. Events from ingestion

- [ ] 3.1 `enrichment/events.py`: `EventPublisher.publish(IngestEvent)` with a 2-second timeout, `MAXLEN ~100000`, best-effort logging and `opencg_enrichment_events_total`
- [ ] 3.2 `pipeline_runner.py`: after a parent document and its chunks are written, publish `document_created` or `document_updated` from the previous hash; nothing when unchanged or for chunks
- [ ] 3.3 Tests: new, changed and unchanged documents; Valkey down leaves the ingest result unchanged

## 4. Freshness sweep and the worker entry point

- [ ] 4.1 `enrichment/freshness.py`: the `freshness_sweep` handler calling `sweep_freshness` with per-source thresholds; `opencg_freshness_transitions_total`
- [ ] 4.2 `enrichment/worker.py`: registers the freshness schedule and the ingest-events consumer always (acking without work when inference is disabled), and the recent-inference schedule when inference is enabled (the D8 registration list); `/healthz` and `/metrics` on port 8190
- [ ] 4.3 `cli.py`: `opencg-ingest worker`, and `opencg-ingest enrichment run <schedule>` to run one schedule once (used by the smoke step)
- [ ] 4.4 `infra/compose/docker-compose.yml`: `enrichment-worker` service (ingestion build, `command`, `profiles: [dev]`, `OPENCG__POSTGRES__URL`, `OPENCG__VALKEY__URL` and the chat-provider settings, depends on healthy `postgres`, `valkey` and `otel-collector`, healthcheck on `/healthz`, port `127.0.0.1:${OPENCG__ENRICHMENT__HOST_PORT:-8190}:8190`); `infra/prometheus/prometheus.yml`: scrape job
- [ ] 4.5 Tests: sweep thresholds, per-source override, tombstoned and `unknown` rows untouched; `enrichment.enabled: false` runs nothing; inference disabled still acks ingest events without a model call or job-state write

## 5. Relationship inference

- [ ] 5.1 `services/pipeline/src/opencg_pipeline/graph/infer.py`: prompt builder, JSON schema, parser and filter (listed concepts only, different chunks, vocabulary, `min_confidence`), modelled on `extract.py`; span with token attributes and `record_stage_tokens(stage="relationship_inference")`
- [ ] 5.2 `text_graph_writer.py`: `write_inferred_edges` that creates no concepts, inserts edges with `ON CONFLICT DO NOTHING RETURNING`, reflects to AGE and writes a graph audit row (actor `enrichment-worker`) only for new edges, and adds evidence to new and existing edges without changing their state, confidence or `extractor_version`
- [ ] 5.3 `enrichment/inference.py`: the `relationship_inference` job (concept collection per document, too-few-concepts skip, job-state idempotency; raises on model errors), its dead-letter callback calling `record_failure`, and the `relationship_inference_recent` schedule with its cap, catching each document's error and calling `record_failure`
- [ ] 5.4 Tests: cross-chunk edge written; same-chunk and unknown dropped; single-chunk skipped; confirmed and tombstoned edges keep state; duplicate event skipped; timeout records `failed` and the run continues; a stream entry failing three times counts one error; existing candidate keeps `extractor_version` and gets no audit row; tokens counted even when the reply is rejected
- [ ] 5.5 `reextract.py`: `_list_chunks` reads only evidence with `extractor_version LIKE 'text-extractor/%'`; unit test where a newer inferred evidence row doesn't make a current chunk re-extract
- [ ] 5.6 `docs/EXTRACTOR_PROMPT.md`: the inference prompt beside the extractor's

## 6. Docs and roadmap

- [ ] 6.1 `docs/ARCHITECTURE.md`: the worker, the event stream and the two tables (Mermaid flow)
- [ ] 6.2 `docs/OPERATIONS.md`: what `stale` means, thresholds, turning inference on and its cost, `make db-apply SQL=150_enrichment.sql`, the metrics; `CHANGELOG.md` entry
- [ ] 6.3 `make check-docs`, `make check-dashboards`, `make check-agent-guides`

## 7. Live-stack checks and archive

- [ ] 7.1 `make db-apply SQL=150_enrichment.sql`, `make up-d`; worker `/healthz` returns 200
- [ ] 7.2 Smoke step (`tests/smoke/run.sh`): ingest a fixture document, see one event on the stream, see `freshness_state` flip to `stale` after back-dating `last_verified_at` on a smoke-owned row and forcing a sweep; with inference enabled and a chat key, see a `relationship-inference/v1/` candidate edge (skipped with a notice when no key is set)
- [ ] 7.3 `make smoke`, `make e2e`, `make up-obs && make smoke-obs` (worker scraped)
- [ ] 7.4 `openspec archive add-background-enrichment` and delete its `ROADMAP.md` item in the same PR (leave `add-usage-feedback`'s `Depends on` as it is; it is valid once this item is archived)
