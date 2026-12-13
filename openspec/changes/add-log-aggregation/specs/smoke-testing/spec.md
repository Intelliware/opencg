## MODIFIED Requirements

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
