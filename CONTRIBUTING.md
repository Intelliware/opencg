# Contributing to openCG

Thanks for helping. This guide covers getting a working checkout, the OpenSpec workflow every change goes through, how to run each test tier, and what a pull request needs.

By taking part you agree to follow the [Code of Conduct](./CODE_OF_CONDUCT.md). Report security problems privately, as described in [`SECURITY.md`](./SECURITY.md), not in issues.

## Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Docker with Compose v2 | a recent v2 release | Runs the whole stack. The first start downloads the service images and the 262 MB embedding model. |
| Node.js | 22 (20 or newer works) | `corepack enable` provides the pnpm version pinned in `package.json`. |
| pnpm | 9 | Via corepack. |
| Python | 3.12 | uv installs it if it is missing. |
| [uv](https://docs.astral.sh/uv/) | recent | Python workspaces and the dev tools (pytest, ruff). |
| make, git, curl | any | |

## Getting started from a fresh clone

```bash
git clone https://github.com/Intelliware/opencg.git && cd opencg
make bootstrap        # pnpm + uv installs from the lockfiles, plus Playwright's Chromium
cp .env.example .env  # local defaults; change the passwords before sharing the stack
make up-d             # build and start the stack (dev profile)
make smoke            # end-to-end check against the running stack, about 10 s
open http://localhost:3000
```

Every published port binds to `127.0.0.1` and can be moved in `.env` if something else already uses it. For example, set `OPENCG__ADMIN_UI__HOST_PORT=3100` or `OPENCG__POSTGRES__HOST_PORT=15432`. The full list is in `.env.example` and [`docs/OPERATIONS.md`](./docs/OPERATIONS.md).

`make help` lists every target.

While you edit a service, `make up-hot` runs the dev stack with your `src` folders mounted and a file watcher in each service, so a saved change reloads without a rebuild (edits to `packages/shared` still need `docker compose build`). Run `make up-d` before you open a pull request, since smoke, e2e and CI use built images. To see openCG run the way production does, use `make local-prod-init` and `make up-local-prod` (see [`docs/OPERATIONS.md`](./docs/OPERATIONS.md), "Production-shaped local stack").

## Picking up work

[`ROADMAP.md`](./ROADMAP.md) is the backlog. Pick an item with status `ready`, preferably from **Now**, and check what it depends on. Its heading is the name of the OpenSpec change you'll create. To suggest something that isn't there, add an item in a pull request or open a feature proposal issue.

- **Starting:** in your proposal PR, set the item to `proposed`, add yourself as `Owner`, and link the two: the item's `Change` field links to `proposal.md`, and a `Roadmap item:` line at the top of the proposal links back to the item.
- **Approved:** set it to `in-progress`.
- **Shipped:** the PR that runs `openspec archive <id>` deletes the item. The CHANGELOG and `openspec/changes/archive/` record it from then on.

`make check-roadmap` (part of `make ci-static`) fails if the roadmap and `openspec/changes/` disagree, and says how to fix it.

## The OpenSpec workflow (required)

Every feature, scope change, architectural pivot, significant dependency change, or anything that adds, changes or removes a requirement goes through an [OpenSpec](https://github.com/Fission-AI/OpenSpec) change **before code is written**:

1. Read the item in [`ROADMAP.md`](./ROADMAP.md), the summary at the top of its band and its dependencies. The proposal builds on that item and stays within its Scope; change the item in the same pull request if it must grow.
2. `openspec new change <kebab-case-name>`, using the roadmap item's ID, and set the item to `proposed` (add an item first if there isn't one)
3. Write `proposal.md`: why, what changes, affected capabilities, impact.
4. Write `design.md` (decisions with alternatives, risks, open questions) and `specs/<capability>/spec.md` (requirements using SHALL/MUST, each with testable WHEN/THEN scenarios).
5. Write `tasks.md`: the implementation checklist, grouped by phase.
6. `openspec validate <name> --strict` must pass.
7. Open the proposal for review and get agreement **before implementing**.
8. Implement phase by phase, ticking tasks as you go. Anything you discover along the way is recorded in the change, not worked around silently.
9. Run the smoke and e2e suites against a live stack.
10. When it ships, `openspec archive <name>` merges the change's spec deltas into `openspec/specs/`; delete the item from `ROADMAP.md` in the same PR.

Tiny fixes that change no requirement or scenario (a typo, a lint fix, a dependency bump) can go straight to code. When in doubt, write the proposal.

The OpenSpec CLI is pinned in the Makefile (`make openspec-validate` runs it with `npx`), so you don't need a global install. Useful commands are `openspec list`, `openspec show <name>` and `openspec list --specs`.

## Tests

| Tier | Command | Needs the stack | What it covers |
|---|---|---|---|
| Lint | `make lint` | no | ESLint and `tsc` for TypeScript; `ruff check` and `ruff format --check` for Python |
| Type-check | `make typecheck` | no | Every TypeScript package, including the e2e suite |
| Unit | `make test` | no | vitest (MCP server, admin UI) and pytest (shared, pipeline, ingestion) |
| Storybook | `make storybook` | no | Static build of every component story |
| Storybook accessibility | `make storybook-a11y` | no | Builds Storybook, then runs axe on every story in both themes; accepted findings are listed in `services/admin-ui/e2e/a11y-exceptions.ts` |
| Smoke | `make smoke` | yes | Ingests a uniquely named fixture with a deterministic chat stub, then checks retrieval, audit, vector search, tombstoning, the graph and telemetry |
| End-to-end | `make e2e` | yes (started if needed) | Playwright against the admin UI in Chromium |
| Observability smoke | `make smoke-obs` | yes, with `make up-obs` | The smoke test plus Prometheus, Alertmanager, Tempo, Loki and Grafana, including alert rules, watchdog delivery, log-to-trace links and content checks |
| Dashboards and alerts | `make check-dashboards`, `make check-alerts` | no (Docker for promtool/amtool) | Grafana dashboard metrics/UIDs, Prometheus alert rules, `promtool test rules` and `amtool check-config` |
| Observability negative | `make smoke-obs-negative` | yes, with `make up-obs` | Injects observability config faults to prove `make smoke-obs` fails, then restores and checks green |
| Keycloak production check | `make idp-prod-check` | no (Docker only; starts its own throwaway Postgres and Keycloak) | The bundled Keycloak refuses anonymous client registration when its realm is imported for production or with `OPENCG__ENVIRONMENT` unset, and administrators can still register clients |
| Docs and guides | `make check-docs`, `make check-agent-guides` | no | Documentation rules from [`docs/STYLE.md`](./docs/STYLE.md); the four agent guides match |
| Compose settings | `make check-service-env` | no | Each openCG service in the compose files gets exactly the settings its code reads, and every `.env.example` line reaches something |

`make ci-static` runs everything that doesn't need Docker services, exactly as CI's `static` job does. `make ci-stack` starts the stack and runs smoke and e2e, like CI's `stack` job. `make ci` runs both.

In CI, `static` and `dependency-review` run on every pull request. The full-stack `stack` job (smoke and e2e) and the `observability` job (`make smoke-obs`) run on pull requests into `main`, on pushes to `main` and nightly. The `observability-negative` job (`make smoke-obs-negative`) runs nightly and on manual dispatch. The `idp-prod-check` workflow runs `make idp-prod-check` only on pull requests that change `infra/keycloak/`, `infra/compose/docker-compose.yml`, Keycloak's database script or the check itself.

### Bumping the Keycloak image

Dependabot opens a pull request each week when a new Keycloak image is out. The bundled Keycloak turns anonymous client registration off in production through a realm policy, and a new version could change how that policy behaves. Check it before you merge:

1. Change the `keycloak` image tag in `infra/compose/docker-compose.yml`, or check out Dependabot's branch.
2. Run `make idp-prod-check`. It needs Docker but not the dev stack, and it leaves nothing behind.
3. Run `make smoke` against a stack with `keycloak` recreated, which checks that local MCP clients still register themselves in `dev`.

Success looks like `✓ idp-prod-check: anonymous client registration is off for production unset` and a green smoke. The `idp-prod-check` workflow runs the same check on the pull request.

### Running the e2e suite

```bash
make e2e      # headless Chromium; the report is in services/admin-ui/playwright-report/
make e2e-ui   # Playwright's UI mode, for writing and debugging tests
```

What the suite does:

- **Overlays.** It applies the smoke and e2e compose overlays (`infra/compose/docker-compose.{smoke,e2e}.yml`). These add a deterministic chat stub and point ingestion's extraction at it, so no external provider is ever called.
- **Run-scoped data.** It seeds its own uniquely named fixture. Every assertion and every change it makes (tombstones, promotions, vocabulary edits) targets only that run's data, so it is safe on a stack you use day to day.
- **Pruning.** Before it seeds, it prunes the fixture copies earlier smoke and e2e runs left behind, as `make smoke` does (see [Full smoke and cloud canary](docs/OPERATIONS.md#full-smoke-and-cloud-canary)). It touches nothing outside those copies. Don't run `make smoke` and `make e2e` at the same time: each recreates the ingestion container the other is using.
- **Teardown.** On teardown it puts ingestion back on your `.env` chat settings. Set `E2E_KEEP_OVERLAY=1` to skip that when re-running often, as `make e2e-ui` does.
- **Auth mode.** `OPENCG_TEST_AUTH_MODE` (default `oidc`) runs smoke and e2e against the bundled Keycloak and OPA: e2e signs in as `alice` (admin) and `bob` (reader) and covers sign-in, a reader's denied action, attribution and sign-out. `OPENCG_TEST_AUTH_MODE=none` is the lighter path; it skips those tests and runs the "unauthenticated banner" test instead.
- **More browsers.** `E2E_ALL_BROWSERS=1` adds Firefox and WebKit locally.

Specs live in `services/admin-ui/e2e/`. Locate elements by role, label or a run-scoped ID, never by position or "the first row". Assert on DOM state, not on canvas pixels: the graph map is a canvas, so test its side panel instead.

## Project conventions

The agent guide ([`AGENTS.md`](./AGENTS.md)) holds the full list. The ones reviewers check most:

- A new connector or model provider adapter follows [`docs/CONNECTORS.md`](./docs/CONNECTORS.md) or [`docs/MODEL_PROVIDERS.md`](./docs/MODEL_PROVIDERS.md), and each guide has a test that fails when it falls behind its interface.
- Admin UI components live in `services/admin-ui/src/components/`, and each has a `*.stories.tsx` neighbour.
- Browser code reaches the pipeline only through Next route handlers under `src/app/api/proxy/`.
- Every model call records token usage on its OTel span and in `opencg_tokens_total`.
- The audit logs are append-only, enforced by triggers. Write a new state-transition row instead of updating one.
- Ingest-time extraction is best-effort: an extractor failure is logged and counted, and never fails the ingest.
- Python tests against asyncpg use the fake `_Pool`/`_Conn` pattern (see `services/pipeline/tests/test_catalog.py`).
- New compose ports use `${OPENCG__<SERVICE>__HOST_PORT:-default}` and bind to `${OPENCG__BIND_ADDRESS:-127.0.0.1}`.

`AGENTS.md`, `CLAUDE.md`, `.cursor/rules/opencg.mdc` and `.github/copilot-instructions.md` must keep identical bodies; `make check-agent-guides` enforces it.

## Changing the admin UI

A pull request that changes what an admin UI page shows or does updates `docs/ADMIN_UI.md` and reruns `make screenshots`; for a change with nothing visible, add the commit trailer `UI-guide: unchanged (<reason>)`. `make check-ui-guide` runs the same check as CI, and `make screenshots` needs a seeded demo stack (`make demo-up && make demo-seed`).

## Writing documentation

The README is for someone deciding whether to use openCG and trying it for the first time; reference material belongs in `docs/`. Follow [`docs/STYLE.md`](./docs/STYLE.md), and run `make check-docs` before you commit documentation changes.

## Commits and pull requests

- Branch from `main`, and keep each pull request to one OpenSpec change or one small fix.
- Write commit messages in the imperative ("Add …", "Fix …"), with a body explaining why. Reference the change and task numbers where they apply, such as `prepare-open-source-release 4.12`.
- Never commit `.env`, `.env.keycloak` or any real credential. CI runs gitleaks over the whole history (`make secrets-scan` locally).
- Fill in the pull request template. CI must be green: `static` and `dependency-review` on every PR, plus `stack` (smoke and e2e) on PRs into `main`. Merging into `main` needs one approving review with all review threads resolved.
- When a change ships, archive it in the same pull request or the next one.
