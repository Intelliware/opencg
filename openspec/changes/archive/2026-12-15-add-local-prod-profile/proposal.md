# add-local-prod-profile

Roadmap item: [`add-local-prod-profile`](../../../ROADMAP.md#add-local-prod-profile)

Status: approved for implementation under the owner's instruction to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-local-prod-profile` (Next band; source `add-foundation` tasks 15.2 and 15.3). Compose has one way to run openCG: the `dev` profile, with images built from the repo, the open `none` auth mode by default, and every port published on loopback. Two gaps follow.

- **No production-shaped local stack.** Nobody can start openCG locally the way it must run in production (`OPENCG__ENVIRONMENT=production`, OIDC only, no API keys, no dev users or `dev-only-*` secrets, no anonymous client registration, data stores unreachable from the host) and see that it works. Every guard exists in the services' code, but nothing runs them together, so a regression that only shows when they combine goes unnoticed. Banks that trial openCG ask for exactly this shape.
- **No hot reload.** Every code change to a service means rebuilding its image, which slows work on the pipeline, ingestion, MCP server and admin UI.

`add-helm-chart` depends on this item: it needs a production settings contract it can check its own rendered configuration against. This change leaves that seam and builds nothing for Kubernetes.

This is not a benchmark row. The benchmark runs in `dev` and is unaffected.

## What Changes

- **A `local-prod` profile**, started with `make up-local-prod` and stopped with `make down-local-prod`. It is the base compose file plus a new overlay, `infra/compose/docker-compose.local-prod.yml`, run as its own compose project (`opencg-local-prod`) with its own volumes. It reads its settings from two new gitignored files, `.env.local-prod` and `.env.local-prod.keycloak`, and never from `.env` or `.env.keycloak`, so a developer's dev settings can't leak into it.
  - **Built images:** the same Dockerfiles and image tags as `dev`; no source mounts. Every long-running service restarts unless stopped.
  - **Production guards forced by the overlay**, whatever the env file says: `OPENCG__ENVIRONMENT=production` on every openCG service and Keycloak; `OPENCG__AUTH__MODE=oidc` against the bundled Keycloak on the pipeline, ingestion, MCP server and admin UI; and an empty API-keys file and legacy MCP bearer on the three services that read them (pipeline, ingestion, MCP server). The openCG services start only once Keycloak is healthy, and `make up-local-prod` waits until the stack is. Keycloak therefore starts in production mode, imports no dev users, and (with `restrict-dynamic-client-registration`) refuses anonymous client registration.
  - **Restricted ports:** only the admin UI, the MCP server and Keycloak (which browsers need for sign-in) are published, on `OPENCG__BIND_ADDRESS` (loopback by default), each through its `OPENCG__<SERVICE>__HOST_PORT` variable. Postgres, Qdrant, Valkey, Ollama, the OTel collector, OPA, the pipeline and ingestion publish nothing. The template's default host ports differ from `dev`'s, so both stacks can run side by side.
  - **No observability overlay:** Prometheus, Tempo and Grafana are never part of it.
- **A preflight, `scripts/check-production-env.py`**, run by `make up-local-prod` before anything starts. It reads an env file pair and refuses, one line per problem: a missing or git-tracked file; a Keycloak-only variable in the app file; an `OPENCG__ENVIRONMENT` other than `production` or an auth mode other than `oidc`; an API-keys file, legacy MCP bearer or removed stopgap setting; any `dev-only-*` value or a secret left at its `.env.example` default (such as the Postgres password `opencg`); a required secret left unset (per file, so a Keycloak file is checked only when one is passed); or a non-loopback bind address. It takes file paths and knows nothing about compose, so `add-helm-chart` can run it against its own rendered settings.
- **`make local-prod-init`** writes both env files from new templates (`.env.local-prod.example`, `.env.local-prod.keycloak.example`), filling every secret with a fresh random value, mode `600`. It never overwrites an existing file and never prints a secret.
- **A static check, `make check-local-prod`**, in `make ci-static` and CI's `static` job. It renders the profile with `docker compose config` and a placeholder env pair, and fails if any service has an `env_file`, a data-store or internal service publishes a port, the forced settings differ, an observability service is present, or a service mounts source.
- **A live check, `make smoke-local-prod`**, run by hand against a running `local-prod` stack. It checks the forced settings in each container, that `docker compose port` reports no published port for the eight unpublished services, that the dev users are absent from the realm, that requests without a token or with an API key are refused, that anonymous client registration is refused, and that a short-lived confidential client created with the Keycloak admin API can retrieve through the MCP server. It deletes that client.
- **Hot reload for `dev`, opt in.** `make up-hot` adds a new overlay, `infra/compose/docker-compose.hot-reload.yml`, to the `dev` profile. It mounts each service's `src` read-only and runs it with a file watcher: uvicorn `--reload` for the pipeline and ingestion, and the Node services' development servers from their build stage. Edits to `@opencg/shared` still need a rebuild. `make up-d`, smoke, e2e, CI and the benchmark keep using built images, unchanged.
- **Docs:** a "Production-shaped local stack" section and a "Hot reload" section in `docs/OPERATIONS.md`, a line in `CONTRIBUTING.md`, the new targets and files in the four agent guides' "Where stuff lives", and `CHANGELOG.md`. The README's Documentation table needs no new row.

## Capabilities

### New Capabilities

- `deployment`: how openCG is run. This change adds the `local-prod` profile and its forced guards, restricted ports, env files, preflight, static and live checks, and the opt-in hot-reload overlay for `dev`. `add-helm-chart` will add its Kubernetes requirements here.

### Modified Capabilities

None. The services' own guards (`identity-access`) and the dev stack's network defaults (`release-readiness`) are unchanged; this change runs them together.

## Impact

- **New files:** `infra/compose/docker-compose.local-prod.yml`, `infra/compose/docker-compose.hot-reload.yml`, `.env.local-prod.example`, `.env.local-prod.keycloak.example`, `scripts/check-production-env.py`, `scripts/local-prod-init.py`, `scripts/check-local-prod.py`, `tests/smoke/local-prod.sh`, and tests in `scripts/tests/`.
- **Changed files:** `Makefile` (`up-local-prod`, `down-local-prod`, `local-prod-init`, `check-local-prod` in `ci-static`, `smoke-local-prod`, `up-hot`), `.gitignore` (the two new env files), `.github/workflows/ci.yml` (one `static` step), `scripts/check-service-env.py` (the overlays' file-watcher variables; see design D7), and the docs above.
- **No change** to service code, OPA, the realm, the base compose file's services, or the `dev`, `idp`, demo or observability behaviour.
- **Roadmap:** the item goes to `proposed`. Its `Depends on` changes from `none` to `isolate-service-env, restrict-dynamic-client-registration`, because the profile is only safe once both have shipped (design D2). No Scope change; the Scope's "source-mounted `dev` profile with hot reload" is met by an opt-in overlay instead of changing the default `dev` (design D7, open question 1).
- **Neighbouring items and PRs:**
  - `isolate-service-env` (draft PR #41): removes `env_file: ../../.env` from every service. Without it, the base compose file would load the developer's `.env` into the `local-prod` containers, so this change builds on it and its `check-service-env` covers the new overlays.
  - `restrict-dynamic-client-registration` (PR #28, open): sets the anonymous client limit to 0 for realms imported in `production`. `local-prod`'s fresh Keycloak database relies on it; the live check asserts it.
  - `split-keycloak-env` (merged): `local-prod` keeps its split, with a separate Keycloak env file that no openCG service receives.
  - `add-helm-chart`: reuses `scripts/check-production-env.py` and the `deployment` capability; nothing Kubernetes-specific is added here.
  - `add-observability-negative-checks` and `add-alerting`: untouched; the overlay stays out of `local-prod`.
