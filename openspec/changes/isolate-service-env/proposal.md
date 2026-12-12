# isolate-service-env

Status: approved for implementation under the owner's instruction (2026-12-08) to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `isolate-service-env` (Now band; follow-up from the `split-keycloak-env` review, 2026-12-02). Compose gives the pipeline, ingestion, MCP server and admin UI the whole shared `.env` through `env_file: ../../.env` (`infra/compose/docker-compose.yml:245`, `:272`, `:291`, `:335`). Each of those containers therefore holds every setting in the file, including secrets it never reads:

- the Ollama Cloud chat key `OPENCG__PROVIDERS__CHAT__API_KEY`, which only ingestion's text extractor uses, reaches all four;
- the admin UI's OIDC client secret `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` reaches the pipeline, ingestion and MCP server;
- the legacy MCP bearer `OPENCG__MCP__HTTP_TOKEN` and the embeddings key `OPENCG__OLLAMA__API_KEY` reach the admin UI.

Anyone who can read one container's environment (`docker inspect`, a process dump, a code-execution bug in one service) gets them all. `split-keycloak-env` moved the Keycloak-only secrets out of `.env`; this change closes the rest of the gap, as that change's proposal promised.

This is a security follow-up, not a benchmark row. It sits in Now because it finishes the identity work that the benchmark's persona and leak checks rely on. It changes no retrieval, entitlement or answer behaviour.

## What Changes

- **No `env_file` on any service.** The four openCG services each get an explicit `environment:` list of exactly the settings their code reads. Every existing `${NAME:-default}` entry stays as it is. Every other setting is a bare key (`NAME:`), which Compose passes through only when it is set in the shell, `.env` or `.env.keycloak`, so an unset setting still falls back to `opencg.yaml` or the code default. YAML anchors hold the groups several services share, as `x-opencg-auth-env` does today.
- **What each service reads comes from its code.** For the two Node services, that is every `OPENCG__*` or `OTEL_*` name the non-test source reads. For the two Python services, it is the names their source and `opencg_shared` read directly, plus the `OPENCG__<SECTION>__<KEY>` override of every `opencg.yaml` setting their source uses (design D2). Examples of the result:
  - `OPENCG__PROVIDERS__CHAT__*` reaches ingestion only;
  - `OPENCG__ADMIN_UI__OIDC__CLIENT_ID`, `…CLIENT_SECRET`, `OPENCG__ADMIN_UI__PUBLIC_URL` and `OPENCG__VALKEY__URL` reach, of the four openCG services, only the admin UI (Keycloak also receives the client secret and the public URL by name);
  - `OPENCG__OPA__URL` and `…TIMEOUT_MS` reach the pipeline and ingestion, the only callers of OPA;
  - `OPENCG__MCP__HTTP_TOKEN` reaches the MCP server, the pipeline and ingestion, which all accept it in `dev`, but not the admin UI.
- **Two removed stopgap settings still reach the services that refuse them.** `OPENCG__ADMIN_UI__PASSWORD` and `OPENCG__MCP__OAUTH_PASSWORD` are passed as bare keys to each service whose code checks them. So the baseline rule "Removed stopgap settings are refused" keeps working: a deployment that still sets one stops instead of silently starting open. The bundled Keycloak's nine secrets (the names in `.env.keycloak.example`) are never passed, as `split-keycloak-env` requires.
- **A new offline check, `make check-service-env`** (`scripts/check-service-env.py`), in `make ci-static` and CI's `static` job. It fails, one line per problem, when:
  - any compose file gives any service an `env_file`;
  - an openCG service is given a setting its code doesn't read, in the base compose file or an overlay;
  - its code reads an `OPENCG__*` or `OTEL_*` setting that the base compose file doesn't give it;
  - an openCG service is given a name from `.env.keycloak.example`;
  - a setting `.env.example` assigns, active or commented out, reaches no service, no compose substitution and no host-side reader named in the check;
  - a Python service holds its configuration in a variable not named `cfg`, which the check could not see.
- **Smoke checks every container's environment.** A new `check_service_env` in `tests/smoke/lib.sh`, called by `run.sh` in both auth modes, compares each running service's variable names with what Compose gives it plus what its image sets. It fails on a name nobody gave the container, and on a value Compose gives that the container lacks, such as a stale container. Names only, never values. The existing Keycloak check stays.
- **`.env.example`:** its comments say which services read each group. Two lines nothing reads go: `OTEL_SERVICE_NAMESPACE` (the namespace is `OPENCG__TELEMETRY__SERVICE_NAMESPACE`) and `OPENCG__ADMIN_UI__URL`. So does the commented `OTEL_LOG_LEVEL`, which neither openCG nor the OpenTelemetry libraries it uses read. The Keycloak note no longer says compose loads `.env` into every service.
- **Messages that say compose loads `.env` into every service** are reworded, keeping their names and rules: the leftover refusal in `scripts/keycloak-env.sh` and the Keycloak-only startup message in each of the three services.
- **Docs:** `docs/OPERATIONS.md` (Configuration: which service gets what and where that is decided, the shell now winning over `.env` for every setting, how to give a service a new setting, a troubleshooting row), the compose convention and the Secrets and Where-stuff-lives sections of the four agent guides, `CONTRIBUTING.md` and `CHANGELOG.md`.
- **Behaviour change, not breaking for a stack started from `.env.example`.** Names, defaults and files stay the same, and `make up-d` recreates the four services once. Two things change for an operator:
  - a variable in `.env` that no service reads, or that only an image or library reads (for example an extra `OTEL_*` SDK setting), no longer reaches any container;
  - a variable exported in the shell now wins over `.env` for every setting, as it already did for the auth settings.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `identity-access`: each openCG service receives only the settings it reads, never the whole shared env file. A static check keeps the compose file in step with the code, and smoke checks the running containers. The requirements are new; no baseline requirement changes. They refer to `.env.keycloak.example`, which `split-keycloak-env` adds to `identity-access`, so this change archives after that one.

## Impact

- **Compose and config:** `infra/compose/docker-compose.yml` (the four services' `environment:` lists, its anchors and comments). `.env.example`: comments, and three dead lines removed. No overlay changes: every overlay key is already read by its service.
- **New check:** `scripts/check-service-env.py`, with tests in `scripts/tests/test_check_service_env.py`; `Makefile` (`check-service-env`, in `ci-static`); `.github/workflows/ci.yml` (one step in `static`, and a stale `env_file` mention in the stack job's bake comment).
- **Smoke:** `tests/smoke/lib.sh` (`check_service_env`, added after `check_keycloak_secret_isolation`) and `tests/smoke/run.sh` (one call), tested with a stub `docker` in `scripts/tests/test_smoke_service_env.py`.
- **Messages:** `scripts/keycloak-env.sh`, `packages/shared-py/src/opencg_shared/auth.py`, `services/mcp-server/src/config.ts`, `services/admin-ui/src/lib/auth/config.ts`, and any unit test asserting the old wording.
- **Docs:** `docs/OPERATIONS.md`, `AGENTS.md` and its three mirrors, `CONTRIBUTING.md`, `CHANGELOG.md`. The README is unchanged.
- **Roadmap:** the item goes to `proposed`, then `in-progress`; no Scope change.
- **Neighbouring items:**
  - `split-keycloak-env` (in progress, merged to main): this change builds on its file split and its smoke container check, and changes only the wording of its messages, not their rules. It archives first.
  - `isolate-smoke-fixtures` ([PR #15](https://github.com/Intelliware/opencg/pull/15)) also edits `tests/smoke/lib.sh` and `run.sh`. This change adds its function after `check_keycloak_secret_isolation` and its call next to the Keycloak check, away from #15's hunks, so whichever lands second rebases without conflicts in those lines.
  - `add-local-prod-profile` and `add-helm-chart` (Next) will package the services for production. They can reuse the per-service lists and the check; this change doesn't pre-empt them.
  - `add-provider-adapters` (Next) will change how model settings are read; the check then tells it which compose lists to update.
