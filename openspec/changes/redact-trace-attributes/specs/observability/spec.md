## ADDED Requirements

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

## MODIFIED Requirements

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
