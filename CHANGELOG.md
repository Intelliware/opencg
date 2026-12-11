# Changelog

All notable changes to openCG are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html). Each entry names the OpenSpec change that carries its full contract; archived changes are in [`openspec/changes/archive/`](./openspec/changes/archive/).

## [Unreleased]

### Breaking

- **Removed the shared-secret stopgaps** (`add-identity-and-opa`): the admin UI password gate (`OPENCG__ADMIN_UI__PASSWORD`, `/login`, `/api/auth/login`, `/api/auth/logout`) and the MCP server's built-in OAuth server (`OPENCG__MCP__OAUTH_PASSWORD`, `/authorize`, `/token`, `/register`, `/revoke`, `/.well-known/oauth-authorization-server`, `POST /oauth/approve`). Services **refuse to start** if either variable is set. See `docs/OPERATIONS.md` "Migrating from the stopgaps".
- `OPENCG__MCP__HTTP_TOKEN` is accepted only when `OPENCG__ENVIRONMENT=dev`. An **unset `OPENCG__ENVIRONMENT` means `production`**, in the services and in compose; `.env.example` sets `dev`. Add `OPENCG__ENVIRONMENT=dev` to an existing local `.env` that lacks it.
- `none` auth mode refuses to start when `OPENCG__BIND_ADDRESS` is not a loopback address.
- Outside `OPENCG__ENVIRONMENT=dev` or `test`, every service and the bundled Keycloak refuse to start while any `OPENCG__*` or `KC_*` variable still holds a `dev-only-*` value from `.env.example`.
- With `OPENCG__AUTH__OIDC__TENANT_CLAIM` set, a token without that claim gets `401 token_invalid` instead of the default tenant. `/audit/recent` and `/audit/{id}` are scoped to the caller's tenant.
- `GET /entities` and `GET /entities/{id}` apply retrieval entitlement: rows the caller may not retrieve are not listed, and a denied entity is a `404`.
- OPA's REST API accepts only decision queries and `/health` (`--authorization=basic`, `infra/opa/policies/system_authz.rego`), and its debugging port is always loopback.
- The admin UI refuses cross-origin `POST`/`PUT`/`PATCH`/`DELETE` requests to `/api/**` (`403 cross_origin`).
- The pipeline's and ingestion service's `/readyz` return `503` until `060_audit_cost.sql` and `070_access_audit.sql` are applied to an existing volume.
- `retrieve_for_context`'s text content holds only `correlation_id` and `fragments`; per-stage usage and the context hash moved to the result's `_meta` (`improve-retrieval-basics`). `/retrieve` and `retrieve_for_context` reject `filters` keys other than `source` and `classification` with `invalid_arguments`, where they were ignored. The pipeline's and ingestion service's `/readyz` return `503` until `080_retrieval_fts.sql` is applied.
- Graph routes apply entitlement per concept and edge (`add-graph-entitlement`). A concept or edge with no readable document behind it is a `404` and is not listed, its fields come only from the caller's readable documents, and writes to hidden items answer as for missing ones with an `item_not_entitled` deny row. `total` on graph lists counts only visible rows in a bounded window (`OPENCG__GRAPH__LIST_SCAN_LIMIT`, default 1,000), and lists gain `has_more`. Write responses are the projected item, not the stored row. OPA failures on any guarded route return `503` with the generic `policy_unavailable` body, without the policy client's error text. The pipeline's and ingestion service's `/readyz` return `503` until `085_concept_source.sql` is applied; then run `re-extract` and re-ingest code repositories to restore descriptions, aliases and symbols.
- The pipeline's and ingestion service's `/readyz` return `503` until `110_ossie_import.sql` is applied (`add-ossie-import`).
- The pipeline's and ingestion service's `/readyz` return `503` until `100_ontology.sql` is applied (`add-domain-ontology`). The text extractor's prompt version is now `text-extractor/v2`, so `re-extract` treats every chunk extracted before as due.
- Retrieval entitlement moved from a role map in the pipeline to OPA. `confidential:<domain>` content now needs the `<domain>` role, and unknown classifications are denied.

### Added

- **Apache Ossie import** (`add-ossie-import`): `POST /graph/import/ossie` (new OPA action `graph.import`, admin only) reads an Ossie semantic model, version `0.1.1` or `0.3.0.dev0`, and stores it as one catalogue entity (source `ossie`) with a required classification. Datasets, fields and metrics become confirmed concepts with the new `Semantic dataset`, `Semantic field` and `Semantic metric` kinds; relationships become `references` edges (a new relationship type), metrics get `uses` edges to the fields they name, and each concept gets a `defined_in` link to the model. Every row cites the model, so its classification decides who sees the terms. Re-importing the same document writes nothing; a new version replaces the old one's contribution. `import` lineage and graph audit rows for every write, and the counter `opencg_ossie_imports_total{outcome}`. Existing stacks apply `110_ossie_import.sql`.
- **Domain ontology** (`add-domain-ontology`): concept kinds in `opencg.concept_kind` and `opencg.kind_label`, proposed by a chat model after a run (one call per chunk classification, stages `kind_induction` and `concept_classify`), consolidated against existing kinds, and reviewed through `/graph/kinds` (confirm, rename, merge, tombstone, alias review). Extraction prompts list each chunk's nearest kinds, under `annotate` or `strict` grounding (`OPENCG__GRAPH__ONTOLOGY__*`). Concept links (`opencg.concept_link`, `/graph/concepts/{id}/links`, `/graph/links/{id}`, `/graph/link-vocab`), with candidate `mentioned_in` links from extraction. Candidate `implemented_by` edges from a domain concept to a code symbol whose name matches. Append-only lineage in `opencg.graph_provenance` and `opencg.graph_provenance_input`, backfilled for existing concepts and edges and read through `GET /graph/lineage/{target_kind}/{id}`. Kinds, kind assignments, links, name-matched edges and lineage rows follow the documents they came from. `GET /graph/concepts` gains `kind_id` and `unkinded`; ingestion runs report `kinds_created`, `kinds_reused` and `concepts_kinded`; new `induce-kinds` and `classify-concepts` CLI commands; counters `opencg_kind_induction_total` and `opencg_kind_assignments_total`.
- **Graph entitlement** (`add-graph-entitlement`): `opencg.concept_source` records what each document said about a concept, and `opencg.entity_graph_state` records each extraction. Both, and the evidence rows, are bound to their document's text and classification, so a re-ingest with new text or a new classification drops the old contributions. `re-extract` skips only chunks with a current extraction record and gains `--force`. The admin UI's graph pages show a policy outage instead of an empty graph. Traced as the `pipeline.graph_entitle` span.
- **Retrieval fixes** (`improve-retrieval-basics`):
  - keyword search uses English stemming over a stored, title-weighted column, matches a chunk on any of the query's terms, ranks chunks with more of them first, and no longer returns whole files beside their own chunks;
  - chunks are embedded with nomic's document prefix, the document title (from front matter or the first heading) and their Markdown heading path, and queries with the query prefix;
  - access control decides an overfetched candidate list (at most 200) and keeps the first `top_k` allowed, so a user with less access still gets a full set;
  - `filters` works, with `source` and `classification`, and unknown keys are rejected;
  - `retrieve_for_context` puts usage in the MCP result's `_meta`, not in the text the model reads.

  Each fix has a switch under `retrieval.basics` for benchmark comparisons. An existing stack applies `080_retrieval_fts.sql` (`/readyz` names it) and re-ingests every source. See `docs/OPERATIONS.md` "Changing the embedding profile".

- **Bank-scale demo corpus** (`add-demo-corpus`): `make demo-seed CORPUS=juniper-bay[@<version>]` downloads a release of the synthetic Juniper Bay corpus (about 1,500 documents, 14 divisions, 345 questions), verifies the SHA-256 pinned in `demo/corpora.json`, and loads each division's folders with their classification. Text extraction is off for the corpus unless `CORPUS_EXTRACT=1`. `make demo-corpus-smoke` fails on any confidential fragment returned to `demo-reader`, or any corpus fragment carrying a confidential fact's leak term (pack text isn't matched for leak terms), and reports how often each question's answering document is retrieved. Each division is a confidential domain with a demo role and an `opencg-demo-<division>` service account; `demo-compliance` holds every domain role. The demo's confidential domains, the packs' included, now live in a demo-only OPA data file, `infra/opa/demo/opencg-demo.json`, which only the demo overlay loads: the base policy data lists only `legal`, so a real group called `hr` or `finance` opens nothing. See `docs/DEMO.md` step 7.

- **Demo packs** (`add-showcase-seed-packs`):
  - synthetic wealth, payments and retail banking content at the fictional Juniper Bay Financial Group (`demo/packs/`), split into public, internal and `confidential:<pack>` folders;
  - five demo personas created in the bundled Keycloak at seed time (dev only), plus optional per-persona dev API keys;
  - `make demo-up` (`OBS=1` for Grafana), `make demo-seed PACK=…`, `make demo-reset` and `make demo-smoke`. The last runs in the CI `stack` job on every PR and checks every scripted question's split answer;
  - [`docs/DEMO.md`](./docs/DEMO.md): connecting Claude Code, Claude Desktop and Cursor, and the per-pack scripts;
  - `wealth`, `payments` and `retail` are confidential domains on the demo stack only (see the corpus entry above).
- **`ROADMAP.md`**: the project backlog, grouped Now / Next / Later. Each item's ID is its OpenSpec change name; proposing a change marks the item `proposed`, and archiving it removes the item. `make check-roadmap` (in `make ci-static`) keeps the roadmap and `openspec/changes/` consistent. `add-foundation` is archived as superseded, with each open task recorded as shipped, moved to the roadmap, or dropped.
- **Real identity and policy** (`add-identity-and-opa`): `OPENCG__AUTH__MODE=oidc` validates access tokens from any OIDC issuer in every service; the MCP server is an OAuth protected resource; the admin UI signs in with authorization code + PKCE and keeps server-side sessions in Valkey. A bundled Keycloak (`26.8.1`) runs in the same compose project for local use, smoke, e2e and CI.
- OPA (`1.21.4`) decides every retrieval candidate (one batched call, before the token budget) and every API action, in both auth modes, failing closed with `503 policy_unavailable`. Policies, data and tests live in `infra/opa/` (`make opa-test`, `make opa-revision`).
- `opencg.access_audit_log` (append-only) records denials and allowed state-changing actions; retrieval audit rows record `auth_method` and each candidate's policy decision and revision. Apply `070_access_audit.sql` to an existing volume with `make db-apply`.
- Ingestion runs take a `classification` (`--classification` on the CLI); runs record `requested_by`.
- Dev-only named API keys (`make api-key`), `OPENCG__ENVIRONMENT`, and `opencg_auth_failures_total{service,reason}`.
- **Optional observability stack** (`add-observability-stack`): Prometheus `v3.15.1`, Tempo `3.1.1` and Grafana `13.2.5` in a new opt-in compose overlay, `infra/compose/docker-compose.observability.yml`. It is **not** part of the default stack: start it with `make up-obs` (about 700 MB more RAM), stop it with `make down`. Grafana (port 3030, login required, no anonymous access) ships six provisioned dashboards: requests, pipeline stages, tokens and cost, ingestion, audit, and providers. Prometheus and Tempo, which have no login, always bind to `127.0.0.1`; Grafana does too unless `OPENCG__GRAFANA__BIND_ADDRESS` is set, and `make up-obs` refuses that with the default password. See `docs/OPERATIONS.md` § Observability.
- One connected trace per MCP tool call: the MCP server now exports OpenTelemetry spans (`mcp.<tool>`) and propagates `traceparent` to the pipeline, every span carries `correlation_id`, and each model call has its own `model.embed` / `model.chat` span.
- `/metrics` on the ingestion service (multiprocess, so CLI runs count) and the MCP server, alongside the pipeline. New series for cost, unpriced tokens, audit writes and ingestion runs, documents, chunks and duration; stage latency, provider errors and error outcomes are now recorded.
- Estimated cost: an `observability.pricing` table in `opencg.yaml` (with `source` and `as_of` on every row), `opencg_cost_usd_total`, `by_provider` / `estimated_cost_usd` / `cost_complete` in the usage envelope, cost columns on the retrieval audit row (`infra/postgres/init/060_audit_cost.sql`; apply it by hand on an existing volume), and cost beside every token count in the admin UI. A model with no price shows as "unpriced", never as free.
- `make smoke` now also checks every service's `/metrics`; `make smoke-obs` checks Prometheus targets, token and cost series, the Tempo trace and the Grafana dashboards. `make check-dashboards` lints the dashboard JSON in `make ci-static`.
- CI: a new `observability` job runs `make smoke-obs` on every pull request into `main`, on pushes to `main` and nightly. It is listed as a required check in `.github/rulesets/main-branch-protection.json`.

### Changed

- **Admin UI on Next.js 16.4.5 and React 19** (`upgrade-admin-ui-next-16`). 16.4.5 is taken as a recorded exception to the two-week rule because it is a security release. `middleware.ts` is now `proxy.ts` (Node runtime). Contributors need Node 20.9 or newer.
- New `make hydration-stress` check; CI runs a smaller pass nightly.
- The default chat model (used by knowledge-graph text extraction) is now Ollama Cloud `gemma4:31b` instead of `gemma3:4b`, which has no published per-token price. Set `OPENCG__PROVIDERS__CHAT__MODEL` to keep the old model.
- **Provider label for Ollama Cloud chat is now `ollama-cloud`** (was `ollama`) on tokens, cost, provider errors and spans; `providers.chat.provider` defaults to `ollama-cloud`, and an older `provider: ollama` block with an `ollama.com` base URL is relabelled at start-up. Queries or dashboards that filter chat on `provider="ollama"` need updating.
- Embedding tokens spent during ingestion are now counted (`opencg_tokens_total{stage="ingest_embed"}`).
- `make down` and `make down-v` also remove the observability overlay's containers (and, for `down-v`, its volumes) and orphaned overlay services.
- **The README is rewritten for first-time readers**, following the structure of NVIDIA's auto-ontology README: what openCG is and why, a numbered Quickstart with expected output, how it works, and connecting AI tools. Reference material moved to the new `docs/ARCHITECTURE.md`, `docs/API.md` and `docs/MCP.md`. The documentation rules are in `docs/STYLE.md`, enforced by the new `make check-docs` (CI `static` job), and carried in the agent guides, which now include `.github/copilot-instructions.md` for GitHub Copilot.

### Fixed

- Intermittent React hydration error #418 in the admin UI under load (#2): 0 in 1,680 stressed loads on Next 16 vs 34 in 560 on 15.5.29. The e2e reload workaround is removed.

## [0.1.0] - 2026-11-10

The first public release.

### Added

- **Retrieval pipeline and MCP server** (`bootstrap-thin-mvp`). A TypeScript MCP server and a Python pipeline: stub identity, hybrid retrieval (Qdrant dense search fused with Postgres full-text search by reciprocal rank fusion), token-budgeted assembly, and an append-only audit log. Embeddings come from a compose-internal Ollama.
- **Git ingestion** (`bootstrap-thin-mvp`, `adopt-graphifyy`). A CLI and HTTP API that clone, chunk, embed and catalogue a repository. graphifyy provides language-aware file discovery and code symbols.
- **Admin UI** (`add-admin-vector-and-content`): vector search, an entity browser with detail, lineage and tombstoning, and ingestion control with a "Run now" form.
- **Knowledge graph** (`add-knowledge-graph`). Named concept relationships on Apache AGE: deterministic code graphs, best-effort text extraction, traversal, candidate review and an editable relationship vocabulary.
- **Graph explorer** (`add-graph-explorer-view`, `default-graph-to-map`, `update-graph-map-detail`). An interactive force-directed map, now the default view of `/graph`, with concept search and a navigable detail panel.
- **Remote MCP** (`add-mcp-http-transport`, `add-mcp-oauth-stopgap`). A Streamable HTTP transport with an optional bearer token, and a minimal OAuth stopgap for claude.ai connectors.
- **Deterministic smoke test** (`stabilize-full-smoke`): a bounded end-to-end check that uses a local fixture, a chat stub and OpenTelemetry verification.
- **Release readiness** (`prepare-open-source-release`):
  - A Playwright end-to-end suite for every admin UI route (`make e2e`).
  - CI with `static`, `dependency-review` and full-stack `stack` jobs, plus Dependabot.
  - `make ci`, an optional admin UI access gate, and validation of submitted ingestion URLs.
  - A main-branch ruleset, and the community files: contributing guide, security policy, code of conduct and third-party notices.

### Changed

- **Admin UI redesign** (`adopt-shadcn-and-tremor`, `reorder-admin-nav`): shadcn/ui and Tremor, light and dark themes, an overview dashboard, and Graph second in the navigation.
- **Project name** (`rename-to-cortex`, `rename-to-open-context-graph`): now **Open Context Graph** (openCG).
- **Safer compose defaults** (`prepare-open-source-release`):
  - Every port binds to `127.0.0.1` and can be moved in `.env`.
  - The Postgres credentials live in `.env`.
  - The MCP host port is 8181, and the container Ollama is published on 11435.
  - Smoke-only services moved into an overlay.
  - Images run as non-root with health checks, and build from the lockfiles.

### Fixed

- Code-graph nodes and symbol IDs use the real repository path instead of a temporary file name, so re-ingesting an unchanged file no longer creates duplicate symbol chunks (`fix-code-graph-filename-leak`).
- Tombstoned entities are no longer returned by retrieval or the admin vector search (`exclude-tombstoned-from-retrieval`).
- A fresh clone now builds, lints, type-checks and tests cleanly (the admin UI image was missing `public/`), and `make lint` no longer depends on a leftover build (`prepare-open-source-release`).
- Admin UI (`prepare-open-source-release`):
  - Concept search on the Concepts tab no longer jumps to the Map tab.
  - Entity detail pages no longer raise a hydration error outside UTC.
  - Sidebar links clicked just after opening the graph are no longer cancelled.

### Security

- Dependencies upgraded to clear every critical and high advisory; the remaining moderate and low ones are listed in [`SECURITY.md`](./SECURITY.md).
- "Run now" ingestion refuses option injection, `ext::` and `file://` transports, embedded credentials, and hosts that resolve to private addresses.
- A root `.dockerignore` keeps `.env` and local build state out of image build contexts.

[Unreleased]: https://github.com/Intelliware/opencg/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/Intelliware/opencg/releases/tag/v0.1.0
