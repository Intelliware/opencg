## Context

Verified on `main` (FastAPI `0.162.2`, OTel Python SDK, OTel JS SDK `2.12.0`):

- **FastAPI request spans.** Neither service calls `FastAPIInstrumentor`. FastAPI's native telemetry (`fastapi/telemetry/_asgi.py`) opens a `SERVER` span per request as soon as `setup_otel` installs the global SDK tracer provider. At span start it sets `url.path = scope["path"]` and, when there is a query string, `url.query` (only `sig`, `X-Amz-Signature` and similar cloud-signature keys become `REDACTED`). At the end it adds `http.route`, `http.response.status_code` and, on failure, `error.type`. Its own spans pass `record_exception=False`, so they hold no exception messages. This applies to the pipeline and the ingestion service, and to any query parameter, whether or not the route declares it.
- **MCP server.** `withSpan` (`telemetry.ts`) calls `span.recordException(err)` and `setStatus({ code: ERROR, message: err.message })`. `instrumentedCallTool` uses it for every `mcp.<tool>` span. `PipelineRequestError`'s message is `pipeline <status>: <response body>`.
- **Python stage spans.** `stage_span` and the direct `start_as_current_span` calls use the SDK defaults `record_exception=True` and `set_status_on_exception=True`, so an exception escaping `pipeline.retrieve`, `pipeline.vector_search`, `pipeline.graph_extract_text` or `ingestion.run` adds an `exception` event (message and traceback) and a status description `"<Type>: <message>"`. `_fail_model_span` (`providers.py`) does the same explicitly. The graphifyy fallback in `pipeline_runner.py` calls `record_exception`; #54 replaces that with `error.type`.
- **#54's approach**, which this change follows: content stays out of telemetry by construction, error type rather than message, and no global OTel logger provider (`setup_otel` never calls `set_logger_provider`, so FastAPI's own exception log records stay off). #54 records that FastAPI's request span is now the root of a direct `/retrieve` trace and leaves the baseline scenario alone; this change corrects it.

## Goals / Non-Goals

**Goals:** no query string, raw path, exception message, traceback or status description leaves any service in a span, whatever code created the span; tests that fail if one does; the root-span scenario matches the code.

**Non-goals:** logs (owned by #54); span attributes that our code sets on purpose (`correlation_id`, `tenant`, `principal`, token counts), which carry no request text; turning off FastAPI's native tracing; the admin UI, which exports no spans.

## Decisions

### D1. Sanitise at the exporter, once per service

A `SanitisingSpanExporter` wraps the real exporter: `opencg_shared.otel.SanitisingSpanExporter(inner)` in Python, `SanitisingSpanExporter` in `telemetry.ts`. `export(spans)` passes the inner exporter a sanitised copy of each span; `shutdown` and `force_flush` delegate. `setup_otel` and `initTelemetry` always wrap the OTLP exporter, so every span from every source (FastAPI, our stages, a future library) goes through it, and so do test exporters wired the same way.

*Why here:* a `SpanProcessor` can't remove attributes (`on_start` has no delete, `on_end` gets a read-only span), and fixing every call site misses spans that libraries create, like FastAPI's. The exporter is the one point every span passes.

*Alternatives:* turning off FastAPI tracing (`telemetry={"tracing": False}`) loses the request span that #54's log lines and trace continuation rely on; a collector `attributes`/`transform` processor leaves the data in the process and protects only deployments that use our collector config.

### D2. What the sanitiser removes

- **Attributes** (on the span, its events and links): `url.query`, `url.full`, `url.path`, `http.url`, `http.target`. The two old names guard against the unused contrib instrumentation ever being switched on. `http.route` stays, so Tempo still shows `GET /graph/concepts`.
- **Exception events** (`name == "exception"`): keep `exception.type` and `exception.escaped`; drop `exception.message`, `exception.stacktrace` and any other attribute.
- **Status:** keep the code; drop the description.

`url.path` goes too, a small widening of the roadmap Scope (which names query strings): paths hold entity IDs and concept names, which #54 already keeps out of the request log line for the same reason. The roadmap item's Scope is updated in this PR.

### D3. Clean at the source as well

`withSpan` sets `error.type` (the error's class name, or `Error`) and `{ code: ERROR }` with no message, and stops calling `recordException`. `_fail_model_span` sets `error.type = type(exc).__name__` and `Status(StatusCode.ERROR)` with no description, and stops calling `record_exception`. These are the two places that write a message deliberately; the SDK's default exception recording on stage spans is left to the sanitiser rather than editing every call site, which collides with four open PRs.

### D4. Tests prove nothing leaks

One helper per language serialises every exported span (name, attributes, events with their attributes, links, status description) to text. Each test puts a unique marker in the request and asserts the marker is absent from that text:

- **Unit (shared-py, TS):** a span with `url.query`, `url.path`, an exception event and a status description containing the marker comes out with none of them, and with `http.route`, `exception.type` and the status code intact.
- **Pipeline:** through the app, `GET /graph/concepts?search=<marker>`, and a `/retrieve` whose provider raises an error whose message carries the marker. The existing `test_retrieve_observability.py` provider wraps its in-memory exporter in the sanitiser.
- **Ingestion:** a request with `?q=<marker>` and a route failure carrying the marker, through the ingestion app.
- **MCP server:** a tool call whose pipeline returns an error body with the marker; the `mcp.<tool>` span has `error.type = PipelineRequestError` and no marker.
- **Wiring:** a test asserts `setup_otel`/`initTelemetry` wrap their exporter in the sanitiser, so a test can't pass while production bypasses it.

### D5. Root-span scenario

The scenario becomes: without a `traceparent`, the trace's root is the pipeline's `SERVER` span `POST /retrieve` and `pipeline.retrieve` is nested under it (via FastAPI's `fastapi.endpoint` span). `test_retrieve_without_traceparent_starts_new_trace` asserts that root's name and kind.

## Risks / Trade-offs

- **Building span copies.** Python's `ReadableSpan` constructor is public but documented as not for direct use; the JS `ReadableSpan` is an interface whose SDK implementation has getters. The copy lists every field explicitly, and the unit tests compare a copy field by field with the original, so an SDK upgrade that adds a field fails a test rather than dropping data silently.
- **Less to debug with in Tempo.** No paths, queries or messages. `http.route`, `error.type`, status codes, `correlation_id` and #54's redacted logs (frames and types) remain. That is the item's intent.
- **Merge order with #54.** Both edit `setup_otel` and `initTelemetry`. The wrap is one expression around the exporter constructor in each, so whichever lands second rebases trivially. If #54 lands first, its graphifyy `error.type` change is already in; if not, the sanitiser still strips that event's message.

## Migration Plan

None: no config, schema or API change. Deploying the new images changes what the collector receives. Rollback is redeploying the previous images.

## Open Questions

1. Is dropping `url.path` (D2) acceptable, or should it be kept for unmatched routes? Default: drop it; `http.route` and the status code identify the request.
2. Should the Python stage spans also stop recording exceptions at the source (`record_exception=False` in `stage_span`)? Default: no, to avoid colliding with the open PRs; the sanitiser covers them. A later tidy-up can do it once those land.
