## ADDED Requirements

### Requirement: Anonymous client registration only in dev and test

When the bundled Keycloak imports the `opencg` realm with `OPENCG__ENVIRONMENT` set to `staging` or `production`, or unset, the realm SHALL refuse every anonymous registration request, whatever URIs or grant types it declares, and a refused request MUST create no client. A realm that already exists keeps its stored policies until an operator changes them. In every environment the entrypoint MUST log what the import sets and that an existing realm keeps its stored policy.

#### Scenario: Anonymous registration refused in production

- **WHEN** the bundled Keycloak imports the realm with `OPENCG__ENVIRONMENT=production` and an anonymous registration request declares the redirect URI `http://localhost:33418/callback`
- **THEN** the realm returns `403` and its client count is unchanged

#### Scenario: Client-credentials registration refused in production

- **WHEN** the bundled Keycloak imports the realm with `OPENCG__ENVIRONMENT=production` and an anonymous registration request declares no URIs and the `client_credentials` grant type
- **THEN** the realm returns `403`, its client count is unchanged, and no new service account exists that could obtain a token with audience `opencg`

#### Scenario: Unset environment refuses registration

- **WHEN** the bundled Keycloak imports the realm with no `OPENCG__ENVIRONMENT` set and an anonymous registration request arrives
- **THEN** the realm returns `403` and its client count is unchanged, as in `production`

#### Scenario: Entrypoint reports the import setting honestly

- **WHEN** the bundled Keycloak starts with `OPENCG__ENVIRONMENT=production`
- **THEN** the entrypoint logs that the realm import sets anonymous client registration off, that this applies on first import only, and that an existing realm keeps its stored policy

#### Scenario: Existing realm keeps its policy

- **WHEN** a realm imported with `OPENCG__ENVIRONMENT=dev` is restarted with `OPENCG__ENVIRONMENT=production` without recreating the `keycloak` database
- **THEN** the realm keeps its anonymous client limit of 200 until an operator applies the documented one-time step

#### Scenario: Entrypoint reports the import setting in dev

- **WHEN** the bundled Keycloak starts with `OPENCG__ENVIRONMENT=dev`
- **THEN** the entrypoint logs that the realm import sets anonymous client registration on for local URIs, that this applies on first import only, and that an existing realm keeps its stored policy

### Requirement: Development registration limits

When the realm is imported with `OPENCG__ENVIRONMENT` set to `dev` or `test`, an anonymous registration SHALL be accepted only if every URI the client declares is on `localhost`, `127.0.0.1` or `host.docker.internal`; a client that declares no URIs passes this check. Anonymously registered clients MUST require consent and have full scope disabled. Anonymous requests MUST be refused once the realm holds 200 or more clients of any kind.

#### Scenario: Local MCP client registers itself in dev

- **WHEN** the bundled Keycloak's realm was imported with `OPENCG__ENVIRONMENT=dev` and an anonymous registration request declares the redirect URI `http://localhost:33418/callback`
- **THEN** the realm returns `201` with a `client_id` and a registration access token

#### Scenario: Non-local redirect URI refused in dev

- **WHEN** the bundled Keycloak's realm was imported with `OPENCG__ENVIRONMENT=dev` and an anonymous registration request declares the redirect URI `https://registration-check.invalid/cb`
- **THEN** the realm returns `403` with no `client_id`

### Requirement: Administrators register clients in every environment

A realm administrator SHALL be able to register clients through the Keycloak admin console, the admin API or an initial access token in every environment, including when anonymous registration is off. The anonymous client limit MUST NOT apply to these registrations.

#### Scenario: Administrator registers an MCP client in production

- **WHEN** a realm administrator creates a public client with PKCE through the Keycloak admin API in a realm imported with `OPENCG__ENVIRONMENT=production`
- **THEN** the client is created with PKCE method `S256`, and an MCP client configured with its client ID completes the authorization-code flow and calls `/mcp` with the token it receives

#### Scenario: Initial access token registration in production

- **WHEN** an administrator creates an initial access token in a realm imported with `OPENCG__ENVIRONMENT=production` and a registration request presents it
- **THEN** the realm returns `201` with a `client_id`

### Requirement: MCP client registration is documented

`docs/OPERATIONS.md` SHALL give numbered steps for registering an MCP client with the bundled Keycloak by hand: a public client for local tools or a confidential one for claude.ai, standard flow only, PKCE `S256`, full scope off, and their redirect URIs. It MUST explain a `403` during MCP sign-in. `docs/MCP.md` MUST say that clients register themselves only in `dev` and `test`, and that claude.ai always needs a pre-registered client.

#### Scenario: Pre-registered Claude Code client signs in

- **WHEN** an operator of a `production` stack follows the documented steps to create a client for Claude Code and runs `claude mcp add --transport http --client-id <client-id> --callback-port <port> opencg <mcp-url>`
- **THEN** Claude Code signs in through the bundled Keycloak and lists openCG's tools

#### Scenario: Hand-made client's roles claim

- **WHEN** a user with role `reader` signs in through a client created with the documented steps
- **THEN** the access token's `roles` claim is `["reader"]`, without `default-roles-opencg` or `offline_access`

#### Scenario: Hand-made client refuses the password grant

- **WHEN** a client created with the documented steps sends a token request with `grant_type=password`
- **THEN** Keycloak refuses it, because direct access grants are off

### Requirement: Existing realm remediation is documented

`docs/OPERATIONS.md` SHALL give a one-time step, copy-pasteable from the repository root, that turns anonymous registration off in an `opencg` realm imported before this behaviour existed, and a review that removes clients registered anonymously while it was on.

#### Scenario: Existing realm brought in line

- **WHEN** an operator runs the documented one-time step from the repository root against a `production` realm imported with the old limit of 200
- **THEN** a later anonymous registration request gets `403`
- **AND** the documented client review leaves only Keycloak's built-in clients, `opencg-admin-ui`, the disabled `opencg-smoke*` clients and the clients the operator registered on purpose
