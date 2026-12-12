# Changelog

All notable changes to openCG are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html). Each entry names the OpenSpec change that carries its full contract; archived changes are in [`openspec/changes/archive/`](./openspec/changes/archive/).

## [Unreleased]

### Breaking

- **The bundled Keycloak refuses anonymous client registration outside `dev` and `test`** (`restrict-dynamic-client-registration`). A realm imported with `OPENCG__ENVIRONMENT` set to `staging` or `production`, or unset, sets its anonymous Max Clients Limit to 0, so MCP clients can no longer register themselves there; an administrator creates one client per kind of MCP client (`docs/OPERATIONS.md` "Registering MCP clients by hand", `docs/MCP.md`). claude.ai always needs such a client with the bundled Keycloak. `dev` and `test` are unchanged. **Existing `staging`/`production` realms keep their old policy**, because Keycloak imports a realm only once: run `make idp-restrict-registration`, then delete the clients it lists that you didn't create on purpose, which stay active otherwise. A realm imported in `dev` and later switched to production must be recreated instead (`docs/OPERATIONS.md` "Turning off registration in an existing realm"). `make idp-prod-check` proves the production policy with a throwaway Keycloak, and CI runs it on pull requests that touch Keycloak.
- **The bundled Keycloak's secrets moved from `.env` to `.env.keycloak`** (`split-keycloak-env`). This affects **every existing checkout**, in every auth mode, because the old `.env.example` set the nine lines uncommented. `make up-d`, smoke, e2e and the demo targets stop and list any of `OPENCG__KEYCLOAK__DB_PASSWORD`, `OPENCG__KEYCLOAK__ADMIN_PASSWORD`, `OPENCG__SMOKE__CLIENT_SECRET`, `OPENCG__SMOKE_READER__CLIENT_SECRET`, `OPENCG__SMOKE_LEGAL__CLIENT_SECRET`, `OPENCG__IDP__ALICE_PASSWORD`, `OPENCG__IDP__BOB_PASSWORD`, `OPENCG__IDP__CAROL_PASSWORD` or `OPENCG__DEMO__PASSWORD` still in `.env` (names only). Without the bundled Keycloak (`none` mode or your own IdP), delete those lines. With it, move them to `.env.keycloak`, keeping their values: `scripts/keycloak-env.sh --move` does it. Outside `dev` and `test`, the pipeline, ingestion, MCP server and admin UI refuse to start when one of them reaches their environment. Compose v2.17 or later is required. See `docs/OPERATIONS.md` "Moving Keycloak secrets to .env.keycloak".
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
- The pipeline's and ingestion service's `/readyz` return `503` until `110_connector_state.sql` is applied to an existing volume (`add-connector-framework`). The unused `ingestion.git.repos` setting is gone; configured sources replace it.
- Retrieval entitlement moved from a role map in the pipeline to OPA. `confidential:<domain>` content now needs the `<domain>` role, and unknown classifications are denied.

### Added

- **Superseded document versions** (`add-supersession-aware-retrieval`):
  - ingestion records the `id`, `version`, `effective`, `supersedes` and `superseded_by` a Markdown file declares in its front matter;
  - retrieval leaves out a document that a live document of the same repository and classification supersedes, and records it in the audit row as `drop` with reason `superseded`; current versions fill `top_k` in its place, and entitlement still decides every candidate in one OPA call;
  - `include_superseded: true` on `/retrieve` and `retrieve_for_context` returns superseded versions too, ranked after every current one;
  - a fragment from a versioned document carries a `version` object saying which version it is, and whether it is current;
  - `retrieval.supersession.enabled` (default on) turns it off; `opencg_retrieval_superseded_total{tenant,action}` counts it. Apply `095_supersession_index.sql` to an existing volume and re-ingest sources that declare versions.
- **Web indexer** (`add-web-indexer`): a `web` connector for configured sources that crawls an allow-listed part of a public or intranet site. It obeys robots.txt (with the `protego` parser), `nofollow` and `noindex`, paces its requests and identifies itself; identifies each page by its canonical URL; skips binaries; and tombstones a page only when the site says it is gone. Every request goes through a new safe-HTTP module that refuses loopback, link-local, cloud metadata and (unless allow-listed) private addresses, pins each connection to the address it checked, re-checks redirects and caps size and time. `GET /connectors` lists `web` as supported. See `docs/OPERATIONS.md` "Crawling web pages".
- **Custom API connector** (`add-custom-api-connector`):
  - a `custom-api` connector for configured sources: one `GET` to one JSON URL per run, records picked out with JSONPath (`python-jsonpath`, no regular-expression functions), and fields mapped to the document's ID, body, title, revision, classification key and metadata; every document goes to the paragraph chunker;
  - header auth from a secret reference only, sent only over `https` and never after a redirect to another origin; static headers that look like credentials or change routing are refused at startup;
  - `opencg_ingestion.safe_http`, a reusable guard for outbound requests: it refuses loopback, link-local, `0.0.0.0/8`, multicast, reserved and cloud metadata addresses, and private ones unless the host is allow-listed, pins each connection to the address it checked (so DNS rebinding can't redirect it), re-checks every redirect, ignores proxy settings, keeps no cookies, refuses compressed responses, and caps time and size;
  - an unchanged response is not ingested again; records without a usable ID, a text body or storable values are skipped and counted, and a record that echoes the source's token is never ingested;
  - `GET /connectors` lists `custom-api` as supported. `httpx` is bounded to `0.28` and `httpcore` is a declared dependency. See `docs/OPERATIONS.md` "Custom API sources".

- **Connector framework and scheduled sources** (`add-connector-framework`):
  - one connector interface (`discover`, `list_changes`, `fetch`, `chunk`, `metadata`) and one runner, which git now uses; one-off git runs produce the same entities as before;
  - configured sources in `opencg.yaml` (`ingestion.sources`), each with its own classification, an optional map from source labels to classifications, an optional schedule, retry settings and secret references (environment variables or files only), checked at startup;
  - scheduled runs, one at a time, with exponential backoff and jitter on failure; each source's position and last-run state are kept in `opencg.connector_state`, so an unchanged git repository costs one `git ls-remote`;
  - deletions a connector reports are tombstoned, with one access-audit row per entity, and each scheduled or `source` CLI run writes an `ingestion.run` audit row;
  - `GET /connectors` lists each connector's sources with their status, and the admin UI's connector cards show them; `GET /runs/recent` entries gain `source`, `trigger`, `tombstoned` and `embed_errors`;
  - `opencg-ingest source <name> [--full]`, and the counters `opencg_ingestion_retries_total`, `opencg_ingestion_skipped_total` and `opencg_ingestion_tombstoned_total`;
  - `opencg_ingestion.connectors.testing`, a fixture connector and the contract check every connector's tests call.

  An existing stack applies `110_connector_state.sql`. See `docs/OPERATIONS.md` "Configured sources and schedules".
- **Structured logs and Loki** (`add-log-aggregation`):
  - every service (pipeline, ingestion server and CLI, MCP server, admin UI server) writes one JSON line per log record to stderr, with `trace_id`, `span_id` and `correlation_id` when they are in scope;
  - one summary line per unit of work: a `request` line in the pipeline and ingestion service (route template, never the path or query string), a `tool call` line in the MCP server, a `pipeline call` line in the admin UI, and an `ingestion run finished` line under the run ID;
  - logs never carry query text, chunk or document content, model output or secrets, and a shared redactor masks tokens, keys and URL credentials in every service;
  - the admin UI sends a correlation ID and a W3C `traceparent` with every pipeline call, so its lines and the pipeline's share both IDs;
  - the optional observability overlay adds Loki (`grafana/loki:3.7.11`, loopback port 3100, 72 h retention), ships every service's logs to it through the collector, and links traces and log lines both ways in Grafana; `make smoke-obs` checks it end to end.
- **Audit search and legal hold** (`add-audit-search`):
  - `GET /audit/search` finds retrieval audit rows by correlation ID, user, tool, entity (returned, denied or dropped) and time range, newest first, with a keyset cursor. It needs the new `audit.search` action, which the default policy gives only to `admin`, and returns the fields of `GET /audit/recent` plus `legal_hold`;
  - `POST /audit/{id}/legal-hold` sets an audit row's `legal_hold`, which can never be cleared, under the new state-changing `audit.legal_hold` action (`admin` only). Each hold writes an `access_audit_log` row in the same transaction;
  - a GIN index on `audit_log.candidate_ids` serves the entity filter. An existing stack applies `make db-apply SQL=115_audit_search.sql`, rebuilds the pipeline image and restarts `opa` to load the new actions. See `docs/OPERATIONS.md` "Searching the audit log".
- **Model provider adapters** (`add-provider-adapters`): embeddings and chat can run on any OpenAI-compatible server (vLLM, LM Studio, llama.cpp, OpenAI, Ollama's `/v1` routes) by configuration alone.
  - A new `adapter` setting per endpoint (`OPENCG__PROVIDERS__CHAT__ADAPTER` and the same for `EMBEDDINGS` and `RERANK`) picks the client: `ollama`, `openai-compatible` or `rerank-api`. Unset, every endpoint keeps the client it used before, so existing stacks are unchanged; an adapter that can't serve its endpoint stops the services at start-up.
  - Every model call goes through a provider protocol (`EmbeddingProvider`, `ChatProvider`, `Reranker`) and one registry, which logs each endpoint once as `provider:model` with its adapter, never its key or URL. The OpenAI-compatible clients report tokens from the response's `usage`, trace and count errors like the Ollama clients, and are tested only against recorded responses.
  - Once `OPENCG__PROVIDERS__EMBEDDINGS__ADAPTER` is set, the embeddings endpoint takes its address, model and key from `OPENCG__PROVIDERS__EMBEDDINGS__*` instead of `OPENCG__OLLAMA__*`. The pipeline's `/readyz` reports `embedding_provider` and `embedding_adapter` beside `embedding_model`, which now names the model actually in use.
  - The ingestion `/readyz` probe counts its embedding tokens (`stage="readyz_probe"`) and labels a failure `embeddings:`. Ingest skips a chunk whose OpenAI-compatible embedding response is malformed, as it does on an HTTP error.
  - See `docs/OPERATIONS.md` "Choosing model providers". An Anthropic adapter is a separate roadmap item, `add-anthropic-adapter`.
- **Reranking and compression** (`add-rerank-and-compression`), both off by default until the benchmark keeps them:
  - a rerank stage after access control scores up to `max(top_k, 20)` allowed candidates with a local cross-encoder (`bge-reranker-v2-m3` on a pinned llama.cpp server, the optional `reranker` service in the `rerank` compose profile, `make up-d RERANK=1`) and keeps the best `top_k`. It goes through a new `Reranker` provider protocol and `/v1/rerank` adapter, counts its tokens and zero cost under `stage="rerank"`, and falls back to fused order if the reranker fails;
  - a compression stage drops duplicate text, then whole fragments that don't fit the budget, and shortens the best fragment (marked ` […]`) only when nothing whole fits;
  - switches `OPENCG__RETRIEVAL__RERANK__ENABLED` and `OPENCG__RETRIEVAL__COMPRESSION__ENABLED`; audit decisions `rerank_cut` and `duplicate`, `rerank_score` and `truncated` fields, `model_versions.reranker` and `retriever_versions.compress`;
  - the benchmark harness renders the compose configuration it hashes with the same env files the demo stack starts with.
- **Structured-data routing, off by default** (`add-structured-data-routing`). Configure one external MCP server, such as auto-ontology, under `OPENCG__ROUTING__STRUCTURED__*`. When coverage is `none` or `weak` and the question asks for a figure ("how many", "total" or a configured term), `/retrieve` and `retrieve_for_context` carry `routing`:
  - in `hint` mode, the server's name and tool, with a note to ask it;
  - in `forward` mode, the server's answer, asked with the caller's own OIDC token, sent only when the token names the server's audience; never an API key or a shared credential.

  OPA decides a new action, `route.structured` (admin only by default), before any hint or forward. A forward writes its `access_audit_log` allow row before anything is sent, and the retrieval audit row records the outcome in `intent_plan.routing`. Startup refuses unsafe settings, such as forward mode in `none` auth mode, plain `http` outside dev and test, or a URL holding a user name or password. A forward goes straight to the server and ignores proxy settings in the environment. It makes no model call, adds a `pipeline.routing` span and `opencg_structured_routing_total{tenant,outcome}`, and leaves every response unchanged when off.
- **Answerability coverage, off by default** (`add-answerability-check`). With `OPENCG__RETRIEVAL__COVERAGE__ENABLED=true`, `/retrieve` and the text of `retrieve_for_context`'s result carry `coverage`:
  - which words of the question the returned fragments contain;
  - the best dense similarity;
  - a level (`strong`, `partial`, `weak`, `none`);
  - a note that tells the model to say it can't find the answer rather than give a nearby value.

  It makes no model call, looks only at the fragments the caller receives, and adds a `pipeline.coverage` span and `opencg_retrieval_coverage_total{tenant,level}`. `/retrieve` always has the `coverage` key, `null` when off; the MCP text has no `coverage` key when off. The benchmark decides whether it stays.
- **Public benchmark datasets** (`add-public-benchmarks`): MultiHop-RAG (ODC-BY 1.0) runs across the benchmark's answering arms, and FiQA-2018 from BEIR (non-commercial terms; its download needs `BENCH_ACCEPT_LICENCE=fiqa`) is scored on retrieval only, openCG against plain RAG, by nDCG@10, recall@10 and recall@100. `demo/scripts/public_sets.py` downloads a set pinned by SHA-256 in `demo/public-sets.json` and converts it; nothing is vendored. `make demo-seed PUBLIC_SET=<name>` loads a set alone on a fresh stack with extraction off; `make bench-public SET=<name>` and `make bench-public-report RUN=<id>` run and score it. Public results are descriptive: they leave the pre-registered hypotheses, the keep rule and the ledger unchanged. `make check-bench-workflows` also refuses a workflow that runs a public set. See `docs/BENCHMARK.md` "Public datasets".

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

- **Re-ingest removes deleted and renamed files** (`tombstone-deleted-git-files`). After a complete git run, every live entity under the repository's `git://<repo-name>/` prefix that the run did not write is tombstoned: deleted or renamed files and their chunks, chunks a changed file no longer produces, and files now skipped as too large or not UTF-8, or code files newly listed in `.graphifyignore`. Each tombstone writes an `access_audit_log` row (`service = 'ingestion'`, `reason = 'source_removed'`, the run ID as `correlation_id`), and the swept chunks' vector points are deleted. Failed or truncated runs, unreadable files and rows written after the run started are never tombstoned. The CLI summary ends with `tombstoned=<n>` or `tombstoned=skipped`, `/runs/recent` gains `tombstoned`, and there is a new counter, `opencg_ingestion_tombstoned_total{connector}`. **The first complete re-ingest of each repository after upgrading tombstones everything deleted since it was last ingested.** Give each repository a distinct last path segment: two URLs ending in the same name share one prefix. See `docs/OPERATIONS.md` "What re-ingest does with removed files".

### Changed

- **Log format** (`add-log-aggregation`): `docker compose logs` shows JSON lines instead of text in every stack, the default one included, and uvicorn's text access log is replaced by the `request` line. Failures while processing a document log the exception type and the document's identifier, not the exception message.
- **Each openCG service now receives only the settings it reads** (`isolate-service-env`). The compose files no longer load `.env` into the pipeline, ingestion, MCP server and admin UI with `env_file`; each lists its own settings, so, for example, the chat model's key reaches only ingestion and the admin UI's client secret only the admin UI and Keycloak. `make check-service-env` (in `make ci-static` and CI's `static` job) derives each service's settings from its code and fails when a compose list gains or misses one, or when an `.env.example` line reaches nothing. Smoke checks every running container's variable names against the compose configuration. A stack started from `.env.example` needs no change; `make up-d` recreates the four services once. Two things behave differently: a variable in `.env` that no service reads (such as an extra `OTEL_*` library setting) no longer reaches any container, and a variable exported in the shell now wins over `.env` for every setting. `OTEL_SERVICE_NAMESPACE` and `OPENCG__ADMIN_UI__URL`, which nothing read, are gone from `.env.example`. See `docs/OPERATIONS.md` "Configuration".
- **Benchmark: closed book and long context answer through the answer tool** (`add-benchmark-harness`). gemma4:31b on Ollama Cloud ignores the structured-answer setting, so A0 and A1 now end, as the retrieval arms do, with the strict `submit_answer` tool, offered alone: no search tool, one model turn. The shared instruction and the scorer are unchanged. `bench/config.yaml`'s `retrieval_final_answer` is now `final_answer` and sets the channel for every arm; `structured` is refused for Ollama Cloud models. The tool's description repeats the closed-book permission, and text written beside a valid answer is now kept in the results, though not yet scored. Each arm's answer channel and the tool's definition are in the run manifest, the channel is in the configuration hash, and `make bench-report` won't compare a run with one from before this change. No baseline had run yet.
- A git ingest whose file listing fails now fails the run (`tombstone-deleted-git-files`); it used to succeed with no documents.
- **A missing chat model is reported, and the legacy fallback no longer guesses one** (`fix-chat-fallback-model`). When the chat provider answers `404` or `410` for the model, ingestion keeps going but logs one `ERROR` per process naming the model and `OPENCG__PROVIDERS__CHAT__MODEL`, counts `opencg_provider_errors_total{error_code="model_unavailable"}`, and adds a `warnings` list to ingestion's `/readyz` (still `200`; the field is absent when empty). A config with no `providers.chat` block used to fall back to `gemma3:4b` on the compose Ollama; it now leaves chat unset, skips graph extraction and understanding, and logs one start-up warning. If you relied on the fallback, add a `providers.chat` block (see `opencg.yaml`).
- Whenever the stack starts the bundled Keycloak, it creates Keycloak's database first (`split-keycloak-env`), so `make db-apply SQL=015_keycloak_db.sh` is no longer a manual step. The first time on a stack that ran without Keycloak, Postgres is recreated once to get the database password; its volume is kept. `015_keycloak_db.sh` reads the password with `psql`'s `\getenv`, so it is on no command line. Smoke checks that no openCG container holds a Keycloak-only variable.
- **Admin UI on Next.js 16.4.5 and React 19** (`upgrade-admin-ui-next-16`). 16.4.5 is taken as a recorded exception to the two-week rule because it is a security release. `middleware.ts` is now `proxy.ts` (Node runtime). Contributors need Node 20.9 or newer.
- New `make hydration-stress` check; CI runs a smaller pass nightly.
- The default chat model (used by knowledge-graph text extraction) is now Ollama Cloud `gemma4:31b` instead of `gemma3:4b`, which has no published per-token price. Set `OPENCG__PROVIDERS__CHAT__MODEL` to keep the old model.
- **Provider label for Ollama Cloud chat is now `ollama-cloud`** (was `ollama`) on tokens, cost, provider errors and spans; `providers.chat.provider` defaults to `ollama-cloud`, and an older `provider: ollama` block with an `ollama.com` base URL is relabelled at start-up. Queries or dashboards that filter chat on `provider="ollama"` need updating.
- Embedding tokens spent during ingestion are now counted (`opencg_tokens_total{stage="ingest_embed"}`).
- **Code ingestion on graphifyy 0.9** (`upgrade-graphifyy`):
  - more languages are recognised (COBOL, OCaml, R, Solidity, Lisp and CommonJS among them), so repositories containing them yield more documents, and some files yield more symbols;
  - names a file only references (`Path`, decorators, base classes) are no longer stored as concepts, unless a stored code-graph edge points at them;
  - stylesheets keep the paragraph chunker;
  - capital-F Fortran is parsed without the C preprocessor, so its `#ifdef` branches and `#define` macros are no longer expanded.

  Symbols both releases find keep their IDs. On the first re-ingest after the upgrade, chunks whose symbol ID changed (shell scripts) stay in the catalogue beside the new ones.
- `make down` and `make down-v` also remove the observability overlay's containers (and, for `down-v`, its volumes) and orphaned overlay services.
- **The README is rewritten for first-time readers**, following the structure of NVIDIA's auto-ontology README: what openCG is and why, a numbered Quickstart with expected output, how it works, and connecting AI tools. Reference material moved to the new `docs/ARCHITECTURE.md`, `docs/API.md` and `docs/MCP.md`. The documentation rules are in `docs/STYLE.md`, enforced by the new `make check-docs` (CI `static` job), and carried in the agent guides, which now include `.github/copilot-instructions.md` for GitHub Copilot.

### Fixed

- An OPA response whose body isn't a JSON object now answers `503 policy_unavailable` instead of `500`, and an access audit row records a NUL in a path segment as the text `\x00`, so a denied request with one still records its denial (`add-audit-search`).
- **Admin UI writes report their outcome** (`surface-admin-write-errors`). Promote, demote, edit, merge, create, save, delete, tombstone and deprecate used to treat any status but 401 and 403 as success. Each now shows a success toast, or the pipeline's error message and leaves the page unchanged. A 503 `policy_unavailable` shows a fixed "policy service is unavailable" message instead of the raw OPA error. Deleting a relationship, tombstoning a concept or an entity and deprecating a relationship type first open a confirmation dialog, with an optional reason for the audit log; the entity page no longer uses the browser's `confirm()`. The entity tombstone proxy route passes the pipeline's status and body through instead of answering every failure with 502.
- **Entity list and vector search for users with less access** (`fix-entitled-list-paging`). `GET /entities` and `POST /search/vector` used to fetch a page and then drop the rows the caller may not see, so a reader got short or empty pages, a `total` that counted hidden rows, and 7 vector hits for a `top_k` of 20. OPA now names the caller's classifications once per request (the new `classification_filter` rule), and Postgres and Qdrant filter on them: every page is full, `total` counts visible rows only, and vector search fills `top_k`, asking again after tombstoned hits up to 1,000 points. A `classification` filter the caller may not see looks like one no entity has. The overview's "Top sources by entities" card reads the new `GET /entities/sources` instead of counting 200 rows. Policy outages on these routes return a generic `503 policy_unavailable` body. `make opa-test` now fails if an entitlement rule reads anything but the classification and the caller's roles. The pipeline adds a `classification` payload index to existing Qdrant collections at startup.
- **`make smoke` and `make e2e` no longer fail intermittently on long-lived stacks** (`isolate-smoke-fixtures`). Fixture copies left by earlier runs, with identical text, pushed the current run's documents out of retrieval and its 0.9 candidate edge off the admin UI's candidate tab; on a stack with about 120 leftover copies, 3 of 5 smokes and the e2e graph test failed. Each copy now carries a one-word run token in every chunk, and the smoke's queries include it. Before it builds its fixture, the smoke (and the e2e setup) prunes earlier copies whose run has finished: their entities, chat-stub concepts and edges are tombstoned through the pipeline API (audited like any other tombstone) and their points deleted from Qdrant. Only what a copy provably owns is touched: entities at a fixture commit the harness recorded in `opencg_smoke.fixture_copy`, and stub concepts and edges with no evidence from elsewhere, each checked again where the change is made. Copies from before that record existed are pruned only after `tests/smoke/fixture.sh adopt` lists them and you confirm. The prune stage has its own deadline (`SMOKE_PRUNE_TIMEOUT_SECONDS`, 120 s); `tests/smoke/fixture.sh prune` clears a large backlog without one. A copy whose directory is still present is kept for `SMOKE_PRUNE_MAX_AGE_SECONDS` (2 hours). Smoke stages now run in their own process groups and stop with everything they started. See `docs/OPERATIONS.md` § Full smoke and cloud canary.
- The Makefile reads `.env` the way Compose does: `export`, spaces around `=`, one layer of quotes and inline ` #` comments now give the value the containers get. Before, `OPENCG__AUTH__MODE=oidc # bundled` left the bundled Keycloak out of `make up-d` while the services started in `oidc` mode, and quotes inside a value were deleted.
- Intermittent React hydration error #418 in the admin UI under load (#2): 0 in 1,680 stressed loads on Next 16 vs 34 in 560 on 15.5.29. The e2e reload workaround is removed.
- Code-graph rows and code chunks record the installed graphifyy release in `extractor_version`; they said `graphifyy/0.0.0` (`upgrade-graphifyy`). Each code file is now extracted once per ingest, not twice.
- Shell-script symbol IDs no longer contain the temporary checkout path, so re-ingesting a shell script updates its chunks instead of adding new ones (`upgrade-graphifyy`).

### Security

- **graphifyy 0.9.129 fixes GHSA-pcc4-rvhr-2pr8** (`upgrade-graphifyy`). Before, a repository with capital-F Fortran sources (`.F`, `.F90`, ...) could make ingestion read a file from the ingestion host through an `#include` line, and store its content in the code graph. Because graphifyy's own filter doesn't cover every form the C preprocessor accepts, ingestion also never runs the preprocessor on repository content. Rebuild the ingestion image to take the fix: `docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev build ingestion`, then `make up-d`. `make up-d` on its own keeps the old image.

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
