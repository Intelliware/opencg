## ADDED Requirements

### Requirement: Keycloak secrets in their own env file

The Keycloak admin and database passwords, the smoke service-account secrets, and the dev and demo user passwords SHALL be read from a gitignored `.env.keycloak` at the repository root, not from `.env`. The pipeline, ingestion, MCP server and admin UI containers MUST NOT receive any of them. Of the variables in `.env.keycloak`, Postgres MUST receive only the Keycloak database password. The admin UI client secret SHALL stay in `.env`, and Keycloak SHALL receive it by name.

#### Scenario: openCG services carry no Keycloak secrets

- **WHEN** the stack starts in `oidc` mode with the bundled Keycloak and `.env.keycloak` holds the Keycloak secrets
- **THEN** the environment of the `pipeline`, `ingestion`, `mcp-server` and `admin-ui` containers contains none of `OPENCG__KEYCLOAK__ADMIN_PASSWORD`, `OPENCG__KEYCLOAK__DB_PASSWORD`, `OPENCG__SMOKE__CLIENT_SECRET`, `OPENCG__SMOKE_READER__CLIENT_SECRET`, `OPENCG__SMOKE_LEGAL__CLIENT_SECRET`, `OPENCG__IDP__ALICE_PASSWORD`, `OPENCG__IDP__BOB_PASSWORD`, `OPENCG__IDP__CAROL_PASSWORD` or `OPENCG__DEMO__PASSWORD`
- **AND** Keycloak becomes healthy and issues a token for `opencg-smoke`

#### Scenario: Postgres gets only the database password

- **WHEN** the stack starts with `.env.keycloak` present
- **THEN** the `postgres` container's environment contains `OPENCG__KEYCLOAK__DB_PASSWORD`
- **AND** it contains no other name listed in `.env.keycloak.example`

#### Scenario: Shared admin UI client secret

- **WHEN** the stack starts with the bundled Keycloak from `.env.example` and `.env.keycloak.example` copies
- **THEN** `.env` has an active `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` assignment and `.env.keycloak` has none
- **AND** the `admin-ui` container's environment contains `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET`
- **AND** a user signs in to the admin UI through the `opencg-admin-ui` client

### Requirement: Keycloak env file needed only for the bundled Keycloak

Starting the stack without the bundled Keycloak, in `none` mode or with an external IdP, MUST NOT require `.env.keycloak`, and no compose command run by the repository's tooling SHALL fail because the file is missing.

#### Scenario: Open mode needs no Keycloak env file

- **WHEN** an operator runs `make up-d` in `none` mode with no `.env.keycloak`
- **THEN** the stack starts without Keycloak and without an error about the missing file

#### Scenario: External IdP needs no Keycloak env file

- **WHEN** an operator runs `make up-d` in `oidc` mode with `OPENCG__AUTH__OIDC__ISSUER` pointing at their own IdP and no `.env.keycloak`
- **THEN** the stack starts without Keycloak and without an error about the missing file

#### Scenario: None-mode e2e restores without the file

- **WHEN** `OPENCG_TEST_AUTH_MODE=none make e2e` runs with no `.env.keycloak` and its teardown restores the services
- **THEN** the restore succeeds

### Requirement: Missing Keycloak env file when the bundled Keycloak starts

When a command is about to start the bundled Keycloak and `.env.keycloak` is missing, the tooling SHALL copy `.env.keycloak.example` to `.env.keycloak` and say so if `OPENCG__ENVIRONMENT` is `dev` or `test`. Otherwise it MUST exit non-zero before starting any container, naming `.env.keycloak.example`. This SHALL hold for `make up*`, `make smoke*`, `make e2e*`, `make ci-stack`, `make demo-up` and `make demo-smoke`. Demo commands MUST still refuse to run outside `dev` before this step.

#### Scenario: Dev stack creates the file from the example

- **WHEN** an operator runs `make up-d` with `OPENCG__ENVIRONMENT=dev`, the bundled issuer and no `.env.keycloak`
- **THEN** the example is copied to `.env.keycloak`, the operator is told so, and the stack starts with Keycloak using its values

#### Scenario: Demo started from open mode

- **WHEN** `.env` is in `none` mode with `OPENCG__ENVIRONMENT=dev`, there is no `.env.keycloak`, and an operator runs `make demo-up`
- **THEN** `.env.keycloak` is created from the example and the demo stack starts with Keycloak

#### Scenario: E2E from open mode outside dev and test

- **WHEN** `.env` is in `none` mode with `OPENCG__ENVIRONMENT=production`, there is no `.env.keycloak`, and an operator runs `make e2e`
- **THEN** the command exits non-zero naming `.env.keycloak.example` before starting any container

#### Scenario: Demo outside dev touches nothing

- **WHEN** `OPENCG__ENVIRONMENT=test`, there is no `.env.keycloak`, and an operator runs `make demo-up` or `./demo/scripts/smoke.sh`
- **THEN** it exits non-zero with the dev-only demo message
- **AND** no `.env.keycloak` is created and no container is started or changed

#### Scenario: Empty shell environment counts as production for the demo

- **WHEN** `.env` has `OPENCG__ENVIRONMENT=dev`, the shell exports `OPENCG__ENVIRONMENT` as an empty string, and an operator runs `./demo/scripts/smoke.sh`
- **THEN** it exits non-zero with the dev-only demo message, because Compose would run the stack as `production`

#### Scenario: Missing file outside dev and test stops the stack

- **WHEN** an operator runs `make up-d` with `OPENCG__ENVIRONMENT=production`, the bundled issuer and no `.env.keycloak`
- **THEN** the command exits non-zero before starting any container
- **AND** the message names `.env.keycloak.example`

### Requirement: Keycloak database prepared before Keycloak starts

Before the tooling starts the bundled Keycloak, it SHALL give the Postgres container the Keycloak database password (shell first, then `.env.keycloak` read after `.env`) and make sure Keycloak's database and role exist with it, even when the Postgres volume or container was created without it. An empty password, or one starting `dev-only-` outside `dev` and `test`, MUST stop the command before Postgres is touched. The password MUST NOT appear on any command line or in any output.

#### Scenario: Fresh clone from open mode to OIDC smoke

- **WHEN** a fresh clone runs `cp .env.example .env`, `make up-d` in `none` mode, then `make smoke` in `oidc` mode
- **THEN** the `keycloak` database and role exist before Keycloak starts, Keycloak becomes healthy, and smoke passes
- **AND** the `postgres` container's environment contains `OPENCG__KEYCLOAK__DB_PASSWORD`, and its data volume is the same one

#### Scenario: Empty database password stops the command

- **WHEN** `.env.keycloak` has `OPENCG__KEYCLOAK__DB_PASSWORD=` and the shell does not set it, and an operator runs `make up-d` with the bundled issuer
- **THEN** it exits non-zero naming `OPENCG__KEYCLOAK__DB_PASSWORD` and `.env.keycloak.example` before starting Keycloak

#### Scenario: Public database password refused outside dev and test

- **WHEN** `OPENCG__ENVIRONMENT=production`, `.env.keycloak` (or the shell) still has `OPENCG__KEYCLOAK__DB_PASSWORD=dev-only-keycloak-db`, and an operator runs `make up-d` with the bundled issuer
- **THEN** it exits non-zero naming `OPENCG__KEYCLOAK__DB_PASSWORD`, without its value, before any Postgres container is started, changed or sent the database script

#### Scenario: Database password that refers to the shared env file

- **WHEN** `.env` has `DB_BASE=<value>` and `.env.keycloak` has `OPENCG__KEYCLOAK__DB_PASSWORD=${DB_BASE:-}`
- **THEN** the password resolves to `<value>`, as Compose resolves it, and the command proceeds

#### Scenario: Preflight output never reaches stdout

- **WHEN** `demo/scripts/smoke.sh` or `tests/smoke/fixture.sh up` runs the preflight and it copies the example or sets up the database
- **THEN** every line it and the database script print goes to stderr

#### Scenario: Applying the Keycloak database script by hand

- **WHEN** an operator runs `make db-apply SQL=015_keycloak_db.sh` on a Postgres container created before `.env.keycloak` existed
- **THEN** it runs the same checks as any command that starts Keycloak, gives Postgres the password, and creates the role and database instead of skipping them

### Requirement: Keycloak database script runs on the final Postgres server

The tooling SHALL run the Keycloak database script only once Postgres accepts TCP connections, so the script never runs against the temporary server that initialises a new volume and listens only on the Unix socket. It MUST stop, naming `KEYCLOAK_ENV_PG_WAIT`, if Postgres doesn't accept TCP connections within that many seconds (default 60).

#### Scenario: New Postgres volume

- **WHEN** the tooling starts Postgres on a new volume and its healthcheck passes on the temporary server's socket
- **THEN** the database script runs only after Postgres accepts a TCP connection

### Requirement: Keycloak secrets left in the shared env file are refused by the tooling

Every repository command that starts the stack (the `make` targets, the smoke runner and the demo smoke) SHALL exit non-zero, in every environment and auth mode, when `.env` has an active assignment of a variable named in `.env.keycloak.example`, in any form Compose reads, empty values included. Commented lines MUST be ignored. The message MUST name each variable, MUST NOT print its value, and MUST point to the migration section of `docs/OPERATIONS.md`.
#### Scenario: Leftover line refused

- **WHEN** `.env` contains an `OPENCG__KEYCLOAK__ADMIN_PASSWORD=` line and an operator runs `make up-d`
- **THEN** it exits non-zero before starting any container
- **AND** the message names `OPENCG__KEYCLOAK__ADMIN_PASSWORD`, points to the migration section, and does not contain the value

#### Scenario: Leftover line refused by smoke and demo

- **WHEN** `.env` contains an `export OPENCG__SMOKE__CLIENT_SECRET=…` line and an operator runs `make smoke` or `./demo/scripts/smoke.sh`
- **THEN** it exits non-zero naming `OPENCG__SMOKE__CLIENT_SECRET` before starting any container

#### Scenario: Commented line allowed

- **WHEN** `.env` contains `# OPENCG__KEYCLOAK__ADMIN_PASSWORD=old` and no active assignment of a moved variable
- **THEN** the command proceeds

#### Scenario: Every form Compose reads

- **WHEN** `.env` contains `OPENCG__KEYCLOAK__DB_PASSWORD: <value>`, or a bare `OPENCG__KEYCLOAK__DB_PASSWORD` line (which passes the shell's value through), and an operator runs `make up-d`
- **THEN** it exits non-zero naming `OPENCG__KEYCLOAK__DB_PASSWORD`

### Requirement: Env files Compose can't read are stopped before Compose

Before running Compose, every repository command that starts the stack SHALL exit non-zero when Compose could not read `.env`, or `.env.keycloak` if it exists, naming the file, the line and the variable but never the value, because Compose's own error can print it.

#### Scenario: Unreadable Keycloak env file stopped before Compose

- **WHEN** `.env.keycloak` has `OPENCG__KEYCLOAK__DB_PASSWORD='<secret>` with no closing quote and an operator runs `make up-d`
- **THEN** it exits non-zero naming `.env.keycloak`, the line and `OPENCG__KEYCLOAK__DB_PASSWORD`, before any Compose command runs
- **AND** `<secret>` appears in no output

### Requirement: One command moves the Keycloak secrets out of the shared env file

`scripts/keycloak-env.sh --move` SHALL move the active assignments in `.env` of the variables named in `.env.keycloak.example`, found by the same rule as the leftover check, into a new `.env.keycloak` (mode 600), word for word, after backing up `.env`. Every variable MUST resolve to the same value afterwards as Compose reads the two files. It MUST print names only, never values, and MUST NOT touch any container. A refusal MUST exit non-zero and change no file.

#### Scenario: Operator moves the lines

- **WHEN** `.env` holds `export OPENCG__KEYCLOAK__ADMIN_PASSWORD="…"`, a CRLF-terminated `OPENCG__SMOKE__CLIENT_SECRET` line, two `OPENCG__KEYCLOAK__DB_PASSWORD` lines and a commented-out `# OPENCG__IDP__CAROL_PASSWORD=…`, no `.env.keycloak` exists, and the operator runs `scripts/keycloak-env.sh --move`
- **THEN** `.env.keycloak` (mode 600) holds exactly those four active lines, byte for byte and in order
- **AND** `.env` holds every other line, including the commented one, with its mode and group unchanged, also when its mode is read-only (400)
- **AND** a missing final newline stays missing
- **AND** `.env.bak-keycloak-split` is a byte-for-byte copy of the previous `.env` with the same permissions
- **AND** stdout is empty, and stderr names the moved variables and the example variables that were not in `.env`, without any value

#### Scenario: Re-run after a move

- **WHEN** the operator runs `--move` again after it succeeded
- **THEN** it exits 0, says there is nothing to move, and changes no file

#### Scenario: Re-run after an interrupted move

- **WHEN** an earlier `--move` was killed (for example with SIGKILL) after writing `.env.keycloak` and before replacing `.env`, and the operator runs it again
- **THEN** it finishes the move, because `.env.keycloak` holds exactly the lines it would move
- **AND** it removes the temporary copies of `.env` that the killed run left behind

#### Scenario: Re-run after a move killed after replacing the env file

- **WHEN** an earlier `--move` was killed with SIGKILL just after replacing `.env`, leaving its temporary copies of `.env` and its lock, and the operator runs it again
- **THEN** it says there is nothing to move, removes those temporary files and the stale lock, and exits 0

#### Scenario: Colon and bare-name lines

- **WHEN** `.env` holds `OPENCG__KEYCLOAK__DB_PASSWORD: <value>` and a bare `export OPENCG__SMOKE__CLIENT_SECRET` line
- **THEN** `--move` moves both lines to `.env.keycloak`

#### Scenario: A move that would change a value

- **WHEN** `.env` holds `OPENCG__KEYCLOAK__DB_PASSWORD=${LATER:-original}` followed by `LATER=new`, or a kept line such as `URL=x${OPENCG__KEYCLOAK__DB_PASSWORD}`, so that Compose would resolve a variable differently once the moved lines are read after `.env`
- **THEN** `--move` exits non-zero naming the variables whose value would change, without their values, and every file is as it was

#### Scenario: The env file is saved while the move runs

- **WHEN** another program saves `.env` after `--move` read it and before `--move` replaces it
- **THEN** `--move` exits non-zero and leaves the saved `.env` as it is
- **AND** it removes the `.env.keycloak` and backup it created if the saved `.env` still holds the lines it moved, and otherwise keeps them and says so

#### Scenario: Interrupted or failing move

- **WHEN** `--move` receives INT (Ctrl-C), TERM or HUP, or a step fails, before it replaces `.env`
- **THEN** it removes the `.env.keycloak` and backup it created, leaves no temporary file, and every file is as it was
- **AND** an interrupted run exits by the same signal

#### Scenario: Move refused

- **WHEN** `.env` is missing, or Compose could not read it, or `.env.keycloak` exists with other content, or `.env.bak-keycloak-split` exists and differs from `.env`, or either of those two paths is a symlink or not a regular file, or `.env` has a quoted value that continues on the next line (including a single-quoted value with an escaped `\'`), or the checkout's directory is not writable, or Git in the checkout does not ignore (or tracks) `.env.keycloak`, the backup or a `.env.bak-keycloak-split.tmp-*` file, or Git can't answer, or an extra argument is given, or another `--move` is running in the checkout (its process exists, even under another user), or the lock path holds something other than a lock `--move` made, or another run is taking over a stale lock
- **THEN** `--move` exits non-zero with a message saying what to do, and every file's bytes and mode are as they were

#### Scenario: Symlinked env file

- **WHEN** `.env` is a symlink to another checkout's `.env`
- **THEN** `--move` exits non-zero and names the command to run against the checkout that holds the file, so `.env.keycloak` is created next to it

### Requirement: Keycloak secrets in a service's environment are refused outside dev and test

Every openCG service SHALL exit non-zero at startup when a variable named in `.env.keycloak.example` is set to a non-empty value in its environment and `OPENCG__ENVIRONMENT` is not `dev` or `test` (unset counts as `production`), and SHALL log one warning in `dev` and `test`. Such a variable MUST be reported only with this message, never also as a `dev-only-` value. Messages MUST name each variable, MUST NOT print its value, and MUST point to the migration section.

#### Scenario: Service refuses a leftover secret in production

- **WHEN** the pipeline starts with `OPENCG__ENVIRONMENT=production` and `OPENCG__KEYCLOAK__DB_PASSWORD=dev-only-keycloak-db` in its environment
- **THEN** it exits non-zero naming `OPENCG__KEYCLOAK__DB_PASSWORD` and pointing to the migration section, without its value
- **AND** the message is not the `dev-only-` message

#### Scenario: Admin UI reports a moved dev-only value once

- **WHEN** the admin UI starts with `OPENCG__ENVIRONMENT=production`, `OPENCG__KEYCLOAK__DB_PASSWORD=dev-only-keycloak-db` and `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET=dev-only-admin-ui-secret`
- **THEN** it exits non-zero with the migration message naming `OPENCG__KEYCLOAK__DB_PASSWORD`
- **AND** a `dev-only-` message naming `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` only

#### Scenario: Unset environment counts as production

- **WHEN** the pipeline starts without `OPENCG__ENVIRONMENT` and with `OPENCG__SMOKE__CLIENT_SECRET` set
- **THEN** it exits non-zero naming `OPENCG__SMOKE__CLIENT_SECRET`

#### Scenario: Empty value is not a leftover

- **WHEN** the pipeline starts with `OPENCG__ENVIRONMENT=production` and `OPENCG__KEYCLOAK__ADMIN_PASSWORD` set to an empty value
- **THEN** this check does not stop it

#### Scenario: Service warns in dev

- **WHEN** the admin UI or the MCP server starts with `OPENCG__ENVIRONMENT=dev` and `OPENCG__SMOKE__CLIENT_SECRET` in its environment
- **THEN** it starts
- **AND** it logs one warning naming `OPENCG__SMOKE__CLIENT_SECRET` (the MCP server on stderr)

#### Scenario: Unused Keycloak values no longer block a service

- **WHEN** the MCP server starts with `OPENCG__ENVIRONMENT=production`, its own secrets set to real values, and `.env.keycloak` still holding `dev-only-` values for a Keycloak that is not running
- **THEN** it starts

### Requirement: Smoke checks which containers hold Keycloak secrets

In `oidc` mode, smoke SHALL fail when the `pipeline`, `ingestion`, `mcp-server` or `admin-ui` container has a variable named in `.env.keycloak.example`, when `admin-ui` lacks `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET`, or when `postgres` lacks `OPENCG__KEYCLOAK__DB_PASSWORD` or has another such variable. It MUST read names only and MUST NOT print values.

#### Scenario: Smoke passes on a correct split

- **WHEN** `make smoke` runs in `oidc` mode on a stack started by the repository's tooling
- **THEN** the container check passes and prints no variable values

#### Scenario: Smoke catches a leak

- **WHEN** a moved variable is injected into the `ingestion` container and `make smoke` runs in `oidc` mode
- **THEN** smoke fails naming the container and the variable

### Requirement: Test and demo tooling read Keycloak credentials from the Keycloak env file

The smoke runner, the admin UI e2e suite and the demo scripts SHALL read the moved credentials from the shell environment first, then from `.env.keycloak` as it is when the value is needed. Their messages about a missing credential MUST name `.env.keycloak`.

#### Scenario: E2E on a fresh clone

- **WHEN** a fresh clone with only `cp .env.example .env` runs `make e2e` in `oidc` mode, so `.env.keycloak` is created during setup
- **THEN** the suite signs in as the dev users with the passwords from `.env.keycloak`

#### Scenario: Demo seed reads the demo password

- **WHEN** `make demo-seed` runs and `OPENCG__DEMO__PASSWORD` is set only in `.env.keycloak`
- **THEN** the demo personas are created with that password

#### Scenario: Shell value wins

- **WHEN** `OPENCG__SMOKE__CLIENT_SECRET` is set in the shell and in `.env.keycloak` with different values
- **THEN** the smoke runner uses the shell value

## MODIFIED Requirements

### Requirement: Development IdP secrets stay out of git

User passwords and client secrets for the dev realm SHALL come from `.env.keycloak`, except the admin UI client secret, which comes from `.env`. They MUST NOT appear in the committed realm file. `.env.keycloak` MUST be gitignored, and `.env.keycloak.example` and `.env.example` MUST mark the values they ship as development-only.

#### Scenario: No secrets in the realm file

- **WHEN** the secret scan runs over `infra/keycloak/`
- **THEN** it finds no password or client secret

#### Scenario: No dev users outside dev and test

- **WHEN** the bundled Keycloak starts with `OPENCG__ENVIRONMENT=production`
- **THEN** the `opencg` realm has no users `alice`, `bob` or `carol`

#### Scenario: Keycloak env file is not committed

- **WHEN** an operator creates `.env.keycloak` and runs `git status`
- **THEN** git does not list `.env.keycloak`
- **AND** `.env.keycloak.example` is tracked

### Requirement: Development-only values refused outside dev and test

When `OPENCG__ENVIRONMENT` is not `dev` or `test` (unset counts as `production`), every openCG service SHALL exit non-zero at startup if an `OPENCG__*` or `KC_*` variable in its environment, other than a name listed in `.env.keycloak.example`, starts `dev-only-`. The bundled Keycloak SHALL do so for every such variable. The message MUST name each variable and both example files, and MUST NOT print values.

#### Scenario: Copied example secrets refused in production

- **WHEN** the bundled Keycloak starts with `OPENCG__ENVIRONMENT=production` and `KC_BOOTSTRAP_ADMIN_PASSWORD=dev-only-keycloak-admin`
- **THEN** it exits non-zero naming `KC_BOOTSTRAP_ADMIN_PASSWORD`, before importing the realm

#### Scenario: Moved names left to the migration check

- **WHEN** the admin UI starts with `OPENCG__ENVIRONMENT=production` and `OPENCG__KEYCLOAK__DB_PASSWORD=dev-only-keycloak-db`
- **THEN** no `dev-only-` message names `OPENCG__KEYCLOAK__DB_PASSWORD`; the migration message does

#### Scenario: Example secrets allowed in dev

- **WHEN** the admin UI starts with `OPENCG__ENVIRONMENT=dev` and `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET=dev-only-admin-ui-secret`
- **THEN** it starts
