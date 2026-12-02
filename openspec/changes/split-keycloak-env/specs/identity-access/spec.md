## ADDED Requirements

### Requirement: Keycloak secrets in their own env file

The bundled Keycloak's admin and database passwords, the smoke service-account secrets, and the dev and demo user passwords SHALL be read from a gitignored `.env.keycloak` at the repository root, not from `.env`. The pipeline, ingestion, MCP server and admin UI containers MUST NOT receive any of them. Postgres MUST receive only the Keycloak database password. The admin UI client secret SHALL stay in `.env`, and Keycloak SHALL receive it by name.

#### Scenario: openCG services carry no Keycloak secrets

- **WHEN** the stack starts in `oidc` mode with the bundled Keycloak and `.env.keycloak` holds the Keycloak secrets
- **THEN** the environment of the `pipeline`, `ingestion`, `mcp-server` and `admin-ui` containers contains none of `OPENCG__KEYCLOAK__ADMIN_PASSWORD`, `OPENCG__KEYCLOAK__DB_PASSWORD`, `OPENCG__SMOKE__CLIENT_SECRET`, `OPENCG__SMOKE_READER__CLIENT_SECRET`, `OPENCG__SMOKE_LEGAL__CLIENT_SECRET`, `OPENCG__IDP__ALICE_PASSWORD`, `OPENCG__IDP__BOB_PASSWORD`, `OPENCG__IDP__CAROL_PASSWORD` or `OPENCG__DEMO__PASSWORD`
- **AND** Keycloak becomes healthy and issues a token for `opencg-smoke`

#### Scenario: Postgres gets only the database password

- **WHEN** the stack starts with `.env.keycloak` present
- **THEN** the `postgres` container's environment contains `OPENCG__KEYCLOAK__DB_PASSWORD`
- **AND** it contains no other variable from `.env.keycloak`

#### Scenario: Shared admin UI client secret

- **WHEN** `.env` sets `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` and the stack starts with the bundled Keycloak
- **THEN** the admin UI signs a user in through the `opencg-admin-ui` client

#### Scenario: Open mode needs no Keycloak env file

- **WHEN** an operator runs `make up-d` in `none` mode with no `.env.keycloak`
- **THEN** the stack starts without Keycloak and without an error about the missing file

#### Scenario: Dev stack creates the file from the example

- **WHEN** an operator runs `make up-d` with `OPENCG__ENVIRONMENT=dev`, the bundled issuer and no `.env.keycloak`
- **THEN** the Makefile copies `.env.keycloak.example` to `.env.keycloak`, says so, and starts the stack with Keycloak

#### Scenario: Missing file outside dev stops the stack

- **WHEN** an operator runs `make up-d` with `OPENCG__ENVIRONMENT=production`, the bundled issuer and no `.env.keycloak`
- **THEN** the command exits non-zero before starting any container
- **AND** the message names `.env.keycloak.example`

#### Scenario: Smoke checks the split

- **WHEN** `make smoke` runs in `oidc` mode
- **THEN** it fails if any of the `pipeline`, `ingestion`, `mcp-server` or `admin-ui` containers has a variable named in `.env.keycloak.example`
- **AND** it prints variable names only, never values

### Requirement: Keycloak secrets left in the shared env file are refused

A make target that starts the stack SHALL exit non-zero when `.env` still holds a variable that belongs in `.env.keycloak`. Every openCG service SHALL exit non-zero at startup when such a variable is in its environment and `OPENCG__ENVIRONMENT` is not `dev` or `test`, and SHALL log a warning in `dev` and `test`. Messages MUST name each variable and MUST NOT print its value.

#### Scenario: Makefile refuses a leftover line

- **WHEN** `.env` contains an `OPENCG__KEYCLOAK__ADMIN_PASSWORD` line and an operator runs `make up-d`
- **THEN** it exits non-zero before starting any container
- **AND** the message names `OPENCG__KEYCLOAK__ADMIN_PASSWORD`, points to the migration section of `docs/OPERATIONS.md`, and does not contain the value

#### Scenario: Service refuses a leftover secret in production

- **WHEN** the pipeline starts with `OPENCG__ENVIRONMENT=production` and `OPENCG__KEYCLOAK__DB_PASSWORD` in its environment
- **THEN** it exits non-zero naming `OPENCG__KEYCLOAK__DB_PASSWORD`, without its value

#### Scenario: Service warns in dev

- **WHEN** the admin UI starts with `OPENCG__ENVIRONMENT=dev` and `OPENCG__SMOKE__CLIENT_SECRET` in its environment
- **THEN** it starts
- **AND** it logs one warning naming `OPENCG__SMOKE__CLIENT_SECRET`

#### Scenario: Unused Keycloak values no longer block a service

- **WHEN** the MCP server starts with `OPENCG__ENVIRONMENT=production`, its own secrets set to real values, and `.env.keycloak` still holding `dev-only-` values for a Keycloak that is not running
- **THEN** it starts

### Requirement: Test and demo tooling read Keycloak credentials from the Keycloak env file

The smoke runner, the admin UI e2e suite and the demo scripts SHALL read the moved credentials from the shell environment first, then from `.env.keycloak`, and SHALL pass `.env.keycloak` to every compose command they run when the file exists.

#### Scenario: Smoke and e2e run from the example files

- **WHEN** a fresh clone runs `cp .env.example .env` and then `make smoke` and `make e2e`
- **THEN** both pass in `oidc` mode, reading the smoke and dev-user credentials from `.env.keycloak`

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
