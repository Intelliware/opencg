## 0. Roadmap and approval

- [x] 0.1 Set `add-connector-framework` in `ROADMAP.md` to `proposed`
- [ ] 0.2 On approval, set it to `in-progress` and record the approval in `proposal.md`

## 1. Interface, registry and contract tests

- [ ] 1.1 `connectors/base.py`: `ItemRef`, `ChangeSet`, `ChunkPlan`, `DocumentMetadata`, `Document` (with `classification`), `stable_entity_id`, the `Connector` base class with the default `list_changes`, `chunk` (D8) and `metadata`; `GitDocument` and `git._stable_id` kept as aliases. Tests for the defaults
- [ ] 1.2 `connectors/registry.py`: name-to-class registry and the deferred reasons. Tests
- [ ] 1.3 `connectors/testing.py`: `FixtureConnector`, `make_git_repo` and `commit`, and `check_connector_contract` (D14). Tests that a correct fixture passes and that each broken case (duplicate URI, outside prefix, incomplete full listing, changes on an unchanged cursor, wrong `source_uri`, wrong `entity_id`, wrong `source`, bad `content_hash`) fails naming the problem

## 2. Configuration, secrets and classification

- [ ] 2.1 `opencg_shared.config`: `IngestionSourceCfg` (name, connector, classification, classification map, `force_text`, schedule, retry, secret references, options), `IngestionSchedulerCfg`, `IngestionCfg.sources` with unique names; remove `ingestion.git.repos` (config and `opencg.yaml`). Tests for every rejection in the `Configured sources` and `Source secrets` scenarios
- [ ] 2.2 `sources.py`: resolve sources against the registry at startup (unknown connector, options, required secrets; git password and repository-name collision checks); `Secrets` (env and file, trailing newline, redacted `repr`), `redact`; `settings_fingerprint`; classification resolution (D5). Tests
- [ ] 2.3 `opencg_shared.metrics`: `opencg_ingestion_retries_total{connector}`, `opencg_ingestion_skipped_total{connector,reason}`, `opencg_ingestion_tombstoned_total{connector}`; `record_ingestion_run(tombstoned=...)`, `record_ingestion_skip`, `record_ingestion_retry`. Tests, including multiprocess mode

## 3. State, runs and deletions

- [ ] 3.1 `infra/postgres/init/110_connector_state.sql` (re-runnable, with grants); `schema.REQUIRED` entry. Test for the readiness message
- [ ] 3.2 `source_state.py`: load all, load one, save (upsert). Tests with the fake `_Pool`/`_Conn` pattern, checking SQL and arguments
- [ ] 3.3 `CatalogStore.live_child_ids`. Test
- [ ] 3.4 `ingest_documents`: connector name for collection, payload and span; per-document classification; chunk plan. Tests that git output is unchanged and that a `fixture` connector writes under its own name
- [ ] 3.5 `sync.run_source` (D7): secrets, cursor and fingerprint, connector in a worker thread, prefix and document checks, skip counting, ingest, reported deletions with audit rows (D6), state save, metrics, redacted errors. Tests with `FixtureConnector` for every `Incremental sync cursor`, `Classification per source`, `Reported deletions` and `Connector metrics` scenario
- [ ] 3.6 Shared types: `SourceStatus`, `ConnectorStatus.sources`, `IngestionRun.source`, `trigger`, `tombstoned`, `IngestionSummary.skipped`, `tombstoned`, `unchanged`; TypeScript mirrors in `packages/shared`

## 4. Git on the framework

- [ ] 4.1 `GitConnector` (D11): prefix, `ls-remote` short cut, clone and walk, cached fetch, `close`; registered as `git`. Contract test on a fixture repository; tests for the unchanged short cut and a new commit
- [ ] 4.2 `pipeline_runner.run` through `sync.run_source` with a one-off source. Test that a fixture repository gives the same entity IDs, URIs, classifications and summary as `ingest_repo` plus `ingest_documents` did; existing runner, server and CLI tests pass unchanged

## 5. Scheduler, status and CLI

- [ ] 5.1 `scheduler.py` (D9): due times, backoff with injected clock and random source, one run at a time, state reload, error containment, the running set, status derivation. Tests for every `Scheduled runs with retry and backoff` scenario
- [ ] 5.2 `server.py`: resolve sources at startup, start and cancel the scheduler, `/connectors` with `sources` (best-effort state read); `RunStore` gains `source`, `trigger`, `tombstoned`. Tests for every `Connector and source status` and `Run records name their source` scenario, and that `/healthz` answers while a run blocks in its worker thread
- [ ] 5.3 `cli.py`: `source <name> [--full]`; the `git` command's output unchanged. Tests

## 6. Admin UI

- [ ] 6.1 `ConnectorCard` source rows; stories for healthy, retrying and failed sources; unit tests
- [ ] 6.2 `IngestionRunRow` shows the source name when there is no repository; unit test

## 7. Documentation

- [ ] 7.1 `docs/OPERATIONS.md`: configuring sources, schedules, retry, secrets, classification maps, the `source` CLI command, `make db-apply SQL=110_connector_state.sql`, the new metrics in the metric catalogue
- [ ] 7.2 `docs/API.md`: the new `/connectors` and `/runs/recent` fields
- [ ] 7.3 `docs/ARCHITECTURE.md`: the connector flow and `opencg.connector_state`
- [ ] 7.4 `CHANGELOG.md` entry; `make check-docs`

## 8. Verification

- [ ] 8.1 Offline: `make lint typecheck test-ingestion test-pipeline test-shared test-ui check-agent-guides check-docs check-dashboards check-roadmap`, `openspec validate add-connector-framework --strict`
- [ ] 8.2 Live stack (owner): `make db-apply SQL=110_connector_state.sql`, rebuild the ingestion, pipeline and admin UI images, then `make smoke` and `make e2e`
- [ ] 8.3 Live stack (owner): add a scheduled git source for a small public repository to `opencg.yaml`, restart ingestion, and check that `/connectors` shows it `scheduled`, that a second run inside the interval is skipped as unchanged (`opencg-ingest source <name>` prints `unchanged`), and that `/ingestion` shows the source row

## 9. Archive

- [ ] 9.1 After merge, `openspec archive add-connector-framework` and delete its `ROADMAP.md` item in the same pull request
