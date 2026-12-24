SHELL := /bin/bash
# The bundled Keycloak's secrets live in .env.keycloak (split-keycloak-env).
# Compose reads it, when it exists, only to fill in variables. The test runs in
# the recipe's shell, not at parse time, so a run that has just created the file
# (scripts/keycloak-env.sh) passes it on.
KC_ENV_FILE := $$(test -f .env.keycloak && printf '%s' '--env-file .env.keycloak')
COMPOSE := docker compose -f infra/compose/docker-compose.yml --env-file .env $(KC_ENV_FILE)
# OPTIONAL observability overlay (Prometheus, Alertmanager, Tempo, Loki, Grafana): only `make up-obs`
# and `make smoke-obs` apply it. See docs/OPERATIONS.md § Observability.
COMPOSE_OBS := docker compose -f infra/compose/docker-compose.yml \
	-f infra/compose/docker-compose.observability.yml --env-file .env $(KC_ENV_FILE)
# Pinned so local runs and CI validate with the same OpenSpec and gitleaks.
OPENSPEC := npx -y @fission-ai/openspec@1.4.1
GITLEAKS_IMAGE := zricethezav/gitleaks:v8.30.1
# Same tag as the `opa` compose service; runs the Rego tests with no host install.
OPA_IMAGE := openpolicyagent/opa:1.21.4
OPA_RUN := docker run --rm -v "$(CURDIR)/infra/opa:/policy:ro" -w /policy $(OPA_IMAGE)

# The bundled Keycloak (compose profile `idp`) starts only when
# OPENCG__AUTH__MODE=oidc and the issuer is unset or points at it (localhost /
# 127.0.0.1 on the Keycloak host port, or the `keycloak` service). The shell
# environment wins over .env, even when empty, as it does for docker compose
# itself. .env is read the way Compose reads it (kenv_get in
# scripts/keycloak-env.sh: `export`, spaces around `=`, one layer of quotes, CRLF,
# inline ` #` comments, last one wins). Use the result only in Make functions:
# a value can hold quotes or `$(...)`, so never paste it into a recipe's shell.
env_value = $(if $(filter undefined,$(origin $(1))),$(shell . ./scripts/keycloak-env.sh && kenv_get .env '$(1)' 2>/dev/null),$(value $(1)))
AUTH_MODE := $(call env_value,OPENCG__AUTH__MODE)
OIDC_ISSUER := $(call env_value,OPENCG__AUTH__OIDC__ISSUER)
KEYCLOAK_HOST_PORT := $(or $(call env_value,OPENCG__KEYCLOAK__HOST_PORT),8380)
BUNDLED_ISSUER := $(strip $(findstring //localhost:$(KEYCLOAK_HOST_PORT)/,$(OIDC_ISSUER))$(findstring //127.0.0.1:$(KEYCLOAK_HOST_PORT)/,$(OIDC_ISSUER))$(findstring //keycloak:,$(OIDC_ISSUER)))
BUNDLED_IDP := $(if $(filter oidc,$(AUTH_MODE)),$(if $(OIDC_ISSUER),$(BUNDLED_ISSUER),yes))
# RERANK=1 adds the optional `reranker` service (compose profile `rerank`) that the
# pipeline's rerank stage calls when OPENCG__RETRIEVAL__RERANK__ENABLED=true.
RERANK_PROFILE := $(if $(filter 1,$(RERANK)),--profile rerank)
PROFILES := --profile dev $(if $(BUNDLED_IDP),--profile idp) $(RERANK_PROFILE)
# Preflight before anything starts the stack: refuses Keycloak secrets left in
# .env and, with --keycloak, creates .env.keycloak (dev/test) and Keycloak's
# database. See scripts/keycloak-env.sh.
KEYCLOAK_ENV := ./scripts/keycloak-env.sh
KEYCLOAK_FLAG := $(if $(BUNDLED_IDP),--keycloak)
# e2e and e2e-ui start Keycloak themselves unless OPENCG_TEST_AUTH_MODE=none.
E2E_KEYCLOAK_FLAG := $(if $(or $(BUNDLED_IDP),$(filter-out none,$(or $(OPENCG_TEST_AUTH_MODE),oidc))),--keycloak)
# down/down-v always name `idp` and `rerank` so a Keycloak or reranker started
# earlier is removed too.
PROFILES_ALL := --profile dev --profile idp --profile rerank

# Production-shaped local stack (add-local-prod-profile): its own compose project
# and env files; never .env or .env.keycloak.
COMPOSE_LOCAL_PROD := docker compose -p opencg-local-prod \
	-f infra/compose/docker-compose.yml -f infra/compose/docker-compose.local-prod.yml \
	--env-file .env.local-prod --env-file .env.local-prod.keycloak --profile dev --profile idp

.PHONY: help chart-sync check-chart chart-package local-prod-init up-local-prod down-local-prod smoke-local-prod bootstrap idp-prod-check idp-restrict-registration up up-d up-hot up-obs down down-v logs ps db-apply opa-test opa-revision test test-mcp test-shared test-pipeline test-ingestion test-ui test-scripts lint typecheck format smoke smoke-cloud smoke-obs smoke-obs-negative e2e e2e-ui hydration-stress ingest-git backfill-descriptions backfill-understanding storybook storybook-a11y check-agent-guides check-docs check-dashboards check-alerts check-roadmap check-ui-guide screenshots check-service-env check-local-prod openspec-validate secrets-scan ci ci-static ci-stack api-key demo-up demo-seed demo-reset demo-smoke demo-corpus-smoke test-bench check-bench-workflows bench bench-report bench-target bench-public bench-public-report

help: ## Show this help
	@awk 'BEGIN {FS = ":.*##"; printf "Targets:\n"} /^[a-zA-Z0-9_-]+:.*?##/ {printf "  %-18s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

bootstrap: ## Install JS + Python deps (incl. dev tools: pytest, ruff, Playwright Chromium) locally
	pnpm install --frozen-lockfile
	uv sync --all-packages --frozen
	pnpm --filter @opencg/admin-ui exec playwright install chromium

up: ## Start the dev stack (foreground)
	@$(KEYCLOAK_ENV) $(KEYCLOAK_FLAG)
	$(COMPOSE) $(PROFILES) up

up-d: ## Start the dev stack (detached; adds the bundled Keycloak in oidc mode; RERANK=1 adds the reranker)
	@$(KEYCLOAK_ENV) $(KEYCLOAK_FLAG)
	$(COMPOSE) $(PROFILES) up -d

local-prod-init: ## Write .env.local-prod and .env.local-prod.keycloak with fresh random secrets (never overwrites)
	python3 scripts/local-prod-init.py

up-local-prod: ## Start the production-shaped local stack (preflight first; needs `make local-prod-init`)
	python3 scripts/check-production-env.py --compose .env.local-prod .env.local-prod.keycloak
	$(COMPOSE_LOCAL_PROD) up -d --wait

smoke-local-prod: ## Check a running local-prod stack (forced settings, ports, no dev users, 401s, registration, MCP retrieve)
	./tests/smoke/local-prod.sh

down-local-prod: ## Stop the local-prod stack; V=1 also deletes its volumes
	$(COMPOSE_LOCAL_PROD) down --remove-orphans $(if $(filter 1,$(V)),-v)

up-hot: ## OPTIONAL: dev stack with source mounted and file watchers (no rebuild on save; @opencg/shared edits need a build)
	@$(KEYCLOAK_ENV) $(KEYCLOAK_FLAG)
	$(COMPOSE) -f infra/compose/docker-compose.hot-reload.yml $(PROFILES) up -d --build

up-obs: ## OPTIONAL: dev stack + Prometheus/Alertmanager/Tempo/Loki/Grafana overlay (detached, ~1 GB more RAM)
	@./scripts/check-grafana-exposure.sh
	@$(KEYCLOAK_ENV) $(KEYCLOAK_FLAG)
	$(COMPOSE_OBS) $(PROFILES) up -d --wait

# The observability overlay's files are passed too, so its containers and
# volumes are removed whether or not it was applied; --remove-orphans catches
# the smoke/e2e overlay services.
down: ## Stop the stack (and any overlay, incl. observability) and remove containers
	$(COMPOSE_OBS) $(PROFILES_ALL) down --remove-orphans

down-v: ## Stop the stack (and any overlay) and DELETE volumes, incl. Prometheus/Alertmanager/Tempo/Loki/Grafana data
	$(COMPOSE_OBS) $(PROFILES_ALL) down -v --remove-orphans

logs: ## Tail logs
	$(COMPOSE) logs -f

ps: ## List services
	$(COMPOSE) ps

# Init scripts run only when the Postgres volume is first created. This applies
# one of them (all are re-runnable) to an existing volume, as the superuser the
# image created. .sh scripts run in the container's shell with its environment.
# 015_keycloak_db.sh goes through scripts/keycloak-env.sh, which first gives
# Postgres the Keycloak database password from .env.keycloak.
db-apply: ## Apply an init script to an existing Postgres volume: `make db-apply SQL=070_access_audit.sql`
	@test -n "$(SQL)" || { echo "usage: make db-apply SQL=<file in infra/postgres/init>" >&2; exit 2; }
	@f="infra/postgres/init/$(notdir $(SQL))"; test -f "$$f" || { echo "no such init script: $$f" >&2; exit 2; }; \
	echo "applying $$f"; \
	case "$$f" in \
	  */015_keycloak_db.sh) $(KEYCLOAK_ENV) --keycloak ;; \
	  *.sql) $(COMPOSE) --profile dev exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 --no-psqlrc -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"' < "$$f" ;; \
	  *.sh)  $(COMPOSE) --profile dev exec -T postgres bash -s < "$$f" ;; \
	  *) echo "unsupported init script type: $$f" >&2; exit 2 ;; \
	esac

test: test-mcp test-shared test-pipeline test-ingestion test-projector test-ui test-scripts ## Run all unit tests

test-mcp:
	pnpm --filter @opencg/mcp-server test

test-shared:
	uv run --package opencg-shared pytest packages/shared-py/tests

test-pipeline:
	uv run --package opencg-pipeline pytest services/pipeline/tests

test-ingestion:
	uv run --package opencg-ingestion pytest services/ingestion/tests

test-projector:
	uv run --package opencg-projector pytest services/projector/tests

test-ui:
	pnpm --filter @opencg/admin-ui test

test-scripts:
	uv run --package opencg-shared pytest scripts/tests

# The benchmark harness is its own uv project (bench/); its tests run offline with
# fakes and recorded responses: no stack, no keys, no model calls. Kept out of
# `make test`, so local runs don't need the bench environment; CI runs it as its
# own step in the static job.
test-bench: ## The benchmark harness's offline unit tests (no stack, no keys, no model calls)
	uv run --project bench --frozen pytest bench/tests

lint: ## Lint TS (eslint/tsc) and Python (ruff check + format check)
	pnpm --filter @opencg/shared build
	pnpm -r lint
	uv run ruff check .
	uv run ruff format --check .

typecheck: ## Type-check every TS package
	pnpm --filter @opencg/shared build
	pnpm -r typecheck

format:
	pnpm -r format
	uv run ruff format .

ingest-git: ## Ingest a git repo: `make ingest-git REPO=https://github.com/...`
	$(COMPOSE) exec ingestion uv run --package opencg-ingestion python -m opencg_ingestion.cli git "$(REPO)"

backfill-descriptions: ## Recompute entity descriptions from stored bodies (`DRY_RUN=1` writes nothing)
	$(COMPOSE) exec ingestion uv run --package opencg-ingestion python -m opencg_ingestion.cli backfill-descriptions $(if $(DRY_RUN),--dry-run,)

backfill-understanding: ## Generate document understandings with the chat model (`LIMIT=`, `FORCE=1`, `DRY_RUN=1`)
	$(COMPOSE) exec ingestion uv run --package opencg-ingestion python -m opencg_ingestion.cli backfill-understanding $(if $(LIMIT),--limit $(LIMIT),) $(if $(FORCE),--force,) $(if $(DRY_RUN),--dry-run,)

smoke: ## End-to-end smoke test (applies the overlays itself; OPENCG_TEST_AUTH_MODE=oidc (default) or none)
	./tests/smoke/run.sh

# Throwaway Postgres + Keycloak in their own compose projects and ports, from a
# generated env file: never reads .env or touches the dev stack. (Make itself
# still reads the three auth and port settings above from .env, as for every
# target; nothing here exports them, and the script drops OPENCG__* anyway.)
idp-prod-check: ## Prove the bundled Keycloak refuses anonymous client registration in production and with OPENCG__ENVIRONMENT unset
	./tests/smoke/idp-prod-check.sh

# One-time step for a staging/production realm imported before anonymous
# registration was turned off there (docs/OPERATIONS.md). Runs against the running
# stack's keycloak; deletes nothing. IDP_ADMIN_USER / IDP_ADMIN_PASSWORD replace
# the bootstrap admin; they are passed by name, never on a command line, and
# whenever either is set, so the script can refuse one without the other.
# $(value ...) tests them without expanding them: a `$(...)` in a password
# would otherwise run when make reads this line.
idp-restrict-registration: ## Turn anonymous client registration off in an existing bundled-Keycloak realm, then list unexpected clients
	$(COMPOSE) $(PROFILES_ALL) exec -T $(if $(or $(value IDP_ADMIN_USER),$(value IDP_ADMIN_PASSWORD)),-e IDP_ADMIN_USER -e IDP_ADMIN_PASSWORD) keycloak \
		sh -s < infra/keycloak/restrict-registration.sh

smoke-cloud: ## Bounded real-provider canary (requires chat API key)
	SMOKE_CHAT_MODE=cloud ./tests/smoke/run.sh

smoke-obs: ## OPTIONAL: smoke + observability overlay checks (Prometheus, Alertmanager, Tempo, Loki, Grafana)
	SMOKE_OBS=1 ./tests/smoke/run.sh

smoke-obs-negative: ## OPTIONAL: prove observability smoke checks go red on injected faults, then green
	./tests/smoke/obs-negative.sh

e2e: ## Admin UI e2e suite (Playwright); starts the stack if needed; OPENCG_TEST_AUTH_MODE=oidc (default) or none
	@$(KEYCLOAK_ENV) $(E2E_KEYCLOAK_FLAG)
	$(COMPOSE) $(PROFILES) up -d --wait --no-recreate
	pnpm --filter @opencg/admin-ui e2e

# Demo (add-showcase-seed-packs; docs/DEMO.md): the stack in oidc mode with the
# bundled Keycloak and the demo overlay, which mounts demo/packs into ingestion.
# OBS=1 adds the observability overlay (Prometheus, Tempo, Loki, Grafana) to the demo,
# and RERANK=1 the reranker.
DEMO_COMPOSE := docker compose -f infra/compose/docker-compose.yml \
	-f infra/compose/docker-compose.oidc.yml -f infra/compose/docker-compose.demo.yml \
	$(if $(OBS),-f infra/compose/docker-compose.observability.yml) \
	--env-file .env $(KC_ENV_FILE) --profile dev --profile idp $(RERANK_PROFILE)
PACK ?= all

demo-up: ## Start the demo stack (oidc mode, bundled Keycloak, demo overlay; OBS=1 adds Grafana, RERANK=1 the reranker)
	@env="$${OPENCG__ENVIRONMENT-$$(. ./scripts/keycloak-env.sh && kenv_get .env OPENCG__ENVIRONMENT 2>/dev/null)}"; \
	[ "$$env" = dev ] || { printf '✗ demo tooling runs only with OPENCG__ENVIRONMENT=dev (got %s)\n' "'$${env:-production}'" >&2; exit 1; }
	$(if $(OBS),@./scripts/check-grafana-exposure.sh)
	@$(KEYCLOAK_ENV) --keycloak
	@test -f demo/.api-keys.json || echo '[]' > demo/.api-keys.json
	@mkdir -p demo/.corpus
	$(DEMO_COMPOSE) up -d --wait

demo-seed: ## Seed demo personas and packs (PACK=wealth|payments|retail|all); CORPUS=juniper-bay[@<version>] adds the bulk corpus; PUBLIC_SET=<name> seeds a public benchmark set alone
	CORPUS="$(CORPUS)" CORPUS_DIR="$(CORPUS_DIR)" CORPUS_EXTRACT="$(CORPUS_EXTRACT)" PUBLIC_SET="$(PUBLIC_SET)" ./demo/scripts/seed.sh $(PACK)

demo-reset: ## Tombstone a demo pack's entities and concepts: make demo-reset PACK=...
	./demo/scripts/reset.sh $(PACK)

demo-corpus-smoke: ## Check a seeded bulk corpus: no leaks to demo-reader, answering-document hit rate (CORPUS=... or CORPUS_DIR=...)
	CORPUS="$(CORPUS)" CORPUS_DIR="$(CORPUS_DIR)" ./demo/scripts/corpus-smoke.sh

# Benchmark (add-benchmark-harness; docs/BENCHMARK.md). Run by hand with keys, never
# in pull-request CI. Arguments map to the harness CLI; empty ones are left out.
BENCH_ARGS = $(if $(ARMS),--arms $(ARMS)) $(if $(MODELS),--models $(MODELS)) \
	$(if $(RUNS),--runs $(RUNS)) $(if $(KINDS),--kinds $(KINDS)) $(if $(SLICE),--slice $(SLICE)) \
	$(if $(LIMIT),--limit $(LIMIT)) $(if $(RESUME),--resume $(RESUME)) \
	$(if $(filter 1,$(RETRY_MISSING)),--retry-missing) $(if $(CORPUS),--corpus $(CORPUS)) \
	$(if $(CONCURRENCY),--concurrency $(CONCURRENCY))
bench: ## Run the benchmark by hand: make bench ARMS=A3 MODELS=gemma SLICE=dev LIMIT=20 (see docs/BENCHMARK.md)
	uv run --project bench --frozen python -m opencg_bench run $(BENCH_ARGS)

bench-report: ## Score a run offline: make bench-report RUN=<id> [BASELINE=<id>] [KEEP=<A4 arm> [KEEP_TARGET=<metric>]] [REFRESH_REFERENCE=1] [STRICT=1] [REPRODUCE=1]
	@test -n "$(RUN)" || { echo "usage: make bench-report RUN=<run-id>" >&2; exit 2; }
	uv run --project bench --frozen python -m opencg_bench report --run $(RUN) \
	  $(if $(BASELINE),--baseline $(BASELINE)) $(if $(filter 1,$(STRICT)),--strict) \
	  $(if $(filter 1,$(REPRODUCE)),--reproduce) $(if $(KEEP),--keep $(KEEP)) \
	  $(if $(KEEP_TARGET),--keep-target $(KEEP_TARGET)) \
	  $(if $(filter 1,$(REFRESH_REFERENCE)),--refresh-reference) \
	  $(if $(CORPUS_DIR),--corpus-dir $(CORPUS_DIR))

# Public benchmark sets (add-public-benchmarks; docs/BENCHMARK.md), by hand, never in CI.
BENCH_PUBLIC_ARGS = $(if $(SET),--set $(SET)) $(if $(ARMS),--arms $(ARMS)) \
	$(if $(MODELS),--models $(MODELS)) $(if $(RUNS),--runs $(RUNS)) $(if $(SAMPLE),--sample $(SAMPLE)) \
	$(if $(LIMIT),--limit $(LIMIT)) $(if $(RESUME),--resume $(RESUME)) \
	$(if $(filter 1,$(RETRY_MISSING)),--retry-missing) $(if $(CONCURRENCY),--concurrency $(CONCURRENCY))
bench-public: ## Run a public set by hand: make bench-public SET=multihop-rag|fiqa [ARMS=...] [SAMPLE=...] (see docs/BENCHMARK.md)
	@test -n "$(SET)$(RESUME)" || { echo "usage: make bench-public SET=<name>" >&2; exit 2; }
	uv run --project bench --frozen python -m opencg_bench public-run $(BENCH_PUBLIC_ARGS)

bench-public-report: ## Score a public run offline: make bench-public-report RUN=<id> [BASELINE=<id>]
	@test -n "$(RUN)" || { echo "usage: make bench-public-report RUN=<run-id>" >&2; exit 2; }
	uv run --project bench --frozen python -m opencg_bench public-report --run $(RUN) \
	  $(if $(BASELINE),--baseline $(BASELINE))

bench-target: ## Fix a change's target metric before its scored run: make bench-target ARM=A4-<name> TARGET=<metric>
	@test -n "$(ARM)" && test -n "$(TARGET)" || { echo "usage: make bench-target ARM=<A4 arm> TARGET=<metric>" >&2; exit 2; }
	uv run --project bench --frozen python -m opencg_bench target --arm $(ARM) --target $(TARGET)

demo-smoke: ## Seed all packs with the chat stub, check persona split answers, reset
	./demo/scripts/smoke.sh

hydration-stress: ## Admin UI hydration stress check (needs a seeded stack; BROWSERS=7 CYCLES=30 by default)
	BROWSERS=$(or $(BROWSERS),7) CYCLES=$(or $(CYCLES),30) \
		pnpm --filter @opencg/admin-ui exec node scripts/hydration-stress.cjs

e2e-ui: ## Playwright UI mode; leaves the e2e overlay applied between runs
	@$(KEYCLOAK_ENV) $(E2E_KEYCLOAK_FLAG)
	$(COMPOSE) $(PROFILES) up -d --wait --no-recreate
	E2E_KEEP_OVERLAY=1 pnpm --filter @opencg/admin-ui e2e:ui

storybook: ## Build the admin UI Storybook (static output is gitignored)
	pnpm --filter @opencg/admin-ui build-storybook

storybook-a11y: storybook ## Axe on every admin UI story in both themes; accepted findings are in services/admin-ui/e2e/a11y-exceptions.ts
	pnpm --filter @opencg/admin-ui storybook-a11y

opa-test: ## OPA policy tests (`opa test`, base data plus the demo overlay), format + strict check, and the revision staleness check
	$(OPA_RUN) check --strict policies data demo
	$(OPA_RUN) fmt --list --fail policies
	$(OPA_RUN) test --verbose=false policies data demo
	python3 infra/opa/revision.py --check

api-key: ## Print a new dev-only API key and its key-file entry: `make api-key NAME=ci ROLES=reader`
	@python3 scripts/new-api-key.py "$(NAME)" "$(PRINCIPAL)" "$(or $(ROLES),reader)"

opa-revision: ## Recompute the OPA revisions (data/opencg.json, demo/opencg-demo.json) after editing a policy or data file
	python3 infra/opa/revision.py --write

check-agent-guides: ## Fail if the AGENTS.md / CLAUDE.md / .cursor/rules/opencg.mdc / .github/copilot-instructions.md bodies differ
	./scripts/check-agent-guides.sh

check-docs: ## Check README.md, CONTRIBUTING.md and docs/*.md against docs/STYLE.md
	python3 scripts/check-docs.py

BASE ?= origin/development

check-ui-guide: ## Fail if the branch changes admin UI pages or components without updating docs/ADMIN_UI.md (BASE=origin/development)
	python3 scripts/check-ui-guide.py --base $(BASE)

screenshots: ## Regenerate docs/images/admin-ui/*.png from a running, seeded demo stack (make demo-up && make demo-seed first; SCREENSHOTS_CORPUS_MARKER=<path> if the corpus was seeded from another checkout)
	@. ./scripts/keycloak-env.sh; \
	ui_port="$${OPENCG__ADMIN_UI__HOST_PORT:-$$(kenv_get .env OPENCG__ADMIN_UI__HOST_PORT 2>/dev/null)}"; \
	api_port="$${OPENCG__PIPELINE__HOST_PORT:-$$(kenv_get .env OPENCG__PIPELINE__HOST_PORT 2>/dev/null)}"; \
	curl -fsS -o /dev/null "http://localhost:$${ui_port:-3000}/" && curl -fsS -o /dev/null "http://localhost:$${api_port:-8000}/readyz" \
	  || { echo '✗ the demo stack is not reachable (admin UI and pipeline); run: make demo-up && make demo-seed' >&2; exit 1; }; \
	test -f "$${SCREENSHOTS_CORPUS_MARKER:-demo/.corpus/.seeded}" \
	  || { echo '✗ the Juniper Bay corpus is not loaded; run: make demo-up && make demo-seed CORPUS=juniper-bay' >&2; exit 1; }
	pnpm --filter @opencg/admin-ui exec playwright test -c playwright.screenshots.config.ts

check-roadmap: ## Fail if ROADMAP.md is malformed or out of step with openspec/changes/
	python3 scripts/check-roadmap.py

check-bench-workflows: ## Fail if any CI workflow runs the benchmark or seeds or checks the bulk corpus
	python3 scripts/check-bench-workflows.py

check-dashboards: ## Lint the Grafana dashboards (and promtool-check prometheus.yml when Docker is up)
	uv run --package opencg-shared python scripts/check-dashboards.py

check-alerts: ## Lint Prometheus alert rules, run promtool tests and check Alertmanager config
	uv run --package opencg-shared python scripts/check-alerts.py

check-chart: ## Lint, render and kubeconform the Helm chart and check what it renders (Docker, no cluster)
	uv run --package opencg-shared python scripts/check-chart.py

chart-package: ## Package the Helm chart into dist/ (Docker)
	mkdir -p dist
	docker run --rm -v "$(CURDIR)/deploy/helm:/charts:ro" -v "$(CURDIR)/dist:/out" alpine/helm:3.17.3 package /charts/opencg --destination /out

chart-sync: ## Write the OPA files and env allow-list the Helm chart carries (CHECK=1 fails if stale)
	uv run --package opencg-shared python scripts/sync-chart-files.py $(if $(CHECK),--check,)

check-service-env: ## Fail if compose gives an openCG service a setting its code doesn't read, or misses one it does
	uv run --package opencg-shared python scripts/check-service-env.py

check-local-prod: ## Fail if the rendered local-prod compose config loses a forced guard, publishes a data store or mounts source
	uv run --package opencg-shared python scripts/check-local-prod.py

openspec-validate: ## Strictly validate every OpenSpec change and spec
	$(OPENSPEC) validate --all --strict

# Branches and tags only: local tool refs (for example refs/t3/* checkpoints) are
# never pushed, and a fresh clone in CI has none.
secrets-scan: ## Scan the full git history of branches and tags for secrets (gitleaks, via Docker)
	docker run --rm -v "$(CURDIR):/repo" $(GITLEAKS_IMAGE) detect --source /repo --redact --no-banner \
		--log-opts="--branches --tags"

ci-static: lint typecheck test test-bench opa-test storybook-a11y check-agent-guides check-docs check-dashboards check-alerts check-roadmap check-service-env check-chart check-local-prod check-bench-workflows openspec-validate secrets-scan ## CI's static job, locally

ci-stack: ## CI's stack job, locally: start the stack, then smoke, e2e and demo-smoke (needs .env)
	@$(KEYCLOAK_ENV) --keycloak
	$(COMPOSE) $(PROFILES) up -d --wait
	$(MAKE) smoke
	$(MAKE) e2e
	$(MAKE) demo-smoke

ci: ci-static ci-stack ## The whole CI gate, locally
