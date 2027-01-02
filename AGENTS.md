# Open Context Graph — Agent guide

> **This file is the canonical agent guide. Its body is duplicated to `CLAUDE.md` (Claude Code), `.cursor/rules/opencg.mdc` (Cursor) and `.github/copilot-instructions.md` (GitHub Copilot), so every tool sees the same instructions. If you update one, update all four; `make check-agent-guides` fails if they differ.**

You are working on **Open Context Graph** (openCG) — an open-source, self-hostable enterprise context-engineering pipeline that exposes a private knowledge catalogue to any AI tool through MCP. Read this file before doing anything else.

## Project rule #1: OpenSpec is mandatory for every feature

**Every feature, deviation, or course-correction MUST go through the OpenSpec change workflow before any code is written.** No exceptions for "obvious" features. No inline annotations in another change's `tasks.md` to capture a scope cut. No undocumented architectural pivots.

This applies to:

- New features
- Scope cuts (e.g., picking a thin-MVP subset of a larger change)
- Architectural pivots discovered during implementation (e.g., "the chosen provider doesn't support the operation we need")
- Adding or removing significant dependencies
- Anything that adds, changes, or removes a requirement or scenario in the spec

**The workflow:**

1. `openspec new change <kebab-case-name>` — creates the scaffold; use the `ROADMAP.md` item's ID and set it to `proposed`. Link the two in the same PR: add `- **Change:** [proposal](./openspec/changes/<id>/proposal.md)` to the item, and start `proposal.md` with ``Roadmap item: [`<id>`](../../../ROADMAP.md#<id>)`` (`make check-roadmap` fails without both)
2. Write `proposal.md` — why + what + capabilities + impact
3. Write `design.md` (decisions with rationale, alternatives, risks, open questions) AND `specs/<capability>/spec.md` (testable WHEN/THEN scenarios using SHALL/MUST)
4. Write `tasks.md` — the implementation checklist organised by phase
5. `openspec validate <name> --strict` — MUST pass before you proceed
6. **Stop and show the user the proposal for explicit approval before implementing**
7. Implement phase by phase. Run tests as you go.
8. Run the smoke and e2e suites against the live stack (`make smoke`, `make e2e`)
9. Commit + push. When the change ships, `openspec archive <name>` and delete its `ROADMAP.md` item in the same PR

**Exception**: tiny fixes that don't change a requirement or scenario (typo, lint, dependency bump, perf tweak in an existing function) are code-only OK. When in doubt, write the proposal.

**The strict workflow is non-negotiable.** Skipping it created bugs and confusion early in the project. The user reset that expectation explicitly; honor it.

## Roadmap and in-flight changes

`ROADMAP.md` is the backlog: pick `ready` items, and each item's heading is its OpenSpec change name. Proposing a change sets its item to `proposed`, approval sets `in-progress`, and the archive PR deletes the item. `make check-roadmap` enforces this.

**Every proposal builds on the roadmap.** Before writing one, read `ROADMAP.md`: the item's Problem, Scope and `Depends on`, the summary at the top of its band (the current programme, its targets and how work is measured), and the neighbouring items, so the change neither duplicates nor pre-empts them. The proposal names its item and stays within its Scope; if the work needs more, change the roadmap item in the same PR and say why. If there is no item, add one first. Work outside Now needs a reason in the proposal.

In-flight changes: run `openspec list`. Shipped changes are archived under `openspec/changes/archive/` (including `add-foundation`, the original v0 vision, archived as superseded on 2026-11-27 with its open tasks moved to the roadmap); the merged baseline is in `openspec/specs/`. `main` is protected: changes land through pull requests with one approving review and green `static`, `stack`, `observability` and `dependency-review` checks.

## Stack at a glance

| Concern | Choice |
|---|---|
| Monorepo | `pnpm` + `uv` workspaces |
| MCP server | TypeScript (`@modelcontextprotocol/sdk`) |
| Pipeline, ingestion, workers | Python 3.12 (FastAPI, asyncpg, httpx) |
| Vector store | Qdrant |
| Catalog + audit + graph | PostgreSQL 16 + Apache AGE (graph extension) |
| Cache · admin UI sessions | Valkey |
| Identity · policy | Any OIDC issuer (`OPENCG__AUTH__MODE=oidc`; bundled Keycloak under the `idp` profile); OPA for entitlement + action decisions (`infra/opa/`) |
| Embeddings | Ollama (compose-internal `ollama` service, default `nomic-embed-text`) |
| Chat / generation | Ollama Cloud (`gemma4:31b` default, used by knowledge-graph text extraction) |
| Admin UI | Next.js 16 App Router (React 19) |
| Storybook | **`@storybook/react-vite`** (NOT `@storybook/nextjs`) |
| Tests | pytest, vitest, Playwright (admin UI e2e) |
| Compose | Docker, `dev` profile only |
| Observability | OpenTelemetry → Collector (always on); JSON logs on stderr from every service; Prometheus `v3.15.1`, Alertmanager `v0.35.1`, Tempo `3.1.1`, Loki `3.7.11`, Grafana `13.2.5` only in the opt-in overlay (`make up-obs`), never in the default stack |

## Project conventions

- **TypeScript imports**: the admin UI uses `bundler` moduleResolution; do NOT add `.js` extensions to app-code imports.
- **Python tests against asyncpg**: use a fake `_Pool` / `_Conn` pattern that records SQL + args. See `services/pipeline/tests/test_catalog.py` for the canonical example.
- **Admin UI components**: every shared component lives in `src/components/` and MUST have a `*.stories.tsx` neighbour. The `add-admin-vector-and-content` admin-ui spec is load-bearing on this rule.
- **Admin UI colours come from tokens**: semantic CSS variables in `services/admin-ui/src/app/globals.css` (light and dark), mapped in `tailwind.config.ts`. Lint rejects raw Tailwind palette classes (`text-emerald-600`) and hex colours in authored code; canvas code reads the variables with `getComputedStyle`. Need a new colour? Add a token in both themes, plus its contrast pair in `src/lib/tokens.test.ts`.
- **Client → pipeline calls**: client components go through Next route handlers under `src/app/api/proxy/...`. The pipeline URL is compose-internal, not reachable from the browser.
- **Compose ports**: use `${OPENCG__SERVICE__HOST_PORT:-default}` so collisions can be dodged via `.env`.
- **Compose environment**: no service has an `env_file`. Each openCG service's `environment:` lists exactly the settings its code reads; a bare `NAME:` passes a value through only when it is set. When code starts or stops reading a setting, update that list, and in Python read `opencg.yaml` settings through a variable named `cfg`. `make check-service-env` fails otherwise.
- **Audit logs are append-only**: enforced by triggers on `opencg.audit_log` and `opencg.graph_audit_log`. Don't UPDATE them; write a state-transition row instead.
- **Token accounting on every model call**: emit an OTel span attribute AND increment `opencg_tokens_total{stage,model,provider,tenant,direction}`. The spec's "per-stage token accounting" requirement is non-negotiable.
- **Metrics and dashboards**: every service serves `/metrics`; metric families live in `packages/shared-py/src/opencg_shared/metrics.py` (the MCP server mirrors two in `services/mcp-server/src/metrics.ts`). Ingestion runs in Prometheus multiprocess mode, so use only counters and histograms there (a gauge needs a `multiprocess_mode`). Dashboards are JSON in `infra/grafana/dashboards/`; `make check-dashboards` fails on an `opencg_*` metric the shared module doesn't define. The observability overlay is opt-in: never add Prometheus, Alertmanager, Tempo, Loki, Grafana or a log shipper to the default `dev` stack or the `stack` CI job.
- **Alerting**: alert rules (`infra/prometheus/rules/opencg.rules.yml`) query only shared metric families (plus `up`) and keep allowlisted labels only (`job`, `tool`, `stage`, `provider`, `model`, `error_code`, `action`); run `make check-alerts` to verify rules, `promtool test rules` and Alertmanager config.
- **Logging**: log through the shared loggers only: `logging.getLogger(__name__)` in Python (`opencg_shared.logs` formats it; structured fields go in `extra={"fields": {...}}`), `log()` from `services/mcp-server/src/logger.ts` or `services/admin-ui/src/lib/log.ts` in TypeScript; no `print` or `console.*` on the server side. Lines are JSON on stderr, never stdout. Never log query text, chunk or document content, titles, model prompts or output, request bodies or secrets; on a document-processing failure log the exception type and the document's identifier, not the message. The redactor (`packages/shared/log-redaction-cases.json`, run by both languages' tests) is a second line of defence, not a licence. Python services never set a global OTel logger provider (FastAPI would export unredacted exception records).
- **Best-effort extraction**: ingest-time chat-model calls (the knowledge-graph text extractor) MUST NOT fail the ingest on extractor errors. Log + counter + continue.
- **Admin UI guide**: A pull request that changes what an admin UI page shows or does updates `docs/ADMIN_UI.md` and reruns `make screenshots`; for a change with nothing visible, add the commit trailer `UI-guide: unchanged (<reason>)`.

## Writing documentation

The README is for someone deciding whether to use openCG and trying it for the first time, not for its builders. Reference material belongs in `docs/`, contributor material in `CONTRIBUTING.md`, and project history in `CHANGELOG.md` and `openspec/`. Before editing any Markdown outside `openspec/`, read `docs/STYLE.md`. It has the audiences, the fixed README outline and these rules:

1. Lead with the reader's outcome: the first paragraph says what the page is for and who should read it.
2. Explain before you reference: a concept, a table or a diagram comes before routes, columns or flags.
3. Use plain words: no change names, archive dates or stage jargon in the README or `docs/`; define terms on first use.
4. Keep paragraphs short (about five sentences or 120 words, one idea each), in active voice, addressing the reader as "you".
5. Number the steps, one action each, prerequisites first, and say what success looks like.
6. Make commands copy-pasteable from the repo root, with placeholders written as `<repo-url>`.
7. Give every fenced code block a language tag.
8. Give every image alt text, and prefer Mermaid diagrams.
9. Link, don't duplicate: one home per fact.
10. Use Canadian spelling: catalogue, organisation, behaviour, licence (the noun).

A new file in `docs/` needs a row in the README's Documentation table. Run `make check-docs` before committing documentation; CI runs it in the `static` job.

## Where stuff lives

```text
openspec/changes/<name>/            in-flight changes (proposal + design + specs + tasks)
openspec/specs/                     merged spec baseline
openspec/project.md                 project context loaded by OpenSpec skills
packages/shared/                    TS wire types
packages/shared-py/                 Python mirrors + OTel + Prom + config loader
services/mcp-server/                TS stdio MCP server + HTTP health endpoints
services/pipeline/                  FastAPI retrieve + admin + (soon) graph routes
services/ingestion/                 FastAPI + Click CLI
services/admin-ui/                  Next.js 16 admin UI + Storybook
infra/postgres/                     Dockerfile + init SQL (010_, 020_, ...)
infra/opa/                          OPA policies (Rego), data and policy tests
infra/keycloak/                     bundled Keycloak realm import + entrypoint
infra/ollama/                       entrypoint + healthcheck scripts
infra/otel/                         collector config (+ otel-collector.tempo.yaml and otel-collector.loki.yaml for the overlay)
infra/loki/                         loki.yaml, single binary, 72 h retention (observability overlay only)
infra/alertmanager/                 alertmanager.yml, safe no-op receivers by default (observability overlay only)
infra/prometheus/                   prometheus.yml + rules/opencg.rules.yml & opencg.rules.test.yml (observability overlay only)
infra/tempo/                        tempo.yaml, Tempo 3 monolithic (observability overlay only)
infra/grafana/                      provisioning/ + dashboards/*.json (observability overlay only)
infra/compose/docker-compose.yml    the v0 dev profile
deploy/helm/opencg/                 Helm chart (docs/KUBERNETES.md); files/ is generated by `make chart-sync`
infra/compose/docker-compose.oidc.yml  test overlay: every service in oidc mode against the bundled Keycloak (OPENCG_TEST_AUTH_MODE=oidc, the default)
infra/compose/docker-compose.observability.yml  opt-in Prometheus/Alertmanager/Tempo/Loki/Grafana overlay (make up-obs)
infra/compose/docker-compose.local-prod.yml  production-shaped overlay: forced guards, own env files .env.local-prod[.keycloak], only admin UI/MCP/Keycloak published (make up-local-prod)
infra/compose/docker-compose.hot-reload.yml  opt-in file-watcher overlay for dev (make up-hot)
scripts/check-production-env.py     env-file preflight for production-shaped settings; local-prod-init.py, check-local-prod.py (make check-local-prod)
tests/smoke/local-prod.sh           live local-prod check (make smoke-local-prod)
tests/smoke/run.sh                  end-to-end smoke (helpers in tests/smoke/lib.sh); SMOKE_OBS=1 = make smoke-obs
tests/smoke/obs-negative.sh         observability negative checks (make smoke-obs-negative); fault overrides in tests/smoke/faults/
scripts/                            check-agent-guides.sh, check-docs.py, check-dashboards.py, check-alerts.py, check-roadmap.py, check-service-env.py (+ tests/)
services/admin-ui/e2e/              Playwright e2e suite (make e2e); scripts/hydration-stress.cjs (make hydration-stress)
demo/                               synthetic demo packs, personas and demo-seed/reset/smoke scripts (docs/DEMO.md)
infra/compose/docker-compose.demo.yml  demo overlay: packs mounted into ingestion, persona API keys file
.github/                            CI workflow, Dependabot, ruleset, templates
docs/                               README's reference: ARCHITECTURE, API, MCP, OPERATIONS (runbook), ADMIN_UI (using the admin UI), DEMO, CONNECTORS and MODEL_PROVIDERS (extension guides), STYLE (doc rules)
```

## Secrets

- `.env` is gitignored. NEVER commit it.
- `.env.keycloak` (the bundled Keycloak's secrets, template `.env.keycloak.example`) is gitignored too. NEVER commit it. Never open, print or copy either file: work from `.env.example` and `.env.keycloak.example`. Keycloak-only secrets never go in `.env`: `make` refuses them there.
- The Ollama Cloud API key in `.env` is **chat-only** — Cloud's `/api/embed` is gated on the reference account (probe documented in `openspec/changes/archive/2026-11-10-bootstrap-thin-mvp/design.md` D1). Don't try to use it for embeddings.
- Run `git diff --cached | grep -iE "bearer [a-zA-Z0-9]{20,}|sk-[a-zA-Z0-9]{20,}|<your-known-key>"` before pushing.

## Quickstart

```bash
cp .env.example .env
make up-d                                                    # build + start
make ingest-git REPO=https://github.com/anthropics/anthropic-cookbook
make smoke && make e2e                                       # end-to-end verification
make up-obs && make smoke-obs                               # OPTIONAL: Prometheus/Tempo/Loki/Grafana (Grafana on :3030)
open http://localhost:3000                                   # admin UI
```

Admin UI pages: `/` (overview), `/graph`, `/ontology` (kinds and concepts), `/vectors`, `/entities`, `/queries`, `/ingestion`, `/chat` (ask a question), `/agent` (run an agent), `/help` (help and status). How to use them is in `docs/ADMIN_UI.md`.

## Common gotchas (learned the hard way)

- **Apache AGE image tags** look like `release_PG16_1.6.0`. There is no `PG16_latest` tag.
- **Ollama image tags** are `0.30.x`. There is no `0.5` tag.
- **Postgres init script ordering**: our SQL files start at `010_` so Apache AGE's own bundled `00-create-extension-age.sql` runs first. Don't rename our files back to `00X_` or you'll fight a duplicate-extension error.
- **`uv sync --package X --package Y` does not work**. Use `uv sync --all-packages` or one `--package` at a time.
- **Storybook 8 + Next**: `@storybook/nextjs` chokes on a Next webpack hook (found on 15.5). We use `@storybook/react-vite` with tiny `next/link` + `next/navigation` mocks in `.storybook/mocks/`.
- **Bumping Next.js**: `next build` rewrites `services/admin-ui/tsconfig.json` and `next-env.d.ts`; commit them with the bump. Run the full `make hydration-stress` on every Next or React bump (issue #2 only showed under concurrent load).
- **Compose shell-var escaping**: use `$$VAR` inside healthcheck CMD-SHELL strings so the container shell — not docker compose — evaluates the substitution.
- **Auth host ports**: OPA debugging port 8281 (8181 is the MCP server), bundled Keycloak 8380 (8080 collides, see below). Both via `OPENCG__OPA__HOST_PORT` / `OPENCG__KEYCLOAK__HOST_PORT`.
- **Auth defaults fail safe**: an unset `OPENCG__ENVIRONMENT` means `production` (API keys refused); `none` auth mode refuses non-loopback `OPENCG__BIND_ADDRESS`. Every new pipeline route needs an entry in `services/pipeline/src/opencg_pipeline/security.py` `ROUTE_ACTIONS` (a unit test fails otherwise). After editing `infra/opa/`, run `make opa-revision && make opa-test && make chart-sync` (the Helm chart carries copies of the policy files).
- **Keycloak registration**: the bundled realm allows anonymous client registration only when imported for `dev`/`test`; `infra/keycloak/entrypoint.sh` sets the anonymous Max Clients Limit to 0 otherwise. Never delete the anonymous registration policies to turn it off (with none, Keycloak applies none). After bumping the Keycloak image, run `make idp-prod-check`; an existing realm is fixed with `make idp-restrict-registration`.
- **Port 8080 collision** on the user's machine (something called `nominatim` runs there). The MCP server uses host port 8181, configurable via `OPENCG__MCP__HOST_PORT`.
- **asyncpg + JSONB columns**: serialise dicts with `json.dumps(...)` before binding. Otherwise: `invalid input for query argument: expected str, got dict`.
- **MEMORY.md and per-user memory** live in `~/.claude/projects/...`, NOT in the repo. A new session won't see them. That's why this file exists.

## Working with the spec from the CLI

```bash
openspec list                                  # in-flight changes
openspec list --specs                          # archived baseline
openspec show add-knowledge-graph              # render a change
openspec validate <name> --strict              # MUST pass before implementation
openspec status --change <name>                # progress
```

When you finish implementing a change, the workflow ends with `openspec archive <name>` (consult the OpenSpec skill files in `.claude/skills/openspec-archive-change/` for the full procedure). It merges the change's spec deltas into `openspec/specs/`; use `--skip-specs` only for a change archived as superseded.

## When in doubt

Stop. Ask the user. The OpenSpec workflow exists so the user has a chance to course-correct before code is written. Use it.
