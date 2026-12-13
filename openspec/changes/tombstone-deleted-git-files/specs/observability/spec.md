## MODIFIED Requirements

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
