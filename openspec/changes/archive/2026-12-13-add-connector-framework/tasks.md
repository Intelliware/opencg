## 0. Roadmap and approval

- [x] 0.1 Set `add-connector-framework` in `ROADMAP.md` to `proposed`
- [x] 0.2 On approval, set it to `in-progress` and record the approval in `proposal.md`

## 1. Interface, registry and contract tests

- [x] 1.1 `connectors/base.py`: `ItemRef`, `ChangeSet`, `ChunkPlan`, `DocumentMetadata`, `Document` (with `classification`), `stable_entity_id`, the `Connector` base class with the default `list_changes`, `chunk` (D8) and `metadata`; `GitDocument` and `git._stable_id` kept as aliases. Tests for the defaults
- [x] 1.2 `connectors/registry.py`: name-to-class registry and the deferred reasons. Tests
- [x] 1.3 `connectors/testing.py`: `FixtureConnector`, `make_git_repo` and `commit`, and `check_connector_contract` (D14). Tests that a correct fixture passes, that a connector with only `discover` and `fetch` passes, and that each broken case (prefix not `<name>://.../`, duplicate URI, outside prefix, incomplete full listing, changes on an unchanged cursor, wrong `source_uri`, wrong `entity_id`, wrong `source`, bad `content_hash`) fails naming the problem

## 2. Configuration, secrets and classification

- [x] 2.1 `opencg_shared.config`: `IngestionSourceCfg` (name, connector, classification, classification map, `force_text`, schedule, retry, secret references, options), `IngestionSchedulerCfg`, `IngestionCfg.sources` with unique names; remove `ingestion.git.repos` (config, `opencg.yaml` and the `repos` case in `_apply_env_overrides`). Tests for every rejection in the `Configured sources` and `Source secrets` scenarios
- [x] 2.2 `sources.py`: resolve sources against the registry at startup (unknown connector, options, required secrets, prefix form and overlapping URI prefixes; git password check); empty classification map as none; `Secrets` (env and file, trailing newline, redacted `repr`), `redact`; `settings_fingerprint`; classification resolution (D5). Tests
- [x] 2.3 `opencg_shared.metrics`: `opencg_ingestion_retries_total{connector}`, `opencg_ingestion_skipped_total{connector,reason}`, `opencg_ingestion_tombstoned_total{connector}`; `record_ingestion_run(tombstoned=...)`, `record_ingestion_skip`, `record_ingestion_retry`. Tests, including multiprocess mode

## 3. State, runs and deletions

- [x] 3.1 `infra/postgres/init/110_connector_state.sql` (re-runnable, with grants); `schema.REQUIRED` entry. Test for the readiness message
- [x] 3.2 `source_state.py`: load all, load one, save (upsert). Tests with the fake `_Pool`/`_Conn` pattern, checking SQL and arguments
- [x] 3.3 `CatalogStore.live_child_ids`. Test
- [x] 3.4 `ingest_documents`: connector name for collection, payload and span; per-document classification; chunk plan; `IngestionSummary.embed_errors`. Tests that git output is unchanged, that a `fixture` connector writes under its own name, and that a failed embedding is counted
- [x] 3.5 `sync.run_source` (D7): secrets, cursor and fingerprint saved as a pair, connector in a worker thread, prefix and document checks (`source_uri`, `source`, `entity_id`), metadata attributes merged over the document's, skip counting, no ingest when nothing survives, ingest, reported deletions with audit rows and the live filter (D6), state save, metrics, redacted `SourceRunError`, for runs that resolved a secret, raised outside the `except` block (no `__cause__` or `__context__`), redacted per-item error logs, option values redacted from a configured source's errors, `embed_errors` on the run record and state, the `ingestion.run` span owned here with `record_exception=False`, using `trace.get_tracer` (no `setup_otel` per run; `ingest_documents` takes the tracer). Tests with `FixtureConnector` for every `Incremental sync cursor`, `Classification per source`, `Reported deletions` and `Connector metrics` scenario
- [x] 3.6 Shared types: `SourceStatus`, `ConnectorStatus.sources`, `IngestionRun.source`, `trigger`, `tombstoned`, `IngestionSummary.skipped`, `tombstoned`, `unchanged`; TypeScript mirrors in `packages/shared`, adding the missing `classification` and `requested_by` to `IngestionRun`

## 4. Git on the framework

- [x] 4.1 `GitConnector` (D11): `validate_repo_url` before any git command of a configured run, prefix, `ls-remote` before the clone for configured sources only (short cut and empty-tree cursor), `discover` without a prior `list_changes`, `ingest_repo` with `content_titles` from the config, cached fetch, `close`; registered as `git`. Contract test on a fixture repository; tests for the unchanged short cut and a new commit
- [x] 4.2 `pipeline_runner.run` through `sync.run_source` with a one-off source, `GitConnector` calling `ingest_repo`. Test that a fixture repository gives the same entity IDs, URIs, titles (with `document_profile` on and off), classifications, vector payloads and summary as `ingest_repo` plus `ingest_documents` did. Existing runner and CLI tests pass as they are (they patch `ingest_repo` and `run_sync`), except that `test_pipeline_runner.py`'s `_doc` derives its `entity_id` with `_stable_id`; server test stubs that return a bare `(parents, chunks)` tuple are updated to return an `IngestionSummary`

## 5. Scheduler, status and CLI

- [x] 5.1 `scheduler.py` (D9): due times, the 60-second floor per source, backoff with injected clock and deterministic jitter, the `ingestion.run` audit row before each run, one run at a time, state reload, error containment, the running set, status derivation. Tests for every `Scheduled runs with retry and backoff` scenario
- [x] 5.2 `server.py`: resolve sources at startup, start and cancel the scheduler, `/connectors` with `sources` (best-effort state read); `RunStore` gains `source`, `trigger`, `tombstoned`. Tests for every `Connector and source status` and `Run records name their source` scenario, and that `/healthz` answers while a run blocks in its worker thread
- [x] 5.3 `cli.py`: `source <name> [--full]`, with `setup_otel` called once, with its `ingestion.run` audit row; the `git` command's output unchanged. Tests

## 6. Admin UI

- [x] 6.1 `ConnectorCard` source rows; stories for healthy, retrying and failed sources; unit tests
- [x] 6.2 `IngestionRunRow` shows the source name when there is no repository; unit test

## 7. Documentation

- [x] 7.1 `docs/OPERATIONS.md`: configuring sources; running `source <name> --full` after a chunker or extraction change; (and that `opencg.yaml` is baked into the image: rebuild, or mount it and set `OPENCG_CONFIG`), schedules, retry, secrets, classification maps, the `source` CLI command, `make db-apply SQL=110_connector_state.sql`, the new metrics in the metric catalogue
- [x] 7.2 `docs/API.md`: the new `/connectors` and `/runs/recent` fields
- [x] 7.3 `docs/ARCHITECTURE.md`: the connector flow and `opencg.connector_state`
- [x] 7.4 `CHANGELOG.md` entry; `make check-docs`

## 8. Verification

- [x] 8.1 Offline: `make lint typecheck test-ingestion test-pipeline test-shared test-ui storybook check-agent-guides check-docs check-dashboards check-roadmap`, `openspec validate add-connector-framework --strict`
- [ ] 8.2 Live stack (owner): `make db-apply SQL=110_connector_state.sql`, rebuild the ingestion, pipeline and admin UI images, then `make smoke` and `make e2e`
- [ ] 8.3 Live stack (owner): add a scheduled git source for a small public repository to `opencg.yaml`, rebuild and restart ingestion (the file is baked into the image), and check that `/connectors` shows it `scheduled`, that a second run inside the interval is skipped as unchanged (`opencg-ingest source <name>` prints `unchanged`), and that `/ingestion` shows the source row

## 9. Archive

- [x] 9.1 After merge, `openspec archive add-connector-framework` and delete its `ROADMAP.md` item in the same pull request (Done: archived on 2026-12-13.)

## Disposition at archive (2026-12-13)

| Task | Disposition |
|---|---|
| 8.2 `make db-apply SQL=110_connector_state.sql` on an existing volume | Carried to roadmap `run-live-stack-checks`; smoke and e2e on a fresh volume are covered by the combined `development` stack runs |
| 8.3 A scheduled git source | Carried to roadmap `run-live-stack-checks` |
| 9.1 Archive | Done |
