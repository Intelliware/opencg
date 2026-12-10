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
| `OPENCG__DEMO__PASSWORD` | Host-side demo seed only; no service reads it. Today `env_file` still delivers it to the four app containers with the rest of `.env`. `demo/scripts/seed.sh:121` pipes it on stdin into one `exec` of `kcadm.sh set-password` in the Keycloak container, so it is not in that container's environment. Once it moves to `.env.keycloak`, no container receives it |
| `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` | Admin UI **and** Keycloak (realm import) |

Host-side scripts read secrets themselves, from the shell environment and then `.env`:
- `cfg` in `tests/smoke/lib.sh:20`;
- `setting` in `services/admin-ui/e2e/env.ts:29`, from a copy of `.env` it loads when the module is imported (`:27`);
- `cfg` in `demo/scripts/common.sh:13`.

Each of these builds its compose command when it is sourced or imported (`tests/smoke/lib.sh:30-58`, `demo/scripts/common.sh:42`). Some scripts print data on stdout that a caller parses:
- `demo/scripts/client-token.sh` prints a bare token that `demo/scripts/corpus.py:241-251` reads;
- `tests/smoke/fixture.sh sql` prints rows that `services/admin-ui/e2e/fixture-cli.ts:20-25` parses, with stdout and stderr merged.

Three places guard against the public `dev-only-…` values outside `dev` and `test`:
- `startup_checks` in `opencg_shared/auth.py:196-212` (pipeline and ingestion) raises at the first problem, and also logs startup warnings;
- `loadConfig` in `services/mcp-server/src/config.ts:115-150` throws at the first problem, and its callers log through `log()` in `src/index.ts` (stderr; stdout is the stdio JSON-RPC stream);
- `startupProblems` in `services/admin-ui/src/lib/auth/config.ts:79-100` collects every problem, and its `dev-only-` scan covers every `OPENCG__*` and `KC_*` key (`:91-99`). `src/instrumentation-node.ts` logs the results.

Each scans its own process environment for `OPENCG__*` or `KC_*` values starting `dev-only-`. Keycloak's entrypoint does the same for its own environment (`entrypoint.sh:59-65`). Because every service currently sees Keycloak's secrets, a production stack using its own IdP can be refused over a Keycloak password nobody uses.

## Goals / Non-Goals

**Goals:**
- No openCG service container (pipeline, ingestion, MCP server, admin UI) receives a credential that only Keycloak and the test tooling use.
- Of the variables in `.env.keycloak`, Postgres receives only the Keycloak database password.
- `none` mode, an external IdP, and the README quickstart need no extra step.
- A fresh clone can run `make up-d` in `none` mode and then `make smoke`, `make e2e` or `make demo-up` with no manual step.
- An existing checkout that still has the old lines in `.env` is told exactly what to delete or move, instead of silently keeping the leak.

**Non-Goals:**
- Docker or compose `secrets:` (files under `/run/secrets`). See Alternatives.
- Narrowing what else each service receives from the shared `.env`, such as the admin UI client secret or the Ollama Cloud key. That is the `isolate-service-env` roadmap item, which depends on this change.
- Moving the Postgres password, which the pipeline and ingestion need.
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

When `.env.keycloak` exists, every compose command passes `--env-file .env --env-file .env.keycloak` (Compose v2 merges them; the later file wins on a clash, and the shell wins over both). The compose file keeps its by-name entries. The `keycloak` service gets eight moved names plus the shared client secret it already lists; the ninth, the demo password, stays host-only. `postgres` gets `OPENCG__KEYCLOAK__DB_PASSWORD`, alongside its own `POSTGRES_*` settings. No service has `env_file: .env.keycloak`.

**Why by name, not `env_file` on Keycloak:** Postgres needs the database password too. Giving Postgres the whole file would put Keycloak's admin password in a container that the app connects to as the database superuser, where `COPY … FROM PROGRAM 'env'` can read it. By-name entries are also an allowlist: a variable added to the file reaches no container until the compose file names it.

**What "only Keycloak reads it" means here:** the compose CLI reads the file for substitution. Keycloak receives its eight secrets, Postgres receives only the database password, and no openCG service receives any moved variable. The roadmap item's Scope and the spec say exactly that.

### D4. One preflight script, run only where the stack starts

`scripts/keycloak-env.sh` (alongside `scripts/check-grafana-exposure.sh`) does the checks and setup in one place. It honours `OPENCG_ROOT` (default: the repository root), as `tests/smoke/lib.sh:15` does. **All of its output goes to stderr:** it starts with `exec >&2`, so `docker compose up`, `015_keycloak_db.sh` and its own messages can never corrupt data that a caller reads from stdout.

It is never run when a script is sourced or imported. Only the commands that actually start the stack call it, and each caller says whether the bundled Keycloak is starting:

| Caller | When it runs | Keycloak starting when |
|---|---|---|
| Makefile `up`, `up-d`, `up-obs` | before compose `up`; in `up-obs`, after `check-grafana-exposure.sh` | `BUNDLED_IDP` is set |
| Makefile `e2e`, `e2e-ui` | before their own compose `up` | `BUNDLED_IDP` is set, or `OPENCG_TEST_AUTH_MODE` (default `oidc`) is not `none` |
| Makefile `ci-stack` | before its own compose `up` | always (it runs smoke, e2e and demo-smoke) |
| Makefile `demo-up` | after its `OPENCG__ENVIRONMENT=dev` check and, with `OBS=1`, after `check-grafana-exposure.sh` | always |
| Makefile `db-apply SQL=015_keycloak_db.sh` | instead of the generic `exec` | always |
| `smoke_preflight` in `tests/smoke/lib.sh`, called by `run.sh` (after the `SMOKE_DRY_RUN=1` exit) and by `fixture.sh up` | before compose `up` | `OPENCG_TEST_AUTH_MODE` is not `none` |
| `demo_preflight` in `demo/scripts/common.sh`, called by `demo/scripts/smoke.sh` | after `require_dev`, before its compose `up` | always |

Nothing else runs it:
- `fixture.sh` `restore`, `paths`, `sql`, `create`, `ingest` and `remove`;
- `SMOKE_DRY_RUN=1`;
- `demo/scripts/client-token.sh`, `seed.sh`, `reset.sh` and `corpus-smoke.sh`, which use a stack that is already running.

Demo targets stay dev-only: `demo_preflight` runs after `require_dev`, and `demo-up` runs the preflight after its dev check. So test and production never create `.env.keycloak` or touch Postgres through a demo command.

The script does these steps in order:
1. **`.env` exists.** If not, stop with "run `cp .env.example .env` first" and create nothing.
2. **Leftover check, always** (D5).
3. **When Keycloak is starting and `.env.keycloak` is missing:** with `OPENCG__ENVIRONMENT` `dev` or `test` (shell first, then `.env`, default `production`), copy `.env.keycloak.example` and say so. Otherwise stop, naming `.env.keycloak.example`. `dev` and `test` are the environments where the `dev-only-` values are already accepted, so the copy plants nothing that would be refused.
4. **When Keycloak is starting, prepare Keycloak's database:**
   1. Resolve `OPENCG__KEYCLOAK__DB_PASSWORD` the way Compose does. A shell variable that is set wins, even when empty (`${OPENCG__KEYCLOAK__DB_PASSWORD+set}`); otherwise use the last active assignment in `.env.keycloak`, read with the parser in D6 after `.env`, so `${DB_BASE:-}` sees `.env`'s value. If the result is empty, stop, naming the variable and `.env.keycloak.example`. Otherwise `015_keycloak_db.sh:19-23` would skip without an error. Outside `dev` and `test`, a value starting `dev-only-` stops here too: `015_keycloak_db.sh` resets the role's password, so the live role would get the public one before Keycloak's own check refuses it.
   2. Run `docker compose … --env-file .env --env-file .env.keycloak up -d --wait postgres`. Compose recreates the container only when its configuration changed. That happens once, on the first switch from `none` to the bundled Keycloak, or after the password changes. The data volume is kept. Before recreating, the script checks the running container's variable names (`docker inspect`, names only) and prints a one-line notice on stderr if the password is missing.
   3. Wait until Postgres accepts a TCP connection (`pg_isready -h 127.0.0.1` in the container, up to `KEYCLOAK_ENV_PG_WAIT` seconds, default 60). On a new volume the image runs its init scripts on a temporary server that listens only on the Unix socket, and the socket-based healthcheck can pass on it; the final server is the first to listen on TCP.
   4. Run `015_keycloak_db.sh` through `docker compose exec -T postgres bash -s`. The password is now in the container's own environment, so no `-e` and no value on any docker command line. The script is idempotent: it creates the role and database if they are missing, and resets the password.

Step 4 fixes the fresh-clone path. `make up-d` in `none` mode creates the Postgres volume and container with no Keycloak password. Postgres never re-runs init scripts, and `docker compose exec` inherits the old container's environment. Without step 4, a later `make smoke` would start Keycloak against a database that does not exist. Step 4 also leaves Postgres's environment as the spec and smoke's container check expect, instead of relying on `up keycloak` recreating it through `depends_on`.

**`015_keycloak_db.sh` reads the password with `\getenv`.** Today it passes the password to `psql -v kc_password="…"` (`015_keycloak_db.sh:29`), which puts it on `psql`'s command line inside the container. It changes to `\getenv kc_password OPENCG__KEYCLOAK__DB_PASSWORD` inside its quoted SQL heredoc, which `psql` 15 and later support; the image runs Postgres 16. The quoting with `:'kc_password'` is unchanged. Both the first-volume init and the preflight use it.

**Adding the env file at the time each command runs.** Every compose command adds `--env-file .env.keycloak` only if the file exists at that moment, because the preflight may have just created it:
- **Makefile:** `COMPOSE`, `COMPOSE_OBS` and `DEMO_COMPOSE` gain `$$(test -f .env.keycloak && printf '%s' '--env-file .env.keycloak')`, which the recipe's shell evaluates. Not `$(wildcard …)`: `:=` expands it when the Makefile is parsed, and GNU Make caches directory listings for the whole invocation, so the run that creates the file would miss it.
- **`tests/smoke/lib.sh` and `demo/scripts/common.sh`:** when sourced, they append `--env-file "$ROOT/.env.keycloak"` to their compose array if the file exists. So `fixture.sh sql`, `create`, `ingest` and `remove`, and every demo script, get it. `smoke_preflight` and `demo_preflight` append it too if the preflight has just created the file.
- **`tests/smoke/fixture.sh restore`** builds its own commands (lines 37-41) and adds the flag when the file exists.
- **CI:** `COMPOSE_TEST`, `COMPOSE_OBS` and `COMPOSE_OBS_TEST` (`ci.yml:83-86`, `:291-297`) are fixed strings that the shell splits without quotes, so they stay as they are. Every step that runs one, and the stack job's extra `docker compose … up` at `ci.yml:209`, adds the flag through a bash array: `extra=(); [ -f .env.keycloak ] && extra=(--env-file .env.keycloak)`. The array goes right after the `$COMPOSE_*` string and before the subcommand (`$COMPOSE_TEST "${extra[@]}" logs …`), because `--env-file` is a global option that Compose rejects after `up`, `pull`, `logs` or `ps`. That includes `$COMPOSE_OBS pull` (`:374`) and the `if: failure()` log steps (`:251-257`, `:385-391`), which can run after a failure that came before smoke created the file.

Compose exits non-zero on a missing `--env-file`, so no command passes the flag without checking for the file.

### D5. Leftover copies in `.env` are refused

After this change, a moved line left in `.env` still leaks: compose would copy it into every openCG service. Two guards catch it:

1. **Preflight, every environment and every mode.** Step 2 of the script reads `.env` and matches active assignments only, in every form Compose reads: `NAME=` or `NAME: value`, with `export` and whitespace, including an empty value, and a bare `NAME` line, which passes the shell's value into every service. Lines starting with `#` are ignored. Before that, and before any Compose command, the script checks that Compose can read `.env` and an existing `.env.keycloak`, and names the line of the first problem, because Compose's own parse error can print a value. It lists the matching names, never the values, and points to the migration section. Failing in `dev` too is deliberate: it is the one moment every existing checkout is told to act.
2. **Services, outside `dev` and `test`.** The Python services, MCP server and admin UI refuse to start when a moved variable is set to a non-empty value in their environment and `OPENCG__ENVIRONMENT` is not `dev` or `test` (unset counts as `production`). This catches operators who run compose or their own orchestration without the Makefile. In `dev` and `test` they log one warning naming the variables. A moved variable is reported only with the migration message, never also with the `dev-only-` message. Where it sits:
   - **Python:** `startup_checks` raises at the first problem, so this check runs before the `dev-only-` check. Outside `dev` and `test` it raises; inside them it calls `log.warning`.
   - **MCP server:** `loadConfig` also throws at the first problem, so the same order is enough.
   - **Admin UI:** `startupProblems` collects every problem, so the exclusion below matters most here. With a moved name and another `dev-only-` value both set, it reports two problems: the migration one for the moved name, and the `dev-only-` one for the other, such as `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET`.
   - **Warnings:** each Node `config.ts` exports a pure helper that returns the warning text. `services/mcp-server/src/index.ts` logs it once through `log()` (stderr), and `services/admin-ui/src/instrumentation-node.ts` once with `console.warn`.
   - **Messages:** names only, never values, like the `dev-only-` rule. They point to the section **"Moving Keycloak secrets to .env.keycloak"** in `docs/OPERATIONS.md`, through a new constant next to the existing `MIGRATION_DOC`. That constant points to the stopgaps section and stays as it is.

**The `dev-only-` guards keep their logic, with one exclusion.** In all three openCG services the `dev-only-` scan skips the names listed in `.env.keycloak.example`, which the migration check handles instead. Python and the MCP server usually exit on the migration check before they reach the scan, but the exclusion keeps the rule the same in every service. Each process still refuses other public values in its own environment, and the messages name both example files. The bundled Keycloak keeps scanning every `OPENCG__*` and `KC_*` variable, because those secrets belong there. Keycloak's entrypoint still covers Keycloak's secrets; it scans its environment, which now gets them from `.env.keycloak`. Two of its messages change:
- **The `require` message** (`entrypoint.sh:32`, called at `:41` and `:49-50`) names the file that holds each variable. `KC_DB_PASSWORD`, `KC_BOOTSTRAP_ADMIN_PASSWORD` and the dev/test smoke and dev-user names come from `.env.keycloak.example`. `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` and `OPENCG__ADMIN_UI__PUBLIC_URL` come from `.env.example`.
- **The `dev-only-` message** (`:65`) names both example files.

**Production and the bundled Keycloak.** The entrypoint checks the smoke secrets and dev-user passwords for `dev-only-` values (`:59-65`) before it replaces the smoke secrets with random ones (`:69-71`). A production bundled-Keycloak deployment must therefore delete those six unused lines from `.env.keycloak` or set them to real values. That is true today for `.env`, but OPERATIONS will now say it.

**One consequence:** a production stack using its own IdP is no longer refused over unused `dev-only-` Keycloak values, because those now sit in a file nothing loads into a service.

### D6. Test and demo tooling look in the shell, then `.env.keycloak`

- `cfg` in `tests/smoke/lib.sh` and `cfg` in `demo/scripts/common.sh` check the shell environment, then `.env.keycloak`, then `.env`, then a default. They read `.env.keycloak` with an active-assignment parser shared with the preflight: `NAME=` or `export NAME=` with optional leading whitespace, `#` lines ignored, one layer of matching `"` or `'` quotes and a trailing `\r` stripped, last assignment wins. Compose's own env-file parser accepts these forms, so a line Keycloak receives is never reported missing by the tooling. In the shell scripts it is one function in `scripts/keycloak-env.sh` that they source; `e2e/env.ts` has a TypeScript copy tested against the same cases.
- `setting` in `services/admin-ui/e2e/env.ts` reads `.env.keycloak` when it is called, not when the module is imported. `global-setup.ts` imports it before `fixture("up")` creates the file on a fresh clone, so a copy taken at import would be empty. `.env` can stay loaded at import.
- Messages and comments that point to `.env` or `.env.example` for a moved credential now name `.env.keycloak`. They are in:
  - `tests/smoke/lib.sh:95`;
  - `services/admin-ui/e2e/idp.ts:25`, `e2e/global-setup.ts:36` and `e2e/env.ts:57`;
  - `demo/scripts/seed.sh:111` and `:322`.
- CI does not create `.env.keycloak`. Its `stack` job copies only `.env.example`, starts the stack in `none` mode (`ci.yml:206-209`), then runs `make smoke` in `oidc` mode. That is exactly the fresh-clone sequence, so CI exercises D4's copy and database steps.

### D7. Smoke proves the split

In `oidc` mode, smoke reads the variable names in each container's environment (`docker inspect`, names only, never values) and checks them against the names in `.env.keycloak.example`:
- `pipeline`, `ingestion`, `mcp-server` and `admin-ui` hold none of them;
- `admin-ui` holds `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET`;
- `postgres` holds `OPENCG__KEYCLOAK__DB_PASSWORD` and none of the other eight.

Keycloak becoming healthy, and smoke getting tokens for the three smoke accounts, prove that Keycloak and the tooling still get their values. Tests in `scripts/tests/` cover the preflight, run by `make test-scripts`:
- the leftover parsing;
- the missing-`.env` and `OPENCG_ROOT` handling;
- the copy rule and the empty-password stop;
- the name extraction;
- that nothing reaches stdout.

### D8. `--move` does the migration in one command

Added after approval (decision 6). `scripts/keycloak-env.sh --move` does what the migration plan's step 4 asks for on the bundled-Keycloak path, so an operator doesn't cut secrets between files by hand:
- **What moves:** every active assignment in `.env` of a name in `.env.keycloak.example`, found by the parser the leftover check uses (D5), so `NAME: value` and bare `NAME` lines move too and `#` lines never. Lines move byte for byte and in order, so quoting, a CRLF ending, an inline comment and a repeated name (the last still wins) keep their meaning for Compose.
- **Values stay the same:** Compose reads `.env.keycloak` after `.env`, so a moved `${LATER:-x}` would start seeing a `LATER` assigned further down `.env`, and a kept line can no longer see a moved variable. Before writing anything, the script resolves every variable in the old `.env` and in the two new files, with the shell's copies of the names `.env` assigns left out so the files alone decide, and refuses if any value differs, naming those variables only.
- **One snapshot:** the script reads `.env` once into a temporary copy, splits and backs up that copy, and replaces `.env` only if it still matches it, so an editor's save made meanwhile is never lost. If it no longer matches, the undo below still removes this run's files when the saved `.env` holds the moved lines, and otherwise keeps them and says so.
- **Files:** every file is written into a mode-600 temporary file, then given its final mode and group, then renamed into place. `.env` is first copied to `.env.bak-keycloak-split` with its mode and group (`.gitignore` already covers `.env.bak*`). `.env.keycloak` gets mode 600. `.env` is replaced by an atomic rename, like an editor's save, so a read-only `.env` (mode 400) works and a symlink to it from a worktree follows the new file. A missing final newline stays missing. Temporary files are named `.env.bak-keycloak-split.tmp-*` and are all created before the first write.
- **Output:** names only, on stderr: the names moved, the backup's path, and the example's names that `.env` didn't have (copy them in `dev`/`test`; leave the smoke, dev-user and demo lines out in staging or production, D5).
- **Failure and interruption:** a failed step, or INT, TERM or HUP, before `.env` is replaced removes this run's `.env.keycloak` and backup and every temporary file, then exits (re-raising the signal). Bash skips the EXIT trap when Ctrl-C kills it, so the three signals have their own trap. The undo runs only while `.env` still equals the backup or still holds the moved lines, so it can never delete the only copy of the moved lines.
- **Safe to re-run:** after a success there is nothing to move, so it exits 0 and changes nothing, apart from removing the temporary files a run killed with SIGKILL just after replacing `.env` left behind. A run killed with SIGKILL after writing `.env.keycloak` leaves a file that holds exactly the lines still in `.env`, and a re-run finishes; it also removes the temporary files (copies of `.env`) such a run left behind, once its own checks have passed. A regular backup identical to `.env` is reused.
- **One run at a time:** a lock, `.env.bak-keycloak-split.lock`, is a symlink whose target is the process ID, created atomically (`ln -sn`, after refusing a directory there, where `ln -s` would create the link inside it). A second `--move` refuses while that process exists; `kill -0` failing with "not permitted" means another user's live process. A lock whose process is gone is replaced only by the run that creates the directory `.env.bak-keycloak-split.lock.takeover`, and only while the lock still names that process, so two runs that both saw it stale can't both take it. A run killed during those few steps leaves the directory, and the next run says to delete it.
- **Durability:** before the rename that drops the old `.env`, it runs `sync`, so the backup, `.env.keycloak` and their directory entries reach the disk first. Standard tools offer no portable per-file `fsync`: GNU `sync FILE` doesn't exist on macOS, and only `fcntl(F_FULLFSYNC)` flushes a Mac drive's cache. So this is a global `sync`, which waits for the writes on Linux and starts them on macOS; a power cut at that moment on a Mac can still lose them.
- **Refusals, each before any write and changing nothing:** a missing `.env`, or one that isn't a regular file, belongs to another user or can't be read by Compose; a move that would change a value; an extra argument; an existing `.env.keycloak` with other content (merging two copies of a secret needs a person); an existing backup that differs from `.env` (it may be the only copy of an older `.env`); a symlink or non-regular file at either of those paths (a symlink would follow the rewritten `.env` or point a `chmod` elsewhere); a quoted value that continues on the next line (Compose's multi-line values; line-by-line moving would split it); a directory it can't write to; a Git checkout that doesn't ignore, or tracks, `.env.keycloak`, the backup or a temporary file, such as one older than this change, where `git add -A` would pick up the secrets (adding `.env.keycloak` and `.env.bak*` to the repository's `.git/info/exclude` covers every worktree); a Git checkout where git can't answer; another `--move` holding the lock. The Git check runs against the checkout's own repository, with `GIT_DIR`, `GIT_WORK_TREE`, `GIT_COMMON_DIR` and `GIT_INDEX_FILE` unset.
- **A symlinked `.env`** is refused with the command to run against the checkout that holds the file (the end of a symlink chain, quoted for the shell). Worktrees often share one `.env` through a symlink; the moved lines then belong next to that file, and each worktree links `.env.keycloak` the same way.
- **An older checkout:** when `OPENCG_ROOT` points at a checkout without `.env.keycloak.example`, the names come from the script's own checkout. So the move can run against a main checkout before it has this change.
- It never runs Docker and never starts the stack. The preflight runs `--move` only when asked; the leftover message mentions it.

## Measurement

This item is in the Now band but is not a benchmark row. The band summary measures items from `improve-retrieval-basics` on, and this change does not alter retrieval, entitlement or answers. It is kept when:
- on a fresh clone, after `cp .env.example .env` and `make up-d` (in `none` mode, no `.env.keycloak`), `make smoke`, `make e2e`, `make demo-up` and `make demo-smoke` pass, including the container checks;
- `make demo-corpus-smoke` still gets tokens through `client-token.sh`;
- CI's `stack` and `observability` jobs pass without creating `.env.keycloak` themselves;
- the service unit tests cover the refusal, the warning, the unset and empty cases, the check order and the name list;
- `make secrets-scan` finds nothing in `.env.keycloak.example` beyond the documented `dev-only-` values.

## Alternatives considered

- **Compose `secrets:` (files in `/run/secrets`).** This is the strongest isolation: values never enter any process environment, and Keycloak's entrypoint could export them just before starting. Rejected for this S-sized item. It needs one file per secret, changes to the entrypoint and the Postgres init script, and a different story for host-side tooling. That is a larger change than the item describes. It stays possible later; D1's names and D2's file are compatible with it.
- **`env_file: .env.keycloak` on the Keycloak service.** Simpler compose, but Postgres would still need the database password from substitution, so the CLI reads the file anyway. It also loses the by-name allowlist. Rejected (D3).
- **Pass the password only to the `exec` with `-e`, without recreating Postgres.** This avoids the one-time Postgres restart. But the container keeps a configuration without the password, contradicting the spec and smoke's container check. Compose would also recreate it anyway the next time `up keycloak` runs, as a hidden side effect. Rejected in favour of D4 step 4.2, which makes the restart deliberate and visible.
- **Copy `.env.keycloak.example` on every `make up-d` in `dev`, whatever the mode, so the Postgres volume always gets the password at creation.** Simpler than D4's database step, but it doesn't fix a volume created before the file existed, or one created by plain `docker compose`. It also puts a Keycloak file in `none`-mode stacks that never use it. Rejected.
- **Run the preflight when `common.sh` or `lib.sh` is sourced.** That catches every script, but breaks `client-token.sh`'s stdout contract and `fixture.sh sql` parsing. It would also run before `require_dev`, re-run Postgres setup on every token refresh, and touch the stack from commands that don't start it. Rejected (D4).
- **Move only the admin and database passwords (the item's literal Scope).** Leaves the `admin`-role smoke client secret in every container. Rejected (D1).
- **Keep the old lines working with a deprecation warning.** A warning in a `make up-d` log is easy to miss, and the point is to stop the leak. Rejected in favour of D5's refusal, which names the lines.
- **Copy `.env.keycloak.example` in every environment.** Convenient, but it would plant public values in a non-dev deployment. Only `dev` and `test` get the automatic copy (D4); the `dev-only-` guards are the backstop.

## Risks / Trade-offs

- **Every existing checkout stops on its next stack command**, because `.env.example` shipped the nine lines uncommented in every mode → the message names the variables and the migration section. Stacks in `none` mode or on their own IdP delete the lines. Stacks on the bundled Keycloak move them, keeping their values. Keycloak only reads secrets at first realm import and the database password is unchanged, so nothing needs `make down-v`.
- **The refusal is the preflight's.** A `dev` or `test` start that skips it, such as a plain `docker compose --env-file .env up` with the moved lines still in `.env`, keeps loading them into the four services. Those services only warn there, by design, so this leaks until the lines are moved. Outside `dev` and `test` the services refuse. OPERATIONS says so next to the two-file command.
- **Postgres is recreated once** on the first switch from `none` to the bundled Keycloak, and again if the database password changes → the preflight prints a notice first, and the volume is kept. A request in flight in the pipeline or ingestion during the restart can fail. Task 6.7 checks that both recover without a restart of their own; if not, the preflight also restarts them.
- **The admin UI client secret still reaches the pipeline, ingestion and MCP server** through `env_file: ../../.env`. It grants only the `opencg-admin-ui` client's code flow, which needs a user's sign-in, so it is far less useful than the moved secrets. The `isolate-service-env` roadmap item removes it, along with every other setting a service doesn't use.
- **Someone runs plain `docker compose` without `--env-file .env.keycloak`** → Keycloak's entrypoint stops with a "must be set" message naming `.env.keycloak.example`. The Postgres init script skips creating Keycloak's role and logs a notice. The failure is loud, not silent. OPERATIONS shows the two-file command in the bundled Keycloak section.
- **Old Compose versions don't support several `--env-file` flags** (they came in Compose v2.17). CI and current Docker Desktop are newer, and OPERATIONS names the minimum version.
- **The preflight starts Postgres before the rest of the stack** when Keycloak is starting. That adds a few seconds to the first `up`, and nothing when Postgres is already running with the password.
- **The list of moved names lives in three languages** → the unit tests in D1 tie each list to `.env.keycloak.example`, and the shell tooling reads the file directly.

## Migration plan

1. Pull the change.
2. Run any stack command, such as `make up-d`. If `.env` still has any of the nine lines, it stops and lists them.
3. **If you don't use the bundled Keycloak** (`none` mode or your own IdP), delete those lines from `.env`. You need no `.env.keycloak`.
4. **If you use the bundled Keycloak**, run `scripts/keycloak-env.sh --move` (D8), which moves those lines into a new `.env.keycloak`, keeping their values. In `dev` or `test` you can instead delete them and let `make up-d` create `.env.keycloak` from the example, if you never changed the values.
5. Run `make up-d`. Compose recreates the openCG services without the moved variables, and recreates Postgres once if it lacked the database password. Keycloak keeps its database and realm.

Rollback: revert the change, then restore `.env` from `.env.bak-keycloak-split` (or paste the lines back) and delete `.env.keycloak`.

## Decisions recorded at approval

Decided by the owner, 2026-12-02, accepting each recommendation in the open questions of the reviewed design:

1. **Scope widening (D1).** Decided by the owner, 2026-12-02: all nine Keycloak-only secrets move to `.env.keycloak`, including the smoke, dev-user and demo credentials. The roadmap item's Scope already says so.
2. **Refusing in `dev` (D5).** Decided by the owner, 2026-12-02: the preflight refuses leftover lines in `.env` in every environment and mode, not only outside `dev`. It fires once per checkout and names the lines to move.
3. **Automatic copy in `dev` and `test` (D4).** Decided by the owner, 2026-12-02: the stack copies `.env.keycloak.example` to `.env.keycloak` by itself when the bundled Keycloak starts in `dev` or `test`, so the README quickstart stays one copy step. Other environments still stop.
4. **Postgres restart (D4 step 4.2).** Decided by the owner, 2026-12-02: a one-time, announced Postgres recreation on the first switch to the bundled Keycloak is accepted. If task 6.7 shows the pipeline or ingestion don't recover on their own, the preflight restarts them too.
5. **Size and shape.** Decided by the owner, 2026-12-02: the item is re-sized to M and the change is kept whole, not split. A split would leave fresh clones broken in between. The file move alone takes the Keycloak database password out of `.env`, so a fresh `none`-mode Postgres volume gets no Keycloak database until the preflight's database step lands with it.
6. **`--move` (D8).** Decided by the owner, 2026-12-07: the script gains a tested `--move` mode that performs the bundled-Keycloak migration step: it refuses an existing `.env.keycloak`, backs up `.env` with its permissions, moves the lines word for word into a mode-600 `.env.keycloak`, leaves comments alone, prints names only and is safe to re-run.

## To verify in the first implementation phase

These assumptions are in the design but have not been run. Tasks 0b.1-0b.4 check each one before the code that relies on it is written:

- **`\getenv` in `psql` 16** inside the quoted SQL heredoc of `015_keycloak_db.sh`, so the password stays off every command line (D4; task 0b.1, then 2.2).
- **Compose's env-file parsing and precedence:** it accepts `export NAME=`, strips one layer of quotes, and lets a set-but-empty shell variable win over the env file. The shared parser and the password resolution assume all three (D4, D6; task 0b.2, then 2.3).
- **Recovery from the Postgres restart:** the pipeline and ingestion reconnect after the one-time recreation without a restart of their own, and the data volume survives (D4 step 4.2; task 0b.3, then 6.7).
- **Compose v2.17 minimum:** several `--env-file` flags need Compose v2.17 or later, and the flag must come before the subcommand (D3, D4; task 0b.4, then 4.6 and 5.2).

### Phase 0b findings (2026-12-02)

All four were checked with throwaway containers, env files and a separate compose project (`sketest`), with dummy values only. None of them changes the design's direction. Three add small rules to the implementation, listed after the findings.

1. **`\getenv` holds.** In `psql` 16.10, on the stack's own Postgres image, `\getenv kc_password OPENCG__KEYCLOAK__DB_PASSWORD` inside the quoted heredoc creates the role, and a second run resets its password. Checked over the network: the old password is refused and the new one accepted. `:'kc_password'` quotes a value containing spaces, `'`, `"`, `$` and `;` safely. Every process's command line inside the container was listed while the script ran, and none held the password.
2. **Compose's env-file parsing is broader than the design said.** With Compose v5.7.0, `docker compose config` accepted all of these:
   - `export NAME=`, leading whitespace, and spaces around `=` (`export  P = v`);
   - one layer of `"` or `'` quotes, with `\"` unescaped inside double quotes;
   - a trailing `\r`;
   - an inline comment after an unquoted value (`v # c` gives `v`, while `x#y` stays `x#y`);
   - surrounding whitespace on an unquoted value, which is trimmed;
   - a repeated name, where the last one wins;
   - several files, where the later file wins.

   A shell variable that is set but empty wins over the files for a bare key such as Postgres's `OPENCG__KEYCLOAK__DB_PASSWORD:`, giving an empty value. `${VAR:-x}` falls back instead.
3. **The pools recover from the Postgres restart by themselves.** A client built from the pipeline image used the pipeline's own `CatalogStore` pool, which ingestion also uses. It queried every 0.1 s while Compose recreated Postgres to add the password. Results:
   - two queries failed in a window of about 0.2 s, one on DNS and one on a refused connection;
   - every later query succeeded, with no client restart (restart count 0, same container);
   - Compose recreated only Postgres, not the service that depends on it;
   - the named volume and a marker row survived.

   So the preflight does **not** restart the pipeline or ingestion. A request in flight during the restart can fail; on a larger database the window is the time Postgres takes to stop and start.
4. **Compose v2.17.0 is the minimum, and older versions fail silently.** v2.15.1 and v2.16.0 accept several `--env-file` flags without an error but use only the last one. A variable only in the first file came out unset. v2.17.0 merges them. Compose rejects `--env-file` after `config`, `ps`, `logs` or `up` (`unknown flag`), and exits non-zero on a missing env file.

**Rules added by these findings:**
- **The parser follows Compose's rules** in finding 2, not the narrower list in D6. A leftover line written as `NAME = value` is matched too.
- **The preflight checks the Compose version** and stops below v2.17.0 when it is about to pass two env files. Older Compose would silently drop `.env` (finding 4).
- **Container checks look for `NAME=`, not a bare name.** A bare compose key that is unset anywhere still appears in `docker inspect` as `NAME` with no `=`. That form means "unset" to Docker. The preflight's "Postgres lacks the password" check and smoke's container checks (D7) therefore match `NAME=` entries only.
