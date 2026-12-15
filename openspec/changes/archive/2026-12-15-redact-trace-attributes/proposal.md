Roadmap item: [`redact-trace-attributes`](../../../ROADMAP.md#redact-trace-attributes)

## Why

Roadmap item `redact-trace-attributes` (Next band, size S), from the code review of `add-log-aggregation` (PR #54). It is pulled ahead of the Now band because it closes a live request-content and error-body leak on every trace export and is a small, self-contained fix. Traces leave every service through the OTLP exporter to the collector's `debug` log and, in the observability overlay, to Tempo. Two kinds of request content reach them today:

- **Request URLs.** FastAPI `0.162` traces every request natively once a global tracer provider exists. Its `SERVER` span records `url.path` (the raw path) and `url.query` (the query string, with only a fixed list of cloud-signature parameters masked). So `GET /graph/concepts?search=<text>` puts the search text in Tempo, and paths such as `/entities/{entity_id}` put entity IDs and concept names there. The roadmap item says `http.url`/`http.target`; those are the old contrib instrumentation's names, which openCG doesn't use (`opentelemetry-instrumentation-fastapi` is a declared but unused dependency). The leak is real under the new names.
- **Error messages.** The MCP server's `withSpan` calls `recordException(err)` and sets the span status message to `err.message`. A `PipelineRequestError` message is `pipeline <status>: <response body>`, so pipeline error bodies reach the `mcp.<tool>` span. The Python services do the same: `start_as_current_span` records every escaping exception (message and traceback) by default, and `_fail_model_span` and the graphifyy fallback call `record_exception` and put `str(exc)` in the status.

The baseline scenario "Direct pipeline call without a trace context" also says `pipeline.retrieve` is the root span. It has been FastAPI's request span since FastAPI gained native tracing.

## What Changes

- Each service's trace export goes through one **trace sanitiser** that wraps the span exporter (Python `opencg_shared.otel`, TypeScript `services/mcp-server/src/telemetry.ts`). Before export it drops `url.query`, `url.full`, `url.path`, `http.url` and `http.target` (`http.route` keeps the route template), strips `exception.message` and `exception.stacktrace` from exception events (keeping `exception.type`), and clears every span status description (keeping the code).
- At the source, the MCP server's `withSpan` and the pipeline's `_fail_model_span` set `error.type` and an `ERROR` status with no description instead of recording the message, so in-process span data is clean too and the error type survives sanitising.
- Tests in the pipeline, ingestion and MCP server put a marker in a query string, a path and an error body, export through the same chain the service installs, and fail if the marker appears anywhere in an exported span.
- The observability spec's root-span scenario names FastAPI's request span (`POST /retrieve`) as the root, with `pipeline.retrieve` nested under it.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `observability`: adds "Request spans carry no query string or raw path" and "Spans carry no error-message text"; modifies "One connected trace per MCP tool call" (the root-span scenario).

## Impact

- **Code:** `packages/shared-py/src/opencg_shared/otel.py` (sanitising exporter wired in `setup_otel`), `services/pipeline/src/opencg_pipeline/providers.py` (`_fail_model_span`), `services/mcp-server/src/telemetry.ts` (sanitising exporter, `withSpan`). The graphifyy fallback in `services/ingestion/src/opencg_ingestion/pipeline_runner.py` is already fixed by #54; the sanitiser covers it either way.
- **Tests:** `packages/shared-py/tests/test_observability.py`, `services/pipeline/tests/test_retrieve_observability.py`, a new ingestion test, `services/mcp-server/src/telemetry.test.ts`.
- **Operators:** Tempo loses the request path, query and exception messages. Debugging uses `http.route`, `error.type`, the status code and the redacted logs, which keep frames and types (#54).
- **No new dependencies, config or migrations.** Logs are untouched; this change never sets a global OTel logger provider.
- **Overlap:** #54 (`add-log-aggregation`), #45 (`add-provider-adapters`), #58 (`fix-chat-fallback-model`) and #44 (`upgrade-graphifyy`) edit the same files. The sanitiser sits at the exporter so it needs only small, rebase-friendly edits there (see design).
