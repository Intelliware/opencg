# observability Specification

## Purpose
TBD - created by archiving change add-observability-stack. Update Purpose after archive.

## Requirements

### Requirement: OpenTelemetry tracing in every service

The MCP server, the pipeline and the ingestion service SHALL each export OpenTelemetry traces over OTLP/HTTP to the compose-local collector, with resource attributes `service.name` (`opencg-mcp-server`, `opencg-pipeline`, `opencg-ingestion`) and `service.namespace` (from `telemetry.service_namespace`). Setting `OTEL_EXPORTER_OTLP_ENDPOINT` to `none`, `off`, `disabled` or empty MUST disable export without errors.

#### Scenario: MCP server spans reach the collector

- **WHEN** a client calls any MCP tool while the collector is running
- **THEN** the collector receives a span from a resource with `service.name = opencg-mcp-server`

#### Scenario: Export disabled

- **WHEN** `OTEL_EXPORTER_OTLP_ENDPOINT` is set to `none`, `off`, `disabled` or an empty value
- **THEN** every service starts and serves requests without an exporter
- **AND** no service retries or logs connection errors for a missing collector

### Requirement: One connected trace per MCP tool call

The MCP server MUST open a root span named `mcp.<tool>` (for example `mcp.retrieve_for_context`) for every tool call and MUST propagate the W3C `traceparent` header on every request it makes to the pipeline. The pipeline MUST continue an incoming trace context rather than start a new trace. Spans for stages that do not exist yet are out of scope; each later change that adds a stage MUST add its span under the same root.

#### Scenario: One trace per MCP retrieve call

- **WHEN** a client calls the MCP tool `retrieve_for_context` and the call succeeds
- **THEN** the collector receives spans `mcp.retrieve_for_context`, `pipeline.retrieve`, `pipeline.identity`, `pipeline.hybrid_retrieval`, `pipeline.assemble` and at least one `model.embed`
- **AND** all of those spans share one `trace_id`

#### Scenario: Direct pipeline call without a trace context

- **WHEN** a caller posts to the pipeline's `/retrieve` without a `traceparent` header
- **THEN** the pipeline starts a new trace whose root span is its `SERVER` request span `POST /retrieve`
- **AND** `pipeline.retrieve` is a descendant of that root span

### Requirement: Correlation ID on every span

Every span created while serving an MCP tool call, a pipeline request or an ingestion run MUST carry a `correlation_id` attribute. For tool calls and pipeline requests it is the request's correlation ID. For ingestion runs it is the run ID.

#### Scenario: All spans of a retrieval share the correlation ID

- **WHEN** a `/retrieve` call with `correlation_id = "c-1"` completes
- **THEN** every span in its trace has the attribute `correlation_id = "c-1"`

### Requirement: Model-call child spans

Every call to a model provider SHALL get its own child span named `model.<operation>` (`model.embed`, `model.chat`) under the span of the stage that made it. The span MUST carry `provider`, `model`, `tokens_in`, `tokens_out`, `latency_ms` and `cost_usd`.

#### Scenario: Embedding call span

- **WHEN** the hybrid retrieval stage embeds a query through the embeddings provider
- **THEN** a `model.embed` span is a child of `pipeline.hybrid_retrieval`
- **AND** it carries `provider`, `model`, `tokens_in`, `tokens_out`, `latency_ms` and `cost_usd`

### Requirement: Prometheus metrics endpoint on every service

The MCP server, the pipeline and the ingestion service SHALL each serve `GET /metrics` in the Prometheus text format, without authentication, on the same port as their health endpoints. Metric labels MUST NOT contain query text, principal names, entity IDs, correlation IDs or any other unbounded value.

#### Scenario: Endpoint reachable without credentials

- **WHEN** `OPENCG__MCP__HTTP_TOKEN` is set and a scraper requests the MCP server's `/metrics` without a token
- **THEN** the response is HTTP 200 in the Prometheus text format
- **AND** `/mcp` still rejects requests without the token

### Requirement: Standard metric families

The pipeline SHALL expose `opencg_requests_total{tool,outcome}` (`outcome` is `ok`, `error` or `rejected`), `opencg_stage_latency_seconds{stage}` (histogram), `opencg_tokens_total{stage,model,provider,tenant,direction}`, `opencg_cost_usd_total{provider,model,tenant}`, `opencg_cost_unpriced_tokens_total{provider,model}`, `opencg_provider_errors_total{provider,error_code}` and `opencg_audit_writes_total{log,outcome}`.

#### Scenario: Pipeline families present

- **WHEN** a test scrapes the pipeline's `/metrics` after one `/retrieve` call
- **THEN** every family listed in this requirement is present

#### Scenario: Errors are counted

- **WHEN** a `/retrieve` call fails with an unhandled error
- **THEN** `opencg_requests_total{outcome="error"}` increases by one for that tool

#### Scenario: Provider failures are counted

- **WHEN** a model-provider call fails with an HTTP error or a timeout
- **THEN** `opencg_provider_errors_total{provider,error_code}` increases by one, where `error_code` is the HTTP status or `timeout`

#### Scenario: Every pipeline stage is timed

- **WHEN** a `/retrieve` call completes
- **THEN** `opencg_stage_latency_seconds_count` increases for `identity`, `hybrid_retrieval` and `assemble`

#### Scenario: Audit writes are counted

- **WHEN** a `/retrieve` call writes its audit row
- **THEN** `opencg_audit_writes_total{log="retrieval",outcome="ok"}` increases by one

### Requirement: Ingestion and MCP metric families

The ingestion service SHALL expose the token, cost, unpriced-token, provider-error and stage-latency families, plus `opencg_ingestion_runs_total{connector,status}`, `opencg_ingestion_documents_total{connector}`, `opencg_ingestion_chunks_total{connector}`, `opencg_ingestion_tombstoned_total{connector}` and `opencg_ingestion_run_duration_seconds{connector}` (histogram). The MCP server SHALL expose `opencg_requests_total{tool,outcome}` and `opencg_stage_latency_seconds{stage="mcp"}`.

#### Scenario: Ingestion families present

- **WHEN** a test scrapes the ingestion service's `/metrics` after one successful git ingestion run
- **THEN** the ingestion run, document, chunk, duration and token families are present

#### Scenario: Tombstone family present after a sweep

- **WHEN** a test scrapes the ingestion service's `/metrics` after a git run whose sweep tombstoned at least one entity
- **THEN** `opencg_ingestion_tombstoned_total{connector="git"}` is present and counts those entities

#### Scenario: MCP families present

- **WHEN** a test scrapes the MCP server's `/metrics` after one tool call
- **THEN** `opencg_requests_total` and `opencg_stage_latency_seconds` with `stage="mcp"` are present

### Requirement: Ingestion metrics survive one-shot CLI runs

Ingestion runs started from the CLI inside the ingestion container (as `make ingest-git` and the smoke do) SHALL be counted in the ingestion service's `/metrics` just like runs started over HTTP. Counters MUST accumulate across processes and MUST NOT reset when a CLI process exits. They MAY reset when the ingestion container restarts. A family MAY be absent from the scrape until some process records a value for it.

#### Scenario: CLI run visible to the scraper

- **WHEN** an operator runs `make ingest-git REPO=<repo>` and the run succeeds
- **THEN** a later scrape of the ingestion service's `/metrics` shows `opencg_ingestion_runs_total{connector="git",status="succeeded"}` increased by one
- **AND** shows `opencg_tokens_total{stage="ingest_embed"}` increased by the run's embedding tokens

### Requirement: Configured price table

The system SHALL read a price table from `observability.pricing` in `opencg.yaml`. Each entry has `provider`, `model`, `input_usd_per_1k`, `output_usd_per_1k`, and a required `source` and `as_of`. The default table SHALL price local Ollama at zero and every Ollama Cloud model on Ollama's published price list at its per-token rate. Price changes MUST take effect on restart and MUST NOT rewrite past counters or audit rows.

#### Scenario: Local Ollama is free

- **WHEN** a query is embedded with the default compose-local Ollama model and the default price table
- **THEN** `opencg_tokens_total` increases
- **AND** `opencg_cost_usd_total` for that provider and model increases by zero
- **AND** `opencg_cost_unpriced_tokens_total` does not increase for that pair

#### Scenario: A published Ollama Cloud model is priced by default

- **WHEN** the chat endpoint is set to an Ollama Cloud model on the published price list (for example the default `gemma4:31b`) and the text extractor calls it with the default price table
- **THEN** `opencg_cost_usd_total{provider="ollama-cloud",model="gemma4:31b"}` increases by a value greater than zero
- **AND** `opencg_cost_unpriced_tokens_total` does not increase for that pair

#### Scenario: A model missing from the price list stays visible

- **WHEN** the chat endpoint is set to an Ollama Cloud model that has no price entry
- **THEN** its tokens are counted in `opencg_cost_unpriced_tokens_total{provider="ollama-cloud",model=<that model>}`

#### Scenario: Entry without provenance is rejected

- **WHEN** a price table entry has no `source` or no `as_of`
- **THEN** configuration loading fails with an error naming the entry

### Requirement: Cost computed wherever tokens are counted

Wherever tokens are counted, the system SHALL compute cost as `tokens_in / 1000 × input_usd_per_1k + tokens_out / 1000 × output_usd_per_1k` and add it to `opencg_cost_usd_total{provider,model,tenant}`. For a pair with no price entry, the reported cost MUST be `null` (never zero), the tokens MUST be added to `opencg_cost_unpriced_tokens_total{provider,model}`, and the service MUST log one warning per pair per process.

#### Scenario: Cost computed for a priced call

- **WHEN** the price table has `{provider: anthropic, model: claude-haiku, input_usd_per_1k: 0.001, output_usd_per_1k: 0.005}` and a call records 500 input tokens and 100 output tokens
- **THEN** `opencg_cost_usd_total{provider="anthropic",model="claude-haiku"}` increases by 0.001

#### Scenario: Unpriced model is visible

- **WHEN** a call is made to a `(provider, model)` pair with no price entry
- **THEN** the cost counter is not increased
- **AND** `opencg_cost_unpriced_tokens_total{provider,model}` increases by the call's tokens
- **AND** a warning naming the pair is logged once by that process

### Requirement: Usage envelope reports providers and cost

The `usage` object on `/retrieve` and `/search/vector` responses, and on MCP tool results built from them, SHALL keep its existing fields and add `by_provider` (one `{provider, model, tokens_in, tokens_out, cost_usd}` per pair used), `estimated_cost_usd` (sum of the non-null `cost_usd` values) and `cost_complete` (false if any `cost_usd` is `null`). Each `by_stage` entry SHALL carry `provider` and `cost_usd`.

#### Scenario: Envelope sums match

- **WHEN** a `/retrieve` call completes
- **THEN** `usage.by_provider` has one entry per provider and model used
- **AND** the sum of `tokens_in` across `by_provider` equals `usage.total_tokens_in`
- **AND** `usage.estimated_cost_usd` equals the sum of the non-null `cost_usd` values across `by_provider`

#### Scenario: Unpriced provider is flagged, not zeroed

- **WHEN** a `/retrieve` call uses a `(provider, model)` pair with no price entry
- **THEN** that pair's `by_provider` entry has `cost_usd = null`
- **AND** `usage.cost_complete` is false

#### Scenario: Existing fields unchanged

- **WHEN** an existing client reads `total_tokens_in`, `total_tokens_out`, `total_latency_ms` or `by_stage`
- **THEN** those fields keep their current names, types and meaning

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

Overlay ports MUST NOT follow `OPENCG__BIND_ADDRESS`. Prometheus, Tempo and Loki MUST publish on `127.0.0.1:${OPENCG__<SERVICE>__HOST_PORT:-<default>}`; Grafana on `${OPENCG__GRAFANA__BIND_ADDRESS:-127.0.0.1}:${OPENCG__GRAFANA__HOST_PORT:-3030}`. Defaults are Grafana 3030 (3001 is taken by the e2e overlay), Prometheus 9090, Tempo 3200 and Loki 3100. Prometheus MUST scrape the pipeline, ingestion service, MCP server, collector and Loki. Prometheus retention MUST default to 7 days (`OPENCG__PROMETHEUS__RETENTION`), Tempo's to 48 hours and Loki's to 72 hours. Each backend MUST use a named volume.

#### Scenario: Prometheus targets up

- **WHEN** an operator runs `make up-obs` and the stack is healthy
- **THEN** the Prometheus targets API reports the pipeline, ingestion, MCP server, collector and Loki targets as `up`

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

### Requirement: Shipped dashboard set

The shipped dashboards SHALL cover request volume and latency, per-stage latency, token spend and estimated cost by tenant, provider and model, ingestion health, audit volume, and provider health. Every PromQL expression in them MUST reference only the standard metric families or the collector's own metrics.

#### Scenario: All six areas covered

- **WHEN** a reviewer lists `infra/grafana/dashboards/`
- **THEN** there is a dashboard for each of the six areas named in this requirement
- **AND** after `make smoke-obs` every panel on the request, stage, token and ingestion dashboards shows data

### Requirement: Provider label from configuration

Every token, cost, provider-error and span record of a model call SHALL take its `provider` value from the configured endpoint that served the call. No service MAY hard-code a provider label. Distinct model endpoints (for example local Ollama and Ollama Cloud) MUST report distinct provider labels.

#### Scenario: Local and Cloud Ollama counted apart

- **WHEN** the default stack embeds a query on the local Ollama container and the text extractor calls Ollama Cloud
- **THEN** `opencg_tokens_total` has series with `provider="ollama"` for the embedding model and `provider="ollama-cloud"` for the chat model

#### Scenario: Retrieval reports the configured provider

- **WHEN** `providers.embeddings.provider` is set to `my-embedder` and a `/retrieve` call completes
- **THEN** the `hybrid_retrieval` usage entry, its `model.embed` span and its `opencg_tokens_total` series all carry `provider="my-embedder"`

### Requirement: Cost recorded in the retrieval audit trail

Each retrieval audit row SHALL record `estimated_cost_usd` and `usage_by_provider` from the request's usage envelope. Both columns MUST be nullable so rows written before this change remain valid, and adding them MUST NOT weaken the audit log's append-only enforcement.

#### Scenario: Audit row carries cost

- **WHEN** a `/retrieve` call completes with the default price table
- **THEN** its audit row has `estimated_cost_usd` equal to the response's `usage.estimated_cost_usd`
- **AND** `usage_by_provider` equals the response's `usage.by_provider`

#### Scenario: Audit log stays append-only

- **WHEN** a client tries to `UPDATE` the `estimated_cost_usd` of an existing audit row
- **THEN** the database rejects the statement

### Requirement: Grafana requires sign-in

Grafana in the overlay SHALL have anonymous access disabled. Its admin password SHALL come from `OPENCG__GRAFANA__ADMIN_PASSWORD`.

#### Scenario: Exposed Grafana needs a real password

- **WHEN** `.env` sets `OPENCG__GRAFANA__BIND_ADDRESS=0.0.0.0` and `OPENCG__GRAFANA__ADMIN_PASSWORD` is unset or `admin`
- **THEN** `make up-obs` exits non-zero before starting any container, naming both variables

#### Scenario: Anonymous request refused

- **WHEN** a client requests a provisioned dashboard from Grafana's API without credentials
- **THEN** Grafana responds with HTTP 401

### Requirement: Observability check required on main

CI SHALL run `make smoke-obs` in a job named `observability` on every pull request to `main`, on every push to `main` and on a nightly schedule, with no path filter. The repository's `main` ruleset SHALL list `observability` as a required status check alongside `static`, `stack` and `dependency-review`.

#### Scenario: Every pull request runs the check

- **WHEN** a pull request to `main` changes only documentation
- **THEN** the `observability` job runs and reports a status

#### Scenario: Ruleset requires the check

- **WHEN** a reviewer reads `.github/rulesets/main-branch-protection.json`
- **THEN** `observability` is listed under `required_status_checks`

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

A log line written while an OpenTelemetry span is active MUST carry that span's `trace_id` (32 lower-case hex digits) and `span_id` (16). When a request to the pipeline or the ingestion service carries a valid `traceparent`, its log lines, the request line included, MUST carry that trace's `trace_id`, and the spans it opens MUST stay in that trace. A line with no trace context MUST leave both keys out.

#### Scenario: Pipeline lines share the MCP call's trace

- **WHEN** an MCP `retrieve_for_context` call reaches the pipeline with a `traceparent`
- **THEN** the pipeline's request line carries the `trace_id` from that `traceparent`
- **AND** the call's spans are still one trace rooted at `mcp.retrieve_for_context`

#### Scenario: Line inside a span

- **WHEN** the pipeline logs a warning inside the `pipeline.entitle` span of a `/retrieve` call
- **THEN** the line's `trace_id` and `span_id` are that span's

#### Scenario: Direct call without a trace context

- **WHEN** a caller posts to `/retrieve` without a `traceparent`
- **THEN** the pipeline starts a new trace
- **AND** the request line and the lines logged inside `pipeline.retrieve` carry that trace's `trace_id`

#### Scenario: No context at start-up

- **WHEN** a service logs a line at start-up
- **THEN** the line has no `trace_id` or `span_id` key

### Requirement: No global logger provider in the Python services

The pipeline and the ingestion service MUST NOT install a global OpenTelemetry logger provider, so that FastAPI's own log records for unhandled exceptions and validation failures, which carry exception messages and request input, are never exported.

#### Scenario: No global logger provider

- **WHEN** a Python service starts with log export on
- **THEN** the global OpenTelemetry logger provider is still the API's default
- **AND** FastAPI exports no log record of its own

### Requirement: Correlation ID on log lines

A pipeline or ingestion request's lines MUST carry its `x-correlation-id` as `correlation_id` when the value matches `^[A-Za-z0-9._:-]{1,128}$`. Without a valid header, a line written inside a span MUST carry the span's `correlation_id`. An MCP tool-call line MUST carry the call's ID. Every line of an ingestion run MUST carry the run ID, from before the clone to a final "ingestion run finished" line. Otherwise the key MUST be left out.

#### Scenario: Header sets the correlation ID

- **WHEN** a request reaches the pipeline with `x-correlation-id = "c-1"`
- **THEN** its request line carries `correlation_id = "c-1"`

#### Scenario: Invalid correlation header ignored

- **WHEN** a request to the pipeline sends `x-correlation-id` with a space or more than 128 characters, and opens no span
- **THEN** its request line has no `correlation_id`

#### Scenario: Span supplies the correlation ID

- **WHEN** a `/retrieve` call with body `correlation_id = "c-2"` and no header logs a warning inside `pipeline.entitle`
- **THEN** the line carries `correlation_id = "c-2"`

#### Scenario: Request line without a header

- **WHEN** a `/retrieve` call has `correlation_id = "c-3"` in its body and no `x-correlation-id` header
- **THEN** its request line has no `correlation_id`

#### Scenario: Ingestion run lines carry the run ID

- **WHEN** an ingestion run with run ID `ingest-r1` clones a repository and ingests it without errors
- **THEN** every line it logs from the clone on carries `correlation_id = "ingest-r1"`
- **AND** the last is an `info` "ingestion run finished" line with `status`, `documents`, `chunks` and `duration_ms`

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

The admin UI SHALL send `x-correlation-id` and a W3C `traceparent` with the sampled flag set on every pipeline call made through `pipelineFetch`, and SHALL log one line per call with `action`, `method`, `status` (when a response arrives), `duration_ms`, `correlation_id` and `trace_id`. The line MUST NOT contain the request path.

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

### Requirement: Log redactor masks secret patterns

Every service MUST redact each line's message, string fields and traceback before stderr and export, replacing with `[REDACTED]`: the token after `Bearer`; JWTs; `sk-` and `ock_` keys of 16 or more characters after the prefix; URL credentials (`scheme://user:pass@` or `scheme://token@`); and the value in `name=value` or `name: value` where the name is `password`, `passwd`, `secret`, `client_secret`, `api_key`, `api-key`, `apikey`, `token`, `access_token`, `refresh_token` or `id_token`.

#### Scenario: Bearer token in a message

- **WHEN** a service logs `"upstream said: Authorization: Bearer abc.def.ghi"`
- **THEN** the line's message does not contain `abc.def.ghi`
- **AND** contains `[REDACTED]`

#### Scenario: openCG API key

- **WHEN** a service logs a message containing an `ock_` key outside any `Bearer` prefix
- **THEN** the line contains `[REDACTED]` and not the key

#### Scenario: Credentials in a repository URL

- **WHEN** ingestion logs the repository URL `https://user:<API_KEY>@git.example.com/org/repo.git`
- **THEN** the line contains `https://[REDACTED]@git.example.com/org/repo.git`

#### Scenario: Token counts pass unchanged

- **WHEN** a service logs `tokens_in=5`
- **THEN** the line contains `tokens_in=5`

### Requirement: Redactor parity across languages

The Python redactor and the TypeScript redactor MUST each pass every case in `packages/shared/log-redaction-cases.json`, which covers the secret patterns and the sensitive field names.

#### Scenario: Same cases in both languages

- **WHEN** the shared-py and the MCP server unit tests run
- **THEN** both redactors produce the expected output for every case in the fixture

### Requirement: Log redactor masks sensitive fields

Every service MUST replace with `[REDACTED]` the value of any structured log field whose name, case-insensitive and with `-` read as `_`, is `authorization`, `cookie`, `set_cookie`, `password`, `passwd`, `secret`, `client_secret`, `token`, `access_token`, `refresh_token`, `id_token`, `api_key`, `apikey`, `x_api_key`, `query`, `text`, `content`, `body`, `fragments`, `prompt` or `response`. Nested objects MUST be handled to a depth of three, and anything deeper MUST become `[REDACTED]`.

#### Scenario: Sensitive field name

- **WHEN** a log call passes a field `query` with a value
- **THEN** the line's `query` is `[REDACTED]`

#### Scenario: Nested sensitive field

- **WHEN** a log call passes a field `upstream` whose value is an object with an `Authorization` key
- **THEN** the line's `upstream.Authorization` is `[REDACTED]`

#### Scenario: Too deep

- **WHEN** a log call passes a field nested four objects deep
- **THEN** the value at the fourth level is `[REDACTED]`

### Requirement: Log export switch

Each service SHALL send its log records over OTLP/HTTP to the collector, with its `service.name` and `service.namespace` as the resource, only when `OPENCG__TELEMETRY__EXPORT_LOGS` is `1`, `true`, `yes` or `on` (any case) and the OTLP endpoint is enabled. A record MUST carry the stderr line's redacted message and fields, its trace context and `correlation_id`. The OTel SDK's own log records MUST NOT be exported. An export failure MUST NOT fail or block the operation that logged.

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

#### Scenario: One exporter per process

- **WHEN** a Python service calls `setup_otel` again, as an ingestion run does after the server's start-up
- **THEN** the process still has exactly one log exporter and one export handler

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

Grafana in the overlay SHALL provision a Loki datasource with UID `opencg-loki`, whose `trace_id` structured metadata links to the `opencg-tempo` datasource. The Tempo datasource SHALL link a trace or span to its log lines in `opencg-loki` by `trace_id`, across every `opencg-` service, within five minutes either side of the span. Grafana variables in the provisioning file MUST be escaped so that Grafana stores them unexpanded.

#### Scenario: From a trace to its logs

- **WHEN** an operator opens the trace of an MCP `retrieve_for_context` call in Grafana and follows its logs link
- **THEN** Grafana runs a Loki query filtered on that `trace_id` that returns the MCP server's and the pipeline's lines for the call

#### Scenario: From a log line to its trace

- **WHEN** an operator opens a Loki line with a `trace_id` in Grafana Explore
- **THEN** the line offers a link that opens that trace in Tempo

#### Scenario: Variables survive provisioning

- **WHEN** a client reads the provisioned Tempo datasource from Grafana's API
- **THEN** its trace-to-logs settings have `customQuery` true and `filterByTraceID` false, and the query contains the literal text `${__trace.traceId}`
- **AND** the provisioned Loki datasource's `trace_id` link URL is the literal text `${__value.raw}`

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

### Requirement: Request spans carry no query string or raw path

Every span the MCP server, the pipeline or the ingestion service exports MUST NOT carry the attributes `url.query`, `url.full`, `url.path`, `http.url` or `http.target`, whichever code created the span. Request spans SHALL keep `http.route` (the route template) and the response status code. Each service SHALL enforce this in one sanitiser that wraps its span exporter.

#### Scenario: Search text stays out of the pipeline's spans

- **WHEN** a caller requests the pipeline's `GET /graph/concepts?search=<marker>`
- **THEN** no exported span contains `<marker>` in its attributes, events, links or status
- **AND** the request span carries `http.route = /graph/concepts`

#### Scenario: Ingestion request query stays out of spans

- **WHEN** a caller requests any ingestion service route with the query string `q=<marker>`
- **THEN** no exported span contains `<marker>`

#### Scenario: Entity IDs in paths stay out of spans

- **WHEN** a caller requests the pipeline's `GET /entities/<marker>`
- **THEN** no exported span contains `<marker>`
- **AND** the request span carries `http.route = /entities/{entity_id}`

#### Scenario: Production export uses the sanitiser

- **WHEN** a service starts with OTLP export enabled
- **THEN** its span exporter is wrapped in the trace sanitiser

### Requirement: Spans carry no error-message text

Every exported span MUST NOT carry an exception message, a stack trace or a status description. An exception event SHALL keep only `exception.type` and `exception.escaped`; a failed span SHALL keep its `ERROR` status code and SHOULD carry `error.type`. The MCP server's tool spans and the pipeline's model spans MUST set `error.type` instead of recording the error's message.

#### Scenario: Pipeline error body stays out of the MCP span

- **WHEN** an MCP tool call fails because the pipeline answers with an error body containing `<marker>`
- **THEN** the `mcp.<tool>` span has status `ERROR` and `error.type = PipelineRequestError`
- **AND** no exported span contains `<marker>`

#### Scenario: Provider error stays out of the model span

- **WHEN** a model call in the pipeline raises an error whose message contains `<marker>`
- **THEN** the `model.<operation>` span has status `ERROR` and an `error.type` attribute
- **AND** no exported span contains `<marker>`

#### Scenario: Escaping exception in a stage span

- **WHEN** an exception whose message contains `<marker>` escapes a pipeline or ingestion span
- **THEN** the exported span's exception event carries `exception.type` and no `exception.message` or `exception.stacktrace`
- **AND** no exported span contains `<marker>`

### Requirement: Policy-unavailable responses are counted

The shared metrics module SHALL define `opencg_policy_unavailable_total{service,action}`. A service SHALL increment it by one each time it answers a request with `policy_unavailable`, whatever the route. `action` MUST be the route's action from `ROUTE_ACTIONS`, so the label stays bounded.

#### Scenario: Retrieve fails closed

- **WHEN** OPA is unreachable and a client calls `/retrieve`
- **THEN** the response is HTTP 503 with code `policy_unavailable`
- **AND** `opencg_policy_unavailable_total{service="pipeline",action="retrieve"}` increases by one

#### Scenario: Admin route fails closed

- **WHEN** OPA returns no result and a client calls an admin route that needs a policy decision
- **THEN** the response is HTTP 503 with code `policy_unavailable`
- **AND** `opencg_policy_unavailable_total` increases by one for that route's action

#### Scenario: Ingestion route fails closed

- **WHEN** OPA is unreachable and a client calls an ingestion route
- **THEN** the response is HTTP 503 with code `policy_unavailable`
- **AND** `opencg_policy_unavailable_total{service="ingestion"}` increases by one for that route's action

#### Scenario: Allowed request not counted

- **WHEN** OPA is healthy and allows a `/retrieve` call
- **THEN** `opencg_policy_unavailable_total` does not change

### Requirement: Alert rules as code

The repository SHALL ship Prometheus alert rules in `infra/prometheus/rules/opencg.rules.yml`, in one group named `opencg`, alerting on: a scraped openCG service down, request error share, provider errors, policy-unavailable responses, MCP tool-call p95 latency, rolling 24-hour estimated cost, unpriced tokens, and an always-firing watchdog.

#### Scenario: Rule group loaded with the overlay

- **WHEN** the overlay stack is healthy
- **THEN** Prometheus's rules API lists the group `opencg` with eight alerting rules, each with health `ok`

#### Scenario: Default stack has no rules

- **WHEN** an operator runs `make up-d`
- **THEN** no Prometheus or Alertmanager container is started and no rule is evaluated

### Requirement: Alert metadata

Every alert SHALL carry a `severity` label of `critical`, `warning`, `info` or `none`, and `summary`, `description` and `runbook` annotations. `runbook` MUST name an anchor in `docs/OPERATIONS.md` that exists.

#### Scenario: Missing runbook anchor rejected

- **WHEN** an alert's `runbook` annotation names an anchor that is not a heading in `docs/OPERATIONS.md`
- **THEN** `make check-alerts` exits non-zero naming the alert and the anchor

### Requirement: Alerts query only defined metrics

Every `opencg_*` metric an alert expression queries, including a histogram's `_bucket`, `_count` and `_sum` series, SHALL be defined in `packages/shared-py/src/opencg_shared/metrics.py`. Any other metric MUST be on the check's short allowlist (`up`).

#### Scenario: Unknown metric rejected

- **WHEN** a rule queries `opencg_not_a_metric_total`
- **THEN** `make check-alerts` exits non-zero naming the rule and the metric

### Requirement: Alert notifications carry no content or secrets

An alert's labels MUST be limited to `alertname`, `severity` and the allowlist `job`, `tool`, `stage`, `provider`, `model`, `error_code`, `action`. Annotation templates MUST reference only those labels and the alert's value. No alert MAY carry query text, document text, a tenant, a principal, a correlation ID or a secret.

#### Scenario: Disallowed label in a template rejected

- **WHEN** an annotation template references `{{ $labels.tenant }}`
- **THEN** `make check-alerts` exits non-zero naming the alert and the label

#### Scenario: Aggregation keeps only allowlisted labels

- **WHEN** the rule tests feed `opencg_provider_errors_total` series that also carry `instance` and `job` labels
- **THEN** the firing `OpencgProviderErrors` alert carries exactly `alertname`, `severity`, `provider` and `error_code`

### Requirement: Offline alert rule tests

The repository SHALL ship `promtool` unit tests in `infra/prometheus/rules/opencg.rules.test.yml`. Every alert MUST have at least one test where it fires with exact labels and annotations, and every alert except the watchdog MUST have one where healthy series keep it silent.

#### Scenario: Provider errors fire

- **WHEN** the test feeds six provider errors for one provider and error code within ten minutes
- **THEN** `OpencgProviderErrors` fires for that provider and error code after its `for` duration

#### Scenario: Low traffic does not page

- **WHEN** the test feeds one failed request and no successful ones in ten minutes
- **THEN** `OpencgRequestErrors` does not fire

#### Scenario: Alert without a test rejected

- **WHEN** an alert is added to the rule file with no firing test case
- **THEN** `make check-alerts` exits non-zero naming the alert

### Requirement: Alert check in static CI

`make check-alerts` SHALL run the static checks, then `promtool check rules`, `promtool test rules` and `amtool check-config` in the images pinned in the overlay compose file. It SHALL be part of `make ci-static`. Without Docker it MAY skip the tool steps locally, but MUST fail when the `CI` variable is set.

#### Scenario: Failing rule test fails CI

- **WHEN** a pull request changes a threshold so a firing test no longer fires
- **THEN** the `static` job fails at `make check-alerts`

#### Scenario: No silent skip in CI

- **WHEN** `CI=true` and Docker is not available
- **THEN** `make check-alerts` exits non-zero saying the tool steps could not run

### Requirement: Alertmanager in the overlay only

The overlay SHALL add Alertmanager at a pinned image tag, and Prometheus SHALL load the rule files and send alerts to it. The default `dev` stack and the CI `stack` job MUST NOT start Alertmanager. `make down` SHALL remove its container and `make down-v` its named volume.

#### Scenario: Prometheus sends to Alertmanager

- **WHEN** the overlay stack is healthy
- **THEN** Prometheus's Alertmanagers API lists one active Alertmanager

#### Scenario: Teardown removes Alertmanager

- **WHEN** an operator runs `make down-v` after `make up-obs`
- **THEN** no Alertmanager container or `alertmanager-data` volume remains

### Requirement: Alertmanager stays on loopback

Alertmanager MUST publish only on `127.0.0.1:${OPENCG__ALERTMANAGER__HOST_PORT:-9093}`, whatever `OPENCG__BIND_ADDRESS` is, and Prometheus SHALL scrape it.

#### Scenario: Non-loopback bind ignored

- **WHEN** `.env` sets `OPENCG__BIND_ADDRESS=0.0.0.0` and an operator runs `make up-obs`
- **THEN** Alertmanager is published only on `127.0.0.1`

### Requirement: Safe default receivers

The shipped Alertmanager config SHALL route every alert to receivers with no integrations, so nothing is sent off the machine. `OPENCG__ALERTMANAGER__CONFIG` SHALL select another config file. The repository MUST NOT contain a receiver secret.

#### Scenario: Nothing sent by default

- **WHEN** the overlay runs with the shipped config and an alert fires
- **THEN** the alert is visible in Alertmanager and no notification is sent to any integration

#### Scenario: Operator config used

- **WHEN** `.env` sets `OPENCG__ALERTMANAGER__CONFIG` to a valid config file with a webhook receiver
- **THEN** Alertmanager loads that file and routes alerts to the webhook

### Requirement: Watchdog alert

The rules SHALL include `OpencgAlertingWatchdog`, which always fires with severity `none` and routes to its own receiver, so an operator can see that evaluation and delivery work.

#### Scenario: Watchdog reaches Alertmanager

- **WHEN** the overlay has run for two evaluation intervals
- **THEN** Alertmanager's alerts API lists `OpencgAlertingWatchdog` as active

### Requirement: Alerts visible in Grafana

Grafana SHALL provision an Alertmanager datasource with the fixed UID `opencg-alertmanager`. Grafana MUST NOT be provisioned with alert rules or contact points of its own.

#### Scenario: Datasource provisioned

- **WHEN** the overlay stack starts
- **THEN** Grafana's datasource API lists `opencg-alertmanager` pointing at the overlay's Alertmanager

### Requirement: Alerting documented

`docs/OPERATIONS.md` SHALL describe each alert with what it means and what to do, under one anchor per alert, plus adding a receiver with secrets kept in files, silencing, changing a threshold, ports and RAM. `.env.example` and `make help` SHALL name the new settings.

#### Scenario: Runbook covers every alert

- **WHEN** a reviewer follows each alert's `runbook` annotation
- **THEN** it lands on a section of `docs/OPERATIONS.md` that explains the alert and the first steps to take

### Requirement: Nightly observability negative checks

CI SHALL run `make smoke-obs-negative` in a job named `observability-negative` on the nightly schedule and on manual dispatch only. The job MUST NOT run on pull requests or pushes and MUST NOT be a required status check in the `main` ruleset. On failure it MUST upload each case's smoke log.

#### Scenario: Nightly run

- **WHEN** the nightly schedule triggers CI
- **THEN** the `observability-negative` job runs `make smoke-obs-negative`

#### Scenario: Not on pull requests

- **WHEN** a pull request to `main` triggers CI
- **THEN** the `observability-negative` job is skipped
- **AND** `.github/rulesets/main-branch-protection.json` does not list it under `required_status_checks`
