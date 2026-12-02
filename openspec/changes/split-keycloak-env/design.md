## Context

`add-identity-and-opa` bundled Keycloak with the stack and put every Keycloak setting in `.env`. Compose uses `.env` twice:

1. **Substitution.** Every compose command passes `--env-file .env`, so `${VAR}` and bare `VAR:` keys in `infra/compose/docker-compose.yml` resolve from it. The `keycloak` service already gets each of its secrets by name this way, and `postgres` gets `OPENCG__KEYCLOAK__DB_PASSWORD` for `infra/postgres/init/015_keycloak_db.sh`.
2. **Container environment.** `pipeline`, `ingestion`, `mcp-server` and `admin-ui` each have `env_file: ../../.env`, which copies every line of the file into the container.

The second use is the leak that task 15.8 recorded. Today each of those four containers holds:

| Variable | Who actually needs it |
|---|---|
| `OPENCG__KEYCLOAK__ADMIN_PASSWORD` | Keycloak (bootstrap admin); demo scripts use it inside the Keycloak container |
| `OPENCG__KEYCLOAK__DB_PASSWORD` | Keycloak; Postgres init script |
| `OPENCG__SMOKE__CLIENT_SECRET`, `…SMOKE_READER…`, `…SMOKE_LEGAL…` | Keycloak (realm import); host-side smoke and e2e |
| `OPENCG__IDP__ALICE_PASSWORD`, `…BOB…`, `…CAROL…` | Keycloak (dev users import); host-side e2e |
| `OPENCG__DEMO__PASSWORD` | Host-side demo seed, which sets it through Keycloak's admin CLI |
| `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` | Admin UI **and** Keycloak (realm import) |

Host-side scripts read secrets themselves: `tests/smoke/lib.sh` (`setting`), `services/admin-ui/e2e/env.ts` (`setting`) and `demo/scripts/common.sh` (`cfg`) each look at the shell environment, then `.env`.

Three places guard against the public `dev-only-…` values outside `dev` and `test`: the Python services (`opencg_shared.auth.dev_only_variables`), the MCP server (`devOnlyVariables`) and the admin UI (`config.ts`). Each scans its own process environment for `OPENCG__*` or `KC_*` values starting `dev-only-`. Keycloak's entrypoint does the same for its own environment. Because every service currently sees Keycloak's secrets, a production stack using its own IdP can be refused over a Keycloak password nobody uses.

## Goals / Non-Goals

**Goals:**
- No openCG service container (pipeline, ingestion, MCP server, admin UI) receives a credential that only Keycloak and the test tooling use.
- Postgres receives only the Keycloak database password.
- `none` mode and the README quickstart need no extra step.
- An existing checkout that still has the old lines in `.env` is told exactly what to move, instead of silently keeping the leak.

**Non-Goals:**
- Docker or compose `secrets:` (files under `/run/secrets`). See Alternatives.
- Moving other secrets out of the shared `.env`, such as the Postgres password (the pipeline and ingestion need it) or the chat provider key. Those are separate problems with no roadmap item.
- Changing realm contents, dynamic client registration (`restrict-dynamic-client-registration`) or the Keycloak image.
- Kubernetes or Helm packaging, which the repo doesn't have.

## Decisions

### D1. Which variables move

Every credential in the table except the admin UI client secret:
- `OPENCG__KEYCLOAK__ADMIN_PASSWORD`, `OPENCG__KEYCLOAK__DB_PASSWORD`;
- `OPENCG__SMOKE__CLIENT_SECRET`, `OPENCG__SMOKE_READER__CLIENT_SECRET`, `OPENCG__SMOKE_LEGAL__CLIENT_SECRET`;
- `OPENCG__IDP__ALICE_PASSWORD`, `OPENCG__IDP__BOB_PASSWORD`, `OPENCG__IDP__CAROL_PASSWORD`;
- `OPENCG__DEMO__PASSWORD`.

**Why wider than the item's "admin and database secrets":** task 15.8 says "Keycloak-only secrets", and the smoke and dev-user credentials are Keycloak-only by the same test: no openCG service reads them. `opencg-smoke` is a client-credentials account with the `admin` role, so in `dev` and `test` its secret in every container is a direct path to admin access. Leaving it behind would fix the smaller leak and keep the larger one. In `staging` and `production` the entrypoint already replaces the smoke secrets with random ones and disables those clients, so the widening matters mostly for shared dev stacks.

**The admin UI client secret stays in `.env`:** the admin UI needs it in its own environment. Keycloak keeps receiving it by name through substitution, as now.

**Non-secret Keycloak settings stay in `.env`:** `OPENCG__KEYCLOAK__HOST_PORT` and `OPENCG__KEYCLOAK__PUBLIC_URL` feed the Makefile's bundled-issuer check and the `oidc` overlay's issuer, and are not secret. `OPENCG__KEYCLOAK__DB_USER` and `…DB_URL` stay optional substitution names; either file works.

**Names do not change.** Moving is cut and paste, the compose file's substitution names stay as they are, and the guard lists below name the same variables operators already know.

### D2. File name and location: `.env.keycloak` at the repository root

It sits next to `.env`, where operators already keep secrets, with a committed `.env.keycloak.example`. `.gitignore` gains an exact `.env.keycloak` line, which doesn't match the example file. The `gitleaks` scan already covers the root.

Alternative: `infra/keycloak/keycloak.env`. Rejected: secrets would sit beside committed realm files that the "no secrets in `infra/keycloak/`" scan checks, and one slip in `.gitignore` would commit them.

### D3. Delivery: substitution only, each secret passed by name

Every compose command passes `--env-file .env --env-file .env.keycloak` (Compose v2 merges them; the later file wins on a clash). The compose file keeps its by-name entries: `keycloak` gets the nine moved names plus the shared client secret it already lists, and `postgres` gets `OPENCG__KEYCLOAK__DB_PASSWORD`. No service has `env_file: .env.keycloak`.

**Why by name, not `env_file` on Keycloak:** Postgres needs the database password too. Giving Postgres the whole file would put Keycloak's admin password in a container that the app connects to as the database superuser, where `COPY … FROM PROGRAM 'env'` can read it. By-name entries are also an allowlist: a variable added to the file reaches no container until the compose file names it.

**Trade-off:** the item says "a file only the Keycloak service reads". Here the compose CLI reads it and hands Keycloak its values, and hands Postgres one value. No openCG service sees any of it, which is the item's intent. The spec states this precisely.

### D4. The Makefile wires it in and keeps the quickstart one step

- `COMPOSE`, `COMPOSE_OBS` and `DEMO_COMPOSE` add `--env-file .env.keycloak` when the file exists (`$(wildcard …)`), so `none` mode with no file still works.
- A `keycloak-env` prerequisite runs before every target that can start the bundled Keycloak (`up`, `up-d`, `up-obs`, `e2e`, `e2e-ui`, `ci-stack`, `demo-up`, and the other demo targets that start the stack). When the bundled Keycloak will start and `.env.keycloak` is missing:
  - with `OPENCG__ENVIRONMENT=dev` it copies `.env.keycloak.example` and says so, as `demo-up` already does for `demo/.api-keys.json`;
  - otherwise it stops and names `.env.keycloak.example`.
- `make smoke` and `make e2e` start Keycloak through `tests/smoke/lib.sh` whatever `.env` says. That script does the same copy-or-stop step for its own `oidc` run.

### D5. Leftover copies in `.env` are refused

After this change, a moved line left in `.env` still leaks: compose would copy it into every openCG service. Two guards catch it:

1. **Makefile, every environment.** The `keycloak-env` prerequisite, run by every target that starts the stack (also in `none` mode), fails when `.env` has a line for any moved variable. It lists the names, never the values, and points to the migration section of `docs/OPERATIONS.md`. Failing in `dev` too is deliberate: it is the one moment every existing checkout is told to move them.
2. **Services, outside `dev` and `test`.** The Python services, MCP server and admin UI refuse to start when a moved variable is in their environment. This catches operators who run compose or their own orchestration without the Makefile. In `dev` and `test` they log one warning naming the variables. This sits next to the `dev-only-` check and follows its rule: names only, never values. The list of moved names is defined once per language, next to `DEV_ONLY_PREFIX`.

**The `dev-only-` guards keep their logic.** Each process still refuses public values in its own environment. Keycloak's entrypoint still covers Keycloak's secrets; it scans its environment, which now gets them from `.env.keycloak`. Only its error message changes, to point to `.env.keycloak.example`. One consequence: a production stack using its own IdP is no longer refused over unused `dev-only-` Keycloak values, because those now sit in a file nothing loads into a service.

### D6. Test and demo tooling look in the shell, then `.env.keycloak`

`setting` in `tests/smoke/lib.sh`, `setting` in `services/admin-ui/e2e/env.ts` and `cfg` in `demo/scripts/common.sh` check the shell environment, then `.env.keycloak`, then `.env`, then a default. Their compose arrays add `--env-file "$ROOT/.env.keycloak"` when the file exists. CI copies both example files before the stack job runs.

### D7. Smoke proves the split

In `oidc` mode, smoke lists the environment variable **names** of the `pipeline`, `ingestion`, `mcp-server` and `admin-ui` containers (`docker inspect`, names only) and fails if any moved name is present. Keycloak becoming healthy and smoke getting tokens for the three smoke accounts prove that Keycloak and the tooling still get their values.

## Measurement

This item is in the Now band but is not a benchmark row. The band summary measures items from `improve-retrieval-basics` on, and this change does not alter retrieval, entitlement or answers. It is kept when:
- `make smoke` (in `oidc` mode, including the new name check), `make e2e` and `make demo-smoke` pass from a fresh `cp .env.example .env` with no manual `.env.keycloak` step;
- CI's `stack` job passes;
- the service unit tests cover both the refusal and the warning;
- `make secrets-scan` finds nothing in `.env.keycloak.example` beyond the documented `dev-only-` values.

## Alternatives considered

- **Compose `secrets:` (files in `/run/secrets`).** This is the strongest isolation: values never enter any process environment, and Keycloak's entrypoint could export them just before starting. Rejected for this S-sized item. It needs one file per secret, changes to the entrypoint and the Postgres init script, and a different story for host-side tooling. That is a larger change than the item describes. It stays possible later; D1's names and D2's file are compatible with it.
- **`env_file: .env.keycloak` on the Keycloak service.** Simpler compose, but Postgres would still need the database password from substitution, so the CLI reads the file anyway. It also loses the by-name allowlist. Rejected (D3).
- **Move only the admin and database passwords (the item's literal Scope).** Leaves the `admin`-role smoke client secret in every container. Rejected (D1).
- **Keep the old lines working with a deprecation warning.** A warning in a `make up-d` log is easy to miss, and the point is to stop the leak. Rejected in favour of D5's refusal, which names the lines to move.
- **Copy `.env.keycloak.example` in every environment.** Convenient, but it would plant public values in a non-dev deployment. Only `dev` gets the automatic copy (D4); the `dev-only-` guards are the backstop.

## Risks / Trade-offs

- **Existing `oidc` checkouts stop on the next `make up-d`** → the message names the variables and the migration section. It is a single cut and paste with no data change. Keycloak only reads secrets at first realm import, so the values stay the same and nothing needs `make down-v`.
- **Someone runs plain `docker compose` without `--env-file .env.keycloak`** → Keycloak's entrypoint stops with "must be set". The Postgres init script skips creating Keycloak's role and logs a notice, so the failure is loud, not silent. OPERATIONS documents the full command.
- **The Postgres container was created before `.env.keycloak` existed** → it lacks the database password until it is recreated. The init script runs only on a new volume anyway, and `make db-apply SQL=015_keycloak_db.sh` (which runs through `COMPOSE`) is the documented path for an existing volume.
- **Old Compose versions don't support several `--env-file` flags** (they came in Compose v2.17). CI and current Docker Desktop are newer, and OPERATIONS names the minimum version.
- **The list of moved names lives in three languages plus the Makefile and smoke** → a unit test in each service asserts its list equals the names in `.env.keycloak.example`, so the lists cannot drift.

## Migration plan

1. Pull the change.
2. Create `.env.keycloak` from `.env.keycloak.example`. `make up-d` does this in `dev` when the bundled Keycloak is in use.
3. Cut the nine moved lines from `.env` into `.env.keycloak`, keeping their values. Until you do, `make up-d` lists them and stops.
4. Run `make up-d`. Compose recreates the openCG services without the moved variables. Keycloak keeps its database and realm.

Rollback: revert the change, then paste the lines back into `.env`.

## Open questions

1. **Scope widening (D1).** Is moving the smoke, dev-user and demo credentials as well as the admin and database passwords acceptable? The roadmap item's Scope is edited in this pull request to say so.
2. **Refusing in `dev` (D5).** The Makefile refuses leftover lines in every environment, which interrupts every existing `oidc` checkout once. A warning-only option for `dev` is easy if you prefer it.
3. **Automatic copy in `dev` (D4).** Is copying `.env.keycloak.example` automatically in `dev` acceptable, or should the README quickstart gain an explicit `cp .env.keycloak.example .env.keycloak` step?
4. **Archive order.** The `identity-access` delta modifies a requirement that `add-identity-and-opa` creates. That item only needs its archive pull request, so this change archives after it. Should `Depends on` say so, or is a note in `tasks.md` enough?
