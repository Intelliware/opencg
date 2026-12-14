## MODIFIED Requirements

### Requirement: Re-extract CLI subcommand

The `opencg-ingest` CLI SHALL gain a `re-extract` subcommand that walks every chunk in the catalog (filtered optionally by `--source` and `--since`) and runs `extract_for_chunk` against each. The subcommand SHALL be idempotent: it MUST skip a chunk only when `opencg.entity_graph_state` holds a record for the chunk's current `content_hash` and `classification` with the current or a newer extractor version. A `--force` option MUST re-extract every selected chunk regardless. It SHALL respect the same `extraction.timeout_seconds` and best-effort error handling as the connector hook.

#### Scenario: Re-extract uses latest version filtering

- **WHEN** the operator runs `opencg-ingest re-extract --source git` and the configured `extractor_version` is `v2`
- **THEN** chunks with an `entity_graph_state` record at `v2` for their current content and classification are skipped
- **AND** chunks with no record, an older version, or a record for other content or classification are re-extracted

#### Scenario: Legacy chunks without edges are re-extracted

- **WHEN** a chunk extracted before graph extraction records existed yielded concepts but no edges
- **THEN** a plain `re-extract` processes it

#### Scenario: Forced re-extract

- **WHEN** the operator runs `opencg-ingest re-extract --force`
- **THEN** every selected chunk is re-extracted, including chunks with a current record

#### Scenario: Re-extract is best-effort

- **WHEN** the chat model fails on a single chunk during re-extract
- **THEN** the CLI continues with the next chunk
- **AND** logs a summary at the end with succeeded / failed / skipped counts
