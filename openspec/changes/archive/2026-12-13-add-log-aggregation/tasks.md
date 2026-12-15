## 0. Roadmap and approval

- [x] 0.1 Set `add-log-aggregation` in `ROADMAP.md` to `proposed` with Owner; `make check-roadmap` and `openspec validate add-log-aggregation --strict` pass
- [x] 0.2 On approval, set it to `in-progress`

## 1. Shared Python logging (D1, D2, D3, D4, D7)

- [x] 1.1 `packages/shared/log-redaction-cases.json`: the redaction cases (bearer tokens, JWTs, `sk-` and `ock_` keys, URL credentials, `name=value` pairs, sensitive field names, nesting depth, strings that must pass unchanged such as `tokens_in=5`)
- [x] 1.2 `opencg_shared/logs.py`: `redact_text`, `redact_fields`, `JsonFormatter`, `ContextFilter`, `correlation_scope`, `configure_logging(service_name)` (root handler on stderr, uvicorn routed, `uvicorn.access` off, `httpx`/`httpcore` at `WARNING`, idempotent)
- [x] 1.3 `OtlpLogHandler` and `setup_otel(..., export_logs=...)`: `LoggerProvider` with the trace resource, `BatchLogRecordProcessor`, `OTLPLogExporter` at `<endpoint>/v1/logs`; skipped when the endpoint is disabled; drops `opentelemetry.*` records. `setup_otel` is idempotent per process (later calls return a tracer and install nothing). `TelemetryCfg.export_logs` (default `false`) and `opencg.yaml`
- [x] 1.4 `request_log_middleware`: runs inside FastAPI's request span; as a fallback, attaches a valid incoming `traceparent` when no span is active; opens the correlation scope from a valid `x-correlation-id`, logs the request line with the route template, `debug` for probes, `error` and re-raise on an unhandled exception
- [x] 1.5 Tests (`packages/shared-py/tests/test_logs.py`): every fixture case; JSON shape and reserved fields; stderr only; trace and span IDs inside a span; correlation from the scope and from the span; no keys outside context; exporter records via an in-memory exporter (body, attributes, trace context, redaction of the traceback); disabled endpoint creates no exporter; `opentelemetry.*` records not exported; a second `setup_otel` call adds no handler or provider; middleware route template, no query string, probe level, invalid header ignored, `traceparent` continued on the request line through FastAPI's request span and through the fallback; the global logger provider left unset

## 2. Pipeline and ingestion (D2, D3, D5, D7)

- [x] 2.1 Pipeline `app.py`: `configure_logging("opencg-pipeline")` at import, `request_log_middleware` replacing `_tag_correlation_id`, `export_logs` passed to `setup_otel`
- [x] 2.2 Ingestion `server.py` and `cli.py`: `configure_logging("opencg-ingestion")` (replacing `logging.basicConfig`), `request_log_middleware` replacing `_tag_correlation_id`, `export_logs` passed to `setup_otel`; each CLI command calls `setup_otel` right after `load_config()`, before the clone; the run ID created before the clone, a correlation scope around every run (server background task and CLI) and an "ingestion run finished" line; `re-extract` gets its own scope and summary line
- [x] 2.3 Document-processing failure lines log the exception type and identifier, not the message: `pipeline_runner.py` (embed, text extractor, graph writer, graphifyy), `chunking.py`, `reextract.py`, `connectors/git.py` (discovery, skips), and the ingestion server's failed-run line (type and repository URL instead of `log.exception`)
- [x] 2.4 Tests: pipeline request line through the app with a `traceparent` (log `trace_id` equals the header's, `pipeline.retrieve` parent unchanged) and without one (a new trace, whose ID the request line carries); a line inside `pipeline.entitle` carries its span and correlation ID; ingestion run lines carry the run ID from the clone to the finished line; a graphifyy failure whose message quotes the document logs only the type and source URI; the CLI keeps stdout for the summary

## 3. TypeScript shared helpers and MCP server (D1, D4, D5, D7, D8)

- [x] 3.1 `packages/shared/src/logging.ts`: `buildLogLine` (with `traceId`, `spanId` and `correlationId` options that `fields` can't overwrite), `redactLogText`, `redactLogFields`, the level type; exported from the package index
- [x] 3.2 MCP server dependencies `@opentelemetry/api-logs`, `@opentelemetry/sdk-logs`, `@opentelemetry/exporter-logs-otlp-http` at `0.223.0` (peers of the pinned api `1.9.1` and SDK `2.12.0`); `pnpm-lock.yaml` updated
- [x] 3.3 `src/logger.ts` (stderr line with the active span's IDs, plus an OTel logs record); `telemetry.ts` installs and flushes the `LoggerProvider` when `OPENCG__TELEMETRY__EXPORT_LOGS` is true and the endpoint is enabled
- [x] 3.4 Tool-call line in `instrumentedCallTool` (inside the span); `index.ts` start-up lines through the logger
- [x] 3.5 Tests: every fixture case; line shape and reserved fields; nothing on stdout; tool-call line for `ok`, `rejected` and `error` with trace and correlation IDs and no arguments; export on and off (in-memory log exporter), disabled endpoint

## 4. Admin UI (D3, D4, D5, D8)

- [x] 4.1 Dependencies `@opentelemetry/api` `1.9.1`, `@opentelemetry/resources` `2.12.0`, and `@opentelemetry/api-logs`, `@opentelemetry/sdk-logs`, `@opentelemetry/exporter-logs-otlp-http` `0.223.0` (the MCP server's versions); lockfile updated
- [x] 4.2 `src/lib/log.ts`; `instrumentation-node.ts` installs the `LoggerProvider` when export is on and logs "admin UI started"; the existing `console.*` calls move to the logger
- [x] 4.3 `pipelineFetch`: mint `x-correlation-id` and a sampled `traceparent`, log the "pipeline call" line (`status` when a response arrives; `error` on a failed fetch), never the path. `getReadyz` is unchanged
- [x] 4.4 Tests: headers sent and valid; line carries both IDs, action, status and duration and no path; failed fetch logs `error` and re-throws; logger redaction and line shape

## 5. Overlay, collector, Loki and Grafana (D4, D6, D10)

- [x] 5.1 `infra/loki/loki.yaml` (single binary, filesystem, TSDB `v13`, `limits_config.retention_period: 72h` with compactor `retention_enabled` and `delete_request_store: filesystem`, reporting off)
- [x] 5.2 `infra/otel/otel-collector.loki.yaml` (`otlphttp/loki` and only the `service.pipelines.logs` key, so the traces pipeline of the Tempo file is not replaced); the overlay's collector `command` and healthcheck load all three configs
- [x] 5.3 Overlay: `loki` service at `grafana/loki:3.7.11`, loopback `${OPENCG__LOKI__HOST_PORT:-3100}`, `loki-data` volume, Grafana depends on it; `OPENCG__TELEMETRY__EXPORT_LOGS: "true"` on the pipeline, ingestion, MCP server and admin UI
- [x] 5.4 Grafana datasources: `opencg-loki` with the `trace_id` derived field (label matcher) to Tempo; Tempo `tracesToLogsV2`; `customQuery: true`, `filterByTraceID: false`, `filterBySpanID: false`; Grafana variables escaped as `$${...}`. Prometheus job `loki`
- [x] 5.5 `scripts/check-dashboards.py` accepts `opencg-loki`; its test
- [x] 5.6 Offline validation: `otelcol-contrib validate` on the three merged collector configs and `loki -verify-config` on `loki.yaml`, each with a one-off `docker run --rm` of the pinned image (no compose); `make check-dashboards` (promtool on `prometheus.yml`)

## 6. Smoke and CI (D9)

- [x] 6.1 `tests/smoke/lib.sh`: Loki query helpers; `tests/smoke/run.sh`: `LOKI_URL` and `loki` in the overlay `up` list; Loki ready, the call's lines from the MCP server and pipeline with the Tempo trace ID, every service present (admin UI since its container started), no query text or bearer token in lines, labels or metadata, `loki` in the Prometheus targets check; Loki `query_range` with `limit=5000`, failing on a full page; admin UI check skipped visibly when its container started more than 72 h ago; Grafana Loki datasource and derived field with the literal `${__value.raw}`, Tempo link with `customQuery` true, `filterByTraceID` false and the literal `${__trace.traceId}`
- [x] 6.2 CI `observability` job: pull `loki`; Loki readiness in the failure evidence
- [x] 6.3 `bash -n` and `shellcheck` (if installed) on the smoke scripts; `SMOKE_DRY_RUN=1` still works (shellcheck was not installed on the build machine; the new Loki and Grafana helpers were exercised against fake responses)

## 7. Documentation

- [x] 7.1 `docs/OPERATIONS.md` Observability: opt-in callout with Loki, log format and fields without the overlay, the overlay table (Loki, collector change), ports (Loki 3100), finding the logs of a trace, what logs never contain, retention and RAM, "no logs in Loki" troubleshooting
- [x] 7.2 README "Status and roadmap" line; `CONTRIBUTING.md` smoke table; `.env.example` (Loki port, RAM, the export switch set by the overlay); `make help` and Makefile comments
- [x] 7.3 `CHANGELOG.md` (Added: structured logs, Loki; Changed: JSON logs on stderr in every stack, uvicorn access log replaced)
- [x] 7.4 The four agent guides: stack table (Loki `3.7.11` in the overlay), a logging convention (shared loggers, no content, the redactor), `infra/loki/` in "Where stuff lives"; `make check-agent-guides`
- [x] 7.5 `make check-docs`

## 8. Offline checks

- [x] 8.1 `make lint typecheck`
- [x] 8.2 `make test-shared test-pipeline test-ingestion test-mcp test-ui test-scripts`
- [x] 8.3 `make check-agent-guides check-docs check-dashboards check-roadmap check-bench-workflows`
- [x] 8.4 `make secrets-scan` (if offline); `openspec validate add-log-aggregation --strict` (gitleaks scanned 0 commits from the build worktree, whose `.git` is a file the container can't follow; the diff's secret-pattern greps were run instead. Owner: run `make secrets-scan` from the main checkout)

## 9. Live stack (owner)

- [ ] 9.1 `make up-obs`, then `make smoke-obs`: every observability pass line, including the Loki, redaction and Grafana Loki checks
- [x] 9.2 `make smoke` and `make e2e` on the default stack: unchanged results, no Loki container, no `logs` pipeline in the collector (Done: covered by the combined `development` stack, which includes this change. `make smoke` and `make e2e` passed in `oidc` and `none` modes (`add-mcp-connect-page` task 4.3, 2026-12-13), and smoke, e2e and smoke again passed after `make down-v` (`fix-legal-fixture-prune` task 3.3, 2026-12-12). The default compose file defines no Loki service and the default collector config has no `logs` pipeline.)
- [ ] 9.3 In Grafana (http://localhost:3030), open the trace of an MCP call, follow "Logs for this span", and from a Loki line follow the trace link
- [ ] 9.4 `make ingest-git REPO=<repo>` with the overlay: the CLI run's lines are in Loki under its run ID
- [ ] 9.5 Measure Loki's resident memory after `make smoke-obs` and correct the RAM figures in the docs if they differ
- [ ] 9.6 The CI `observability` job passes on the pull request

## 10. Archive

- [x] 10.1 `openspec archive add-log-aggregation` and delete its `ROADMAP.md` item in the same pull request (Done: archived on 2026-12-13.)

## Disposition at archive (2026-12-13)

| Task | Disposition |
|---|---|
| 9.1 `make up-obs` and `make smoke-obs` | Carried to roadmap `run-live-stack-checks` |
| 9.2 Default stack unchanged | Covered by the combined `development` stack runs (smoke and e2e, both auth modes); no Loki service or `logs` pipeline in the default config |
| 9.3 Trace-to-logs links in Grafana | Carried to roadmap `run-live-stack-checks` |
| 9.4 CLI run's lines in Loki | Carried to roadmap `run-live-stack-checks` |
| 9.5 Loki memory figure in the docs | Carried to roadmap `run-live-stack-checks` |
| 9.6 CI `observability` job | Carried to roadmap `run-live-stack-checks`: `stack` and `observability` are skipped on pull requests into `development` |
| 10.1 Archive | Done |
