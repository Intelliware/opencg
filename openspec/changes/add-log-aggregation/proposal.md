# add-log-aggregation

Status: approved for implementation under the owner's instruction (2026-12-08) to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-log-aggregation` (Next band, Size M, capabilities `observability` and `smoke-testing`, no dependencies; source: `add-observability-stack` task 9.4a and `add-foundation` 13.1). Its problem: traces and metrics are in the opt-in observability overlay, but logs are not, so there is no jump from a trace to its log lines.

**Why a Next item now:** the owner asked (2026-12-08) for the whole roadmap to be executed, with each pull request merged in order. This item touches none of the retrieval code the Now items change, so it can be built alongside them; its only overlap with the benchmark programme is that benchmark runs get searchable logs. The roadmap item's Capabilities gain `smoke-testing`, because the observability smoke is where the end-to-end check belongs.

Today each service logs differently and none of them carries trace context:

- **Pipeline and ingestion** (Python) log through the standard library with uvicorn's default text format. Nothing configures a formatter, so a warning inside `/retrieve` can't be tied to its trace or its `correlation_id`. Uvicorn's access log prints the full request path with its query string.
- **Ingestion CLI runs** (`make ingest-git`, the smoke) log to the `docker compose exec` session with `logging.basicConfig`, so their lines never reach the container log at all.
- **MCP server** writes `[mcp-server] <text>` lines to stderr (stdout is the stdio JSON-RPC channel) and logs nothing per tool call.
- **Admin UI** writes a handful of `console.warn` / `console.error` lines and logs nothing per pipeline call.

So an operator who finds a slow or failed trace in Tempo has to guess which lines in `docker compose logs` belong to it.

## What Changes

- **One structured log format in every service.** The pipeline, the ingestion service (server and CLI), the MCP server and the admin UI's server side write one JSON object per line to stderr, with `time`, `level`, `service`, `message`, and, when they are in scope, `trace_id`, `span_id` and `correlation_id`. Python services get it from a new `opencg_shared.logs` module. The TypeScript services share the line builder and redactor from `@opencg/shared`.
- **Trace and correlation context on log lines.** A line written while a span is active carries that span's `trace_id` and `span_id`. A line written while serving a request, a tool call or an ingestion run carries its `correlation_id` (the run ID for ingestion runs). The pipeline and ingestion service continue an incoming `traceparent` for their log lines. The admin UI, which is not traced, mints a correlation ID and a W3C `traceparent` for each pipeline call, so its lines and the pipeline's share both IDs.
- **One line per unit of work.** The Python services replace uvicorn's access log with a request line (method, route template, status, duration; never the query string). The MCP server logs one line per tool call (tool, outcome, error code, duration). The admin UI logs one line per pipeline call (action, method, status, duration). Probe and scrape requests (`/healthz`, `/readyz`, `/metrics`) log at debug level only.
- **No secrets or content in logs.** Query text, fragment and chunk text, document bodies and model responses are never logged. Failures while processing a document name the exception type and the document's identifier, not the exception message. As a second line of defence, every service passes each line through the same redactor: bearer tokens, JWTs, `sk-` keys, URL credentials and `password=`-style pairs are masked, and fields with sensitive names (`authorization`, `token`, `query`, `text`, and so on) are replaced. One fixture file holds the redaction cases, and both languages' tests run it.
- **Loki in the observability overlay only.** `infra/compose/docker-compose.observability.yml` adds Loki (`grafana/loki:3.7.11`, single binary, local disk, 72 h retention, loopback port 3100). Services ship their log records over OTLP to the existing collector, which forwards them to Loki's OTLP endpoint through a third merged collector config (`infra/otel/otel-collector.loki.yaml`). Export is off unless `OPENCG__TELEMETRY__EXPORT_LOGS` is true, and only the overlay sets it. The default `dev` stack and the CI `stack` job start no Loki and export no logs; their collector config is unchanged.
- **Trace-to-logs links in Grafana.** A provisioned Loki datasource with the fixed UID `opencg-loki` links each line's `trace_id` to Tempo, and the Tempo datasource links each span and trace to its log lines in Loki. `make check-dashboards` accepts `opencg-loki` as a datasource UID. Prometheus also scrapes Loki.
- **End-to-end check in `make smoke-obs`.** After the traced MCP call, the observability smoke checks that Loki is ready, that the call's `correlation_id` finds log lines from both the MCP server and the pipeline carrying the same `trace_id` as the Tempo trace, that every service has lines in Loki, that no line contains the smoke's query text or a bearer token, and that Grafana provisions the Loki datasource and the Tempo-to-Loki link. The CI `observability` job pulls the Loki image. Running it is left to the owner (it needs the live stack).
- **Docs.** `docs/OPERATIONS.md` (Observability: what logs look like without the overlay, what the overlay adds, finding logs for a trace, what logs never contain, ports, retention and RAM, troubleshooting), `.env.example`, `make help`, the README's one-line mention, `CONTRIBUTING.md`'s smoke table, the CHANGELOG, and the four agent guides (stack table, a logging convention, `infra/loki/` in "Where stuff lives").

Not in this change: alert rules or contact points, including log-based alerts (`add-alerting`); scripted negative runs that break the log path and confirm smoke goes red (`add-observability-negative-checks`); a logs dashboard; tracing the admin UI; per-reader access control inside Loki or Grafana; a human-readable log format switch.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `observability`: adds structured JSON logs with trace and correlation context, the per-service log lines, the content rule and the redactor, log export and Loki in the overlay, and trace-to-logs links; modifies the overlay, ports and retention, and Grafana provisioning requirements to include Loki; replaces "Observability overlay documented as opt-in" with a requirement that covers logs and matches the current README (design, Context).
- `smoke-testing`: the observability smoke also verifies Loki, log-to-trace correlation, redaction and the Grafana Loki wiring.

## Impact

- **Python:** new `packages/shared-py/src/opencg_shared/logs.py` (JSON formatter, context filter, redactor, OTLP log handler, request-log middleware, correlation scope); `otel.setup_otel` gains log export and becomes idempotent per process; `TelemetryCfg.export_logs`. The pipeline and ingestion apps call `configure_logging` at import and swap their correlation middleware for the request-log middleware; the ingestion CLI drops `logging.basicConfig` and sets up telemetry before the clone; ingestion runs open a correlation scope and end with a summary line; a few existing log calls stop printing exception messages from document processing. No new Python dependencies: the OTLP log exporter ships in `opentelemetry-exporter-otlp-proto-http`, already a dependency.
- **TypeScript:** `packages/shared/src/logging.ts` (line builder and redactor). The MCP server gets `src/logger.ts` and log export in `telemetry.ts`; the admin UI gets `src/lib/log.ts`, log export in `instrumentation-node.ts`, and correlation and trace headers in `pipelineFetch`. New dependencies: `@opentelemetry/api-logs`, `@opentelemetry/sdk-logs` and `@opentelemetry/exporter-logs-otlp-http` (all `0.223.0`, the release of the pinned trace exporter, which fits the pinned api `1.9.1` and SDK `2.12.0`) in both services, plus `@opentelemetry/api` `1.9.1` and `@opentelemetry/resources` `2.12.0` in the admin UI.
- **Infra:** `infra/loki/loki.yaml`, `infra/otel/otel-collector.loki.yaml`, the overlay (Loki service, volume, collector `--config`, `OPENCG__TELEMETRY__EXPORT_LOGS` on the four services), `infra/grafana/provisioning/datasources/datasources.yaml`, `infra/prometheus/prometheus.yml`. The base compose file and `infra/otel/otel-collector.yaml` are unchanged.
- **Tests and checks:** unit tests in shared-py, pipeline, ingestion, MCP server and admin UI; `scripts/check-dashboards.py` and its test; `tests/smoke/run.sh` and `lib.sh`; the CI `observability` job's image pull and failure evidence.
- **Behaviour change for operators:** `docker compose logs` shows JSON lines instead of text in every stack, the default one included. Uvicorn's text access log is gone; the request line replaces it. The overlay needs about 150 to 300 MB more RAM for Loki.
- **No database, API, MCP tool or policy change.** No model calls, so no token accounting is involved. No new metric families.
- **Rollback:** revert the change. Loki's `loki-data` volume can be deleted with `make down-v`.
