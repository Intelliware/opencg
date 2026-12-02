## Why

Roadmap item `split-keycloak-env` (Now band; follow-up from `add-identity-and-opa` task 15.8). Keycloak's admin and database secrets sit in the shared `.env`, and compose loads that whole file into the pipeline, ingestion, MCP server and admin UI with `env_file: ../../.env`. Those four containers never use the secrets, but anyone who can read a container's environment (`docker inspect`, a process dump, a code-execution bug in a service) gets the Keycloak admin password and the password for Keycloak's database.

The same is true of the dev realm's credentials, which are just as Keycloak-only: the `opencg-smoke` service account (roles `admin`, `reader`), the other two smoke accounts, and the dev and demo user passwords. No openCG service reads them; only Keycloak and the host-side smoke, e2e and demo scripts do. This change moves them too. The roadmap item's Scope named only the admin and database secrets, so this pull request widens its text to say so (see Impact).

This is a security follow-up, not a benchmark row. It sits in Now because it closes a review finding on the identity work that the benchmark's persona and leak checks rely on, and it is size S.

## What Changes

- **A new env file for Keycloak, `.env.keycloak`, at the repository root.** It is gitignored, with a committed `.env.keycloak.example` holding the same public `dev-only-…` values that `.env.example` holds today. It holds:
  - `OPENCG__KEYCLOAK__ADMIN_PASSWORD` and `OPENCG__KEYCLOAK__DB_PASSWORD`;
  - the smoke service-account secrets `OPENCG__SMOKE__CLIENT_SECRET`, `OPENCG__SMOKE_READER__CLIENT_SECRET` and `OPENCG__SMOKE_LEGAL__CLIENT_SECRET`;
  - the dev and demo user passwords `OPENCG__IDP__ALICE_PASSWORD`, `OPENCG__IDP__BOB_PASSWORD`, `OPENCG__IDP__CAROL_PASSWORD` and `OPENCG__DEMO__PASSWORD`.

  Variable names do not change, so moving is a cut and paste. `.env.example` loses these lines and points to the new file.
- **Compose passes each secret by name, only where it is needed.** Compose reads `.env.keycloak` for variable substitution only. The `keycloak` service gets its secrets by name, as it does today. `postgres` gets only the Keycloak database password, which its init script needs to create Keycloak's role. The four openCG services keep `env_file: ../../.env`, which no longer holds any of them.
- **The admin UI's client secret stays in `.env`.** `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` is shared: the admin UI uses it and Keycloak imports it into the realm. Keycloak keeps receiving it by name.
- **The Makefile wires the file in.** Every compose command adds `--env-file .env.keycloak` when the file exists. When the bundled Keycloak is about to start and the file is missing, the Makefile copies `.env.keycloak.example` if `OPENCG__ENVIRONMENT=dev`, and otherwise stops with a message. `none` mode needs no file, so the README quickstart (`cp .env.example .env`, `make up-d`) is unchanged.
- **Leftover Keycloak secrets in `.env` are refused.** These guards sit next to the existing `dev-only-` guards:
  - the Makefile refuses to start the stack while `.env` still holds any of the moved variables, naming them (never their values) and pointing to the migration steps;
  - every openCG service refuses to start outside `dev` and `test` when one of them is in its environment, and logs a warning in `dev` and `test`.

  The existing `dev-only-` guards keep working as they do, but each process now checks only its own variables. Keycloak's entrypoint still refuses public values for its own secrets.
- **Smoke, e2e, demo and CI read the new file.** `tests/smoke/lib.sh`, `services/admin-ui/e2e/env.ts` and `demo/scripts/common.sh` look for a secret in the shell environment first, then in `.env.keycloak`. Their compose commands add the file. CI copies `.env.keycloak.example` next to `.env.example`. Smoke in `oidc` mode also asserts that no openCG service container carries a moved variable, checking names only.
- **Docs:** `docs/OPERATIONS.md` (bundled Keycloak, configuration, a short migration section, troubleshooting), the `docs/DEMO.md` troubleshooting rows that point to `.env`, and `SECURITY.md`'s default-credentials rows.
- **BREAKING for existing checkouts in `oidc` mode:** after pulling, `make up-d` stops until the moved lines are cut from `.env` into `.env.keycloak`. The message lists the lines to move.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `identity-access`: the bundled Keycloak's secrets and the dev realm's credentials come from their own env file, which no openCG service receives. Leftover copies in `.env` are refused. The existing "Development IdP secrets stay out of git" requirement changes from `.env` to the new file. `identity-access` is still in flight in `add-identity-and-opa`, so this change archives after that one.

## Impact

- **Config and compose:** `.env.example`, new `.env.keycloak.example`, `.gitignore`, `infra/compose/docker-compose.yml` (comments and the Keycloak and Postgres blocks; the substitution names stay the same), `Makefile`.
- **Services:** the startup config checks in `packages/shared-py/src/opencg_shared/auth.py` (pipeline and ingestion), `services/mcp-server/src/config.ts` and `services/admin-ui/src/lib/auth/config.ts`, with unit tests. `infra/keycloak/entrypoint.sh` changes only its error message (`.env.keycloak.example`, not `.env.example`).
- **Tooling:** `tests/smoke/lib.sh`, `tests/smoke/run.sh` and `tests/smoke/fixture.sh`, `services/admin-ui/e2e/env.ts`, `demo/scripts/common.sh` and `demo/scripts/seed.sh`, `.github/workflows/ci.yml`.
- **Docs:** `docs/OPERATIONS.md`, `docs/DEMO.md`, `SECURITY.md`. The README is unchanged.
- **Roadmap:** this item's Scope is widened from "admin and database secrets" to every Keycloak-only credential, for the reason in Why.
- **Neighbouring items:**
  - `restrict-dynamic-client-registration` also edits the bundled Keycloak, but its realm settings, not secrets; the two don't overlap.
  - `isolate-smoke-fixtures` edits `tests/smoke/`, so the two pull requests may need a rebase, but neither changes what the other tests.
  - `add-demo-corpus` adds per-division demo service accounts. Their secrets are read through Keycloak's admin CLI and never stored in an env file, so they are unaffected.
  - `add-identity-and-opa` must archive first (see Modified Capabilities).
