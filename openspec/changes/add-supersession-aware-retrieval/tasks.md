## 0. Roadmap and approval

- [x] 0.1 Set `add-supersession-aware-retrieval` in `ROADMAP.md` to `proposed`, and edit its Scope, Capabilities and Depends on: declared front-matter links, not extracted graph edges; `retrieval-pipeline, ingestion, mcp-server`; `improve-retrieval-basics` (proposal, Deviations)
- [x] 0.2 Blind proposal review; address every finding (three rounds; both reviewers approved round 3)
- [x] 0.3 Record approval: set the item to `in-progress` and add the approval line to `proposal.md`

## 1. Configuration and wire types (D6, D7, D9)

- [x] 1.1 `opencg_shared/config.py` and `opencg.yaml`: `retrieval.supersession.enabled` (default `true`). Tests for the default and `OPENCG__RETRIEVAL__SUPERSESSION__ENABLED=false`
- [x] 1.2 `opencg_shared/types.py`: `RetrievalRequest.include_superseded` (strict boolean, default `false`); `FragmentVersion`; `ContextFragment.version`, dropped from the JSON when unset by a wrap serializer (D6). Tests that an unversioned fragment serialises without a `version` key, through `model_dump` and a FastAPI response model, and a versioned one with it
- [x] 1.3 `packages/shared/src/index.ts`: the same fields on `RetrievalRequest` and `ContextFragment`
- [x] 1.4 `opencg_shared/metrics.py`: `opencg_retrieval_superseded_total{tenant,action}` and its recorder. Test

## 2. Ingestion (D2)

- [x] 2.1 `connectors/git.py`: read the front matter for the title and the version keys (`doc_id`, `supersedes`, `superseded_by`, `version`, `effective`), with the D2 limits. Tests: each key, a scalar `superseded_by`, lists, stripped whitespace, YAML nulls, invalid shapes and lengths, a list with one bad item, an empty list, invalid YAML, no front matter, non-Markdown files, the switches don't matter, and chunks inheriting the keys through the runner

## 3. Lookup query and index (D3, D8)

- [x] 3.1 `infra/postgres/init/095_supersession_index.sql`: the partial GIN index, `IF NOT EXISTS`
- [x] 3.2 `CatalogStore.supersession_links`: the documents statement and the links statement, as D8. Fake-connection tests (the `_Pool`/`_Conn` pattern) for the SQL shape and arguments, no query for no candidates, and the links statement skipped when no document has a `doc_id` or `superseded_by`
- [x] 3.3 Run both statements and the index script (twice) against a scratch Postgres 16 with Apache AGE, outside the shared stack, covering every D3 rule and the plan's use of the index. Record the result here. **Done 2026-12-10** on an embedded Postgres 16.2 (`pgserver`, a throwaway data directory; `opencg.entity` from `020_catalog.sql`), through `CatalogStore.supersession_links` itself: the index script applied twice without error; links found for `superseded_by` on the old version, `supersedes` on the new one, and a chain (`v1` to `v2`, `v2` to `v3`); none for a missing or tombstoned replacement, another repository, another classification, another tenant, mutual claims, a scalar (non-list) `superseded_by`, URIs without an authority, or schemeless paths that share a third part; a chunk resolves to its document. With sequential scans off, both branches of the links statement use `entity_document_metadata_ix`. The same cases are committed as `services/pipeline/tests/test_supersession_postgres.py`, which runs when `OPENCG_TEST_POSTGRES_URL` names a scratch database (in one transaction, always rolled back) and is skipped otherwise; it fails if the classification predicate is removed

## 4. Supersession stage (D3–D6, D9)

- [x] 4.1 `stages/supersession.py`: resolve links into superseded documents and `version` objects; order (current first, default mode only); exclude after entitle, replacing `beyond_top_k` entries for superseded candidates and leaving denials alone; history mode (fused order for the `top_k` cut, then current first; design D5, implementation deviation). Unit tests for each rule, chains, mutual claims and a missing replacement
- [x] 4.2 `app.py`: run the stage when the switch is on; pass the ordered list to entitle; exclude before assemble; merge the decisions; `version` on fragments; `retriever_versions.supersession` on every audit row, error rows included; the stage span, `superseded_excluded` on the request span, stage latency, usage entry, and the counter after entitle succeeds. Tests through `/retrieve` with fakes: the old version left out and backfilled with one OPA call over every candidate, the audit row's `candidate_ids` in fused order, superseded overflow recorded as `superseded`, history ordering, `demoted` counting only allowed candidates, a non-boolean `include_superseded` (422), the `version` key, a denied superseded candidate, switch off (no lookup, no `version`), lookup failure (500), policy unavailable (no counter change, and the error row records the mode), and the audit decisions
- [x] 4.3 Update the existing `/retrieve` test fakes for the new catalogue method

## 5. MCP server (D7)

- [x] 5.1 `tools.ts`: declare `include_superseded`, validate it, forward it only when set. Tests: forwarded, absent, rejected, and `version` objects passed through to the text content

## 6. Smoke, docs and changelog

- [x] 6.1 `tests/smoke/run.sh`: ingest a run-unique two-version fixture; default mode returns no superseded fragment and a `current` `version`; `include_superseded` returns the old version after the new one, marked `superseded`; the audit row records the `superseded` drop. Written and syntax-checked (`bash -n`); it runs with `make smoke` (task 8.2)
- [x] 6.2 `docs/MCP.md` (the argument and the `version` object), `docs/API.md` (`/retrieve`), `docs/ARCHITECTURE.md` (the stage, the index script, the metadata keys, the business rule), `docs/OPERATIONS.md` (the switch, the index, re-ingest, the counter). `make check-docs`
- [x] 6.3 `CHANGELOG.md` entry

## 7. Offline checks

- [x] 7.1 `make lint typecheck test-shared test-pipeline test-ingestion test-mcp test-bench opa-test check-agent-guides check-docs check-dashboards check-roadmap check-bench-workflows secrets-scan` and `openspec validate add-supersession-aware-retrieval --strict`. All pass (shared 101, pipeline 190 and 1 skipped, ingestion 166, MCP 101, scripts 410, bench 780, OPA 39/39). `secrets-scan` runs but sees 0 commits from a worktree, whose `.git` lies outside the mounted directory; the diff was checked for secrets by pattern instead
- [x] 7.2 Blind code review; address every finding (two rounds; both reviewers approved round 2)

## 8. Live stack (owner)

- [ ] 8.1 Apply the index to the live volume: `make db-apply SQL=095_supersession_index.sql`; build the images, `docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev build postgres pipeline ingestion mcp-server`, then `make up-d` (or `make demo-up` on the demo stack)
- [ ] 8.2 `make smoke` and `make e2e` pass

## 9. Measure (D10; owner, paid gemma4:31b run)

- [ ] 9.1 Wait for `add-benchmark-harness` to publish corpus v1.1.0 (its task 6.3) and its reference row in `bench/scorecards/LEDGER.md`
- [ ] 9.2 Re-seed with this build: `make demo-up`, then `make demo-seed CORPUS=juniper-bay@1.1.0` (re-ingest updates metadata in place); confirm a superseded document's metadata has `superseded_by`, and that `make demo-corpus-smoke CORPUS=juniper-bay@1.1.0` reports no leaks
- [ ] 9.3 Optional development-slice look: `make bench ARMS=A4-supersession MODELS=gemma SLICE=dev RUNS=1`; stop if supersession accuracy or leaks clearly get worse
- [ ] 9.4 Evaluation-set keep decision: `make bench ARMS=A4-supersession SLICE=eval`, then `make bench-report RUN=<run-id> BASELINE=<reference-run-id> KEEP=A4-supersession`. Compare against the reference row: entitled accuracy (the keep target), `supersession` accuracy by kind, the entitled `stale` and `mixed` shares, leaks, reader withholding and abstention. Record the ledger entry; the pull request states kept or not kept
- [ ] 9.5 If not kept, before archiving: set the default of `retrieval.supersession.enabled` to `false` in `opencg.yaml`, the config model, `design.md` and the spec, and bring the scorecard to the owner

## 10. Archive

- [ ] 10.1 Reconcile the entitlement wording with `improve-retrieval-basics` (design, Risks): if it was archived first, rewrite this change's wording as a MODIFIED "Entitlement enforcement at assembly" (the cut follows the supersession order; superseded overflow is `superseded`, not `beyond_top_k`) and validate; if this change is archived first, note in that change's pull request that its MODIFIED requirement must say the same
- [ ] 10.2 `openspec archive add-supersession-aware-retrieval` and delete its `ROADMAP.md` item in the same pull request
