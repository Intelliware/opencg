# smoke-testing Specification

## Purpose

Provide a deterministic, bounded end-to-end smoke test of the running stack. It ingests a uniquely named local fixture with a chat stub, asserts only on that run's data, verifies telemetry, and offers an opt-in, capped real-provider canary.

## Requirements

### Requirement: Deterministic full-stack fixture

The project SHALL provide a committed smoke fixture that produces fewer than 20 chunks and contains both prose and supported code. Each smoke run MUST construct a uniquely named local Git repository from the fixture so all generated `source_uri` values can be attributed to that run.

The fixture MUST contain enough information to exercise vector retrieval, Graphifyy symbol extraction, text relationship extraction, graph traversal, candidate promotion, and both audit stores.

Each fixture copy MUST carry a token derived from its ID, made only of lowercase letters and digits, as a whole word in every chunk it produces. Distinct IDs MUST give distinct tokens. Every smoke query whose assertion expects content from a copy MUST include that copy's token.

#### Scenario: Default fixture remains small

- **WHEN** the full smoke ingests the committed fixture with default chunking settings
- **THEN** ingestion reports fewer than 20 chunks
- **AND** at least one chunk contains symbol metadata
- **AND** at least one candidate relationship is supported by a fixture text chunk

#### Scenario: Repeated runs are isolated

- **WHEN** the full smoke is run twice against the same persistent development stack
- **THEN** each run uses a different `git://opencg-smoke-<run-id>/` source prefix
- **AND** apart from the start-of-run prune of earlier `git://opencg-smoke-` prefixes, every mutation in the second run targets only entities and edges supported by the second run

#### Scenario: Every chunk carries its copy's token

- **WHEN** the fixture is stamped for a copy and chunked by the ingestion chunkers
- **THEN** every prose chunk and every code symbol chunk contains the copy's token as a whole word
- **AND** no chunk contains another copy's token as a whole word

#### Scenario: IDs that fold alike get distinct tokens

- **WHEN** tokens are derived for IDs that differ only in case or in `-` and `_`, such as `AB`, `A-B`, `A_B`, `ab` and `Foo`, `foo`
- **THEN** every ID gets a different token

#### Scenario: Current-run queries carry the token

- **WHEN** the smoke calls `/retrieve`, `/search/vector` or the MCP `retrieve_for_context` tool and asserts that a fragment or hit from the main copy or the confidential:legal copy is returned or withheld
- **THEN** the query text includes the token of the copy the assertion targets

#### Scenario: Older copies do not match the lexical leg

- **WHEN** the catalogue holds live copies of the fixture from earlier runs and the smoke retrieves with its token query
- **THEN** the lexical leg's full-text match ranks only the targeted copy's entities above zero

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

The default full smoke MUST also scrape `/metrics` on the pipeline, the ingestion service and the MCP server, and MUST fail if any metric family that service is required to expose (see the observability capability) is missing, or if `opencg_tokens_total{stage="ingest_embed"}` on the ingestion service did not increase during the smoke. These checks MUST NOT need Prometheus, Tempo, Loki or Grafana.

Telemetry assertions MAY be skipped only when the operator explicitly sets the exporter endpoint to `none`, `off`, `disabled`, or an empty value. The skip MUST be visible in smoke output. The `/metrics` assertions MUST still run in that mode.

The repository SHALL also provide an opt-in observability smoke (`make smoke-obs`). It applies the observability overlay on top of the smoke overlay, runs the default smoke, and then MUST verify, within a bounded wait:

1. the Prometheus targets API reports the pipeline, ingestion, MCP server, collector and Loki targets as `up`;
2. Prometheus returns a non-zero increase for `opencg_tokens_total` and a present `opencg_cost_usd_total` series;
3. an MCP `retrieve_for_context` call made by the smoke can be found in Tempo by its `correlation_id`, as a single trace containing `mcp.retrieve_for_context` and `pipeline.hybrid_retrieval`;
4. Loki is ready, and a Loki query for that call's `correlation_id` returns lines from both `opencg-mcp-server` and `opencg-pipeline`, all carrying one `trace_id` equal to the Tempo trace's ID;
5. Loki has lines from `opencg-pipeline`, `opencg-ingestion` and `opencg-mcp-server` written since the smoke started, and from `opencg-admin-ui` written since its container last started (skipped, visibly, when that was more than 72 hours ago, Loki's retention);
6. no Loki line written since the smoke started contains that call's query text or a bearer token, in its text, labels or structured metadata, and the check fails rather than pass on a truncated result;
7. the Grafana search API, called with the admin credentials, lists every dashboard in `infra/grafana/dashboards/` in the "openCG" folder;
8. the same Grafana API refuses the request without credentials (HTTP 401);
9. Grafana, called with the admin credentials, returns the `opencg-loki` datasource with a `trace_id` link to `opencg-tempo` whose URL is the literal `${__value.raw}`, and the `opencg-tempo` datasource links traces to `opencg-loki` with a custom query (`customQuery` true, `filterByTraceID` false) containing the literal `${__trace.traceId}`.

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
- **THEN** the smoke prints a pass line for Prometheus targets, metric series, the Tempo trace, the Loki log lines, the log redaction check, the Grafana dashboards, the Grafana anonymous-access refusal and the Grafana Loki datasource
- **AND** exits non-zero, naming the failed check, if any of them does not pass within its bounded wait

#### Scenario: Observability smoke finds the call's logs

- **WHEN** `make smoke-obs` has made its traced MCP `retrieve_for_context` call
- **THEN** Loki returns lines for that call's `correlation_id` from the MCP server and the pipeline
- **AND** every one of them carries the `trace_id` of the call's Tempo trace

#### Scenario: Observability smoke fails on a leaked query

- **WHEN** any service writes the traced call's query text into a log line or a log attribute during `make smoke-obs`
- **THEN** the smoke exits non-zero, naming the redaction check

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

### Requirement: Graph entitlement smoke assertions

In `oidc` mode the smoke suite SHALL check graph entitlement against the `confidential:legal` fixture copy. A client without the `legal` role MUST find none of the legal run's concepts, get `404` for one by ID and by traversal, see no edge citing a legal entity, and get `404` plus an `item_not_entitled` deny row when promoting a legal-only edge. A client with the `legal` role MUST get that concept and its edges. In `none` mode the checks MUST be skipped with a reason.

#### Scenario: Reader cannot see the legal copy's concepts

- **WHEN** `make smoke` runs in `oidc` mode
- **THEN** the client without the `legal` role finds none of the legal run's concepts and gets `404` for one by ID and by traversal
- **AND** the client with the `legal` role finds that concept and its edges

#### Scenario: Open mode skips graph entitlement

- **WHEN** `OPENCG_TEST_AUTH_MODE=none make smoke` runs
- **THEN** the graph entitlement checks are reported as skipped with a reason

### Requirement: Fixture prune reaches every classification

The fixture prune SHALL tombstone the stub concepts and edges of earlier fixture copies of every classification the suites create, including `confidential:legal`. In oidc mode it MUST use the `opencg-smoke-prune` service account when a token can be obtained for it, and `opencg-smoke` otherwise.

#### Scenario: A legal copy left by e2e is pruned

- **WHEN** e2e has ingested a `confidential:legal` fixture copy and its directory is gone, and smoke or e2e starts on the same stack
- **THEN** the prune tombstones that copy's stub concepts and edges
- **AND** the run's setup succeeds

### Requirement: Direct tombstone for hidden fixture graph items

A graph item the prune selected that the API answers with `404` SHALL be tombstoned through the pipeline's graph store, with the same state change and `graph_audit_log` row the API writes, as actor `opencg-smoke-prune (direct)`. Entity tombstones MUST NOT use that path.

#### Scenario: An older realm falls back

- **WHEN** no token can be obtained for `opencg-smoke-prune` and a selected edge answers `DELETE /graph/edges/{id}` with `404`
- **THEN** the prune tombstones that edge through `GraphStore.transition_edge`
- **AND** a `graph_audit_log` row with actor `opencg-smoke-prune (direct)` records it

#### Scenario: An entity 404 still stops the prune

- **WHEN** a selected entity answers its tombstone with `404`
- **THEN** the prune stops and reports it

### Requirement: Earlier-run selection

Before it creates its fixture, each full smoke run SHALL prune every fixture prefix that starts with `git://opencg-smoke-`, is in the configured tenant, belongs to no fixture ID the run keeps, has prune work left and is finished. The prune MUST NOT touch anything outside the selected prefixes, or anything in them that they don't own. It MUST prune in rounds and select each round's prefixes again before changing anything in that round.

#### Scenario: Kept IDs are left alone

- **WHEN** the prune runs with a fixture ID to keep whose directory is missing
- **THEN** that ID's prefix is not selected, and its entities, concepts, edges and Qdrant points are unchanged

#### Scenario: Data outside smoke prefixes is untouched

- **WHEN** the prune runs on a stack that also holds demo packs, the demo corpus, a user's own ingested repositories or another tenant's data
- **THEN** no entity, concept, edge or Qdrant point outside the selected `git://opencg-smoke-` prefixes in the configured tenant is tombstoned or deleted

#### Scenario: A run that starts during an earlier round is left alone

- **WHEN** the prune selects more prefixes than one round holds, and a selected prefix's run recreates its directory while an earlier round is being pruned
- **THEN** that prefix is not pruned in a later round

### Requirement: Prune work

A fixture prefix SHALL count as having prune work while it has a live entity, a non-tombstoned chat-stub concept or a non-tombstoned edge at one of those concepts, each of which it owns as `Fixture ownership` defines.

#### Scenario: Fully pruned prefixes are not selected again

- **WHEN** a prefix has no live entity, no non-tombstoned chat-stub concept and no non-tombstoned edge at one of its chat-stub concepts
- **THEN** the prune does not select it, whatever its age or directory

#### Scenario: A left-over edge is still work

- **WHEN** a prefix's entities and chat-stub concepts are tombstoned but an edge with an endpoint at one of those concepts is not
- **THEN** the prune selects the prefix and tombstones that edge

### Requirement: Finished prefixes

A fixture prefix SHALL count as finished when its directory no longer exists in the ingestion container, or when the newest `updated_at` among its entities is older than a configurable maximum age (default 7200 seconds). If the directories can't be listed, the prune MUST stop before changing anything.

#### Scenario: A prefix with its directory is left alone

- **WHEN** the prune runs while an earlier fixture prefix's directory exists in the ingestion container and its newest entity is younger than the maximum age
- **THEN** that prefix's entities, concepts, edges and Qdrant points are unchanged

#### Scenario: A prefix abandoned with its directory is pruned after the maximum age

- **WHEN** the prune runs and an earlier prefix's directory still exists but its newest entity `updated_at` is older than the maximum age
- **THEN** that prefix is pruned
- **AND** its directory is removed from the ingestion container

#### Scenario: A failed directory listing stops the prune

- **WHEN** the prune cannot list fixture directories in the ingestion container
- **THEN** it exits non-zero without tombstoning or deleting anything

### Requirement: Audited prune order

For each selected prefix the smoke SHALL, in this order, delete its owned chunk points that exist in the Qdrant git collection the pipeline uses, waiting for the deletion to apply, then tombstone through the pipeline API the non-tombstoned edges it owns at its chat-stub concepts, then tombstone the chat-stub concepts it owns, and last tombstone its live owned entities through the pipeline API. It MUST read the pipeline's Qdrant URL as the pipeline's Qdrant client does.

#### Scenario: A finished earlier run is pruned

- **WHEN** a smoke run starts on a stack holding live entities, stub concepts, candidate edges and Qdrant points from an earlier run whose directories are gone
- **THEN** that run's entities, stub concepts and stub edges are tombstoned
- **AND** in `oidc` mode, `access_audit_log` has an `entity.tombstone` allow row for each pruned entity, with the smoke service account as principal
- **AND** `graph_audit_log` has a tombstone row for each pruned concept and edge
- **AND** the Qdrant git collection holds no point with that run's entity IDs
- **AND** the smoke prints the number of prefixes, entities, concepts, edges and points pruned

#### Scenario: A Qdrant URL without a scheme or port

- **WHEN** the pipeline's Qdrant URL is `host:port` with no scheme, or an http(s) URL with no port
- **THEN** the prune deletes the points through http at that port, or at port 6333 when none is given

#### Scenario: Missing collection

- **WHEN** the prune runs and the Qdrant git collection does not exist
- **THEN** it deletes no point and does not fail

#### Scenario: Repeated runs on a long-lived stack stay green

- **WHEN** the full smoke runs on a stack that already holds the fixtures of at least 30 earlier runs
- **THEN** every current-run retrieval, vector search and review-queue assertion passes

### Requirement: Run-unique graph objects only

The prune SHALL tombstone only those of the chat stub's two concepts named after a selected prefix's ID (`Smoke catalogue <id>` and `Context windows <id>`) that the prefix owns, and the edges it owns with an endpoint at one of them. It MUST NOT tombstone Graphifyy concepts or edges.

#### Scenario: Shared code concepts survive

- **WHEN** the prune removes earlier runs and the current run then ingests its fixture
- **THEN** the Graphifyy concepts for `context_tools.py`, `select_context()` and `assemble_context()` are not tombstoned
- **AND** the current run's code-graph assertions pass

### Requirement: Bounded prune stage

The prune SHALL run as its own smoke stage whose deadline is capped at the overall smoke budget remaining, and the stage MUST fail at once when none remains. Every HTTP call it makes MUST have a timeout, and any failed call MUST fail the stage. On the stage deadline or an interrupt, the runner MUST stop every process the stage started before it exits.

#### Scenario: Stopping one prune leaves another running

- **WHEN** two prunes run against the same stack and one of them is stopped
- **THEN** only the stopped prune's helper process in the pipeline container is stopped

#### Scenario: Pruning failure stops the smoke

- **WHEN** a tombstone or Qdrant call fails, or the prune stage exceeds its deadline
- **THEN** the smoke exits non-zero naming the prune stage, its elapsed time and `tests/smoke/fixture.sh prune`
- **AND** a later prune continues from what is left

#### Scenario: A timed-out prune sends nothing after the runner exits

- **WHEN** the prune stage reaches its deadline while the prune helper is sending requests
- **THEN** the helper process has exited by the time the runner exits
- **AND** the pipeline receives no prune request after that

### Requirement: Resumable prune

The prune SHALL skip what is already tombstoned or deleted, so a later prune finishes a partial one. A failed prune stage MUST name the command that resumes it.

#### Scenario: The prune is idempotent

- **WHEN** the prune runs twice in a row with no fixture ingested in between
- **THEN** the second prune selects no prefix, tombstones nothing and deletes no point
- **AND** it exits zero

### Requirement: Pruning shared with the e2e suite

The prune SHALL be available as `tests/smoke/fixture.sh prune`, without a deadline. It MUST use the auth mode the running pipeline reports, sending service-account tokens only in `oidc` mode. The admin UI e2e global setup MUST run it before it creates its fixture.

#### Scenario: Standalone prune on an open-mode stack

- **WHEN** `tests/smoke/fixture.sh prune` runs, with `OPENCG_TEST_AUTH_MODE` unset, against a stack whose pipeline runs in `none` mode and has no Keycloak
- **THEN** it prunes without requesting a token and exits zero

#### Scenario: e2e prunes before it builds its fixture

- **WHEN** the admin UI e2e suite starts on a stack holding a finished smoke run's fixtures
- **THEN** that run's prefixes are pruned before the e2e fixture is created
- **AND** the e2e review-queue lookups and the admin UI's candidate tab show the e2e run's candidates

#### Scenario: A failed e2e setup restores the stack

- **WHEN** a step of the e2e global setup after the overlays are applied fails, such as the prune
- **THEN** the setup removes the run's fixture copies and, unless `E2E_KEEP_OVERLAY=1`, restores the stack to its `.env` settings before the suite fails

### Requirement: Fixture ownership

Every fixture commit the smoke and e2e create SHALL be recorded, by fixture ID, in the stack's Postgres before anything is ingested from it. A prefix SHALL own only its entities at one of its recorded commits, the chat-stub concepts named after its ID that were first seen in those entities and that no edge, live or tombstoned, links to evidence from another entity, and the edges at those named concepts whose evidence all comes from its entities.

#### Scenario: A real repository with a fixture-shaped name survives

- **WHEN** the prune runs on a stack where a user ingested a repository named `opencg-smoke-tests`, or a repository whose name matches a recorded fixture ID at a commit that was never recorded
- **THEN** none of its entities, concepts, edges or Qdrant points is tombstoned or deleted

#### Scenario: A stub concept linked to other evidence survives

- **WHEN** a prefix's chat-stub concept was first seen in its entities, but an edge at it, live or tombstoned, has evidence from a user's document
- **THEN** the prune does not tombstone that concept
- **AND** it still tombstones the edges at it whose evidence is only the prefix's

### Requirement: Ownership checked at each change

The prune SHALL check ownership again where it makes each change. It MUST stop, naming the entity, when an entity it tombstoned was written after it was checked, and it MUST delete a Qdrant point only while the point's payload holds the owned chunk's text and the tenant.

#### Scenario: An entity written again during the prune stops it

- **WHEN** a repository with a selected prefix's name and path is ingested after the prune checked one of that prefix's entities and before it tombstoned it
- **THEN** the prune exits non-zero, naming that entity, and tombstones nothing after it

#### Scenario: A rewritten Qdrant point is kept

- **WHEN** a selected prefix's chunk point holds text other than the chunk's catalogue text, or another tenant, at the moment of the delete
- **THEN** the prune does not delete that point

### Requirement: Adopting copies made before the registry

The smoke SHALL provide `tests/smoke/fixture.sh adopt`, which records, in the configured tenant, the commits of fixture copies made before fixture commits were recorded. It MUST offer only commits whose entities and README text match the fixture exactly, list them, and record them only after the user confirms at a terminal or passes `--yes`.

#### Scenario: Only exact look-alikes are offered

- **WHEN** `tests/smoke/fixture.sh adopt --yes` runs on a stack holding unrecorded copies in the fixture's current and earlier README formats, next to look-alikes with an extra file, no stamp, another ID's stamp or no amber-context paragraph, another tenant's copy and an already recorded copy
- **THEN** it records only the two unrecorded copies, whose entities are all `README.md` or `context_tools.py` (or their chunks) under `git://opencg-smoke-<id>/` and whose README has `Smoke run: <id>` on a line of its own and the amber-context paragraph
- **AND** a following prune prunes them and the already recorded copy, and nothing else

#### Scenario: Nothing is recorded without confirmation

- **WHEN** `tests/smoke/fixture.sh adopt` runs without `--yes` and its input is not a terminal, or the user does not answer `y`
- **THEN** it lists the copies it would record and records none of them

### Requirement: Alerting smoke checks

When `SMOKE_OBS=1`, the smoke SHALL check that Alertmanager is ready, that Prometheus has loaded the `opencg` rule group with every rule healthy and has an active Alertmanager, that `OpencgAlertingWatchdog` reaches Alertmanager, and that Grafana provisions `opencg-alertmanager`. `make smoke` without the overlay MUST NOT run these checks.

#### Scenario: Alert path verified

- **WHEN** an operator runs `make smoke-obs` on a healthy overlay stack
- **THEN** the smoke reports the rule group loaded, Alertmanager active and the watchdog alert received

#### Scenario: Missing rule group fails

- **WHEN** Prometheus starts without the rules mount and an operator runs `make smoke-obs`
- **THEN** the smoke fails naming the missing `opencg` rule group

### Requirement: Alert content smoke check

The observability smoke SHALL fetch every active alert from Alertmanager and fail if any label or annotation contains the smoke's query text or a bearer token.

#### Scenario: Alerts carry no content

- **WHEN** `make smoke-obs` has run its traced MCP call and fetched Alertmanager's alerts
- **THEN** no alert contains the smoke's query text or the string `Bearer `

### Requirement: Observability negative-check runner

The repository SHALL provide `make smoke-obs-negative`, which runs `make smoke-obs` once per fault case listed in `tests/smoke/faults/cases.tsv`, each with that case's compose override applied, and then once more with no override. It MUST NOT change `tests/smoke/run.sh`, the files under `infra/`, or what `make smoke-obs` checks.

#### Scenario: One run per case, then a clean run

- **WHEN** an operator runs `make smoke-obs-negative` with two cases listed
- **THEN** `make smoke-obs` runs three times: once with each case's override, then once with none
- **AND** no file under `infra/` or `tests/smoke/run.sh` is modified

### Requirement: Fault cases target named checks

The runner SHALL ship at least two cases: `tempo-exporter-removed`, which drops the collector's Tempo trace exporter while keeping its metrics endpoint, and `ingestion-metrics-unscraped`, which points Prometheus's `ingestion` job at a path that serves nothing. Each case MUST name the failure text of the check it targets and the pass text of the step before it.

#### Scenario: Tempo exporter removed

- **WHEN** the `tempo-exporter-removed` case runs
- **THEN** the smoke fails with the Tempo trace check's failure message
- **AND** the Prometheus targets check, including `otel-collector`, passed earlier in the same run

#### Scenario: Ingestion scrape broken

- **WHEN** the `ingestion-metrics-unscraped` case runs
- **THEN** the smoke fails with the Prometheus targets check's failure message naming `ingestion`

#### Scenario: Fault files break only what they claim

- **WHEN** the unit tests compare the fault Prometheus config with `infra/prometheus/prometheus.yml`
- **THEN** they differ only in the `ingestion` job's `metrics_path`
- **AND** the fault collector config has no Tempo exporter in its traces pipeline and still serves collector metrics on port 8888

### Requirement: Red only for the targeted reason

A fault case SHALL count as passing only when the smoke exits non-zero, its output contains the case's expected failure text, and it contains the case's earlier pass text. A case that exits zero MUST be reported as `unexpectedly green`, and any other non-zero run as `red for the wrong reason`; either MUST make the runner exit non-zero.

#### Scenario: Unrelated failure is not accepted

- **WHEN** a fault run exits non-zero but its output lacks the expected failure text
- **THEN** the runner prints `red for the wrong reason` for that case with the last 20 lines of its log
- **AND** the runner exits non-zero

#### Scenario: Fault not detected

- **WHEN** a fault run exits zero
- **THEN** the runner prints `unexpectedly green` for that case and exits non-zero

### Requirement: Green after red, stack restored

After the fault cases, the runner SHALL require the clean `make smoke-obs` run to pass, and MUST exit non-zero otherwise. On every exit, including failure and interrupt, it MUST bring the collector and Prometheus back up with the clean overlay configuration.

#### Scenario: Clean run passes

- **WHEN** every case is red as expected and the clean run exits zero
- **THEN** the runner prints a pass line per case and for the clean run, and exits zero

#### Scenario: Interrupted run restores the stack

- **WHEN** the operator interrupts the runner during a fault case
- **THEN** the runner recreates the collector and Prometheus without any fault override before exiting

### Requirement: Compose extension point for smoke runs

`tests/smoke/lib.sh` SHALL append each file listed in `SMOKE_COMPOSE_EXTRA` to its compose command, after the other overlays. When the variable is unset or empty, the compose command MUST be unchanged.

#### Scenario: Unset variable changes nothing

- **WHEN** `make smoke` or `make smoke-obs` runs without `SMOKE_COMPOSE_EXTRA`
- **THEN** the compose command has the same files as before this change

### Requirement: Negative-check runner testable without Docker

The runner SHALL support a dry run (`OBS_NEGATIVE_DRY_RUN=1`) that prints each case's override and expected texts and exits zero, and SHALL let the smoke and restore commands be replaced, so unit tests cover every classification without Docker.

#### Scenario: Stubbed classification

- **WHEN** the unit tests run the runner with a stub smoke command that exits non-zero and prints a case's expected texts
- **THEN** the runner reports that case as `red as expected` without calling Docker
