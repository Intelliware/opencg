## Why

Roadmap item `split-keycloak-env` (Now band; follow-up from `add-identity-and-opa` task 15.8). Keycloak's admin and database secrets sit in the shared `.env`, and compose loads that whole file into the pipeline, ingestion, MCP server and admin UI with `env_file: ../../.env`. Those four containers never use the secrets, but anyone who can read a container's environment (`docker inspect`, a process dump, a code-execution bug in a service) gets the Keycloak admin password and the password for Keycloak's database.

The same is true of the dev realm's credentials, which are just as Keycloak-only: the `opencg-smoke` service account (roles `admin`, `reader`), the other two smoke accounts, and the dev and demo user passwords. No openCG service reads them; only Keycloak and the host-side smoke, e2e and demo scripts do. This change moves them too. The roadmap item's Scope named only the admin and database secrets, so this pull request widens its text to say so (see Impact).

This is a security follow-up, not a benchmark row. It sits in Now because it closes a review finding on the identity work that the benchmark's persona and leak checks rely on, and it is size S.

## What Changes

- **A new env file for Keycloak, `.env.keycloak`, at the repository root.** It is gitignored, with a committed `.env.keycloak.example` holding the same public `dev-only-…` values that `.env.example` holds today. It holds:
  - `OPENCG__KEYCLOAK__ADMIN_PASSWORD` and `OPENCG__KEYCLOAK__DB_PASSWORD`;
  - the smoke service-account secrets `OPENCG__SMOKE__CLIENT_SECRET`, `OPENCG__SMOKE_READER__CLIENT_SECRET` and `OPENCG__SMOKE_LEGAL__CLIENT_SECRET`;
  - the dev user passwords `OPENCG__IDP__ALICE_PASSWORD`, `OPENCG__IDP__BOB_PASSWORD` and `OPENCG__IDP__CAROL_PASSWORD`;
  - the demo persona password `OPENCG__DEMO__PASSWORD`, which only the host-side demo scripts read.

  Variable names do not change, so moving is a cut and paste. `.env.example` loses these lines and points to the new file. `.env.keycloak.example` is the one list of moved names: the guards and smoke read the names from it.
- **Compose passes each secret by name, only where it is needed.** Compose reads `.env.keycloak` for variable substitution only. The `keycloak` service gets its eight secrets by name, as it does today. `postgres` gets only the Keycloak database password, which its init script needs to create Keycloak's role. The four openCG services keep `env_file: ../../.env`, which no longer holds any of them.
- **The admin UI's client secret stays in `.env`.** `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` is shared: the admin UI uses it and Keycloak imports it into the realm. Keycloak keeps receiving it by name. The pipeline, ingestion and MCP server still receive it through `env_file`; moving it is out of this item's scope.
- **One preflight script, `scripts/keycloak-env.sh`, used by every command that starts the stack.** This covers the Makefile (`up*`, `e2e*`, `ci-stack`, `db-apply`), `tests/smoke/lib.sh` (smoke and e2e) and `demo/scripts/common.sh` (every demo target). Each caller states whether the bundled Keycloak is starting. The script:
  - refuses leftover moved lines in `.env` (see below);
  - when Keycloak is starting and `.env.keycloak` is missing, copies the example if `OPENCG__ENVIRONMENT` is `dev` or `test`, and otherwise stops with a message;
  - when Keycloak is starting, makes sure Keycloak's database and role exist, passing the password to Postgres explicitly. This covers a Postgres volume created earlier in `none` mode, before `.env.keycloak` existed.

  `none` mode and an external IdP need no `.env.keycloak`, so the README quickstart (`cp .env.example .env`, `make up-d`) is unchanged. A compose command adds `--env-file .env.keycloak` only when the file exists, and checks for it when the command runs.
- **Leftover Keycloak secrets in `.env` are refused.** These guards sit next to the existing `dev-only-` guards:
  - the preflight refuses to start the stack while `.env` has an active assignment of any moved variable. It names the variables, never their values, and points to the migration steps;
  - every openCG service refuses to start outside `dev` and `test` when one of them is in its environment, and logs a warning in `dev` and `test`. This check runs before the `dev-only-` check, so the message points to the migration.

  The existing `dev-only-` guards keep working as they do, but each process now checks only its own variables. Keycloak's entrypoint still refuses public values for its own secrets.
- **Smoke, e2e, demo and CI read the new file.** `tests/smoke/lib.sh` (`cfg`), `services/admin-ui/e2e/env.ts` (`setting`, which reads the file when it is called, not at import) and `demo/scripts/common.sh` (`cfg`) look for a secret in the shell environment first, then in `.env.keycloak`. CI no longer creates the file itself: its stack job starts in `none` mode from `.env.example` and then runs `oidc` smoke, which is the fresh-clone path. Smoke in `oidc` mode also checks container environments, by name only:
  - no openCG service container holds a moved variable;
  - Postgres holds only the database password.
- **Docs:** `docs/OPERATIONS.md` (bundled Keycloak, configuration, a short migration section, troubleshooting, the compose command for applying `060_audit_cost.sql`), `docs/DEMO.md`, `SECURITY.md`, and the `## Secrets` section of the four agent guides.
- **BREAKING for every existing checkout:** `.env.example` shipped the nine moved lines uncommented in every mode, so after pulling, `make up-d` stops on any `.env` copied from it. The message lists the lines. Stacks in `none` mode or on their own IdP delete them; stacks on the bundled Keycloak move them into `.env.keycloak`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `identity-access`: the bundled Keycloak's secrets and the dev realm's credentials come from their own env file, which no openCG service receives. The stack prepares Keycloak's database before Keycloak starts, and leftover copies in `.env` are refused. Two existing requirements change: "Development IdP secrets stay out of git" moves from `.env` to the new file, and "Development-only values refused outside dev and test" names both example files. `identity-access` is still in flight in `add-identity-and-opa`, so this change archives after that one. The roadmap item's `Depends on` now says so.

## Impact

- **Config and compose:** `.env.example`, new `.env.keycloak.example`, `.gitignore`, `infra/compose/docker-compose.yml` (comments and the Keycloak and Postgres blocks; the substitution names stay the same), `Makefile`.
- **New script:** `scripts/keycloak-env.sh`, with tests in `scripts/tests/`.
- **Services:**
  - `packages/shared-py/src/opencg_shared/auth.py` (`startup_checks`, used by the pipeline and ingestion);
  - `services/mcp-server/src/config.ts`, with its warning logged in `services/mcp-server/src/index.ts`;
  - `services/admin-ui/src/lib/auth/config.ts`, with its warning logged in `services/admin-ui/src/instrumentation-node.ts`;
  - unit tests for each.

  In `infra/keycloak/entrypoint.sh`, only the error messages change: each names the example file that holds the variable.
- **Tooling:** `tests/smoke/lib.sh`, `tests/smoke/run.sh` and `tests/smoke/fixture.sh`; `services/admin-ui/e2e/env.ts`, `e2e/idp.ts` and `e2e/global-setup.ts`; `demo/scripts/common.sh` and `demo/scripts/seed.sh`; `.github/workflows/ci.yml`.
- **Docs:** `docs/OPERATIONS.md`, `docs/DEMO.md`, `SECURITY.md`, `AGENTS.md` and its three mirrors. The README is unchanged.
- **Roadmap:** this item's Scope is widened from "admin and database secrets" to every Keycloak-only credential, for the reason in Why. Its `Depends on` becomes `add-identity-and-opa`.
- **Neighbouring items:**
  - `restrict-dynamic-client-registration` also edits the bundled Keycloak, but its realm settings, not secrets; the two don't overlap.
  - `isolate-smoke-fixtures` edits `tests/smoke/`, so the two pull requests may need a rebase, but neither changes what the other tests.
  - `add-showcase-seed-packs` (in progress) owns `OPENCG__DEMO__PASSWORD`, `demo/scripts/common.sh`, `demo/scripts/seed.sh` and `docs/DEMO.md`. This change moves the password and edits those files without changing what the packs or personas do. Whichever pull request lands second rebases.
  - `add-demo-corpus` adds per-division demo service accounts. Their secrets are read through Keycloak's admin CLI and never stored in an env file, so they are unaffected.
  - `add-identity-and-opa` must archive first (see Modified Capabilities).
