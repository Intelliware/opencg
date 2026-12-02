## 0. Roadmap and approval

- [x] 0.1 Set the `split-keycloak-env` item in `ROADMAP.md` to `proposed`, with Owner `emphilip`
- [x] 0.2 Widen the item's Scope to every Keycloak-only credential (design D1)
- [ ] 0.3 Owner approves the proposal and answers design.md's open questions; set the item to `in-progress`

## 1. Env files

- [ ] 1.1 Add `.env.keycloak.example` with the nine moved variables (design D1) and their existing `dev-only-…` values. Keep the development-only warning and the note that Keycloak reads them at first realm import
- [ ] 1.2 Remove those lines from `.env.example`. In the bundled Keycloak section, point to `.env.keycloak.example` and keep `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET`
- [ ] 1.3 Add `.env.keycloak` to `.gitignore`. Check that `git check-ignore .env.keycloak` matches and that `.env.keycloak.example` is tracked

## 2. Compose and Makefile

- [ ] 2.1 `infra/compose/docker-compose.yml`: update the comments on the `keycloak` and `postgres` blocks to say their secrets come from `.env.keycloak` by name. Keep the by-name entries; add no `env_file` for the new file (design D3)
- [ ] 2.2 `Makefile`: `COMPOSE`, `COMPOSE_OBS` and `DEMO_COMPOSE` add `--env-file .env.keycloak` when the file exists
- [ ] 2.3 `Makefile`: add a `keycloak-env` prerequisite to every target that starts the stack. It refuses leftover moved lines in `.env`, naming them only. When the bundled Keycloak will start and the file is missing, it copies the example in `dev` and stops otherwise (design D4, D5)
- [ ] 2.4 Check that `make up-d` in `none` mode with no `.env.keycloak` starts the stack, and that `make db-apply SQL=015_keycloak_db.sh` still gets the database password

## 3. Service guards

- [ ] 3.1 `packages/shared-py/src/opencg_shared/auth.py`: define the moved-name list next to `DEV_ONLY_PREFIX`. Refuse at startup outside `dev`/`test` when any of them is in the environment, and warn once in `dev`/`test`. Names only
- [ ] 3.2 The same in `services/mcp-server/src/config.ts`
- [ ] 3.3 The same in `services/admin-ui/src/lib/auth/config.ts`
- [ ] 3.4 Unit tests in each (`packages/shared-py/tests/test_auth.py`, `services/mcp-server/src/auth.test.ts` or `config.test.ts`, `services/admin-ui/src/lib/auth/config.test.ts`): production refusal names the variable and omits the value; dev warning; the list equals the names in `.env.keycloak.example`
- [ ] 3.5 `infra/keycloak/entrypoint.sh`: point its "must be set" message to `.env.keycloak.example` for the moved names. The `dev-only-` check is unchanged

## 4. Test, demo and CI tooling

- [ ] 4.1 `tests/smoke/lib.sh`: `setting` reads the shell, then `.env.keycloak`, then `.env`. The compose array adds `--env-file "$ROOT/.env.keycloak"` when present. The `oidc` path copies the example in `dev`/`test` or stops, as the Makefile does
- [ ] 4.2 `tests/smoke/run.sh`: in `oidc` mode, fail if any of `pipeline`, `ingestion`, `mcp-server` or `admin-ui` has a moved variable name in its container environment (`docker inspect`, names only) (design D7)
- [ ] 4.3 `services/admin-ui/e2e/env.ts`: `setting` reads `.env.keycloak` after the shell and before `.env`
- [ ] 4.4 `demo/scripts/common.sh`: `cfg` reads `.env.keycloak` after the shell and before `.env`; the compose array adds the file. `demo/scripts/seed.sh`: the "not set" message names `.env.keycloak.example`
- [ ] 4.5 `.github/workflows/ci.yml`: each job that creates `.env` from the example also copies `.env.keycloak.example` to `.env.keycloak`, and `COMPOSE_TEST` and the other inline compose commands add `--env-file .env.keycloak`
- [ ] 4.6 `tests/smoke/fixture.sh` and the compose commands quoted in `docs/OPERATIONS.md`: add `--env-file .env.keycloak` (find them all with `grep -rn -- '--env-file'`)

## 5. Docs

- [ ] 5.1 `docs/OPERATIONS.md`, "Using the bundled Keycloak": secrets come from `.env.keycloak`, except the admin UI client secret. Restate the `dev-only-` refusal per process
- [ ] 5.2 `docs/OPERATIONS.md`, "Configuration": `.env` goes into every openCG service and `.env.keycloak` into none of them. Name the minimum Compose version for several `--env-file` flags
- [ ] 5.3 `docs/OPERATIONS.md`: a short section on moving Keycloak secrets out of `.env`, with the numbered steps from design.md's migration plan, which the Makefile and service messages link to. Add a troubleshooting row for the leftover-lines message
- [ ] 5.4 `docs/DEMO.md`: persona password and troubleshooting rows point to `.env.keycloak`
- [ ] 5.5 `SECURITY.md`: the bundled Keycloak and default-credentials rows name `.env.keycloak.example`
- [ ] 5.6 `CHANGELOG.md`: an Unreleased entry, marked breaking for existing `oidc` checkouts, with the migration link
- [ ] 5.7 `make check-docs`

## 6. Verify

- [ ] 6.1 `make test` and `make lint`
- [ ] 6.2 Fresh clone, `cp .env.example .env` only: `make smoke`, `make e2e` and `make demo-smoke` pass in `oidc` mode, including the name check from 4.2
- [ ] 6.3 Existing checkout with the old lines in `.env`: `make up-d` stops and lists them; after moving them, `make up-d` brings Keycloak back with its realm and data
- [ ] 6.4 `OPENCG__ENVIRONMENT=production` with a moved variable injected into the pipeline: the pipeline refuses to start, naming it only
- [ ] 6.5 `make secrets-scan` and the pre-push secret grep in AGENTS.md
- [ ] 6.6 `openspec validate split-keycloak-env --strict`, `make check-roadmap`

## 7. Finish

- [ ] 7.1 Commit, push and open the pull request; CI `static`, `stack`, `observability` and `dependency-review` checks pass
- [ ] 7.2 After `add-identity-and-opa` is archived (this delta modifies its `identity-access` requirement), run `openspec archive split-keycloak-env` and delete the `split-keycloak-env` item from `ROADMAP.md` in the same pull request
- [ ] 7.3 Tick `add-identity-and-opa` task 15.8, or note in its archive that this change closes it
