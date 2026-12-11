## 0. Approval

- [ ] 0.1 Blind proposal review passes; record approval in proposal.md and set the `ROADMAP.md` item to `in-progress`

## 1. Schema, config and shared pieces

- [ ] 1.1 `infra/postgres/init/105_document_links.sql`: `opencg.document_link`, `document_link_target_ix`, `entity_doc_id_ix`, and the `graph_audit_log.target_kind` check widened to `concept, edge, vocab, kind, link, document_link`; idempotent (D3)
- [ ] 1.2 Note in the script and the PR that #27's `100_ontology.sql` must keep `document_link` in its check if it merges after this change (D3, Risks)
- [ ] 1.3 `storage/schema.py REQUIRED` gains `document_link`; unit test that `/readyz` names `105_document_links.sql` (D3)
- [ ] 1.4 Shared config: `graph.document_links` (`enabled`, `markdown_links`, `front_matter_keys`) with the loader's key and value checks; tests for the defaults, env overrides and each rejected key and value (D11)
- [ ] 1.5 Shared metrics: `opencg_document_link_writes_total{outcome}` and `opencg_document_links_changed_total{change}` (counters); tests (D4)
- [ ] 1.6 Wire types for the lookup response in `packages/shared-py` and `packages/shared` (D7)

## 2. Ingestion: `doc_id` and link parsing

- [ ] 2.1 `connectors/git.py`: `_front_matter_fields` (the #43 helper) and `doc_id` in Markdown documents' metadata, with #43's validation; tests for valid, padded, null, list, overlong, absent and non-Markdown cases (D10)
- [ ] 2.2 `opencg_ingestion/document_links.py` `declared_links(text, source_uri, cfg)`: front-matter keys and Markdown links per D2; tests for every skip rule, the caps, self-links, duplicates, fenced code, front matter, percent-decoding and resolution outside the root

## 3. Ingestion: the writer

- [ ] 3.1 `write_document_links`: lock, diff, insert, delete and one audit row per change in one transaction; `link_id` by `uuid5`; tests with the fake `_Pool`/`_Conn` for a first import, an unchanged re-ingest (no writes), an add-and-withdraw re-ingest and an empty set (D4)
- [ ] 3.2 `pipeline_runner.py`: call it for every Markdown document after the document row, gated by `graph.document_links.enabled`, independent of extraction; a failure logs, counts and continues; tests for extraction off, switch off, non-Markdown and failure (D4)

## 4. Pipeline: resolution, visibility and lookup

- [ ] 4.1 `storage/document_links.py`: `load_document_links` (outgoing and incoming, live documents only, the repository rule, no self-links) and the document reference queries (by entity ID or chunk ID, by `source_uri`, by `doc_id`) and document-concept query; tests of the SQL and arguments, including the ambiguity rule (D5, D7, D9)
- [ ] 4.2 `graph/document_links.py visible_links`: pure; tests for each endpoint hidden and both visible (D6)
- [ ] 4.3 `graph/entitlement.py`: `entity_ids` keyword argument (loaded and added to the one decision), `GraphView.entity_entitled`, and `graph.lookup` in `GRAPH_TOOLS`, with #27's names; tests that the extra entities join the single OPA call (D7)
- [ ] 4.4 `graph/lookup_routes.py` `GET /graph/lookup`, registered in `app.py`, with `("GET", "/graph/lookup"): "graph.read"` in `ROUTE_ACTIONS`; `opencg_stage_latency_seconds{stage="graph_lookup"}` (D7, D13)
- [ ] 4.5 Route tests: name to concept with exact match first; entity, chunk, URI-with-fragment and `doc_id` references; a hidden document and a hidden concept look missing (equal responses); a link to a hidden document is absent; one OPA call per request; `400` for empty and overlong `q`; generic `503`; caps applied after entitlement (D6, D7)

## 5. MCP server

- [ ] 5.1 `opencg/lookup_graph` in `tools.ts`, `pipeline-client.ts` (`lookup`) and `config.ts` (`OPENCG__MCP__GRAPH_LOOKUP`, default on); the listed tools follow the switch (D8)
- [ ] 5.2 Tests: forwarding with the caller's token, argument validation, `unknown_tool` and a five-tool list when off, six tools on both transports when on (D8)

## 6. Smoke and docs

- [ ] 6.1 Smoke fixture: an internal Markdown document whose front matter `refers_to` a confidential fixture document, and a relative Markdown link between two internal ones; smoke checks that a reader sees the internal link and not the confidential one, a domain persona sees both, and a lookup of the confidential `id` as the reader returns empty lists (D12)
- [ ] 6.2 Smoke check that `graph_audit_log` holds `document_link` rows after the fixture ingest and that the table rejects `UPDATE` and `DELETE` on them (D4)
- [ ] 6.3 `docs/API.md` (`GET /graph/lookup`), `docs/MCP.md` (`lookup_graph`), `docs/ARCHITECTURE.md` (document links), `docs/OPERATIONS.md` (the migration, re-ingest, the switches, the metrics), `README.md` (the MCP tool list), `CHANGELOG.md`; `make check-docs`

## 7. Checks and live verification

- [ ] 7.1 Offline: `make lint typecheck test-pipeline test-ingestion test-mcp test-shared opa-test check-agent-guides check-docs check-dashboards check-roadmap`, and `openspec validate add-document-links --strict`
- [ ] 7.2 Live stack (owner): `make db-apply SQL=105_document_links.sql`, then `make smoke && make e2e` in `oidc` mode
- [ ] 7.3 Corpus (owner): re-seed with `make demo-seed CORPUS=juniper-bay@<version>`, then confirm as `demo-reader` that no lookup of an internal document that `refers_to` a confidential one lists that link (D12)
- [ ] 7.4 Benchmark (owner, paid): `make bench-target ARM=A4-document-links TARGET=entitled_calculation_accuracy`, `make bench ARMS=A4-document-links SLICE=eval`, `make bench-report RUN=<run-id> BASELINE=<reference-run-id> KEEP=A4-document-links`; if not kept, default `OPENCG__MCP__GRAPH_LOOKUP` to `false` in config, design and spec before archiving (D12)

## 8. Archive

- [ ] 8.1 `openspec archive add-document-links` and delete the item from `ROADMAP.md` in the same pull request
