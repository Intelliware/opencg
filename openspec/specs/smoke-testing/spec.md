# smoke-testing Specification

## Purpose

Provide a deterministic, bounded end-to-end smoke test of the running stack. It ingests a uniquely named local fixture with a chat stub, asserts only on that run's data, verifies telemetry, and offers an opt-in, capped real-provider canary.

## Requirements

### Requirement: Deterministic full-stack fixture

The project SHALL provide a committed smoke fixture that produces fewer than 20 chunks and contains both prose and supported code. Each smoke run MUST construct a uniquely named local Git repository from the fixture so all generated `source_uri` values can be attributed to that run.

The fixture MUST contain enough information to exercise vector retrieval, Graphifyy symbol extraction, text relationship extraction, graph traversal, candidate promotion, and both audit stores.

#### Scenario: Default fixture remains small

- **WHEN** the full smoke ingests the committed fixture with default chunking settings
- **THEN** ingestion reports fewer than 20 chunks
- **AND** at least one chunk contains symbol metadata
- **AND** at least one candidate relationship is supported by a fixture text chunk

#### Scenario: Repeated runs are isolated

- **WHEN** the full smoke is run twice against the same persistent development stack
- **THEN** each run uses a different `git://hive-mind-smoke-<run-id>/` source prefix
- **AND** mutations in the second run target only entities and edges supported by the second run

### Requirement: Deterministic and cloud provider modes

The default full smoke SHALL use an Ollama-compatible deterministic HTTP stub for chat extraction while continuing to use the real configured embeddings service. The stub MUST return schema-valid extraction JSON and fixed non-zero input/output token counts.

The smoke SHALL also expose an opt-in cloud mode. Cloud mode MUST require explicit selection, MUST process no more than one document and two chunks, and MUST fail clearly when provider credentials are absent.

#### Scenario: Default smoke requires no cloud credential

- **WHEN** the operator runs `bash tests/smoke/run.sh` without selecting cloud mode
- **THEN** graph text extraction calls the local deterministic chat stub
- **AND** no request is sent to an external chat provider
- **AND** candidate relationship and token-accounting assertions pass

#### Scenario: Cloud canary is bounded

- **WHEN** the operator runs the smoke with `SMOKE_CHAT_MODE=cloud` and valid provider configuration
- **THEN** ingestion sends at most two chat extraction requests
- **AND** the canary verifies a parseable response and non-zero provider token counts

#### Scenario: Cloud canary rejects missing credentials

- **WHEN** cloud mode is selected without an API key
- **THEN** the smoke exits before ingestion with a message naming the required environment variable

### Requirement: Bounded smoke execution

The full smoke SHALL complete within 300 seconds on an already-built healthy development stack. The deadline MUST be configurable, and each long-running stage MUST have its own deadline no greater than the remaining overall budget.

On timeout, assertion failure, interrupt, or normal exit, the runner MUST terminate its active child processes and remove temporary fixture data from the ingestion container. Output MUST identify the failed stage and elapsed duration.

#### Scenario: Hung ingestion is terminated

- **WHEN** the ingestion subprocess exceeds its stage deadline
- **THEN** the smoke terminates the Docker exec process and its in-container ingestion child
- **AND** exits non-zero with the stage name and elapsed time

#### Scenario: Successful smoke reports stage durations

- **WHEN** every smoke assertion passes
- **THEN** the runner prints a duration for each stage
- **AND** prints the total duration before reporting success

### Requirement: Observable smoke path

The development compose profile SHALL include a healthy OpenTelemetry Collector accepting OTLP/HTTP traffic from openCG services. The default full smoke MUST verify that the collector receives ingestion resource data and both `pipeline.graph_extract_code` and `pipeline.graph_extract_text` spans generated after the smoke starts.

The default full smoke MUST also scrape `/metrics` on the pipeline, the ingestion service and the MCP server, and MUST fail if any metric family that service is required to expose (see the observability capability) is missing, or if `opencg_tokens_total{stage="ingest_embed"}` on the ingestion service did not increase during the smoke. These checks MUST NOT need Prometheus, Tempo or Grafana.

Telemetry assertions MAY be skipped only when the operator explicitly sets the exporter endpoint to `none`, `off`, `disabled`, or an empty value. The skip MUST be visible in smoke output. The `/metrics` assertions MUST still run in that mode.

The repository SHALL also provide an opt-in observability smoke (`make smoke-obs`). It applies the observability overlay on top of the smoke overlay, runs the default smoke, and then MUST verify, within a bounded wait:

1. the Prometheus targets API reports the pipeline, ingestion, MCP server and collector targets as `up`;
2. Prometheus returns a non-zero increase for `opencg_tokens_total` and a present `opencg_cost_usd_total` series;
3. an MCP `retrieve_for_context` call made by the smoke can be found in Tempo by its `correlation_id`, as a single trace containing `mcp.retrieve_for_context` and `pipeline.hybrid_retrieval`;
4. the Grafana search API, called with the admin credentials, lists every dashboard in `infra/grafana/dashboards/` in the "openCG" folder;
5. the same Grafana API refuses the request without credentials (HTTP 401).

#### Scenario: Collector receives extraction spans

- **WHEN** the default full smoke ingests the mixed prose/code fixture
- **THEN** collector output contains resource data for `service.name = opencg-ingestion`
- **AND** contains a `pipeline.graph_extract_code` span
- **AND** contains a `pipeline.graph_extract_text` span

#### Scenario: Default smoke checks metric endpoints

- **WHEN** the default full smoke has ingested the fixture and run a retrieval
- **THEN** each service's `/metrics` contains its required metric families
- **AND** the ingestion service's `opencg_tokens_total{stage="ingest_embed"}` is higher than it was before the smoke started

#### Scenario: Explicit offline mode skips telemetry assertion

- **WHEN** the exporter endpoint is explicitly disabled
- **THEN** ingestion does not retry a missing collector
- **AND** the smoke reports that telemetry verification was skipped
- **AND** the `/metrics` assertions still run

#### Scenario: Observability smoke finds the trace in Tempo

- **WHEN** an operator runs `make smoke-obs`
- **THEN** the smoke prints a pass line for Prometheus targets, metric series, the Tempo trace, the Grafana dashboards and the Grafana anonymous-access refusal
- **AND** exits non-zero, naming the failed check, if any of them does not pass within its bounded wait

### Requirement: Qdrant compatibility

The development stack SHALL use Python Qdrant clients compatible with the configured Qdrant server minor version. The smoke MUST fail with an actionable compatibility message when the versions drift outside the supported range.

#### Scenario: Compatible client and server are quiet

- **WHEN** the development stack starts with the checked-in Qdrant dependency and image pins
- **THEN** ingestion and retrieval construct their Qdrant clients without a version incompatibility warning

#### Scenario: Incompatible version is reported

- **WHEN** the Qdrant client and server versions are outside the supported compatibility range
- **THEN** readiness or smoke fails before fixture ingestion
- **AND** the failure identifies both versions

### Requirement: Current-run assertions

Every destructive or state-changing smoke assertion SHALL first resolve a target whose source or evidence belongs to the current smoke run. The runner MUST NOT tombstone the first global entity or promote the first global candidate edge without proving run ownership.

#### Scenario: Entity tombstone targets fixture data

- **WHEN** the smoke exercises `DELETE /entities/{id}`
- **THEN** the selected entity has the current run's source URI prefix

#### Scenario: Edge promotion targets fixture evidence

- **WHEN** the smoke exercises `POST /graph/edges/{id}/promote`
- **THEN** the selected candidate edge has relationship evidence from a current-run chunk
- **AND** the resulting graph audit row names that edge

### Requirement: Smoke test auth mode

The smoke runner SHALL read `OPENCG_TEST_AUTH_MODE` (default `oidc`). In `oidc` mode it MUST start the bundled IdP through the smoke overlay, set `OPENCG__AUTH__MODE=oidc` on every openCG service, obtain tokens with the client-credentials grant for `opencg-smoke`, `opencg-smoke-reader` and `opencg-smoke-legal`, and send a token on every call. Token acquisition and IdP readiness MUST each have a stage deadline. In `none` mode it MUST print each auth stage it skips.

#### Scenario: Open-mode smoke still works

- **WHEN** an operator runs `OPENCG_TEST_AUTH_MODE=none make smoke`
- **THEN** the smoke passes without Keycloak
- **AND** its output lists the auth stages it skipped

#### Scenario: IdP not ready is reported

- **WHEN** Keycloak does not become ready within its stage deadline
- **THEN** the smoke exits non-zero naming the `idp` stage and the elapsed time

### Requirement: Authenticated smoke assertions

In `oidc` mode the smoke SHALL verify, using only current-run data: a pipeline call without a token returns `401`; the MCP protected-resource metadata names the dev issuer and an authenticated MCP `tools/call` is audited under the service account; a `confidential:legal` fixture copy is hidden from `opencg-smoke` and returned to `opencg-smoke-legal`; a reader's tombstone returns `403` with an `access_audit_log` row; and the graph promotion's `actor` is the service account.

#### Scenario: Default smoke exercises the real auth path

- **WHEN** an operator runs `make smoke` without setting `OPENCG_TEST_AUTH_MODE`
- **THEN** every check above passes
- **AND** no request is made to an IdP or policy service outside the compose stack

#### Scenario: Entitlement denial is audited

- **WHEN** `opencg-smoke` retrieves with the fixture's unique phrase and the current run's `confidential:legal` copy is among the candidates
- **THEN** the copy is not in `fragments`
- **AND** the `audit_log` row records `deny` for it with the policy package and revision
