# release-readiness Specification

## Purpose

Keep openCG releasable as an open-source project: a fresh clone builds, tests and runs with documented commands; CI gates every change, including a full-stack smoke and end-to-end run; secrets and known critical or high vulnerabilities are kept out of releases; the defaults are safe for local use; and the community files and docs match the running system.

## Requirements

### Requirement: Fresh-clone contract

With only Docker, Node 20+, pnpm and uv installed, a contributor SHALL be able to run `make bootstrap`, `make lint`, `make typecheck`, `make test`, `make up-d`, `make smoke` and `make e2e` from a fresh clone, in that order, with every command exiting 0. No command may rely on globally installed Python or Node tools beyond those four prerequisites.

#### Scenario: Python test tooling installs with the workspace

- **WHEN** a contributor runs `make bootstrap` on a fresh clone
- **THEN** `uv run pytest` and `uv run ruff` are both available without further installs

#### Scenario: Whole-repo gate

- **WHEN** a contributor runs `make ci` on a healthy stack
- **THEN** lint, type-check, unit tests, the Storybook build, smoke and e2e all run, and the target exits non-zero if any fails

### Requirement: Continuous integration gates

The repository SHALL run GitHub Actions workflows that execute lint, type-check, unit tests (TypeScript and Python), OPA policy tests (`make opa-test`, run through the pinned OPA image so no new host tool is needed), the Storybook build and secret scanning on every push and pull request. A full-stack job running compose, smoke and the admin UI e2e suite SHALL run on pull requests targeting `main`, on a nightly schedule and on manual dispatch. The full-stack job MUST run smoke and e2e with the test auth mode `oidc`, against the bundled Keycloak IdP and OPA, and MUST NOT depend on an external IdP.

#### Scenario: Static failures block the PR

- **WHEN** a pull request introduces a ruff error, a TypeScript type error, a failing unit test, a failing or stale-revision policy test, or a broken story
- **THEN** the `static` job fails and its required status check blocks merging

#### Scenario: Full-stack failures are diagnosable

- **WHEN** the full-stack job fails
- **THEN** compose service logs (including the `opa` and `keycloak` services) and the Playwright report are uploaded as artifacts

#### Scenario: Full stack runs the real auth path

- **WHEN** the full-stack job runs on a pull request to `main`
- **THEN** smoke and e2e run with `OPENCG__AUTH__MODE=oidc` against the bundled Keycloak and pass without network access to any IdP outside the stack

### Requirement: Secret scanning

CI SHALL run gitleaks over the pushed commits, and the full history SHALL pass a gitleaks scan before the first tagged release. A `make secrets-scan` target MUST run the same scan locally.

#### Scenario: Committed key is rejected

- **WHEN** a commit adds a string matching a provider API-key pattern
- **THEN** the secret-scan step fails and names the file and line

### Requirement: No known critical or high vulnerabilities at release

A tagged release SHALL have no open critical or high-severity Dependabot alerts on its default branch. Each remaining alert MUST either be fixed by upgrading or overriding the affected dependency, or be dismissed in GitHub with a written justification (for example, a vulnerable code path that is unreachable, or a development-only tool that is never exposed). CI MUST fail when a pull request introduces a dependency with a known critical or high vulnerability.

#### Scenario: Release is blocked by a critical advisory

- **WHEN** the default branch has an open critical or high Dependabot alert with no recorded dismissal
- **THEN** release task 8.4 is not satisfied and no tag is created

#### Scenario: PR introduces a vulnerable dependency

- **WHEN** a pull request adds or downgrades a dependency to a version with a known critical or high advisory
- **THEN** the dependency-review check fails and names the package and advisory

### Requirement: Safe network defaults

By default, every host port published by the compose stack SHALL bind to `127.0.0.1` and SHALL be configurable through an `OPENCG__<SERVICE>__HOST_PORT` variable. Database credentials MUST come from `.env` rather than literals in the compose file. Services used only for smoke or e2e MUST NOT start under the default `dev` profile.

#### Scenario: Data stores are not exposed on the LAN

- **WHEN** the stack is started with the default `.env`
- **THEN** Postgres, Qdrant, Valkey and Ollama accept connections on loopback only

#### Scenario: Smoke stub is opt-in

- **WHEN** an operator runs `make up-d`
- **THEN** the `smoke-chat` service is not started and the smoke fixture is not mounted into ingestion

### Requirement: Community and governance files

The repository SHALL include `CONTRIBUTING.md` (including the OpenSpec workflow and the fresh-clone commands), `SECURITY.md` (private disclosure route and a list of known stopgaps), `CODE_OF_CONDUCT.md`, `CHANGELOG.md`, issue and pull-request templates, and a `LICENSE` naming the agreed copyright holder.

#### Scenario: Contributor finds the workflow

- **WHEN** a new contributor opens `CONTRIBUTING.md`
- **THEN** it explains the OpenSpec proposal workflow, the `make` targets and how to run the e2e suite

### Requirement: Documentation matches the running system

The README, `docs/OPERATIONS.md` and the agent guides (`AGENTS.md`, `CLAUDE.md`, `.cursor/rules/opencg.mdc`) SHALL agree with the compose defaults, the Makefile and `openspec list`. The three agent guides MUST be identical in body.

#### Scenario: Documented ports are real

- **WHEN** a user follows the README's MCP HTTP instructions with the default `.env`
- **THEN** the documented URL responds from the MCP server

#### Scenario: Agent guides stay in sync

- **WHEN** CI compares the bodies of `AGENTS.md`, `CLAUDE.md` and `.cursor/rules/opencg.mdc` (ignoring front matter)
- **THEN** they are identical

### Requirement: Admin UI guide

The repository SHALL have a single admin UI guide, `docs/ADMIN_UI.md`, describing each admin UI page with a screenshot, its purpose and what each role can do there, and the README SHALL have a `## See it in action` section, after `## Try the demo`, with screenshots of the main pages that link to the guide. Every screenshot MUST have alt text and MUST be at most 600 KB.

#### Scenario: README shows the UI

- **WHEN** a reader opens the README on GitHub
- **THEN** the `See it in action` section shows screenshots of at least the overview, a query's audit trail, the knowledge graph and an entity page
- **AND** each links to its section of `docs/ADMIN_UI.md`

#### Scenario: Oversized screenshot

- **WHEN** a PNG under `docs/images/` exceeds 600 KB
- **THEN** `make check-docs` fails naming the file

### Requirement: Reproducible screenshots

`make screenshots` SHALL regenerate every screenshot in `docs/images/admin-ui/` from a running demo stack, signed in through the bundled identity provider, in a fixed viewport, scale, theme, locale and time zone with reduced motion, choosing records by content rather than by ID. It MUST fail when a captured page shows an error state, a not-found page or the unauthenticated banner.

#### Scenario: Fresh demo stack

- **WHEN** a contributor runs `make demo-up && make demo-seed` on a fresh clone and then `make screenshots`
- **THEN** every screenshot in the guide is rewritten without editing the script

#### Scenario: Broken page

- **WHEN** a page renders a not-found page during capture
- **THEN** `make screenshots` exits non-zero naming that page

### Requirement: Admin UI changes update the guide

On pull requests, CI SHALL fail when the change modifies admin UI pages or components (`services/admin-ui/src/app/**` or `services/admin-ui/src/components/**`, excluding `services/admin-ui/src/app/api/**` route handlers, tests and stories) without changing `docs/ADMIN_UI.md` or `docs/images/admin-ui/`, unless a commit carries the trailer `UI-guide: unchanged (<reason>)`. The agent guides, `CONTRIBUTING.md` and the pull request template SHALL state this rule.

#### Scenario: UI change without a guide update

- **WHEN** a pull request edits `services/admin-ui/src/app/entities/page.tsx` and neither `docs/ADMIN_UI.md` nor any file under `docs/images/admin-ui/`
- **THEN** the `static` job fails and names the changed UI file

#### Scenario: Test-only change

- **WHEN** a pull request changes only `*.test.tsx` and `*.stories.tsx` files in the admin UI
- **THEN** the check passes

#### Scenario: Waived refactor

- **WHEN** a pull request renames a component with no visible change and a commit says `UI-guide: unchanged (rename only)`
- **THEN** the check passes and prints the reason

#### Scenario: Route handler only

- **WHEN** a pull request changes only `services/admin-ui/src/app/api/proxy/...`
- **THEN** the check passes

### Requirement: A waiver covers only earlier changes

A `UI-guide: unchanged (<reason>)` waiver SHALL cover only the UI files changed by the branch's own non-merge commits up to and including the most recent waiver commit. UI files changed by later commits MUST have a guide update or a new waiver, and commits brought in by merging the base branch SHALL never count.

#### Scenario: Edit after a waiver

- **WHEN** a commit says `UI-guide: unchanged (rename only)` and a later commit on the branch edits `services/admin-ui/src/app/entities/page.tsx` with no guide change
- **THEN** the check fails and names that file
