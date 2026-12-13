# Design: add-log-aggregation

## Context

`add-observability-stack` put OpenTelemetry tracing and Prometheus metrics in every service, and Prometheus, Tempo and Grafana in an opt-in overlay (`make up-obs`). It left logs out on purpose (its D1): "Loki pays off once logs are structured and carry `trace_id`". This change does that.

What exists today, checked against the code:

- **Python services.** `opencg_shared` modules and the services use `logging.getLogger(__name__)`; nothing configures a formatter. Uvicorn's own logging config applies, so lines are plain text, and `uvicorn.access` prints `"POST /entities?source=... HTTP/1.1" 200` with the query string. The ingestion CLI calls `logging.basicConfig(...)` (`services/ingestion/src/opencg_ingestion/cli.py`), and its runs happen in `docker compose exec` sessions, so their lines never reach the container log.
- **Tracing in Python.** `setup_otel` (`opencg_shared/otel.py`) always installs a global SDK `TracerProvider` (with an exporter only when the endpoint is enabled) and a `CorrelationIdSpanProcessor` that copies `correlation_id` from a parent span. The installed FastAPI (`0.162`) has native OpenTelemetry support: once a global SDK tracer provider exists, it wraps every HTTP request in a `SERVER` span named after the method and route (for example `POST /retrieve`), continuing a valid incoming `traceparent`, plus `fastapi.*` operation spans. Our middleware runs inside that span. `extract_context(request.headers)` sees it active and returns `None`, so the routes' spans (`pipeline.retrieve`, `pipeline.vector_search`, graph routes) are its children. (The proposal review rounds took the opposite view, that no span is active in middleware; the build found FastAPI's span in the tests, see D3.) FastAPI's native telemetry also emits log records for unhandled exceptions, with their messages and tracebacks, but only through a *global* OTel logger provider, which openCG doesn't set (D4).
- **MCP server.** `src/index.ts` has a local `log()` that writes `[mcp-server] ...` to stderr; stdout is the stdio JSON-RPC stream. `instrumentedCallTool` (`src/server.ts`) wraps each call in an `mcp.<tool>` span with `correlation_id`; nothing is logged per call. OTel packages are pinned: `@opentelemetry/api` `1.9.1`, the SDK packages (`sdk-trace`, `resources`, `core`, `context-async-hooks`) `2.12.0`, and the trace exporter `0.223.0`. The logs packages of that `0.223.0` release (`api-logs`, `sdk-logs`, `exporter-logs-otlp-http`) depend on SDK `2.12.0` and accept api `>=1.4.0 <1.10.0`, so they fit without bumping anything.
- **Admin UI.** No OpenTelemetry. Eight `console.*` calls on the server side (`instrumentation-node.ts`, `proxy.ts`, auth routes and session code). `pipelineFetch` (`src/lib/api.ts`) calls the pipeline with no correlation or trace header.
- **Collector.** `infra/otel/otel-collector.yaml` has one traces pipeline to `debug`. The overlay merges `otel-collector.tempo.yaml`, which adds `otlp/tempo` and the collector's own metrics. The default smoke greps the collector log for spans.
- **Docs.** The baseline requirement "Observability overlay documented as opt-in" still asks for a README quickstart step and a README stack table. Both went when the README was rewritten to `docs/STYLE.md`'s outline; the README now names the overlay in "Status and roadmap" and links to the runbook for ports, login and RAM. This change has to modify that requirement to add Loki, so it also brings its README scenario in line with the current README instead of re-adding what the style guide moved to `docs/`.
- **Overlay smoke.** `make smoke-obs` checks Prometheus targets, token series, one connected Tempo trace for an MCP `retrieve_for_context` call (query `"amber-context protocol"`), Grafana dashboards and Grafana's 401 for anonymous calls.

### Goals

- Structured JSON logs with `trace_id` and `correlation_id` from all four services.
- Loki in the overlay only, and Grafana links from a trace to its logs and back.
- Logs never carry secrets, tokens, API keys or document content.
- The default stack, its collector config and the CI `stack` job stay as they are, apart from the log format.

### Non-goals

- Alert rules and contact points, log-based or not (`add-alerting`).
- Scripted runs that break the log path to prove the smoke goes red (`add-observability-negative-checks`).
- A logs dashboard, tracing the admin UI, access control inside Loki, a human-readable log format switch.

## Decisions

### D1. One JSON line per log record, on stderr

Every service writes one JSON object per line to **stderr**:

| Field | Always | Value |
|---|---|---|
| `time` | yes | RFC 3339 UTC with milliseconds, for example `2026-12-10T23:02:11.482Z` |
| `level` | yes | `debug`, `info`, `warning`, `error` or `critical` |
| `service` | yes | `opencg-pipeline`, `opencg-ingestion`, `opencg-mcp-server` or `opencg-admin-ui` (the `service.name` of D4) |
| `message` | yes | the redacted message |
| `logger` | Python only | the logger name, for example `opencg_pipeline.security` |
| `trace_id`, `span_id` | when in scope | 32 and 16 lower-case hex digits (D3) |
| `correlation_id` | when in scope | D3 |
| `exception` | when logged with one | the redacted traceback |
| other fields | optional | structured fields of that line, for example `route`, `status`, `duration_ms` |

Reserved fields can't be overwritten by structured fields. Absent context means an absent key, not `null`, so a line outside any request stays short.

*Why stderr:* stdout is taken in two places. It is the MCP server's stdio JSON-RPC channel, and it carries the ingestion CLI's run summary, which `make ingest-git` and the smoke read. Uvicorn and the Python standard library already log to stderr. Docker captures both streams, so `docker compose logs` is unaffected.

*Alternatives:* **logfmt** (shorter, but nested values and escaping differ between libraries, and Loki's OTLP path doesn't need it). **A text format by default, JSON as an option** (friendlier in a terminal, but the roadmap item asks for structured logs from every service, and two formats double the tests). Operators can pipe `docker compose logs` through `jq`; a format switch is listed under Open questions.

### D2. Python: `opencg_shared.logs`

A new module, named `logs` so it doesn't shadow the standard library's `logging` inside the package:

- `configure_logging(service_name)` replaces the root logger's handlers with one stderr handler using `JsonFormatter` and `ContextFilter`, at `INFO`. It routes `uvicorn` and `uvicorn.error` to the root, turns `uvicorn.access` off (D5's request line replaces it, without the query string), and raises `httpx` and `httpcore` to `WARNING` (they log every request URL at `INFO`). It is idempotent.
- The pipeline (`app.py`) and ingestion server (`server.py`) call it at import time. Uvicorn imports the app before it logs "Started server process", so every line after the import is JSON. The ingestion CLI calls it in its group callback instead of `logging.basicConfig`.
- `ContextFilter` (on every handler) redacts the record once (D7), and attaches `correlation_id` and the trace context to it. It marks the record, so a second handler doesn't redact it twice.

### D3. Where `trace_id` and `correlation_id` come from

- **Trace context.** The current OTel span context, when valid. In the services that is FastAPI's request span (see Context), which continues an incoming `traceparent` or starts a new trace, so every request line carries the request's trace ID and the request span's span ID, and lines logged inside a route's spans carry that same trace ID.
  - **With a `traceparent`:** the request span is a child of the caller's span, so the request line carries the header's trace ID. For an MCP `retrieve_for_context` call that is the trace's ID, so the pipeline has a line with the Tempo trace's ID even when `/retrieve` logs nothing else.
  - **Without one:** FastAPI's request span is the root of a new trace (the baseline scenario "Direct pipeline call without a trace context" names `pipeline.retrieve` as the root; it has been FastAPI's request span since FastAPI gained native tracing, and the existing test only checks that the trace has one root, so this change leaves that requirement alone). The request line and the lines inside the route carry the new trace's ID.
  - **Fallback:** if a service ever runs without FastAPI's request span (FastAPI's `telemetry={"tracing": False}`, or an older FastAPI), the request middleware attaches the context extracted from a valid `traceparent` for the duration of the request when no span is active, and writes the request line before detaching it, so the line still carries the caller's trace and the route's spans stay its children. The shared-py tests cover both paths.
- **Correlation ID.** First a `contextvars` scope (`correlation_scope(cid)`), else the current span's `correlation_id` attribute (the existing `current_correlation_id()`). The request middleware opens the scope from `x-correlation-id` when it matches `^[A-Za-z0-9._:-]{1,128}$` (the MCP server's existing rule); anything else is ignored, so callers can't inject arbitrary text into every line. So a line inside a span gets the header's ID or, without a header, the span's (for `/retrieve`, the body's `correlation_id`), and the request line gets the header's ID only, because it is written after the route's span has ended. The MCP server sends both header and body, so its calls are covered either way.
- **Ingestion runs.** The ingestion service opens the scope with the run ID for the whole run (server background task and CLI), so lines logged before the `ingestion.run` span starts (the clone, the document count) carry it too. To make that possible, the run ID is created before the clone rather than inside `ingest_documents`. Each run ends with one "ingestion run finished" line: `info` with `status`, `documents`, `chunks` and `duration_ms` when it succeeds, `error` with `status = failed`, `error_type` and `duration_ms` when it fails, so every run, including a clean CLI run, leaves a line under its run ID. The `re-extract` CLI command opens a scope with a fresh `reextract-<uuid>` ID and logs the same kind of summary line.
- **MCP server.** Trace context from `trace.getActiveSpan()`. The tool-call line passes `correlation_id` explicitly; there are no other lines inside a tool call.
- **Admin UI.** It has no tracer. For each pipeline call through `pipelineFetch` (every user-facing call; `getReadyz`'s unauthenticated `/readyz` probe stays as it is), `pipelineFetch` mints a correlation ID (`crypto.randomUUID()`) and a W3C `traceparent` (`00-<32 hex>-<16 hex>-01`, from `crypto.getRandomValues`) and sends both. Its line for that call carries both IDs, and the pipeline's request line and any span it opens join the same trace. The sampled flag is set because the pipeline's default `ParentBased` sampler would otherwise stop recording spans it records today. Tempo shows such traces with a missing root span (the admin UI never exports one); see Risks.

### D4. Shipping: OTLP from each service, through the existing collector, to Loki

Each service also emits its log records through the OpenTelemetry logs SDK, with the same `service.name` and `service.namespace` resource as its traces, when `OPENCG__TELEMETRY__EXPORT_LOGS` is true and the OTLP endpoint is not disabled. The collector receives them on its existing OTLP/HTTP receiver. The overlay merges a third config, `infra/otel/otel-collector.loki.yaml`, which adds an `otlphttp/loki` exporter (endpoint `http://loki:3100/otlp`) and only a `service.pipelines.logs` key (`otlp` → `batch` → `otlphttp/loki`). The collector merges maps key by key and replaces lists (`otel-collector.tempo.yaml` records this), so the file must not restate the `traces` pipeline, or it would replace that file's exporter list. Reusing the `batch` processor's definition is fine: the collector builds a separate processor instance for each pipeline. Loki stores the OTLP resource attributes `service.name` and `service.namespace` as the stream labels `service_name` and `service_namespace`, and `trace_id`, `span_id` and the record's attributes (`correlation_id`, ...) as structured metadata.

- **Python:** a small `OtlpLogHandler` on the root logger emits through `LoggerProvider` → `BatchLogRecordProcessor` → `OTLPLogExporter` (all in packages already installed). It sets the body to the redacted message and the attributes to `logger`, `correlation_id`, the structured fields and the redacted `exception`, with the current context, so the SDK fills in the trace and span IDs. It drops records from `opentelemetry.*` loggers, so an exporter failure can't feed back into the exporter. It's a custom handler because the SDK's `LoggingHandler` is deprecated in the installed version (it warns on construction) and copies the raw `exc_info` traceback, which would bypass redaction. `LoggerProvider` flushes on exit, so CLI runs don't lose their last batch.
- **Python, no global logger provider:** the `LoggerProvider` is private to the `OtlpLogHandler`; `setup_otel` never calls `set_logger_provider`. FastAPI's native telemetry exports its own records for unhandled exceptions and validation failures, with exception messages, tracebacks and validation input, whenever a global logger provider exists. Those records would bypass the redactor and the content rule, so leaving the global provider unset keeps them off. A test checks it.
- **Python, once per process:** `setup_otel(..., export_logs=...)` becomes idempotent. The first call installs the tracer provider and, when export is on, the logger provider and handler; later calls return a tracer and change nothing. Today `ingest_documents` calls `setup_otel` on every run, after the ingestion server's lifespan already did: OTel refuses to replace the global tracer provider (it logs a warning), so each run builds a provider and span exporter that nothing uses. Making the call idempotent removes that, and means a per-run call can never stack log providers, exporter threads or handlers. The entry points call it first: the pipeline and ingestion lifespans (as today), and each ingestion CLI command right after `load_config()`, before the clone, so the clone and document-count lines of a CLI run are exported too.
- **MCP server:** `initTelemetry` also installs a `LoggerProvider` with a `BatchLogRecordProcessor` and `OTLPLogExporter` when export is on; `shutdownTelemetry` flushes it. The logger emits through the global `logs` API, which is a no-op when no provider is installed.
- **Admin UI:** `instrumentation-node.ts` installs the same provider (resource `service.name = opencg-admin-ui`) when export is on. Its records carry the minted trace context through `trace.setSpanContext(ROOT_CONTEXT, ...)`, so Loki stores the same `trace_id` as the stderr line.
- **Switch:** `OPENCG__TELEMETRY__EXPORT_LOGS` (Python: `telemetry.export_logs`, default `false`; the TypeScript services read the same variable and accept `1`, `true`, `yes` or `on`, case-insensitive, matching pydantic). The overlay sets it to `true` on the pipeline, ingestion, MCP server and admin UI. The default stack's collector has no `logs` pipeline, so export must stay off there: an exporter would get HTTP 404 on every batch.

*Why OTLP:* the collector is already the one path out of every service, it needs no privileges, and it carries the trace context as data rather than as a field a shipper must parse. It also catches the ingestion CLI's runs, which happen in `docker compose exec` sessions and never reach the container log, so no log-file shipper could see them.

*Alternatives:*

- **Grafana Alloy (or Promtail, now end-of-life) reading the Docker socket.** The usual setup, but a container with the Docker socket controls the host's Docker daemon (root-equivalent, read-only mount or not), and it misses the CLI runs.
- **Collector `filelog` receiver on `/var/lib/docker/containers`.** Needs a host path that differs on Docker Desktop, rootless Docker, Podman and Colima, has only container IDs (no service names) without extra log options on every base service, and misses the CLI runs.
- **Docker's Loki logging driver.** Needs a plugin installed on every host and CI runner, and changes the base services' logging driver.
- **Exporting logs always, and dropping them in the default collector** (a `logs` pipeline to `nop`). Simpler switching, but it adds traffic and a collector pipeline to the default stack, which must stay unchanged.

### D5. One line per unit of work

- **Python request line** (`request_log_middleware` in `opencg_shared.logs`, added to the pipeline and ingestion apps): after the response, `info` "request" with `method`, `route` (the matched route template, for example `/entities/{entity_id}`, or `unmatched`), `status` and `duration_ms`. It never logs the raw path or the query string: paths hold entity IDs and concept names, and query strings hold search text (`GET /graph/concepts?search=`). `/healthz`, `/readyz` and `/metrics` log at `debug` (Docker health checks and Prometheus would otherwise add a line every few seconds). An unhandled exception logs `error` with status 500 and is re-raised. It replaces the existing `_tag_correlation_id` middleware in both apps and keeps its one job (tagging an active framework span with the correlation ID, a no-op today).
- **MCP tool-call line:** inside the `mcp.<tool>` span, `info` "tool call" with `tool`, `outcome` (`ok`, `rejected`, `error`), `code` (the tool error code, on failure), `auth_method`, `duration_ms` and `correlation_id`; `warning` when the outcome is `error`. It never logs the arguments or the error message. The start-up lines in `index.ts` move to the logger.
- **Admin UI pipeline-call line:** `info` "pipeline call" with `action` (the human action `pipelineFetch` already receives, for example "view entities"), `method`, `status`, `duration_ms`, `correlation_id` and `trace_id`; `error` when the fetch itself fails. It never logs the path (entity IDs and search text). The existing `console.*` calls move to the logger, and the server logs one "admin UI started" line with its auth mode and environment, so every service has at least one line after start.

### D6. Loki in the overlay

- Image `grafana/loki:3.7.11`, the latest stable release on 2026-12-10 (published 2026-11-27; 4.0 is still in release candidates). Pinned like the other overlay images.
- Single binary (`-target=all`), `auth_enabled: false`, filesystem storage under the `loki-data` named volume, TSDB index with schema `v13`, structured metadata on (the default for `v13`), usage reporting off.
- **Retention 72 hours**, so logs outlive the 48 hours of traces they link to: `limits_config.retention_period: 72h`, and the compactor with `retention_enabled: true` and `delete_request_store: filesystem` (Loki refuses retention without a delete-request store). Fixed in `infra/loki/loki.yaml`, as Tempo's is in `tempo.yaml`. Task 5.6 checks the file with `loki -verify-config`.
- **Port:** `127.0.0.1:${OPENCG__LOKI__HOST_PORT:-3100}:3100`, always loopback whatever `OPENCG__BIND_ADDRESS` is: like Prometheus and Tempo, Loki has no authentication. Grafana reaches it compose-internally.
- No container healthcheck: the image is distroless like Tempo's, so `make smoke-obs` polls `/ready` from the host, and Grafana depends on it with `service_started`. The collector retries exports until Loki is up.
- Prometheus scrapes Loki's `/metrics` (job `loki`), as it scrapes Tempo, so ingestion errors are visible on the existing scrape-targets panel. The scrape requirement and the smoke's targets check include it.
- No ruler configuration and no alerting: those belong to `add-alerting`.

### D7. What logs may and may not contain

The people who can read logs (anyone with `docker` access to the host, Grafana's admin, or Loki on loopback) are operators. They are not subject to per-document entitlement, so the rule is that **logs carry no document content at any classification**, rather than filtering logs by classification:

- **Never logged:** query text, fragment and chunk text, document bodies and titles, model prompts and responses, request and response bodies, tokens, keys, passwords and cookies.
- **Logged:** identifiers and counts that operators need to run the system, such as entity IDs, source URIs, repository URLs (credentials masked), run IDs, route templates, status codes, outcome codes, durations and policy revisions.
- **Exception messages from document processing** can quote the document (a parser that echoes the offending line, for example). Log calls about a failure while chunking, extracting or writing a document's graph log the exception type and the document's identifier, not the message. Today that is `pipeline_runner.py` (embedding, text-extractor, graph-writer and graphifyy failures), `chunking.py`, `reextract.py`, `connectors/git.py` (file discovery and per-file skips) and the ingestion server's failed-run line, which logs the exception type and repository URL instead of `log.exception`'s traceback (the run history still keeps the error message for the admin UI). The text extractor's parse-failure line already logs only the response length.

On top of that rule, a **redactor** runs on every line in every service, as a second line of defence:

- **Text patterns:** `Bearer <token>` (any length); JWTs (`eyJ...` with three dot-separated parts); `sk-` keys and openCG's own API keys (`ock_`, from `scripts/new-api-key.py`), each of 16 characters or more after the prefix; URL credentials (`scheme://user:pass@` or `scheme://token@`); and `name=value` or `name: value` pairs (the name and value optionally in single or double quotes, a quoted value masked whole) whose name is `password`, `passwd`, `secret`, `client_secret`, `api_key`, `api-key`, `apikey`, `token`, `access_token`, `refresh_token` or `id_token`. Each match is replaced with `[REDACTED]`, keeping the prefix (`Bearer [REDACTED]`, `password=[REDACTED]`).
- **Field names:** a structured field whose name (case-insensitive, `-` read as `_`) is `authorization`, `cookie`, `set_cookie`, `password`, `passwd`, `secret`, `client_secret`, `token`, `access_token`, `refresh_token`, `id_token`, `api_key`, `apikey`, `x_api_key`, `query`, `text`, `content`, `body`, `fragments`, `prompt` or `response` has its value replaced with `[REDACTED]`. Other string values pass through the text patterns. Nested objects are handled to a depth of three; deeper values become `[REDACTED]`.
- **Applied to:** the message, every structured field (values that are not strings, numbers, booleans or containers are stringified first), the correlation ID and the formatted traceback, before the line reaches stderr or the OTLP exporter.
- **Uvicorn's unhandled-exception records** keep their frames and the exception type but not the message, which can quote request input; the request line already records the 500. The graphifyy fallback sets `error.type` on its span instead of recording the exception, because span events reach the collector's log and Tempo. (Found in code review.)
- **One fixture, two languages:** `packages/shared/log-redaction-cases.json` lists inputs and expected outputs. The Python tests and the MCP server's tests both run it, so the two implementations can't drift.

The redactor can't recognise free-form content, which is why content is kept out by the rule above and not by redaction. The observability smoke checks the rule end to end: no line in Loki contains the smoke's query text or a bearer token (D9).

### D8. TypeScript: shared helpers, thin service loggers

`packages/shared/src/logging.ts` holds the pure parts: `buildLogLine({service, level, message, fields, traceId, spanId, correlationId})` (the three IDs are first-class options, and `fields` can't overwrite them or the other reserved keys), `redactLogText`, `redactLogFields` and the level type. It has no Node or OTel imports, so the admin UI's client bundles are unaffected (nothing client-side imports it). Each service keeps a thin logger:

- `services/mcp-server/src/logger.ts`: reads the active span, builds the line, writes it to stderr, and emits the same record through the global OTel logs API.
- `services/admin-ui/src/lib/log.ts`: the same, with an optional explicit trace context (D3) instead of an active span.

*Alternative:* one logger in `@opencg/shared` with OTel dependencies. Rejected: `@opencg/shared` is the wire-types package the browser bundle imports, and the two services get their trace context differently.

### D9. End-to-end check in `make smoke-obs`

The smoke brings `loki` up with the other overlay services and reads `LOKI_URL` from `OPENCG__LOKI__HOST_PORT` (default 3100), like the other backends. After the existing Tempo check, `tests/smoke/run.sh` (with helpers in `lib.sh`) adds:

1. Loki answers `/ready` within the bounded wait.
2. `{service_name=~"opencg-.+"} | correlation_id="<the traced call's ID>"` returns lines from both `opencg-mcp-server` and `opencg-pipeline`, all with one `trace_id`, equal to the Tempo trace's ID (both compared as 32 lower-case hex digits). The pipeline's line is its request line (D3).
3. Each of `opencg-pipeline`, `opencg-ingestion` and `opencg-mcp-server` has lines since the smoke started (the ingestion lines come from the smoke's CLI runs, D3), and `opencg-admin-ui` has lines since its container last started (read with `docker inspect` on the admin UI container). The admin UI logs a line at start, the overlay sets the export switch on it, and the smoke makes no admin UI calls, so "since it started" is the window that holds however long the stack has been up, up to Loki's 72-hour retention. If the admin UI container started more than 72 hours ago, its start-up line may have aged out, so the smoke skips the admin UI part and says so in its output.
4. No line since the smoke started contains the traced call's query text (`amber-context protocol`) or matches `(?i)bearer [a-z0-9._~+/=-]{20,}`. Loki's OTLP path keeps attributes in structured metadata, not in the line, so the check fetches every line of the window from `query_range` and searches both the line and its labels and metadata, rather than relying on a `|=` line filter. It asks for `limit=5000` (Loki's default `max_entries_limit_per_query`) and fails if it gets exactly that many lines, so a truncated window can't pass silently.
5. Grafana, with admin credentials, returns the `opencg-loki` datasource with a derived field that links `trace_id` to `opencg-tempo`, whose `url` is the literal `${__value.raw}`, and the Tempo datasource's `tracesToLogsV2` names `opencg-loki`, has `customQuery` true and `filterByTraceID` false, and has a query containing the literal `${__trace.traceId}`. Checking the stored query catches a provisioning file whose `$` was expanded away (D10).

The CI `observability` job pulls `loki` with the other overlay images and saves Loki's readiness in its failure evidence. Running the check needs the live stack, so it is the owner's step (see `tasks.md`).

### D10. Grafana

- Datasource `Loki`, UID `opencg-loki`, URL `http://loki:3100`, with a derived field `Trace` that uses Grafana's label matcher (`matcherType: label`, `matcherRegex: trace_id`), not a regex over the line: the trace ID is structured metadata, not part of the OTLP body. Its link (`url: ${__value.raw}`) opens `opencg-tempo`.
- The Tempo datasource gains `tracesToLogsV2`: datasource `opencg-loki`, a five-minute window either side of the span, `customQuery: true` with `filterByTraceID: false` and `filterBySpanID: false` (Grafana ignores `query` without `customQuery`, and its built-in trace filter looks for a stream label that Loki's OTLP path doesn't create), and the custom query `{service_name=~"opencg-.+"} | trace_id="${__trace.traceId}"`. It filters on structured metadata, not on the line text, for the same reason. It uses the fixed `opencg-` service-name prefix rather than `service_namespace`, which is configurable.
- **Escaping:** Grafana expands `$VAR` and `${VAR}` in provisioning files from its environment, so both Grafana variables are written `$${__value.raw}` and `$${__trace.traceId}` in `datasources.yaml`; Grafana stores them as `${...}`. The smoke checks the stored query (D9).
- `scripts/check-dashboards.py` accepts `opencg-loki` as a datasource UID, so a later dashboard can use it. No dashboard is added here: Explore covers browsing logs, and log panels or alerts belong with `add-alerting`.

## Risks / Trade-offs

- **JSON in the terminal.** `docker compose logs` is harder to read by eye in every stack. Mitigation: the format is documented with a `jq` one-liner; a text switch is an open question.
- **Content in identifiers.** A source URI or entity ID can reveal something (a file named after a deal). It's kept because operators need it; see Open questions.
- **Free-form content the redactor can't see**, such as an exception message from a library outside the document-processing paths of D7. Mitigation: the rule keeps content out of the log calls in those paths, and the smoke checks the query text never appears.
- **Admin UI traces without a root span.** Pipeline spans opened for admin UI calls (vector search, graph edits) now hang under a parent the admin UI never exports; Tempo labels the root "not yet received". The alternative, tracing the admin UI, is out of scope.
- **RAM.** Loki adds about 150 to 300 MB; the overlay goes from about 700 MB to about 1 GB. Documented in the runbook, `.env.example` and `make help`.
- **Export failures.** With Loki down, the collector retries and then drops batches; services never block on logging (batch processors with bounded queues). Python exporter errors are logged to stderr only, never exported.
- **Loki 4.0** is close. Moving to it is a later version bump with its own config review.

## Migration / Rollback

No data migration. Existing overlay volumes are untouched; `loki-data` is new. Rollback is a revert; `make down-v` deletes `loki-data` with the other overlay volumes.

## Open Questions

Each was decided by the conservative default; the owner can change any of them.

1. **Identifiers in logs.** Entity IDs, source URIs and repository URLs (with credentials masked) stay in log lines because operators need them to debug ingestion. Hashing or dropping them would make the logs useless for that.
2. **No text format switch.** Every stack logs JSON. A `text` option for local terminals can be added later if it's missed.
3. **Loki retention is fixed at 72 hours** in `infra/loki/loki.yaml`, not an environment variable.
4. **The admin UI mints trace context** rather than staying out of traces, accepting root-less traces in Tempo for its pipeline calls.
5. **No logs dashboard.** Explore and the trace-to-logs links cover the roadmap item; dashboards and log-based alerts come with `add-alerting`.
6. **Loki has no authentication** and listens on loopback only, like Tempo and Prometheus. Grafana's login is the only gate for remote readers.
