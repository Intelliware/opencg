## Context

`add-identity-and-opa` bundled Keycloak with the stack and put every Keycloak setting in `.env`. Compose uses `.env` twice:

1. **Substitution.** Every compose command passes `--env-file .env`, so `${VAR}` and bare `VAR:` keys in `infra/compose/docker-compose.yml` resolve from it. The `keycloak` service already gets each of its secrets by name this way (`docker-compose.yml:152-175`). `postgres` gets `OPENCG__KEYCLOAK__DB_PASSWORD` (`:50`) for `infra/postgres/init/015_keycloak_db.sh`, which skips creating Keycloak's role and database when the variable is unset (`015_keycloak_db.sh:19-23`).
2. **Container environment.** `pipeline`, `ingestion`, `mcp-server` and `admin-ui` each have `env_file: ../../.env`, which copies every line of the file into the container.

The second use is the leak that task 15.8 recorded. `.env.example` ships every one of these lines uncommented, in every auth mode (`.env.example:63-82`), so today each of those four containers holds:

| Variable | Who actually needs it |
|---|---|
| `OPENCG__KEYCLOAK__ADMIN_PASSWORD` | Keycloak (bootstrap admin); demo scripts use it inside the Keycloak container |
| `OPENCG__KEYCLOAK__DB_PASSWORD` | Keycloak; Postgres init script |
| `OPENCG__SMOKE__CLIENT_SECRET`, `…SMOKE_READER…`, `…SMOKE_LEGAL…` | Keycloak (realm import); host-side smoke and e2e |
| `OPENCG__IDP__ALICE_PASSWORD`, `…BOB…`, `…CAROL…` | Keycloak (dev users import); host-side e2e |
| `OPENCG__DEMO__PASSWORD` | Host-side demo seed only, which sets it through Keycloak's admin CLI. Keycloak's container never receives it |
| `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` | Admin UI **and** Keycloak (realm import) |

Host-side scripts read secrets themselves, from the shell environment and then `.env`:
- `cfg` in `tests/smoke/lib.sh:20`;
- `setting` in `services/admin-ui/e2e/env.ts:29`, from a copy of `.env` it loads when the module is imported (`:27`);
- `cfg` in `demo/scripts/common.sh:13`.

Three places guard against the public `dev-only-…` values outside `dev` and `test`:
- `startup_checks` in `opencg_shared/auth.py` (pipeline and ingestion), which also logs startup warnings;
- `loadConfig` in `services/mcp-server/src/config.ts`, whose callers log through `log()` in `src/index.ts` (stderr; stdout is the stdio JSON-RPC stream);
- `startupProblems` in `services/admin-ui/src/lib/auth/config.ts`, whose results `src/instrumentation-node.ts` logs.

Each scans its own process environment for `OPENCG__*` or `KC_*` values starting `dev-only-`. Keycloak's entrypoint does the same for its own environment (`entrypoint.sh:59-65`). Because every service currently sees Keycloak's secrets, a production stack using its own IdP can be refused over a Keycloak password nobody uses.

## Goals / Non-Goals

**Goals:**
- No openCG service container (pipeline, ingestion, MCP server, admin UI) receives a credential that only Keycloak and the test tooling use.
- Postgres receives only the Keycloak database password.
- `none` mode, an external IdP, and the README quickstart need no extra step.
- A fresh clone can run `make up-d` in `none` mode and then `make smoke`, `make e2e` or `make demo-up` with no manual step.
- An existing checkout that still has the old lines in `.env` is told exactly what to delete or move, instead of silently keeping the leak.

**Non-Goals:**
- Docker or compose `secrets:` (files under `/run/secrets`). See Alternatives.
- Moving other secrets out of the shared `.env`, such as the admin UI client secret (see Risks), the Postgres password (the pipeline and ingestion need it) or the chat provider key. Those are separate problems with no roadmap item.
- Changing realm contents, dynamic client registration (`restrict-dynamic-client-registration`) or the Keycloak image.
- Kubernetes or Helm packaging, which the repo doesn't have.

## Decisions

### D1. Which variables move

Every credential in the table except the admin UI client secret:
- `OPENCG__KEYCLOAK__ADMIN_PASSWORD`, `OPENCG__KEYCLOAK__DB_PASSWORD`;
- `OPENCG__SMOKE__CLIENT_SECRET`, `OPENCG__SMOKE_READER__CLIENT_SECRET`, `OPENCG__SMOKE_LEGAL__CLIENT_SECRET`;
- `OPENCG__IDP__ALICE_PASSWORD`, `OPENCG__IDP__BOB_PASSWORD`, `OPENCG__IDP__CAROL_PASSWORD`;
- `OPENCG__DEMO__PASSWORD`.

**Why wider than the item's "admin and database secrets":** task 15.8 says "Keycloak-only secrets", and the smoke and dev-user credentials are Keycloak-only by the same test: no openCG service reads them. `opencg-smoke` is a client-credentials account with the `admin` role, so in `dev` and `test` its secret in every container is a direct path to admin access. Leaving it behind would fix the smaller leak and keep the larger one. In `staging` and `production` the entrypoint already replaces the smoke secrets with random ones and disables those clients (`entrypoint.sh:69-71`), so the widening matters mostly for shared dev stacks.

**The admin UI client secret stays in `.env`:** the admin UI needs it in its own environment. Keycloak keeps receiving it by name through substitution, as now.

**Non-secret Keycloak settings stay in `.env`:** `OPENCG__KEYCLOAK__HOST_PORT` and `OPENCG__KEYCLOAK__PUBLIC_URL` feed the Makefile's bundled-issuer check and the `oidc` overlay's issuer, and are not secret. `OPENCG__KEYCLOAK__DB_USER` and `…DB_URL` stay optional substitution names; either file works.

**Names do not change.** Moving is cut and paste, and the compose file's substitution names stay as they are.

**`.env.keycloak.example` is the one list of moved names.** The preflight script and smoke read the names from its active assignments. Each service defines its own list (Python, and the TypeScript in each of the two Node services), and a unit test in each asserts the list equals the example file's names, so nothing can drift.

### D2. File name and location: `.env.keycloak` at the repository root

It sits next to `.env`, where operators already keep secrets, with a committed `.env.keycloak.example`. `.gitignore` gains an exact `.env.keycloak` line, which doesn't match the example file. The `gitleaks` scan already covers the root.

Alternative: `infra/keycloak/keycloak.env`. Rejected: secrets would sit beside committed realm files that the "no secrets in `infra/keycloak/`" scan checks, and one slip in `.gitignore` would commit them.

### D3. Delivery: substitution only, each secret passed by name

When `.env.keycloak` exists, every compose command passes `--env-file .env --env-file .env.keycloak` (Compose v2 merges them; the later file wins on a clash). The compose file keeps its by-name entries. The `keycloak` service gets eight moved names plus the shared client secret it already lists; the ninth, the demo password, stays host-only. `postgres` gets `OPENCG__KEYCLOAK__DB_PASSWORD`. No service has `env_file: .env.keycloak`.

**Why by name, not `env_file` on Keycloak:** Postgres needs the database password too. Giving Postgres the whole file would put Keycloak's admin password in a container that the app connects to as the database superuser, where `COPY … FROM PROGRAM 'env'` can read it. By-name entries are also an allowlist: a variable added to the file reaches no container until the compose file names it.

**Trade-off:** the item says "a file only the Keycloak service reads". Here the compose CLI reads it and hands Keycloak its values, and hands Postgres one value. No openCG service sees any of it, which is the item's intent. The spec states this precisely.

### D4. One preflight script for every command that starts the stack

`scripts/keycloak-env.sh` (alongside `scripts/check-grafana-exposure.sh`) does the checks and setup in one place. Its callers pass one flag: whether the bundled Keycloak is starting.

| Caller | Keycloak starting when |
|---|---|
| Makefile `up`, `up-d`, `up-obs`, `e2e`, `e2e-ui`, `ci-stack` (before its own compose `up`) | `BUNDLED_IDP` is set (the existing Makefile rule) |
| `tests/smoke/lib.sh`, only on commands that start or recreate services (`run.sh`, `fixture.sh up`); not on `SMOKE_DRY_RUN=1`, `fixture.sh restore` or `fixture.sh paths` | `OPENCG_TEST_AUTH_MODE` is not `none` |
| `demo/scripts/common.sh` (every demo script, including `./demo/scripts/smoke.sh` run directly) and Makefile `demo-up` | always |
| Makefile `db-apply` with `SQL=015_keycloak_db.sh` | always (runs the database step only) |

The script does these steps in order:
1. **Leftover check, always** (D5).
2. **When Keycloak is starting and `.env.keycloak` is missing:** with `OPENCG__ENVIRONMENT` `dev` or `test` (shell first, then `.env`, default `production`), copy `.env.keycloak.example` and say so. Otherwise stop, naming `.env.keycloak.example`. `dev` and `test` are the environments where the `dev-only-` values are already accepted, so the copy plants nothing that would be refused.
3. **When Keycloak is starting, prepare Keycloak's database.** Start `postgres` (`up -d --wait postgres`, a no-op when it is running). Then run `015_keycloak_db.sh` through `docker compose exec -T -e OPENCG__KEYCLOAK__DB_PASSWORD postgres bash -s`, with the variable exported from `.env.keycloak` into the script's own environment. The value is never on a command line or printed. The init script is idempotent: it creates the role and database if they are missing, and resets the password.

Step 3 fixes the fresh-clone path. `make up-d` in `none` mode creates the Postgres volume with no Keycloak password, Postgres never re-runs init scripts, and `docker compose exec` inherits the old container's environment. So without step 3, a later `make smoke` would start Keycloak against a database that does not exist. It also covers a Postgres container created before `.env.keycloak` existed. It is why `db-apply SQL=015_keycloak_db.sh` goes through the script instead of the generic `exec`.

**Adding the env file at the time each command runs.** Every compose command adds `--env-file .env.keycloak` only if the file exists when that command runs, because the preflight may have just created it:
- **Makefile:** `COMPOSE`, `COMPOSE_OBS` and `DEMO_COMPOSE` gain `$$(test -f .env.keycloak && printf '%s' '--env-file .env.keycloak')`, which the recipe's shell evaluates. Not `$(wildcard …)`: `:=` expands it when the Makefile is parsed, and GNU Make caches directory listings for the whole invocation, so the run that creates the file would miss it.
- **Shell scripts:** `tests/smoke/lib.sh`, `tests/smoke/fixture.sh` and `demo/scripts/common.sh` add the flag after the preflight has run, with `[ -f "$ROOT/.env.keycloak" ]`.

Compose exits non-zero on a missing `--env-file`, so no command passes the flag without checking for the file. That includes `fixture.sh restore`, which also runs in `none`-mode e2e.

### D5. Leftover copies in `.env` are refused

After this change, a moved line left in `.env` still leaks: compose would copy it into every openCG service. Two guards catch it:

1. **Preflight, every environment and every mode.** Step 1 of the script reads `.env` and matches active assignments only: `NAME=` or `export NAME=`, with optional leading whitespace, including an empty value. Lines starting with `#` are ignored. It lists the matching names, never the values, and points to the migration section of `docs/OPERATIONS.md`. Failing in `dev` too is deliberate: it is the one moment every existing checkout is told to act.
2. **Services, outside `dev` and `test`.** The Python services, MCP server and admin UI refuse to start when a moved variable is set (non-empty) in their environment. This catches operators who run compose or their own orchestration without the Makefile. In `dev` and `test` they log one warning naming the variables. Where it sits:
   - **Python:** `startup_checks` raises or warns, and runs this check before the `dev-only-` check. A production operator with an unmigrated `.env` then sees the migration message, not a generic `dev-only-` error.
   - **TypeScript:** `config.ts` in each Node service gets the check in `loadConfig` or `startupProblems`, in the same order. It also exports a pure helper that returns the warning text. `services/mcp-server/src/index.ts` logs it through `log()` (stderr), and `services/admin-ui/src/instrumentation-node.ts` with `console.warn`, each once.
   - **Messages:** names only, never values, like the `dev-only-` rule. They point to a new constant naming the new OPERATIONS section, next to the existing `MIGRATION_DOC` (which points to the stopgaps section and stays as it is).

**The `dev-only-` guards keep their logic.** Each process still refuses public values in its own environment. The requirement's text changes only to name both example files. Keycloak's entrypoint still covers Keycloak's secrets; it scans its environment, which now gets them from `.env.keycloak`. Two of its messages change:
- **The `require` message** (`entrypoint.sh:30-33`, `:41`) names the file that holds each variable. `KC_DB_PASSWORD` and `KC_BOOTSTRAP_ADMIN_PASSWORD` come from `.env.keycloak.example`; `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` and `OPENCG__ADMIN_UI__PUBLIC_URL` come from `.env.example`.
- **The `dev-only-` message** (`:65`) names both example files.

**Production and the bundled Keycloak.** The entrypoint checks the smoke secrets and dev-user passwords for `dev-only-` values (`:59-65`) before it replaces the smoke secrets with random ones (`:69-71`). A production bundled-Keycloak deployment must therefore delete those six unused lines from `.env.keycloak` or set them to real values. That is true today for `.env`, but OPERATIONS will now say it.

**One consequence:** a production stack using its own IdP is no longer refused over unused `dev-only-` Keycloak values, because those now sit in a file nothing loads into a service.

### D6. Test and demo tooling look in the shell, then `.env.keycloak`

- `cfg` in `tests/smoke/lib.sh` and `cfg` in `demo/scripts/common.sh` check the shell environment, then `.env.keycloak`, then `.env`, then a default.
- `setting` in `services/admin-ui/e2e/env.ts` reads `.env.keycloak` when it is called, not when the module is imported. `global-setup.ts` imports it before `fixture("up")` creates the file on a fresh clone, so a copy taken at import would be empty. `.env` can stay loaded at import.
- Messages that point to `.env` or `.env.example` for a moved credential now name `.env.keycloak`. They are in `tests/smoke/lib.sh:95`, `services/admin-ui/e2e/idp.ts:25`, `services/admin-ui/e2e/global-setup.ts:36`, `demo/scripts/seed.sh:111` and `demo/scripts/seed.sh:322`.
- CI does not create `.env.keycloak`. Its `stack` job copies only `.env.example`, starts the stack in `none` mode (`ci.yml:209`), then runs `make smoke` in `oidc` mode. That is exactly the fresh-clone sequence, so CI exercises D4's copy and database steps.

### D7. Smoke proves the split

In `oidc` mode, smoke reads the variable names in each container's environment (`docker inspect`, names only, never values) and checks them against the names in `.env.keycloak.example`:
- `pipeline`, `ingestion`, `mcp-server` and `admin-ui` hold none of them;
- `postgres` holds `OPENCG__KEYCLOAK__DB_PASSWORD` and none of the other eight.

Keycloak becoming healthy, and smoke getting tokens for the three smoke accounts, prove that Keycloak and the tooling still get their values. The preflight's leftover parsing, its copy rule and the name extraction are covered by tests in `scripts/tests/`, run by `make test-scripts`.

## Measurement

This item is in the Now band but is not a benchmark row. The band summary measures items from `improve-retrieval-basics` on, and this change does not alter retrieval, entitlement or answers. It is kept when:
- on a fresh clone, after `cp .env.example .env` and `make up-d` (in `none` mode, no `.env.keycloak`), `make smoke`, `make e2e` and `make demo-smoke` pass, including the container checks;
- CI's `stack` and `observability` jobs pass without creating `.env.keycloak` themselves;
- the service unit tests cover the refusal, the warning, the check order and the name list;
- `make secrets-scan` finds nothing in `.env.keycloak.example` beyond the documented `dev-only-` values.

## Alternatives considered

- **Compose `secrets:` (files in `/run/secrets`).** This is the strongest isolation: values never enter any process environment, and Keycloak's entrypoint could export them just before starting. Rejected for this S-sized item. It needs one file per secret, changes to the entrypoint and the Postgres init script, and a different story for host-side tooling. That is a larger change than the item describes. It stays possible later; D1's names and D2's file are compatible with it.
- **`env_file: .env.keycloak` on the Keycloak service.** Simpler compose, but Postgres would still need the database password from substitution, so the CLI reads the file anyway. It also loses the by-name allowlist. Rejected (D3).
- **Copy `.env.keycloak.example` on every `make up-d` in `dev`, whatever the mode, so the Postgres volume always gets the password at creation.** Simpler than D4's database step, but it doesn't fix a volume created before the file existed, or one created by plain `docker compose`. It also puts a Keycloak file in `none`-mode stacks that never use it. Rejected in favour of D4 step 3, which is idempotent.
- **Move only the admin and database passwords (the item's literal Scope).** Leaves the `admin`-role smoke client secret in every container. Rejected (D1).
- **Keep the old lines working with a deprecation warning.** A warning in a `make up-d` log is easy to miss, and the point is to stop the leak. Rejected in favour of D5's refusal, which names the lines.
- **Copy `.env.keycloak.example` in every environment.** Convenient, but it would plant public values in a non-dev deployment. Only `dev` and `test` get the automatic copy (D4); the `dev-only-` guards are the backstop.

## Risks / Trade-offs

- **Every existing checkout stops on its next stack command**, because `.env.example` shipped the nine lines uncommented in every mode → the message names the variables and the migration section. Stacks in `none` mode or on their own IdP delete the lines. Stacks on the bundled Keycloak move them, keeping their values. Keycloak only reads secrets at first realm import and the database password is unchanged, so nothing needs `make down-v`.
- **The admin UI client secret still reaches the pipeline, ingestion and MCP server** through `env_file: ../../.env`. It grants only the `opencg-admin-ui` client's code flow, which needs a user's sign-in, so it is far less useful than the moved secrets. Removing it needs per-service env files, which is outside this item; it is a candidate for a later roadmap item.
- **Someone runs plain `docker compose` without `--env-file .env.keycloak`** → Keycloak's entrypoint stops with a "must be set" message naming `.env.keycloak.example`. The Postgres init script skips creating Keycloak's role and logs a notice. The failure is loud, not silent. OPERATIONS shows the two-file command in the bundled Keycloak section.
- **Old Compose versions don't support several `--env-file` flags** (they came in Compose v2.17). CI and current Docker Desktop are newer, and OPERATIONS names the minimum version.
- **The preflight starts Postgres before the rest of the stack** when Keycloak is starting. That adds a few seconds to the first `up`, and nothing when Postgres is already running.
- **The list of moved names lives in three languages** → the unit tests in D1 tie each list to `.env.keycloak.example`, and the shell tooling reads the file directly.

## Migration plan

1. Pull the change.
2. Run any stack command, such as `make up-d`. If `.env` still has any of the nine lines, it stops and lists them.
3. **If you don't use the bundled Keycloak** (`none` mode or your own IdP), delete those lines from `.env`. You need no `.env.keycloak`.
4. **If you use the bundled Keycloak**, cut those lines from `.env` into a new `.env.keycloak`, keeping their values. In `dev` or `test` you can instead delete them and let `make up-d` create `.env.keycloak` from the example, if you never changed the values.
5. Run `make up-d`. Compose recreates the openCG services without the moved variables. Keycloak keeps its database and realm.

Rollback: revert the change, then paste the lines back into `.env`.

## Open questions

1. **Scope widening (D1).** Is moving the smoke, dev-user and demo credentials as well as the admin and database passwords acceptable? The roadmap item's Scope is edited in this pull request to say so.
2. **Refusing in `dev` (D5).** The preflight refuses leftover lines in every environment and mode. That interrupts every existing checkout once, including `none`-mode ones made from `.env.example`. A warning-only option for `dev` is easy if you prefer it.
3. **Automatic copy in `dev` and `test` (D4).** Is copying `.env.keycloak.example` automatically when the bundled Keycloak starts in `dev` or `test` acceptable, or should the quickstart and DEMO gain an explicit `cp .env.keycloak.example .env.keycloak` step?
4. **The admin UI client secret (Risks).** Leave it in the shared `.env` for now, or add a roadmap item for per-service env files?
