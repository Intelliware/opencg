## 1. Python sanitiser (shared-py)

- [x] 1.1 Add `SanitisingSpanExporter` to `packages/shared-py/src/opencg_shared/otel.py`: drops `url.query`, `url.full`, `url.path`, `http.url`, `http.target` from span, event and link attributes; keeps only `exception.type` and `exception.escaped` on `exception` events; clears status descriptions; delegates `shutdown`/`force_flush` (design D1, D2)
- [x] 1.2 Wrap the OTLP exporter in `setup_otel` with it
- [x] 1.3 Add a `span_text(span)` test helper (name, attributes, events, links, status description) and unit tests in `packages/shared-py/tests/test_observability.py`: marker removed, `http.route`/`exception.type`/status code kept, every other `ReadableSpan` field copied unchanged, and `setup_otel` wraps its exporter (D4)
- [x] 1.4 `uv run pytest packages/shared-py -q`

## 2. Pipeline and ingestion

- [x] 2.1 `services/pipeline/src/opencg_pipeline/providers.py` `_fail_model_span`: set `error.type = type(exc).__name__` and `Status(StatusCode.ERROR)` with no description; stop calling `record_exception` (D3)
- [x] 2.2 `services/pipeline/tests/test_retrieve_observability.py`: wrap the in-memory exporter in the sanitiser; add tests for `GET /graph/concepts?search=<marker>`, `GET /entities/<marker>`, a model call that fails with `<marker>` in its message, and an exception escaping `pipeline.retrieve`
- [x] 2.3 Update `test_retrieve_without_traceparent_starts_new_trace` to assert the root is the `SERVER` span `POST /retrieve` and `pipeline.retrieve` is a descendant of it (D5)
- [x] 2.4 New `services/ingestion/tests/test_trace_redaction.py`: through the ingestion app with a sanitised in-memory exporter, a request with `?q=<marker>` and a route failure carrying `<marker>`; assert the marker is in no span
- [x] 2.5 `uv run pytest services/pipeline services/ingestion -q`

## 3. MCP server

- [x] 3.1 `services/mcp-server/src/telemetry.ts`: add `SanitisingSpanExporter` (same rules, explicit copy of every `ReadableSpan` field) and wrap the OTLP exporter in `initTelemetry`
- [x] 3.2 `withSpan`: set `error.type` (error class name, else `Error`) and `{ code: ERROR }` without a message; drop `recordException` (D3)
- [x] 3.3 `telemetry.test.ts` / `server.test.ts`: sanitiser unit test, `initTelemetry` wiring test, and a tool call whose pipeline answers an error body with `<marker>`: span has `error.type = PipelineRequestError`, no marker anywhere
- [x] 3.4 `pnpm --filter @opencg/mcp-server test` and lint

## 4. Spec, docs and checks

- [x] 4.1 Check `docs/OPERATIONS.md` (and `docs/ARCHITECTURE.md` if it describes span contents) say traces carry the route, not the path, query or error messages; edit per `docs/STYLE.md`
- [x] 4.2 `openspec validate redact-trace-attributes --strict`, `make check-docs`, `make check-roadmap`, `make lint` and `make test`

## 5. Live stack and archive

- [x] 5.1 `make up-d`, then `make smoke` and `make e2e`; with the overlay, `make up-obs && make smoke-obs` (Covered by CI run 49646261738 on `development` at `1956ec0d` (2026-12-15), which includes this change: `static` (`make ci-static`), `stack` (`make smoke`, `make e2e` and `make demo-smoke`, `oidc` mode), `observability` (`make smoke-obs`) and `observability-negative` (`make smoke-obs-negative`) all passed.)
- [ ] 5.2 Against the live stack, call `GET /graph/concepts?search=<marker>` and a failing MCP tool call, then confirm the collector's `debug` log (and Tempo, with the overlay) has no `<marker>`
- [x] 5.3 When shipped: `openspec archive redact-trace-attributes` and delete the item from `ROADMAP.md` in the same PR (Done: archived on 2026-12-15.)

## Disposition at archive (2026-12-15)

| Task | Disposition |
|---|---|
| 5.1 Smoke, e2e and `smoke-obs` | Covered by CI run 49646261738 |
| 5.2 Marker absent from the collector log and Tempo | Carried to roadmap `run-live-stack-checks` |
| 5.3 Archive | Done |
