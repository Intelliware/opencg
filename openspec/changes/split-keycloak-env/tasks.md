## 0. Roadmap and approval

- [x] 0.1 Set the `split-keycloak-env` item in `ROADMAP.md` to `proposed`, with Owner `emphilip`
- [x] 0.2 Widen the item's Scope to every Keycloak-only credential (design D1), and set `Depends on: add-identity-and-opa` (archive order)
- [ ] 0.3 Owner approves the proposal and answers design.md's open questions; set the item to `in-progress`

## 1. Env files

- [ ] 1.1 Add `.env.keycloak.example` with the nine moved variables (design D1) and their existing `dev-only-…` values. Keep the development-only warning and the note that Keycloak reads them at first realm import. Say that a production bundled Keycloak must delete or replace the six smoke and dev-user lines (design D5)
- [ ] 1.2 Remove those lines from `.env.example`. In the bundled Keycloak section, point to `.env.keycloak.example` and keep `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET`
- [ ] 1.3 Add `.env.keycloak` to `.gitignore`. Check that `git check-ignore .env.keycloak` matches and that `.env.keycloak.example` is tracked

## 2. Preflight script, compose and Makefile

- [ ] 2.1 Add `scripts/keycloak-env.sh` (design D4, D5). It reads the moved names from the active assignments in `.env.keycloak.example`, and runs in order:
  - the leftover check on `.env` (active `NAME=` / `export NAME=` assignments, empty values included; `#` lines ignored; names only);
  - when told Keycloak is starting, the copy-or-stop step for a missing `.env.keycloak` (`dev`/`test` copy, otherwise stop);
  - when told Keycloak is starting, the database step: `up -d --wait postgres`, then `015_keycloak_db.sh` through `exec -T -e OPENCG__KEYCLOAK__DB_PASSWORD`, with the value exported from `.env.keycloak` and never printed
- [ ] 2.2 Tests in `scripts/tests/` for the script: the active-assignment matching (comments, `export`, whitespace, empty values), copy in `dev`/`test`, stop in `production`, name extraction from the example, and no value in any message. Run them with `make test-scripts`
- [ ] 2.3 `infra/compose/docker-compose.yml`: update the comments on the `keycloak` and `postgres` blocks to say their secrets come from `.env.keycloak` by name. Keep the by-name entries; add no `env_file` for the new file (design D3)
- [ ] 2.4 `Makefile`: `COMPOSE`, `COMPOSE_OBS` and `DEMO_COMPOSE` gain `$$(test -f .env.keycloak && printf '%s' '--env-file .env.keycloak')`, evaluated by the recipe's shell, not `$(wildcard …)`
- [ ] 2.5 `Makefile`: call the script first in `up`, `up-d`, `up-obs`, `e2e`, `e2e-ui` and `ci-stack`, saying Keycloak is starting when `BUNDLED_IDP` is set; in `demo-up` always. `db-apply SQL=015_keycloak_db.sh` runs the script's database step instead of the generic `exec`
- [ ] 2.6 Check by hand:
  - `make up-d` in `none` mode with no `.env.keycloak` starts the stack;
  - `make up-d` with an external issuer and no file starts the stack;
  - the run that creates `.env.keycloak` passes it to compose in the same invocation

## 3. Service guards

- [ ] 3.1 `packages/shared-py/src/opencg_shared/auth.py`: define the moved-name list next to `DEV_ONLY_PREFIX`, and a new constant naming the OPERATIONS migration section next to `MIGRATION_DOC`. In `startup_checks`, before the `dev-only-` check, raise outside `dev`/`test` when any of them is set, and otherwise `log.warning` once. Names only. The `dev-only-` message names both example files
- [ ] 3.2 `services/mcp-server/src/config.ts`: the same list, constant and refusal in `loadConfig`, before the `dev-only-` check, whose message names both example files. Export a pure helper that returns the warning text. `services/mcp-server/src/index.ts` logs it once through `log()` (stderr, never stdout)
- [ ] 3.3 `services/admin-ui/src/lib/auth/config.ts`: the same list, constant and refusal in `startupProblems`, ordered before the `dev-only-` problem, whose message names both example files. Export the same pure warning helper. `services/admin-ui/src/instrumentation-node.ts` logs it once with `console.warn`
- [ ] 3.4 Unit tests in each:
  - `packages/shared-py/tests/test_auth.py`, `services/mcp-server/src/auth.test.ts` (or a `config.test.ts`), `services/admin-ui/src/lib/auth/config.test.ts`;
  - the production refusal names the variable and the migration section, and omits the value;
  - a variable that is both moved and `dev-only-` gets the migration message, not the `dev-only-` one;
  - the dev warning;
  - the list equals the names in `.env.keycloak.example`
- [ ] 3.5 `infra/keycloak/entrypoint.sh`:
  - split the `require` call at line 41, or pass the file name to `require`, so `KC_DB_PASSWORD` and `KC_BOOTSTRAP_ADMIN_PASSWORD` (and the dev/test smoke and dev-user names) point to `.env.keycloak.example`, and `OPENCG__ADMIN_UI__*` to `.env.example`;
  - the `dev-only-` message at line 65 names both example files. Its logic is unchanged

## 4. Test, demo and CI tooling

- [ ] 4.1 `tests/smoke/lib.sh`:
  - `cfg` reads the shell, then `.env.keycloak`, then `.env`;
  - run the preflight script only on commands that start or recreate services (`run.sh`, `fixture.sh up`), not on `SMOKE_DRY_RUN=1`, `fixture.sh restore` or `fixture.sh paths`. It says Keycloak is starting when `OPENCG_TEST_AUTH_MODE` is not `none`;
  - append `--env-file "$ROOT/.env.keycloak"` to the compose array after the preflight, and only if the file exists;
  - the message at line 95 names `.env.keycloak`
- [ ] 4.2 `tests/smoke/run.sh`: in `oidc` mode, read each container's variable names with `docker inspect` (names only) and check them against the names in `.env.keycloak.example` (design D7):
  - `pipeline`, `ingestion`, `mcp-server` and `admin-ui` hold none;
  - `postgres` holds `OPENCG__KEYCLOAK__DB_PASSWORD` and no other
- [ ] 4.3 `tests/smoke/fixture.sh`: the `restore` compose commands (lines 37-41) add `--env-file "$ROOT/.env.keycloak"` only when the file exists
- [ ] 4.4 `services/admin-ui/e2e/env.ts`: `setting` reads `.env.keycloak` when called, not at import. It reads the shell, then `.env.keycloak`, then `.env`. Messages name `.env.keycloak` in `e2e/idp.ts:25` and `e2e/global-setup.ts:36`
- [ ] 4.5 `demo/scripts/common.sh`:
  - `cfg` reads the shell, then `.env.keycloak`, then `.env`;
  - run the preflight script (Keycloak always starting) before building the compose array;
  - add the file to the array when it exists.

  `demo/scripts/seed.sh`: the messages at lines 111 and 322 name `.env.keycloak`
- [ ] 4.6 `.github/workflows/ci.yml`: do **not** create `.env.keycloak`. The `stack` and `observability` jobs keep copying only `.env.example`, so their `none`-mode start followed by `oidc` smoke exercises the fresh-clone path. `COMPOSE_TEST`, `COMPOSE_OBS_TEST` and the other inline compose commands add `--env-file .env.keycloak` only when the file exists. The log-collection steps run after smoke, when it does
- [ ] 4.7 Find any remaining compose commands with `grep -rn -- '--env-file'` and apply the same rule: add the file only when it exists

## 5. Docs and agent guides

- [ ] 5.1 `docs/OPERATIONS.md`, "Using the bundled Keycloak":
  - secrets come from `.env.keycloak`, except the admin UI client secret;
  - show the two-file `docker compose` command;
  - restate the `dev-only-` refusal per process;
  - a production bundled Keycloak must delete or replace the unused smoke and dev-user lines in `.env.keycloak`
- [ ] 5.2 `docs/OPERATIONS.md`, "Configuration": `.env` goes into every openCG service and `.env.keycloak` into none of them. Name the minimum Compose version (v2.17) for several `--env-file` flags
- [ ] 5.3 `docs/OPERATIONS.md`: a short section on moving Keycloak secrets out of `.env`, with the numbered steps from design.md's migration plan. It covers both paths: delete the nine lines in `none` mode or with your own IdP, and move them with the bundled Keycloak. The preflight and service messages link to it. Add troubleshooting rows for the leftover-lines and missing-file messages
- [ ] 5.4 `docs/OPERATIONS.md:456`: replace the raw compose command for `060_audit_cost.sql` with `make db-apply SQL=060_audit_cost.sql`
- [ ] 5.5 `docs/DEMO.md`: the persona password (line 37) and troubleshooting rows point to `.env.keycloak`
- [ ] 5.6 `SECURITY.md`: the bundled Keycloak and default-credentials rows name `.env.keycloak.example`
- [ ] 5.7 `AGENTS.md` `## Secrets` and its three mirrors (`CLAUDE.md`, `.cursor/rules/opencg.mdc`, `.github/copilot-instructions.md`): `.env.keycloak` is gitignored too, never commit it, and never open either file. Run `make check-agent-guides`
- [ ] 5.8 `CHANGELOG.md`: an Unreleased entry, marked breaking for **every** existing checkout, with both migration paths and the link
- [ ] 5.9 `make check-docs`

## 6. Verify

- [ ] 6.1 `make test`, `make test-scripts` and `make lint`
- [ ] 6.2 Fresh clone, `cp .env.example .env` only, `make up-d` (`none` mode, no `.env.keycloak`), then `make smoke`, `make e2e` and `make demo-smoke`: all pass in `oidc` mode, including the container checks from 4.2
- [ ] 6.3 `OPENCG_TEST_AUTH_MODE=none make e2e` with no `.env.keycloak`: passes and its restore succeeds
- [ ] 6.4 An existing checkout whose `.env` came from the old `.env.example`:
  - `make up-d` stops and lists the nine lines;
  - after deleting them (`none` mode) it starts;
  - after moving them (bundled Keycloak) Keycloak returns with its realm and data
- [ ] 6.5 `OPENCG__ENVIRONMENT=production` with a moved variable injected into the pipeline: the pipeline refuses to start with the migration message, naming the variable only
- [ ] 6.6 `make secrets-scan` and the pre-push secret grep in AGENTS.md
- [ ] 6.7 `openspec validate split-keycloak-env --strict`, `make check-roadmap`

## 7. Finish

- [ ] 7.1 Commit, push and open the pull request; CI `static`, `stack`, `observability` and `dependency-review` checks pass
- [ ] 7.2 After `add-identity-and-opa` is archived (this delta modifies two of its `identity-access` requirements), run `openspec archive split-keycloak-env` and delete the `split-keycloak-env` item from `ROADMAP.md` in the same pull request
- [ ] 7.3 Tick `add-identity-and-opa` task 15.8, or note in its archive that this change closes it
