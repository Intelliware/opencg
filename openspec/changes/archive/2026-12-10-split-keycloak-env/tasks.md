## 0. Roadmap and approval

- [x] 0.1 Set the `split-keycloak-env` item in `ROADMAP.md` to `proposed`, with Owner `emphilip`
- [x] 0.2 Restate the item's Scope (design D1, D3): every Keycloak-only credential moves; Compose substitutes from the new file, Keycloak receives its secrets, Postgres receives only the database password, and no openCG service receives any of them. Set `Depends on: add-identity-and-opa` (archive order)
- [x] 0.3 Owner approves the proposal and answers design.md's open questions; set the item to `in-progress` (approved 2026-12-02; decisions recorded in design.md)
- [x] 0.4 Re-size the item to M and keep the change whole (design.md, decision 5)

## 0b. Verify assumptions (first implementation phase)

Run these before writing the code that relies on each one (design.md, "To verify in the first implementation phase"). If one fails, update design.md and the affected tasks first.

- [x] 0b.1 In the stack's Postgres 16 container, run a throwaway copy of the `015_keycloak_db.sh` heredoc using `\getenv kc_password OPENCG__KEYCLOAK__DB_PASSWORD`. Check that it creates and updates the role, and that the password is not on `psql`'s command line (`ps` inside the container). Feeds task 2.2
- [x] 0b.2 With the installed Compose, check `docker compose --env-file <file> config` against a throwaway env file using dummy values:
  - `export NAME=value`;
  - `NAME="value"` and `NAME='value'`;
  - a CRLF line;
  - a repeated name;
  - a set-but-empty shell variable against a non-empty file value.

  Record the results as the parser's test cases in task 2.3
- [x] 0b.3 On a running `none`-mode stack, record the Postgres volume name and one catalogue row. Recreate Postgres with the Keycloak database password added. Check the volume and row survive, and whether the pipeline and ingestion serve requests again without a restart. Feeds task 6.7 and decides whether the preflight restarts them
- [x] 0b.4 Confirm the minimum Compose version that accepts several `--env-file` flags, and that Compose rejects `--env-file` after a subcommand. Feeds tasks 4.6 and 5.2

## 1. Env files

- [x] 1.1 Add `.env.keycloak.example` with the nine moved variables (design D1) and their existing `dev-only-…` values. Keep the development-only warning and the note that Keycloak reads them at first realm import. Say that a production bundled Keycloak must delete or replace the six smoke and dev-user lines (design D5)
- [x] 1.2 Remove those lines from `.env.example`. In the bundled Keycloak section, point to `.env.keycloak.example` and keep `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET`
- [x] 1.3 Add `.env.keycloak` to `.gitignore`. Check that `git check-ignore .env.keycloak` matches and that `.env.keycloak.example` is tracked

## 2. Preflight script, Postgres, compose and Makefile

- [x] 2.1 Add `scripts/keycloak-env.sh` (design D4, D5). It honours `OPENCG_ROOT`, starts with `exec >&2` so everything (including `docker compose up` and `015_keycloak_db.sh`) goes to stderr, and reads the moved names from the active assignments in `.env.keycloak.example`. Its steps, in order:
  1. stop cleanly if `.env` is missing, creating nothing;
  2. the leftover check on `.env`: active `NAME=` / `export NAME=` assignments, empty values included, `#` lines ignored, names only;
  3. when told Keycloak is starting, copy or stop for a missing `.env.keycloak`: copy in `dev`/`test`, stop otherwise;
  4. when told Keycloak is starting, the database step:
     - resolve the password as Compose does: a set shell variable wins even when empty, otherwise the last active assignment in `.env.keycloak` (parser below); stop naming it and the example if the result is empty;
     - announce on stderr if the running `postgres` lacks it (`docker inspect`, names only);
     - `up -d --wait postgres` with both env files;
     - `015_keycloak_db.sh` through `exec -T postgres bash -s`.

  Before passing two env files it stops below Compose v2.17.0, which would silently use only the last one (design, phase 0b finding 4). It also provides the shared active-assignment parser, following Compose's rules from phase 0b finding 2 (design D6): an active-assignment parser shared with the preflight: `NAME=` or `export NAME=` with optional leading whitespace, `#` lines ignored, one layer of matching `"` or `'` quotes and a trailing `\r` stripped, last assignment wins.
- [x] 2.2 `infra/postgres/init/015_keycloak_db.sh`: read the password with `\getenv kc_password OPENCG__KEYCLOAK__DB_PASSWORD` inside the SQL heredoc instead of `psql -v kc_password=…` (line 29), so it is on no command line. Check first-volume init and a re-run both work
- [x] 2.3 Tests in `scripts/tests/` for the script, run with `make test-scripts`:
  - active-assignment matching (comments, `export`, whitespace, empty values);
  - missing `.env`, with nothing created;
  - `OPENCG_ROOT`;
  - copy in `dev`/`test`, stop in `production`;
  - empty password stop, including an exported empty shell variable and `""` or `''` in `.env.keycloak`;
  - the parser, with the cases from phase 0b finding 2: `export`, spaces around `=`, quotes and `\"` inside double quotes, a CRLF line, an inline ` #` comment, trimmed whitespace and a repeated name;
  - the Compose version check;
  - name extraction from the example;
  - no output on stdout and no value in any message
- [x] 2.4 `infra/compose/docker-compose.yml`: update the comments on the `keycloak` and `postgres` blocks to say their secrets come from `.env.keycloak` by name. Keep the by-name entries; add no `env_file` for the new file (design D3)
- [x] 2.5 `Makefile`: `COMPOSE`, `COMPOSE_OBS` and `DEMO_COMPOSE` gain `$$(test -f .env.keycloak && printf '%s' '--env-file .env.keycloak')`, evaluated by the recipe's shell, not `$(wildcard …)`
- [x] 2.6 `Makefile`: call the script first, with the Keycloak-starting flag from the table in design D4:
  - `up`, `up-d`, `up-obs`: when `BUNDLED_IDP` is set. In `up-obs`, after `check-grafana-exposure.sh`;
  - `e2e`, `e2e-ui`: when `BUNDLED_IDP` is set or `$${OPENCG_TEST_AUTH_MODE:-oidc}` is not `none`;
  - `ci-stack`: always;
  - `demo-up`: always, after its dev check and, with `OBS=1`, after `check-grafana-exposure.sh`, so no read-only guard runs after a side effect;
  - `db-apply SQL=015_keycloak_db.sh`: runs the whole script (always starting) instead of the generic `exec`
- [x] 2.7 Check (done by running the real Makefile with stub `docker` and `pnpm` in `scripts/tests/test_keycloak_env.py`; the live-stack run is part of 6.2 and 6.5):
  - `make up-d` in `none` mode with no `.env.keycloak` starts the stack;
  - `make up-d` with an external issuer and no file starts the stack;
  - the run that creates `.env.keycloak` passes it to compose in the same invocation
- [x] 2.8 `scripts/keycloak-env.sh --move` (design D8; decided by the owner, 2026-12-07): back up `.env` to `.env.bak-keycloak-split` with its permissions; move the active assignments of the moved names, word for word and in order, into a new mode-600 `.env.keycloak`; rewrite `.env` atomically, leaving comments alone; print names only; finish an interrupted run and do nothing after a finished one; refuse, changing nothing, a missing `.env`, a different existing `.env.keycloak` or backup, an unwritable directory, a symlinked `.env` and a Git checkout that doesn't ignore `.env.keycloak` or the backup; fall back to the script's own example for an older checkout. The leftover message mentions `--move`
- [x] 2.9 `scripts/tests/test_keycloak_env_move.py`, on dummy files only: `export`, quoted, CRLF and repeated lines; byte-for-byte contents and modes of `.env`, `.env.keycloak` and the backup; the re-run and the interrupted run; each refusal leaving every file unchanged; a read-only directory; the symlink; Git not ignoring the file, and `.git/info/exclude` being enough; the older checkout; no temporary file left, no Docker call, empty stdout and no value in any message
- [x] 2.10 Review fixes for `--move` (design D8): refuse a symlink or non-regular file at `.env.keycloak` or the backup, an extra argument, a multi-line quoted value and a Git checkout that doesn't ignore a `.env.bak-keycloak-split.tmp-*` name or can't answer; write through mode-600 temporary files, then apply `.env`'s mode and group (a read-only `.env` works); keep a missing final newline; undo this run's files on failure or INT, TERM and HUP, re-raising the signal. Tests: each case, with every file's bytes and mode compared after a refusal, a signal sent to the process group mid-move, a failed rename and an immutable `.env`
- [x] 2.11 Review round 2 for `--move` (design D8): a lock against a second run; remove the temporary files a SIGKILL-ed run left (never on a refusal); `sync` before replacing `.env`; the Git check ignores `GIT_DIR` and the like; awk reads files on stdin (a path with `=`); only a valid name makes a line an assignment; a resumed `.env.keycloak` keeps its mode until the new `.env` is ready and checked. Tests for each, including SIGINT after `.env.keycloak` exists and a real SIGKILL followed by a re-run
- [x] 2.12 Review round 3 (design D4, D5, D8): the parser (and the e2e copy) strips a UTF-8 byte order mark, reads bare `NAME` lines, ends an unquoted value only at a space before `#`, unescapes `\a \b \f \v` and `\0NNN` in double quotes, rejects ASCII punctuation in a name, and the e2e copy looks names up as own properties only; `--move` splits with that parser (colon and bare lines, `\'` inside a multi-line value), refuses a move that changes a value or an `.env` Compose can't read, works on one snapshot of `.env` and refuses to replace it if it changed, and removes a killed run's leftovers on a no-op re-run; the lock refuses a directory and another user's live process, and takes over a stale lock through a `.lock.takeover` directory; the preflight checks both files' syntax before Compose, reads the database password after `.env`, refuses a `dev-only-` one outside `dev` and `test`, and waits for Postgres over TCP; `require_dev` treats an empty shell `OPENCG__ENVIRONMENT` as `production`; `docs/OPERATIONS.md` names `make db-apply SQL=015_keycloak_db.sh` for a plain two-file start on an existing volume. Tests for each, and 22 more cases recorded from Docker Compose 5.7.0 in `compose-env-cases.json`

## 3. Service guards

- [x] 3.1 `packages/shared-py/src/opencg_shared/auth.py`:
  - define the moved-name list next to `DEV_ONLY_PREFIX`;
  - define a constant for the section `"Moving Keycloak secrets to .env.keycloak"` in `docs/OPERATIONS.md`, next to `MIGRATION_DOC`;
  - in `startup_checks`, before the `dev-only-` check: raise when any moved variable is non-empty and the environment is not `dev`/`test` (unset counts as `production`); otherwise `log.warning` once. Names only;
  - the `dev-only-` scan skips the moved names, and its message names both example files
- [x] 3.2 `services/mcp-server/src/config.ts`: the same list, constant and refusal in `loadConfig`, before the `dev-only-` check, which skips the moved names and whose message names both example files. Export a pure helper that returns the warning text. `services/mcp-server/src/index.ts` logs it once through `log()` (stderr, never stdout)
- [x] 3.3 `services/admin-ui/src/lib/auth/config.ts`:
  - the same list, constant and problem in `startupProblems`;
  - exclude the moved names from the `dev-only-` filter (lines 91-99), which still reports the others and names both example files;
  - export the same pure warning helper, which `services/admin-ui/src/instrumentation-node.ts` logs once with `console.warn`
- [x] 3.4 Unit tests in each:
  - `packages/shared-py/tests/test_auth.py`, `services/mcp-server/src/auth.test.ts` (or a `config.test.ts`), `services/admin-ui/src/lib/auth/config.test.ts`;
  - the production refusal names the variable and the migration section, and omits the value;
  - unset `OPENCG__ENVIRONMENT` refuses; an empty value does not;
  - a moved variable holding `dev-only-…` gets only the migration message. The admin UI test asserts no `dev-only-` problem names it, while `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET=dev-only-…` still gets one;
  - the dev warning;
  - the `dev-only-` message names both `.env.example` and `.env.keycloak.example`;
  - the list equals the names in `.env.keycloak.example`
- [x] 3.5 `infra/keycloak/entrypoint.sh`:
  - change the `require` message (line 32), or pass a file name to `require`, so the names checked at lines 41 and 49-50 point to the right example file: `KC_DB_PASSWORD`, `KC_BOOTSTRAP_ADMIN_PASSWORD` and the smoke and dev-user names to `.env.keycloak.example`, `OPENCG__ADMIN_UI__*` to `.env.example`;
  - the `dev-only-` message at line 65 names both example files. Its logic is unchanged;
  - a test in `scripts/tests/` runs the script with a missing variable and checks the `require` message names the right example file. It fails before any file is touched (line 41 runs before line 43). Task 6.10 checks the `dev-only-` message on a real container. (Done: `scripts/tests/test_keycloak_entrypoint.py` covers the common `require` calls. The dev/test `require` runs after the import directory is created, so it and the `dev-only-` message were checked in a throwaway container of the pinned Keycloak image that stops before `kc.sh`.)

## 4. Test, demo and CI tooling

- [x] 4.1 `tests/smoke/lib.sh`:
  - `cfg` reads the shell, then `.env.keycloak`, then `.env`, reading `.env.keycloak` with the shared parser from 2.1;
  - when sourced, append `--env-file "$ROOT/.env.keycloak"` to `COMPOSE` if the file exists, and run no preflight;
  - add `smoke_preflight`, which runs the script (Keycloak starting when `OPENCG_TEST_AUTH_MODE` is not `none`) and appends the flag if the file has just been created;
  - the message at line 95 names `.env.keycloak`
- [x] 4.2 `tests/smoke/run.sh`: call `smoke_preflight` after the `SMOKE_DRY_RUN=1` exit and before `trap cleanup EXIT` (line 109) and the overall timer, so a failed preflight runs no cleanup and no compose command. In `oidc` mode, read each container's variable names with `docker inspect` (names only) and check them against `.env.keycloak.example` (design D7):
  - `pipeline`, `ingestion`, `mcp-server` and `admin-ui` hold none;
  - `admin-ui` holds `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET`;
  - `postgres` holds `OPENCG__KEYCLOAK__DB_PASSWORD` and no other moved name
- [x] 4.3 `tests/smoke/fixture.sh`: only the `up` branch calls `smoke_preflight`. The `restore` commands (lines 37-41) add `--env-file "$ROOT/.env.keycloak"` only when the file exists. `sql`, `create`, `ingest`, `remove` and `paths` run no preflight and get the flag from `lib.sh`
- [x] 4.4 `services/admin-ui/e2e/env.ts`: `setting` reads `.env.keycloak` when called, not at import, in the order shell, `.env.keycloak`, `.env`, with a TypeScript copy of the parser from 2.1, tested against the same cases. Messages and comments name `.env.keycloak` in `e2e/env.ts:57`, `e2e/idp.ts:25` and `e2e/global-setup.ts:36`
- [x] 4.5 `demo/scripts/common.sh`:
  - `cfg` reads the shell, then `.env.keycloak`, then `.env`, reading `.env.keycloak` with the shared parser from 2.1;
  - when sourced, append the flag to `COMPOSE` if the file exists, and run no preflight;
  - add `demo_preflight` (Keycloak always starting), which appends the flag if the file has just been created.

  `demo/scripts/smoke.sh` calls `demo_preflight` after `require_dev` and before its compose `up` (line 14). `client-token.sh`, `seed.sh`, `reset.sh` and `corpus-smoke.sh` don't call it. In `demo/scripts/seed.sh`, the messages at lines 111 and 322 name `.env.keycloak`
- [x] 4.6 `.github/workflows/ci.yml`:
  - do **not** create `.env.keycloak`. The `stack` and `observability` jobs keep copying only `.env.example`, so their `none`-mode start followed by `oidc` smoke exercises the fresh-clone path;
  - `COMPOSE_TEST`, `COMPOSE_OBS` and `COMPOSE_OBS_TEST` stay fixed strings;
  - every step that runs them, and the extra `docker compose … up` at line 209, builds `extra=(); [ -f .env.keycloak ] && extra=(--env-file .env.keycloak)` and puts `"${extra[@]}"` right after the `$COMPOSE_*` string, before the subcommand (`--env-file` is a global option). That includes `$COMPOSE_OBS pull` (line 374), `$COMPOSE_OBS up` (line 381) and the `if: failure()` log steps (lines 251-257 and 385-391)
- [x] 4.7 Find any remaining compose commands with `grep -rn -- '--env-file'` and apply the same rule: add the file only when it exists. (Done: the only other one, `docs/OPERATIONS.md:456`, is task 5.4; the same raw command in the `060_audit_cost.sql` header now reads `make db-apply SQL=060_audit_cost.sql`. `scripts/tests/test_keycloak_env.py` checks every compose command in `ci.yml`.)

## 5. Docs and agent guides

- [x] 5.1 `docs/OPERATIONS.md`, "Using the bundled Keycloak":
  - secrets come from `.env.keycloak`, except the admin UI client secret;
  - show the two-file `docker compose` command, and say that a `dev`/`test` start without the preflight still loads any leftover lines from `.env`;
  - restate the `dev-only-` refusal per process;
  - a production bundled Keycloak must delete or replace the unused smoke and dev-user lines in `.env.keycloak`;
  - replace line 78 ("On an existing one, run `make db-apply SQL=015_keycloak_db.sh` once"): the stack now prepares Keycloak's database whenever it starts Keycloak, recreating Postgres once if needed
- [x] 5.2 `docs/OPERATIONS.md`, "Configuration": `.env` goes into every openCG service and `.env.keycloak` into none of them. Name the minimum Compose version (v2.17) for several `--env-file` flags. Line 46: `make smoke` and `make e2e` read host ports from `.env` and credentials from `.env.keycloak`
- [x] 5.3 `docs/OPERATIONS.md`: add a section with the exact heading **"Moving Keycloak secrets to .env.keycloak"**, matching the constants in 3.1-3.3. It holds the numbered steps from design.md's migration plan, covering both paths: delete the nine lines in `none` mode or with your own IdP, or move them with the bundled Keycloak. Add troubleshooting rows for the leftover-lines, missing-file and empty-password messages. In "Migrating from the stopgaps" (line 143), drop `SQL=015_keycloak_db.sh` or say it is now automatic
- [x] 5.4 `docs/OPERATIONS.md:456`: replace the raw compose command for `060_audit_cost.sql` with `make db-apply SQL=060_audit_cost.sql`
- [x] 5.5 `docs/DEMO.md`: the persona password (line 37) and troubleshooting rows point to `.env.keycloak`. The prerequisites (lines 13-14) name Compose v2.17 and say `make demo-up` creates `.env.keycloak` from the example in `dev`
- [x] 5.6 `SECURITY.md`: the bundled Keycloak and default-credentials rows name `.env.keycloak.example`
- [x] 5.7 `AGENTS.md` `## Secrets` and its three mirrors (`CLAUDE.md`, `.cursor/rules/opencg.mdc`, `.github/copilot-instructions.md`): `.env.keycloak` is gitignored too, never commit it, and never open either file. Run `make check-agent-guides`. (Also `CONTRIBUTING.md`: never commit `.env.keycloak`.)
- [x] 5.8 `CHANGELOG.md`: an Unreleased entry, marked breaking for **every** existing checkout, with both migration paths and the link
- [x] 5.9 `make check-docs`
- [x] 5.10 `docs/OPERATIONS.md`, "Moving Keycloak secrets to .env.keycloak": the bundled-Keycloak step runs `scripts/keycloak-env.sh --move`, with moving by hand as a short fallback; `CHANGELOG.md` names `--move`

## 6. Verify

- [x] 6.1 `make test`, `make test-scripts` and `make lint` (Also `make typecheck`. Done 2026-12-02, all green.)
- [ ] 6.2 Fresh clone, `cp .env.example .env` only, `make up-d` (`none` mode, no `.env.keycloak`), then `make smoke`, `make e2e`, `make demo-up` and `make demo-smoke`: all pass in `oidc` mode, including the container checks from 4.2
- [ ] 6.3 `make demo-corpus-smoke` on a seeded corpus: `client-token.sh` still prints only the token
- [ ] 6.4 `OPENCG_TEST_AUTH_MODE=none make e2e` with no `.env.keycloak`: passes, and its restore succeeds
- [ ] 6.5 An existing checkout whose `.env` came from the old `.env.example`:
  - `make up-d` stops and lists the nine lines;
  - after deleting them (`none` mode) it starts;
  - after moving them (bundled Keycloak) Keycloak returns with its realm and data
- [ ] 6.6 `OPENCG__ENVIRONMENT=production` with a moved variable injected into the pipeline: the pipeline refuses to start with the migration message, naming the variable only
- [ ] 6.7 The one-time Postgres recreation on a running `none`-mode stack:
  - before switching, record the Postgres volume name and one catalogue row the run did not create;
  - after Keycloak starts, the volume is the same and the row is still there;
  - the pipeline and ingestion recover without a restart of their own. If they don't, the preflight also restarts them (design Risks)
- [x] 6.8 `make secrets-scan` and the pre-push secret grep in AGENTS.md (Done 2026-12-02. `make secrets-scan` scans no commits from a git worktree, so gitleaks ran on a clone of this branch: the change's 13 commits and the checked-out tree, no leaks. The grep finds nothing in the change's diff.)
- [x] 6.9 `openspec validate split-keycloak-env --strict`, `make check-roadmap` (Done 2026-12-02. Validation prints an INFO that archiving needs the `identity-access` spec, which exists once `add-identity-and-opa` is archived; see 7.2.)
- [x] 6.10 Start the bundled Keycloak with `OPENCG__ENVIRONMENT=production` and a `dev-only-` value in `.env.keycloak`: it refuses, and its log names the variable and both example files (Done 2026-12-02 without the shared stack: `docker compose -p sketest … --env-file .env --env-file .env.keycloak run --rm --no-deps keycloak` from a scratch copy of `infra/` with dummy values. Keycloak refused, naming `KC_BOOTSTRAP_ADMIN_PASSWORD` and both example files, no value. Without `--env-file .env.keycloak` it stopped with "KC_DB_PASSWORD must be set (see .env.keycloak.example …)". Everything removed afterwards.)

## 7. Finish

- [x] 7.1 Commit, push and open the pull request; CI `static`, `stack`, `observability` and `dependency-review` checks pass (Done: merged as #17 with all four checks green.)
- [x] 7.2 After `add-identity-and-opa` is archived (this delta modifies two of its `identity-access` requirements), run `openspec archive split-keycloak-env` and delete the `split-keycloak-env` item from `ROADMAP.md` in the same pull request (Done: `add-identity-and-opa` was archived on 2026-12-01; this change was archived on 2026-12-10.)
- [x] 7.3 Tick `add-identity-and-opa` task 15.8, or note in its archive that this change closes it (Done at archive: 15.8 is ticked and its disposition row names this change.)

## Disposition at archive (2026-12-10)

| Task | Disposition |
|---|---|
| 6.2–6.7 Live-stack and by-hand checks | Carried to roadmap `run-live-stack-checks`. The unit and script tests behind each one (6.1) are green |
| 7.1 Commit, push, open the PR | Done: merged as #17 |
| 7.2 Archive | Done |
| 7.3 `add-identity-and-opa` 15.8 | Done: ticked in its archive |
