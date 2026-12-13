## 0. Approval

- [x] 0.1 Blind proposal review passes; record approval in proposal.md under the owner's 2026-12-08 instruction (the owner's merge is the final approval, design open question 3) and set the `ROADMAP.md` item to `in-progress`

## 1. Schema, config and shared pieces

- [x] 1.1 `infra/postgres/init/105_document_links.sql`: `opencg.document_link` (with `source_content_hash`), `document_link_target_ix`, `entity_doc_id_ix`, and the `graph_audit_log.target_kind` check widened to `concept, edge, vocab, kind, link, document_link` in one transaction; idempotent (D3)
- [ ] 1.2 Migration order with #27 (D3, Risks): note in the script and the PR that the change merging second must make its script keep the union; when this branch is rebased onto #27, fix whichever script lacks it and verify on a scratch database: `100_` then `105_`, re-applying each, with `document_link` audit rows present (owner or rebase step; not on the shared stack)
- [x] 1.3 `storage/schema.py REQUIRED` gains `document_link`; unit test that `/readyz` names `105_document_links.sql` (D3)
- [x] 1.4 Shared config: `graph.document_links` (`enabled`, `markdown_links`, `front_matter_keys`) with the loader's key and value checks, and the block in `opencg.yaml`; tests for the defaults, env overrides and each rejected key and value (D11)
- [x] 1.5 Shared metrics: `opencg_document_link_writes_total{outcome}` and `opencg_document_links_changed_total{change}` (counters); tests (D4)
- [x] 1.6 Wire types for the lookup response, and `GraphAuditRow.target_kind` widened, in `packages/shared-py` and `packages/shared` (D3, D7)

## 2. Ingestion: `doc_id` and link parsing

- [x] 2.1 `connectors/git.py`: `_front_matter_fields` (the #43 helper) and `doc_id` in Markdown documents' metadata, with #43's validation plus the control-character rule; tests for valid, padded, null, list, NUL, overlong, absent and non-Markdown cases (D10)
- [x] 2.2 `opencg_ingestion/document_links.py` `declared_links(text, source_uri, cfg)`: front-matter keys and Markdown links per D2; tests for every skip rule (including control characters), the caps, self-links, duplicates, fenced code, front matter, percent-decoding, link titles, encoded NUL, the 2,000-character cap and resolution outside the root

## 3. Ingestion: the writer

- [x] 3.1 `write_document_links`: lock, content-hash check, diff, insert, delete, rebind and one audit row per change (with the correlation ID, counted by `record_audit_write`) in one transaction; `link_id` by `uuid5`; tests with the fake `_Pool`/`_Conn` for a first import, an unchanged re-ingest (no writes), edited text with the same links (rebind, no audit), an add-and-withdraw re-ingest, an empty set and a stale run (no writes, `outcome="stale"`) (D4)
- [x] 3.2 `pipeline_runner.py`: call it for every Markdown document after the document row, gated by `graph.document_links.enabled`, independent of extraction; a failure logs, counts and continues; tests for extraction off, switch off, non-Markdown and failure (D4)

## 4. Pipeline: resolution, visibility and lookup

- [x] 4.1 `storage/document_links.py`: `load_document_links` (outgoing and incoming, current links from live documents only, the exactly-one-holder rule, no self-links, per-document windows by `ROW_NUMBER`), the document reference queries (entity or chunk ID with the chunk revision check, `source_uri`, and always `doc_id`), the document-concept query (the document itself or its live chunks at its revision, bound sources, no tombstoned concepts, ordered window) and the alias-aware concept candidate query with escaped `ILIKE`, all in one `REPEATABLE READ` read-only transaction; tests of the SQL and arguments, including duplicates, cross-repository links, stale links, stale chunks, tombstones and concepts deduplicated per document (D4, D5, D7, D9)
- [x] 4.2 `graph/document_links.py visible_links(links, entitled)`: pure, with an entity predicate; tests for each endpoint hidden and both visible (D6)
- [x] 4.3 `graph/entitlement.py`: `entity_rows` and `conn` keyword arguments (rows added to the one decision as given; `conn` passed to `GraphStore.load_entitlement_inputs`, which gains an optional `conn`), `GraphView.entity_entitled` (#27's name), and `graph.lookup` in `GRAPH_TOOLS`; tests that the extra rows join the single OPA call and that every read uses the one connection (D7)
- [x] 4.4 `graph/lookup_routes.py` `GET /graph/lookup`, registered in `app.py`, with `("GET", "/graph/lookup"): "graph.read"` in `ROUTE_ACTIONS`; a `pipeline.graph_lookup` span and `opencg_stage_latency_seconds{stage="graph_lookup"}`; the fake graph store in the tests gains what the route reads (D7, D13)
- [x] 4.5 Route tests: name and alias-only matches with exact match first, and a hidden alias not matching; entity, chunk, URI-with-fragment, `doc_id`, and UUID-shaped `doc_id` references; hidden and stale chunk IDs, a hidden document and a hidden concept look missing (equal responses); a link to or from a hidden document is absent; response document fields come from the rows OPA decided on; one OPA call per request; `400` for empty, overlong and control-character `q` and for `limit` 0 and 51; generic `503`; caps applied after entitlement within windows (D6, D7)

## 5. MCP server

- [x] 5.1 `opencg/lookup_graph` in `tools.ts` (a config-derived tool list used for listing, dispatch and `toolLabel`), `server.ts` (`tools/list` from that list), `pipeline-client.ts` (`lookup`) and `config.ts` (`OPENCG__MCP__GRAPH_LOOKUP`, default on, strict parsing); pass it through `infra/compose/docker-compose.yml` and document it in `.env.example` (D8)
- [x] 5.2 Tests: forwarding with the caller's token, argument validation (empty, 501 characters, control characters, bad `limit`), an invalid switch value refused at start, a disabled lookup labelled `unknown` in metrics, a disabled lookup handled exactly as an unknown tool name with a five-tool list, and six tools listed over both stdio and `/mcp` when on, checking the serialised results (D8)

## 6. Smoke and docs

- [x] 6.1 Smoke fixture: an internal Markdown document whose front matter `refers_to` a confidential fixture document, and a relative Markdown link between two internal ones; smoke checks that a reader sees the internal link and not the confidential one, a domain persona sees both, and a lookup of the confidential `id` as the reader returns empty lists (D12)
- [x] 6.2 Smoke check that `graph_audit_log` holds `document_link` rows after the fixture ingest and that the table rejects `UPDATE` and `DELETE` on them (D4)
- [x] 6.3 Benchmark leak scoring: `bench/src/opencg_bench/leaks.py` reads `lookup_graph` results, turning each named document and link endpoint into a context item with its document ID and repository-implied classification (corpus and pack URIs), keeping the whole result as a term-matched corpus item; `SCORER_VERSION` to `2.7` with its note; tests for a corpus endpoint, a pack endpoint and a result that leaks only a confidential document's URI and title (D12)
- [x] 6.4 `docs/API.md` (`GET /graph/lookup`), `docs/MCP.md` (`lookup_graph`), `docs/ARCHITECTURE.md` (document links), `docs/OPERATIONS.md` (the migration and numeric script order, both services' `/readyz`, re-ingest, the switches, the metrics), `README.md` (the MCP tool list), `CHANGELOG.md`; `make check-docs`

## 7. Checks and live verification

- [x] 7.1 Offline: `make ci-static` (lint, typecheck, every unit suite including `test-bench` and `test-scripts`, `opa-test`, Storybook, the `check-*` targets, `openspec-validate`, `secrets-scan`), and `openspec validate add-document-links --strict` (run target by target; gitleaks scans 0 commits from a git worktree, so the diff was also checked with the pull request's secret grep)
- [ ] 7.2 Live stack (owner): `make db-apply SQL=105_document_links.sql`, then `make smoke && make e2e` in `oidc` mode
- [ ] 7.3 Corpus (owner): re-seed with `make demo-seed CORPUS=juniper-bay@<version>`, then confirm as `demo-reader` that no lookup of an internal document that `refers_to` a confidential one lists that link (D12)
- [ ] 7.4 Benchmark (owner, paid), only once `bench/scorecards/LEDGER.md` names a current reference row on the same corpus version, re-scored on scorer `2.7`, and the candidate stack lists `opencg/lookup_graph`: `make bench-target ARM=A4-document-links TARGET=entitled_calculation_accuracy`, `make bench ARMS=A4-document-links SLICE=eval`, `make bench-report RUN=<run-id> BASELINE=<reference-run-id> KEEP=A4-document-links`. Unless the ledger records "kept", default `OPENCG__MCP__GRAPH_LOOKUP` to `false` in config, design and spec before archiving (D12)

## 8. Archive

- [ ] 8.1 `openspec archive add-document-links` and delete the item from `ROADMAP.md` in the same pull request; if `add-graph-entitlement` was archived first, add a MODIFIED delta adding `graph.lookup` to its "Graph entitlement decisions" tool list before archiving (D7)
