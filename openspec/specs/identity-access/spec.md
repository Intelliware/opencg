# identity-access Specification

## Purpose
TBD - created by archiving change add-identity-and-opa. Update Purpose after archive.

## Requirements

### Requirement: Auth mode selection

Every openCG service (MCP server, pipeline, ingestion, admin UI) SHALL read the auth mode from `OPENCG__AUTH__MODE`, which MUST accept exactly `oidc` or `none` and MUST default to `none`. All services MUST derive their behaviour from this one variable.

#### Scenario: Default mode

- **WHEN** a service starts without `OPENCG__AUTH__MODE`
- **THEN** it runs in `none` mode and logs that it is unauthenticated

### Requirement: OIDC mode requires a token

In `oidc` mode, every HTTP request except `/healthz`, `/readyz`, `/metrics`, `/api/healthz`, the MCP server's OAuth protected-resource metadata (`/.well-known/oauth-protected-resource` and `/.well-known/oauth-protected-resource/mcp`) and the admin UI's sign-in routes SHALL carry a valid access token. The request's identity MUST be derived only from that token.

#### Scenario: Missing token is rejected

- **WHEN** a client calls `POST /retrieve` on the pipeline in `oidc` mode without an `Authorization` header
- **THEN** the pipeline responds `401` with `code = "token_missing"`
- **AND** no retrieval runs and no `audit_log` row is written

#### Scenario: Health endpoints stay open

- **WHEN** a client calls `GET /healthz` on any service in `oidc` mode without a token
- **THEN** the service responds `200`

#### Scenario: OAuth discovery metadata stays open

- **WHEN** a client calls `GET /.well-known/oauth-protected-resource` on the MCP server in `oidc` mode without a token
- **THEN** the server responds `200` with the protected-resource metadata, so the client can discover the authorization server before it has a token

### Requirement: Open mode uses the stub identity

In `none` mode, requests SHALL run as the stub identity configured in `opencg.yaml` / `OPENCG__IDENTITY__*`, and each service MUST log a warning at startup that it is running without authentication.

#### Scenario: Stub identity is audited as such

- **WHEN** a client calls `POST /retrieve` in `none` mode without a token
- **THEN** the request runs as the configured stub principal and roles
- **AND** the resulting `audit_log` row has `auth_method = "none"`

### Requirement: Unsafe configuration is refused at startup

A service SHALL exit non-zero, with a message naming the offending variable, when `OPENCG__AUTH__MODE` is neither `oidc` nor `none`; when the mode is `none` and `OPENCG__BIND_ADDRESS` is not a loopback address (`127.0.0.1`, `::1`, `localhost`); or when the mode is `oidc` and `OPENCG__AUTH__OIDC__ISSUER` or `OPENCG__AUTH__OIDC__AUDIENCE` is empty.

#### Scenario: Open mode on a network address is refused

- **WHEN** a service starts with `OPENCG__AUTH__MODE=none` and `OPENCG__BIND_ADDRESS=0.0.0.0`
- **THEN** it exits non-zero
- **AND** the message names `OPENCG__AUTH__MODE` and `OPENCG__BIND_ADDRESS`

#### Scenario: OIDC mode without an issuer is refused

- **WHEN** the pipeline starts with `OPENCG__AUTH__MODE=oidc` and no `OPENCG__AUTH__OIDC__ISSUER`
- **THEN** it exits non-zero naming `OPENCG__AUTH__OIDC__ISSUER`

### Requirement: Removed stopgap settings are refused

A service SHALL exit non-zero when `OPENCG__ADMIN_UI__PASSWORD` or `OPENCG__MCP__OAUTH_PASSWORD` is set. The message MUST say the shared-secret stopgap was removed and MUST point to the migration section of `docs/OPERATIONS.md`, so no deployment that relied on it silently becomes open.

#### Scenario: Old admin password is refused

- **WHEN** the admin UI starts with `OPENCG__ADMIN_UI__PASSWORD` set
- **THEN** it exits non-zero with a message that the shared-password gate was removed and where the migration steps are documented

### Requirement: Access token validation

In `oidc` mode, every service SHALL validate access tokens as signed JWTs from one configured issuer. It MUST check the signature against the issuer's JWKS, that `iss` equals `OPENCG__AUTH__OIDC__ISSUER`, that `aud` contains `OPENCG__AUTH__OIDC__AUDIENCE`, and that `exp` and `nbf` hold with at most 60 seconds of clock skew. Tokens signed with `none` or an HMAC algorithm MUST be rejected.

#### Scenario: Issuer with a trailing slash

- **WHEN** `OPENCG__AUTH__OIDC__ISSUER` is `https://tenant.example.auth0.com/` and a token's `iss` is the same string
- **THEN** the token is accepted

#### Scenario: Expired token is rejected

- **WHEN** a client presents a correctly signed token whose `exp` is more than 60 seconds in the past
- **THEN** the service responds `401` with `code = "token_expired"`

#### Scenario: Wrong audience is rejected

- **WHEN** a client presents a token from the configured issuer whose `aud` does not contain the configured audience
- **THEN** the service responds `401` with `code = "token_invalid"`

#### Scenario: Unsigned token is rejected

- **WHEN** a client presents a token with header `alg = none`
- **THEN** the service responds `401` with `code = "token_invalid"`

### Requirement: Issuer discovery and key caching

Discovery, JWKS and token-endpoint requests SHALL use `OPENCG__AUTH__OIDC__INTERNAL_URL` when it is set and the issuer URL otherwise. The JWKS MUST be cached and MUST be refetched when a token names an unknown `kid`, at most once every 30 seconds.

#### Scenario: Key rotation is picked up

- **WHEN** the issuer rotates its signing key and a client presents a token signed with the new key
- **THEN** the service refetches the JWKS once and accepts the token

#### Scenario: Internal URL is used for keys

- **WHEN** the issuer is `http://localhost:8380/realms/opencg` and the internal URL is `http://keycloak:8080/realms/opencg`
- **THEN** the service fetches discovery and JWKS from the internal URL
- **AND** still requires `iss` to equal the public issuer

### Requirement: Authentication failure reporting

A failed token validation SHALL return `401` with exactly one of the codes `token_missing`, `token_expired`, `token_invalid` or `issuer_unreachable`, and MUST increment `opencg_auth_failures_total{service,reason}`. The token MUST NOT be logged.

#### Scenario: Failure is counted

- **WHEN** a client presents an expired token to the pipeline
- **THEN** `opencg_auth_failures_total{service="pipeline",reason="token_expired"}` increases by one
- **AND** the service log does not contain the token

### Requirement: Principal and tenant claim mapping

A validated token SHALL be mapped to the existing `IdentityContext` shape. `principal` MUST come from `OPENCG__AUTH__OIDC__PRINCIPAL_CLAIM` (default `preferred_username`), else `sub`. `tenant` MUST come from `OPENCG__AUTH__OIDC__TENANT_CLAIM` when set, and otherwise from the configured `tenant`. When the tenant claim is configured, a token without it (or with an empty or non-string value) MUST be rejected with `401 token_invalid`, never mapped to the configured tenant.

#### Scenario: Missing principal claim falls back to sub

- **WHEN** the token has no `preferred_username` claim and `sub = "8f2c…"`
- **THEN** the identity's principal is `"8f2c…"`

#### Scenario: Missing configured tenant claim is rejected

- **WHEN** `OPENCG__AUTH__OIDC__TENANT_CLAIM=org` and a valid token has no `org` claim
- **THEN** the response is `401` with `code = "token_invalid"`

#### Scenario: Tenant comes from configuration by default

- **WHEN** `OPENCG__AUTH__OIDC__TENANT_CLAIM` is empty and the configured tenant is `default`
- **THEN** the identity's tenant is `default`

#### Scenario: Tenant comes from the claim when configured

- **WHEN** `OPENCG__AUTH__OIDC__TENANT_CLAIM=tenant`, `tenancy.tenants` is `[default, acme]` and a valid token has `tenant = "acme"`
- **THEN** the identity's tenant is `acme`

### Requirement: Roles claim mapping

`roles` SHALL come from the dotted claim path in `OPENCG__AUTH__OIDC__ROLES_CLAIM` (default `roles`), and MUST be an empty list when the path is absent. A principal with no roles MUST still be authenticated; what it may see is decided by policy.

#### Scenario: Nested roles claim

- **WHEN** `OPENCG__AUTH__OIDC__ROLES_CLAIM=realm_access.roles` and the token contains `{"realm_access":{"roles":["reader","legal"]}}`
- **THEN** the identity's roles are `["reader","legal"]`

#### Scenario: Token without roles is authenticated but entitled to nothing

- **WHEN** a valid token carries no roles claim and the principal calls `POST /retrieve`
- **THEN** the request is authenticated
- **AND** the entitlement policy denies every candidate with `reason = "no_role"`

### Requirement: Bundled identity provider in the same workload

The compose stack SHALL include a pinned Keycloak service in the same compose project and network as the openCG services, storing its state in its own `keycloak` database on the stack's Postgres. `make up-d` MUST start it when `OPENCG__AUTH__MODE=oidc` and the issuer is the bundled Keycloak, and MUST NOT start it in `none` mode. It MUST bind to loopback on `${OPENCG__KEYCLOAK__HOST_PORT:-8380}`, import the committed `opencg` realm, and issue tokens whose `iss` is the public URL.

#### Scenario: Not started in open mode

- **WHEN** an operator runs `make up-d` with the default `.env`
- **THEN** no Keycloak container is started

#### Scenario: Started with the stack in OIDC mode

- **WHEN** an operator sets `OPENCG__AUTH__MODE=oidc` with the bundled issuer and runs `make up-d`
- **THEN** Keycloak starts in the same compose project and becomes healthy
- **AND** `make down` stops it with the other services

#### Scenario: State survives a restart

- **WHEN** an MCP client registers itself and Keycloak's container is then recreated
- **THEN** the registered client still exists

#### Scenario: Service account token works across the network

- **WHEN** a container on the compose network requests a token for `opencg-smoke` from the internal Keycloak URL
- **THEN** the token's `iss` is the public issuer URL and its `aud` contains `opencg`
- **AND** the pipeline accepts it

### Requirement: Development realm contents

The committed `opencg` realm SHALL define realm roles `admin`, `reader` and `legal`. Users `alice` (`admin`, `reader`), `bob` (`reader`) and `carol` (`reader`, `legal`) SHALL be imported only when `OPENCG__ENVIRONMENT` is `dev` or `test`. A client scope MUST add audience `opencg` and a flat `roles` claim to every token the realm issues.

#### Scenario: Roles reach the token

- **WHEN** `bob` signs in to the admin UI through the dev realm
- **THEN** his access token's `roles` claim is `["reader"]`

### Requirement: Development realm clients

The committed `opencg` realm SHALL define a confidential `opencg-admin-ui` client using authorization code with PKCE; client-credentials service accounts `opencg-smoke` (`admin`, `reader`), `opencg-smoke-reader` (`reader`) and `opencg-smoke-legal` (`reader`, `legal`); and anonymous dynamic client registration limited to trusted local hosts.

#### Scenario: Service accounts carry their roles

- **WHEN** a token is requested for `opencg-smoke-legal` with the client-credentials grant
- **THEN** its `roles` claim contains `reader` and `legal`

#### Scenario: MCP clients can register themselves

- **WHEN** an MCP client on `localhost` sends a dynamic client registration request to the dev realm
- **THEN** the realm registers it and returns a `client_id`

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

### Requirement: Deployment environment

Every openCG service SHALL read `OPENCG__ENVIRONMENT`, one of `dev`, `test`, `staging` or `production`. An unset value MUST be treated as `production`, by the services and by the compose stack's defaults alike, and an unknown value MUST stop the service from starting. `.env.example` SHALL set `dev`.

#### Scenario: Unset environment fails safe

- **WHEN** a service starts without `OPENCG__ENVIRONMENT`
- **THEN** it behaves as `production`, including refusing API keys

#### Scenario: Compose does not default to dev

- **WHEN** `.env` has no `OPENCG__ENVIRONMENT` line and the stack starts with the bundled Keycloak
- **THEN** every service and Keycloak run as `production`: no dev users, smoke clients disabled

### Requirement: API keys only in the dev environment

When `OPENCG__ENVIRONMENT` is `dev`, the pipeline, ingestion service and MCP server SHALL accept named API keys, configured as `{name, key_sha256, principal, roles}` and sent as `Authorization: Bearer ock_<key>`, in both auth modes. A matching key MUST authenticate as its entry's principal and roles with `auth_method = "api_key"`, and OPA MUST apply the same rules as for any principal. Raw keys MUST NOT be stored.

#### Scenario: Key accepted in dev

- **WHEN** the environment is `dev`, the mode is `oidc`, and a client sends a configured API key
- **THEN** the request is authenticated as that key's principal and roles
- **AND** the retrieval audit row records `auth_method = "api_key"`

#### Scenario: Keys refuse to start outside dev

- **WHEN** a service starts with `OPENCG__ENVIRONMENT=staging` and at least one API key configured
- **THEN** it exits non-zero naming the API key setting

#### Scenario: Key sent to a non-dev service

- **WHEN** the environment is `production` and a request carries an `ock_` bearer value
- **THEN** the service responds `401` with reason `api_key_disabled`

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

### Requirement: Fixture prune service account

The committed `opencg` realm SHALL define a client-credentials service account `opencg-smoke-prune` with the realm roles `admin`, `reader` and `legal`, enabled only when the realm is imported in `dev` or `test`. Its secret SHALL come from `OPENCG__SMOKE_PRUNE__CLIENT_SECRET` in `.env.keycloak`, which is optional: when it is unset, the bundled Keycloak MUST start with a random secret for the client.

#### Scenario: The prune account carries its roles

- **WHEN** a token is requested for `opencg-smoke-prune` with the client-credentials grant in a realm imported in `dev`
- **THEN** its `roles` claim contains `admin`, `reader` and `legal`

#### Scenario: An older Keycloak env file still starts Keycloak

- **WHEN** the bundled Keycloak starts in `dev` with an `.env.keycloak` that doesn't set `OPENCG__SMOKE_PRUNE__CLIENT_SECRET`
- **THEN** Keycloak starts, and the client's secret is not a known value

### Requirement: No shared env file for any service

The compose files MUST NOT give any service an `env_file`. The `pipeline`, `ingestion`, `mcp-server` and `admin-ui` services SHALL each get their settings from an explicit `environment:` list.

#### Scenario: Shared env file reintroduced

- **WHEN** a compose file gives `pipeline` an `env_file: ../../.env`
- **THEN** `make check-service-env` exits non-zero naming the file and `pipeline`

### Requirement: Each openCG service receives only the settings it reads

The `environment:` list of each openCG service SHALL hold every `OPENCG__*` and `OTEL_*` setting its code reads, other than the names assigned in `.env.keycloak.example`, and no setting its code doesn't read. A setting with no compose default SHALL be a bare key, so that it reaches the container only when the shell or an env file Compose reads sets it, and the service otherwise uses its `opencg.yaml` value or code default.

#### Scenario: Chat key reaches only ingestion

- **WHEN** `.env` sets `OPENCG__PROVIDERS__CHAT__API_KEY` and an operator runs `make up-d`
- **THEN** the `ingestion` container's environment contains `OPENCG__PROVIDERS__CHAT__API_KEY`
- **AND** the `pipeline`, `mcp-server` and `admin-ui` containers' environments do not

#### Scenario: Admin UI client secret reaches no other openCG service

- **WHEN** the stack starts from `.env.example` and `.env.keycloak.example` copies with the bundled Keycloak
- **THEN** the `admin-ui` and `keycloak` containers' environments contain `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET`
- **AND** the `pipeline`, `ingestion` and `mcp-server` containers' environments do not

#### Scenario: A documented override still reaches its reader

- **WHEN** `.env` sets `OPENCG__RETRIEVAL__BASICS__ENGLISH_FTS=false` and the stack starts
- **THEN** the `pipeline` container's environment contains `OPENCG__RETRIEVAL__BASICS__ENGLISH_FTS=false`
- **AND** the `mcp-server` and `admin-ui` containers' environments do not contain it

#### Scenario: An unset setting passes nothing

- **WHEN** neither the shell nor any env file sets `OPENCG__QDRANT__COLLECTION_PREFIX` and the stack starts
- **THEN** no container's environment contains an `OPENCG__QDRANT__COLLECTION_PREFIX=` entry
- **AND** the pipeline uses the `opencg.yaml` value

#### Scenario: Shell value wins

- **WHEN** `.env` sets `OPENCG__RETRIEVAL__DEFAULT_TOP_K=20` and the shell running `make up-d` exports `OPENCG__RETRIEVAL__DEFAULT_TOP_K=7`
- **THEN** the `pipeline` container's environment contains `OPENCG__RETRIEVAL__DEFAULT_TOP_K=7`

### Requirement: Names a service reads only to refuse them

No openCG service SHALL receive a name assigned in `.env.keycloak.example`. Each service that refuses `OPENCG__ADMIN_UI__PASSWORD` or `OPENCG__MCP__OAUTH_PASSWORD` at startup SHALL receive that name when it is set, so the refusal still applies under compose.

#### Scenario: Removed stopgap still refused under compose

- **WHEN** `.env` sets `OPENCG__ADMIN_UI__PASSWORD` and an operator runs `make up-d`
- **THEN** `make up-d` exits non-zero, and the `pipeline` container has a non-zero exit code and the message that the shared-password stopgap was removed in its log
- **AND** the `admin-ui` container, started on its own without its dependencies, has a non-zero exit code and the same message in its log

#### Scenario: Keycloak secret never passed

- **WHEN** the shell running `make up-d` exports `OPENCG__KEYCLOAK__ADMIN_PASSWORD`
- **THEN** none of the `pipeline`, `ingestion`, `mcp-server` and `admin-ui` containers' environments contains it

### Requirement: Static check runs offline in CI

The repository SHALL provide `make check-service-env`, part of `make ci-static` and CI's `static` job. It SHALL run without Docker or a running stack, and MUST NOT read `.env` or `.env.keycloak`.

#### Scenario: Repository passes

- **WHEN** `make check-service-env` runs on a clean checkout
- **THEN** it exits 0

### Requirement: Static check compares each service's settings with its code

`make check-service-env` SHALL derive the settings each openCG service reads from its source code. It SHALL exit non-zero, naming the file, the service and the setting, when the service's `environment:` in any compose file has a key the service doesn't read or a name from `.env.keycloak.example`, or when the base compose file doesn't give it an `OPENCG__*` or `OTEL_*` setting it reads, other than the names assigned in `.env.keycloak.example`.

#### Scenario: A setting given to a service that doesn't read it

- **WHEN** `OPENCG__PROVIDERS__CHAT__API_KEY` is added to the `mcp-server` service's `environment:`
- **THEN** the check exits non-zero naming `mcp-server` and `OPENCG__PROVIDERS__CHAT__API_KEY`

#### Scenario: A setting the code reads but compose doesn't give

- **WHEN** the admin UI's code starts reading `OPENCG__ADMIN_UI__NEW_SETTING` and the compose file is unchanged
- **THEN** the check exits non-zero naming `admin-ui` and `OPENCG__ADMIN_UI__NEW_SETTING`

#### Scenario: A configuration section a Python service reads

- **WHEN** the ingestion code reads `cfg.providers.chat` and the `ingestion` service's `environment:` lacks `OPENCG__PROVIDERS__CHAT__MODEL`
- **THEN** the check exits non-zero naming `ingestion` and `OPENCG__PROVIDERS__CHAT__MODEL`

#### Scenario: Keycloak secret given to a service

- **WHEN** `OPENCG__KEYCLOAK__ADMIN_PASSWORD` is added to the `ingestion` service's `environment:`
- **THEN** the check exits non-zero naming `ingestion` and `OPENCG__KEYCLOAK__ADMIN_PASSWORD`

### Requirement: Every env template line reaches a reader

`make check-service-env` SHALL exit non-zero when a name `.env.example` assigns, in an active or a commented-out line, is not a key in any service's `environment:`, is not substituted in any compose file, and is not read by a host-side tool the check lists.

#### Scenario: Template line that reaches nothing

- **WHEN** `.env.example` gains `# OPENCG__UNUSED__SETTING=x` and nothing reads or substitutes it
- **THEN** the check exits non-zero naming `.env.example` and `OPENCG__UNUSED__SETTING`

#### Scenario: Host-side setting

- **WHEN** `.env.example` assigns `SMOKE_CHAT_MODE`, which no service receives and `tests/smoke/run.sh` reads
- **THEN** the check passes that line

### Requirement: Python configuration visible to the check

`make check-service-env` SHALL exit non-zero when a module a Python service loads holds its `opencg.yaml` configuration in a variable not named `cfg`, or reads a configuration path that the configuration model doesn't define and the check doesn't list.

#### Scenario: Configuration under another name

- **WHEN** a pipeline module assigns `load_config()` to a variable named `settings`
- **THEN** the check exits non-zero naming the module and asking for the name `cfg`

#### Scenario: Unknown configuration path

- **WHEN** an ingestion module reads `cfg.providers.rerank`, which the configuration model doesn't define
- **THEN** the check exits non-zero naming the module and `providers.rerank`

### Requirement: Smoke checks every container's environment against the compose file

Smoke SHALL, in both test auth modes, compare the container environment of each running service in the compose configuration it ran under with that configuration. It SHALL fail when a container holds a variable name, other than `HOSTNAME`, that its image doesn't set and its compose `environment:` doesn't give a value, or when its compose `environment:` gives a value for a name the container lacks. It MUST read names only and MUST NOT print any value.

#### Scenario: Smoke passes on a stack started by the tooling

- **WHEN** `make smoke` runs, in `oidc` or `none` mode, on a stack started by `make up-d`
- **THEN** the container environment check passes for every running service and prints no value

#### Scenario: Docker's host name is not a leak

- **WHEN** a running container's recorded environment holds `HOSTNAME` and its image doesn't set it
- **THEN** the container environment check passes for that container

#### Scenario: Smoke catches an extra variable

- **WHEN** a container of the `pipeline` service holds a variable its compose `environment:` and its image don't set
- **THEN** smoke fails naming `pipeline` and the variable, without its value

#### Scenario: Smoke catches a variable that is no longer set

- **WHEN** `.env` no longer sets `OPENCG__OLLAMA__API_KEY` and a running `pipeline` container still holds it from before
- **THEN** smoke fails naming `pipeline` and `OPENCG__OLLAMA__API_KEY`

#### Scenario: Smoke skips an orphan container

- **WHEN** a Grafana container from an earlier `make up-obs` is running and smoke runs without the observability overlay
- **THEN** the container environment check doesn't judge the `grafana` container

#### Scenario: Smoke catches a stale container

- **WHEN** the compose configuration gives `admin-ui` a value for `OPENCG__VALKEY__URL` and the running `admin-ui` container lacks it
- **THEN** smoke fails naming `admin-ui` and `OPENCG__VALKEY__URL`

### Requirement: Smoke's container check never passes on nothing

The container environment check SHALL fail when it can't list the running services or read the compose configuration, or when the services it judges don't include `pipeline`, `ingestion`, `mcp-server` and `admin-ui`.

#### Scenario: openCG service not running

- **WHEN** smoke's container environment check runs while the `mcp-server` service isn't running
- **THEN** it fails naming `mcp-server`

### Requirement: Configured tenant list

The pipeline and ingestion services SHALL read `tenancy.tenants` (env `OPENCG__TENANCY__TENANTS`, comma-separated), defaulting to the configured `tenant` alone. Each service MUST refuse to start when a listed name does not match `^[a-z0-9][a-z0-9_-]{0,62}$` or when the configured `tenant` is not in the list.

#### Scenario: Default list is the deployment tenant

- **WHEN** `OPENCG__TENANCY__TENANTS` is unset and `OPENCG__TENANT=default`
- **THEN** the tenant list is `[default]`

#### Scenario: Invalid tenant name refuses start-up

- **WHEN** `OPENCG__TENANCY__TENANTS=default,Acme Corp`
- **THEN** the pipeline exits at start-up with an error naming `Acme Corp`

#### Scenario: Deployment tenant missing from the list refuses start-up

- **WHEN** `OPENCG__TENANT=default` and `OPENCG__TENANCY__TENANTS=acme`
- **THEN** the pipeline exits at start-up with an error naming `default`

### Requirement: Unknown tenants are refused

An identity whose tenant is not in the tenant list (from a valid token, or from the `/retrieve` request body in `none` mode) MUST be refused with `403` and body `{"code": "tenant_unknown"}` before any data access or OPA call. The body MUST NOT list the configured tenants. The refusal MUST write an `access_audit_log` deny row with the identity's principal, roles and auth method, `action = "authenticate"` and the claimed tenant truncated to 64 characters.

#### Scenario: Token with an unlisted tenant

- **WHEN** `tenancy.tenants` is `[default, acme]` and a valid token has `tenant = "globex"`
- **THEN** `POST /retrieve` returns `403` with `code = "tenant_unknown"`, no catalogue or vector query runs, and an access audit deny row with tenant `globex` is written

#### Scenario: Open-mode body names an unlisted tenant

- **WHEN** the auth mode is `none` and a `POST /retrieve` body carries an identity with tenant `globex`
- **THEN** the response is `403` with `code = "tenant_unknown"` and no catalogue or vector query runs

### Requirement: One tenant per request

Every pipeline and ingestion route SHALL take the tenant for its data access and audit rows only from the caller's resolved identity. Route handlers MUST NOT read the configured `tenant` for data access; it applies only to the stub identity, API keys, the legacy token, the CLI default, the vocabulary-write check, start-up and `/readyz`.

#### Scenario: Route modules never read the configured tenant

- **WHEN** the unit test suite parses the route handlers in `admin_routes.py`, `graph/routes.py`, `graph/lookup_routes.py`, `graph/ontology_routes.py`, `graph/ossie_routes.py`, `app.py` and the ingestion `server.py`, and all of `graph/entitlement.py`
- **THEN** none of them reads `tenant` from the configuration object, except the `/readyz` handler

#### Scenario: API key callers use the deployment tenant

- **WHEN** a dev-environment API key authenticates and `OPENCG__TENANT=default`
- **THEN** the identity's tenant is `default`
