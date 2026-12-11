## ADDED Requirements

### Requirement: Structured JSON logs from every service

The pipeline, the ingestion service (server and CLI), the MCP server and the admin UI's server side SHALL write every log record as one JSON object per line on stderr, never on stdout. Each object MUST have `time` (RFC 3339, UTC), `level` (`debug`, `info`, `warning`, `error` or `critical`), `service` (`opencg-pipeline`, `opencg-ingestion`, `opencg-mcp-server` or `opencg-admin-ui`) and `message`. A structured field MUST NOT overwrite those fields or `trace_id`, `span_id` and `correlation_id`.

#### Scenario: Pipeline line is JSON on stderr

- **WHEN** the pipeline logs a warning
- **THEN** stderr receives one line that parses as a JSON object with `time`, `level = "warning"`, `service = "opencg-pipeline"` and `message`
- **AND** nothing is written to stdout

#### Scenario: Ingestion CLI keeps stdout for its summary

- **WHEN** an operator runs the ingestion CLI's `git` command
- **THEN** its log lines are JSON objects on stderr
- **AND** stdout holds only the run summary

#### Scenario: MCP server keeps stdout for JSON-RPC

- **WHEN** the MCP server logs a line while the stdio transport is connected
- **THEN** the line is a JSON object on stderr with `service = "opencg-mcp-server"`
- **AND** stdout carries only JSON-RPC messages

#### Scenario: Reserved fields can't be overwritten

- **WHEN** a log call passes a structured field named `service` or `trace_id`
- **THEN** the line's `service` and `trace_id` keep the values the logger set

### Requirement: Trace context on log lines

A log line written while an OpenTelemetry span is active MUST carry that span's `trace_id` (32 lower-case hex digits) and `span_id` (16). The pipeline and the ingestion service MUST use a valid incoming `traceparent` as the trace context of the request's log lines when no span is active, and MUST keep it as the parent of the spans the request opens. A line with no trace context MUST leave both keys out.

#### Scenario: Pipeline lines share the MCP call's trace

- **WHEN** an MCP `retrieve_for_context` call reaches the pipeline with a `traceparent`
- **THEN** the pipeline's request line carries the `trace_id` from that `traceparent`
- **AND** the call's spans are still one trace rooted at `mcp.retrieve_for_context`

#### Scenario: Line inside a span

- **WHEN** the pipeline logs a warning inside the `pipeline.entitle` span of a `/retrieve` call
- **THEN** the line's `trace_id` and `span_id` are that span's

#### Scenario: Direct call without a trace context

- **WHEN** a caller posts to `/retrieve` without a `traceparent`
- **THEN** `pipeline.retrieve` is the root span of a new trace
- **AND** lines logged inside it carry that trace's `trace_id`

#### Scenario: No context at start-up

- **WHEN** a service logs a line at start-up
- **THEN** the line has no `trace_id` or `span_id` key

### Requirement: Correlation ID on log lines

A log line written while serving a pipeline or ingestion request or an MCP tool call MUST carry the request's `correlation_id`: its `x-correlation-id` header when the value matches `^[A-Za-z0-9._:-]{1,128}$`, else the active span's `correlation_id`. A line written during an ingestion run MUST carry the run ID as `correlation_id`, from before the clone to the run summary. A line with no correlation ID in scope MUST leave the key out.

#### Scenario: Header sets the correlation ID

- **WHEN** a request reaches the pipeline with `x-correlation-id = "c-1"`
- **THEN** its request line carries `correlation_id = "c-1"`

#### Scenario: Invalid correlation header ignored

- **WHEN** a request to the pipeline sends `x-correlation-id` with a space or more than 128 characters, and opens no span
- **THEN** its request line has no `correlation_id`

#### Scenario: Span supplies the correlation ID

- **WHEN** a `/retrieve` call with body `correlation_id = "c-2"` and no header logs a warning inside `pipeline.entitle`
- **THEN** the line carries `correlation_id = "c-2"`

#### Scenario: Ingestion run lines carry the run ID

- **WHEN** an ingestion run with run ID `ingest-r1` clones a repository and ingests it
- **THEN** every line it logs from the clone to the summary carries `correlation_id = "ingest-r1"`

### Requirement: Request line in the Python services

The pipeline and the ingestion service SHALL log one line per HTTP request after the response, with `method`, `route` (the matched route template, or `unmatched`), `status` and `duration_ms`: at `info`, or at `debug` for `/healthz`, `/readyz` and `/metrics`. The line MUST NOT contain the raw path or the query string. Uvicorn's access log MUST be off.

#### Scenario: Request line uses the route template

- **WHEN** a client calls `GET /entities/git:repo:secret-plan.md?x=1` on the pipeline
- **THEN** the request line has `route = "/entities/{entity_id}"`, the status and `duration_ms`
- **AND** the line contains neither `secret-plan` nor `x=1`

#### Scenario: Probes stay quiet

- **WHEN** Docker's health check calls `/healthz` at log level `info`
- **THEN** no line is written for it

#### Scenario: Unhandled error

- **WHEN** a route raises an unhandled exception
- **THEN** the request line is logged at `error` with `status = 500`

### Requirement: Tool-call line in the MCP server

The MCP server SHALL log one line per tool call, inside the call's `mcp.<tool>` span, with `tool`, `outcome`, `code` (on failure), `auth_method`, `duration_ms` and `correlation_id`. The line MUST NOT contain the call's arguments or error message.

#### Scenario: Rejected tool call

- **WHEN** a `retrieve_for_context` call fails with `invalid_arguments`
- **THEN** the MCP server logs one line with `tool = "retrieve_for_context"`, `outcome = "rejected"`, `code = "invalid_arguments"`, and the call's `correlation_id` and `trace_id`
- **AND** the line contains no part of the call's arguments

#### Scenario: Successful tool call

- **WHEN** a `retrieve_for_context` call succeeds
- **THEN** the MCP server logs one `info` line with `outcome = "ok"` and no `code`

### Requirement: Pipeline-call line in the admin UI

The admin UI SHALL send `x-correlation-id` and a W3C `traceparent` with the sampled flag set on every pipeline call it makes for a user, and SHALL log one line per call with `action`, `method`, `status`, `duration_ms`, `correlation_id` and `trace_id`. The line MUST NOT contain the request path.

#### Scenario: Admin UI and pipeline lines share IDs

- **WHEN** the admin UI loads the entities page and calls the pipeline
- **THEN** the admin UI's "pipeline call" line and the pipeline's request line carry the same `correlation_id` and the same `trace_id`

#### Scenario: Failed pipeline call

- **WHEN** the pipeline is unreachable during a pipeline call
- **THEN** the admin UI logs the call at `error` and the error still reaches the caller

### Requirement: Logs carry no content or secrets

Log lines and exported log records MUST NOT contain query text, fragment or chunk text, document bodies or titles, model prompts or responses, request or response bodies, tokens, API keys, passwords or cookies. A line about a failure while chunking, embedding, extracting from or writing the graph of a document MUST name the exception type and the document's identifier, and MUST NOT include the exception message.

#### Scenario: Retrieval logs no query

- **WHEN** a `/retrieve` call with query `amber-context protocol` completes
- **THEN** no line any service logs for it contains `amber-context protocol`

#### Scenario: Extractor failure quotes the document

- **WHEN** graphifyy raises an exception whose message quotes a line of the document being chunked
- **THEN** the log line names the exception type and the document's source URI
- **AND** does not contain the quoted line

### Requirement: Log redactor in every service

Every service MUST redact each line's message, fields and traceback before stderr and export: bearer tokens, JWTs, `sk-` keys, URL credentials and `password=`-style pairs become `[REDACTED]`, as does the value of any field with a sensitive name (design D7, including `authorization`, `token`, `query` and `text`). The Python and TypeScript redactors MUST pass the cases in `packages/shared/log-redaction-cases.json`.

#### Scenario: Bearer token in a message

- **WHEN** a service logs `"upstream said: Authorization: Bearer abc.def.ghi"`
- **THEN** the line's message does not contain `abc.def.ghi`
- **AND** contains `[REDACTED]`

#### Scenario: Credentials in a repository URL

- **WHEN** ingestion logs the repository URL `https://user:<API_KEY>@git.example.com/org/repo.git`
- **THEN** the line contains `https://[REDACTED]@git.example.com/org/repo.git`

#### Scenario: Sensitive field name

- **WHEN** a log call passes a field `query` with a value
- **THEN** the line's `query` is `[REDACTED]`

#### Scenario: Same cases in both languages

- **WHEN** the shared-py and the MCP server unit tests run
- **THEN** both redactors produce the expected output for every case in the fixture

### Requirement: Log export switch

Each service SHALL send its log records over OTLP/HTTP to the collector, with its traces' resource, only when `OPENCG__TELEMETRY__EXPORT_LOGS` is `1`, `true`, `yes` or `on` (any case) and the OTLP endpoint is enabled. A record MUST carry the stderr line's redacted message and fields, its trace context and `correlation_id`. The OTel SDK's own log records MUST NOT be exported. An export failure MUST NOT fail or block the operation that logged.

#### Scenario: Export follows the switch

- **WHEN** `OPENCG__TELEMETRY__EXPORT_LOGS=true` and the OTLP endpoint is enabled
- **THEN** a log record reaches the OTLP exporter with the line's message, trace context and `correlation_id`

#### Scenario: Export off by default

- **WHEN** `OPENCG__TELEMETRY__EXPORT_LOGS` is unset
- **THEN** no log exporter is created
- **AND** lines still go to stderr

#### Scenario: Disabled endpoint wins

- **WHEN** `OPENCG__TELEMETRY__EXPORT_LOGS=true` and `OTEL_EXPORTER_OTLP_ENDPOINT=none`
- **THEN** no log exporter is created

#### Scenario: Exporter failures are not exported

- **WHEN** the log exporter fails and the OTel SDK logs the failure
- **THEN** that record goes to stderr only

### Requirement: Logs shipped to Loki only with the overlay

The observability overlay MUST set `OPENCG__TELEMETRY__EXPORT_LOGS` to true on the pipeline, ingestion service, MCP server and admin UI, and MUST add a collector `logs` pipeline that exports to Loki's OTLP endpoint. The default stack MUST NOT set the variable, and the default collector config MUST NOT have a `logs` pipeline.

#### Scenario: Default stack exports no logs

- **WHEN** an operator runs `make up-d`
- **THEN** no service has `OPENCG__TELEMETRY__EXPORT_LOGS` set
- **AND** the collector config has no `logs` pipeline

#### Scenario: CLI runs reach Loki

- **WHEN** the overlay is applied and an operator runs `make ingest-git REPO=<repo>`
- **THEN** Loki has lines with `service_name = "opencg-ingestion"` and the run's `correlation_id`

### Requirement: Trace-to-logs links in Grafana

Grafana in the overlay SHALL provision a Loki datasource with UID `opencg-loki`, whose `trace_id` values link to the `opencg-tempo` datasource. The Tempo datasource SHALL link a trace or span to its log lines in `opencg-loki` by `trace_id`, across every `opencg-` service, within five minutes either side of the span.

#### Scenario: From a trace to its logs

- **WHEN** an operator opens the trace of an MCP `retrieve_for_context` call in Grafana and follows its logs link
- **THEN** Grafana runs a Loki query filtered on that `trace_id` that returns the MCP server's and the pipeline's lines for the call

#### Scenario: From a log line to its trace

- **WHEN** an operator opens a Loki line with a `trace_id` in Grafana Explore
- **THEN** the line offers a link that opens that trace in Tempo

### Requirement: Observability overlay and logs documented

The README, `docs/OPERATIONS.md`, `make help` and `.env.example` SHALL each state that Prometheus, Tempo, Loki and Grafana are opt-in and started with `make up-obs`. `docs/OPERATIONS.md` SHALL also cover the overlay's contents, stopping it, what works without it, ports, login, retention, disk and RAM, the pricing table, the log fields, what logs never contain, finding a trace's logs, and troubleshooting missing targets, traces and logs.

#### Scenario: A new user finds the overlay from the README

- **WHEN** a reader reads the README's "Status and roadmap" section
- **THEN** it names Prometheus, Tempo, Loki and Grafana as optional and started with `make up-obs`
- **AND** links to `docs/OPERATIONS.md`, where the Grafana URL and the extra RAM are given

#### Scenario: The runbook covers the overlay and logs

- **WHEN** a reviewer reads the Observability section of `docs/OPERATIONS.md`
- **THEN** it covers starting and stopping the overlay, what works without it, ports, login, retention, RAM, the pricing table and troubleshooting
- **AND** it covers the log fields, what logs never contain, finding the logs of a trace and a "no logs in Loki" entry

## MODIFIED Requirements

### Requirement: Opt-in observability overlay

The repository SHALL ship `infra/compose/docker-compose.observability.yml`, which adds Prometheus, Tempo, Loki and Grafana at pinned image tags, routes collector traces to Tempo and collector logs to Loki, and turns on log export in the openCG services. The default `dev` stack MUST NOT start these services and MUST keep the collector's `debug` exporter. `make up-obs` SHALL start the dev stack with the overlay, and `make down` SHALL also remove the overlay's containers.

#### Scenario: Default stack unchanged

- **WHEN** an operator runs `make up-d`
- **THEN** no Prometheus, Tempo, Loki or Grafana container is started
- **AND** the collector accepts OTLP/HTTP and logs spans as it does today

#### Scenario: Traces reach Tempo

- **WHEN** the overlay is applied and an MCP `retrieve_for_context` call completes
- **THEN** a Tempo search for that call's `correlation_id` returns exactly one trace containing `mcp.retrieve_for_context` and `pipeline.hybrid_retrieval`

#### Scenario: Logs reach Loki

- **WHEN** the overlay is applied and an MCP `retrieve_for_context` call completes
- **THEN** a Loki query for that call's `correlation_id` returns lines from `opencg-mcp-server` and `opencg-pipeline` that carry the trace's `trace_id`

#### Scenario: Teardown removes overlay containers

- **WHEN** an operator runs `make down` after `make up-obs`
- **THEN** no Prometheus, Tempo, Loki or Grafana container remains

### Requirement: Backend ports, scraping and retention

Overlay ports MUST NOT follow `OPENCG__BIND_ADDRESS`. Prometheus, Tempo and Loki MUST publish on `127.0.0.1:${OPENCG__<SERVICE>__HOST_PORT:-<default>}`; Grafana on `${OPENCG__GRAFANA__BIND_ADDRESS:-127.0.0.1}:${OPENCG__GRAFANA__HOST_PORT:-3030}`. Defaults are Grafana 3030 (3001 is taken by the e2e overlay), Prometheus 9090, Tempo 3200 and Loki 3100. Prometheus MUST scrape the pipeline, ingestion service, MCP server and collector. Prometheus retention MUST default to 7 days (`OPENCG__PROMETHEUS__RETENTION`), Tempo's to 48 hours and Loki's to 72 hours. Each backend MUST use a named volume.

#### Scenario: Prometheus targets up

- **WHEN** an operator runs `make up-obs` and the stack is healthy
- **THEN** the Prometheus targets API reports the pipeline, ingestion, MCP server and collector targets as `up`

#### Scenario: Port override

- **WHEN** `.env` sets `OPENCG__GRAFANA__HOST_PORT=3333`
- **THEN** Grafana is published on `127.0.0.1:3333` and nothing listens on host port 3030 for it

#### Scenario: Unauthenticated backends stay on loopback

- **WHEN** `.env` sets `OPENCG__BIND_ADDRESS=0.0.0.0` and an operator runs `make up-obs`
- **THEN** Prometheus, Tempo and Loki are published only on `127.0.0.1`
- **AND** Grafana is published only on `127.0.0.1` unless `OPENCG__GRAFANA__BIND_ADDRESS` is set

#### Scenario: Loki keeps 72 hours

- **WHEN** a reviewer reads `infra/loki/loki.yaml`
- **THEN** compactor retention is enabled with a retention period of 72 hours

#### Scenario: Volumes removed with the stack

- **WHEN** an operator runs `make down-v`
- **THEN** the Prometheus, Tempo, Loki and Grafana named volumes are deleted

### Requirement: Grafana provisioning as code

The repository SHALL ship Grafana provisioning under `infra/grafana/provisioning/` and dashboard JSON under `infra/grafana/dashboards/`. Datasources MUST have fixed UIDs (`opencg-prometheus`, `opencg-tempo`, `opencg-loki`), and dashboards MUST reference datasources only by those UIDs. Dashboards MUST be provisioned into a folder named "openCG" with UI edits not persisted.

#### Scenario: Dashboards provisioned on start

- **WHEN** the overlay stack starts
- **THEN** the Grafana search API lists every dashboard in `infra/grafana/dashboards/` inside the "openCG" folder

#### Scenario: Static dashboard lint

- **WHEN** `make ci-static` runs
- **THEN** it fails if any dashboard file is invalid JSON, lacks a stable `uid`, references a datasource UID other than `opencg-prometheus`, `opencg-tempo` or `opencg-loki`, or queries an `opencg_*` metric that the shared metrics module does not define

## REMOVED Requirements

### Requirement: Observability overlay documented as opt-in

**Reason**: Replaced by "Observability overlay and logs documented", which adds Loki and the log documentation. Its scenario "A new user finds the overlay from the quickstart" asked for a README quickstart step and a README stack table, which the README no longer has since it was rewritten to `docs/STYLE.md`'s outline; the replacement checks the README's "Status and roadmap" line and the runbook instead.

**Migration**: None for operators. Reviewers check the replacement requirement.
