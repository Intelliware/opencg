## ADDED Requirements

### Requirement: Anonymous client registration only in dev and test

The bundled Keycloak's `opencg` realm SHALL accept anonymous dynamic client registration only when `OPENCG__ENVIRONMENT` is `dev` or `test`. When it is `staging` or `production`, or unset, the realm MUST refuse every anonymous registration request, whatever URIs or grant types the request declares. The Keycloak entrypoint MUST log whether anonymous registration is on or off.

#### Scenario: Anonymous registration refused in production

- **WHEN** the bundled Keycloak imports the realm with `OPENCG__ENVIRONMENT=production` and an anonymous registration request declares the redirect URI `http://localhost:33418/callback`
- **THEN** the realm returns `403` and creates no client

#### Scenario: Client-credentials registration refused in production

- **WHEN** the bundled Keycloak imports the realm with `OPENCG__ENVIRONMENT=production` and an anonymous registration request declares no redirect URIs and the `client_credentials` grant type
- **THEN** the realm returns `403`, and no new service account exists that could obtain a token with audience `opencg`

#### Scenario: Unset environment refuses registration

- **WHEN** the bundled Keycloak imports the realm with `OPENCG__ENVIRONMENT` unset and an anonymous registration request arrives
- **THEN** the realm returns `403`, as in `production`

#### Scenario: Entrypoint reports the registration mode

- **WHEN** the bundled Keycloak starts with `OPENCG__ENVIRONMENT=staging`
- **THEN** the entrypoint logs that anonymous client registration is off

### Requirement: Development registration limits

When `OPENCG__ENVIRONMENT` is `dev` or `test`, the realm SHALL accept an anonymous registration only for a client whose URIs are on `localhost`, `127.0.0.1` or `host.docker.internal`. Registered clients MUST require consent and have full scope disabled, and the realm MUST hold at most 200 clients.

#### Scenario: Local MCP client registers itself in test

- **WHEN** the bundled Keycloak runs with `OPENCG__ENVIRONMENT=test` and an anonymous registration request declares the redirect URI `http://localhost:33418/callback`
- **THEN** the realm returns `201` with a `client_id` and a registration access token

#### Scenario: Non-local redirect URI refused in test

- **WHEN** the bundled Keycloak runs with `OPENCG__ENVIRONMENT=test` and an anonymous registration request declares the redirect URI `https://registration-check.invalid/cb`
- **THEN** the realm returns `403` and creates no client

### Requirement: Administrators register clients in every environment

A realm administrator SHALL be able to register clients through the Keycloak admin console, the admin API or an initial access token in every environment, including when anonymous registration is off.

#### Scenario: Administrator registers an MCP client in production

- **WHEN** a realm administrator creates a public client with PKCE through the Keycloak admin API in a realm imported with `OPENCG__ENVIRONMENT=production`
- **THEN** the client is created, and an MCP client configured with its client ID completes the authorization-code flow and calls `/mcp` with the token it receives

### Requirement: MCP client registration is documented

`docs/OPERATIONS.md` SHALL give numbered steps for registering an MCP client with the bundled Keycloak when anonymous registration is off (a public client with PKCE `S256`, and its redirect URIs for Claude Code and claude.ai) and for turning anonymous registration off in a realm imported before this behaviour existed. `docs/MCP.md` MUST say that clients register themselves only in `dev` and `test`, and link to those steps.

#### Scenario: Pre-registered Claude Code client signs in

- **WHEN** an operator of a `production` stack follows the documented steps to create a client for Claude Code and runs `claude mcp add --transport http --client-id <client-id> --callback-port <port> opencg <mcp-url>`
- **THEN** Claude Code signs in through the bundled Keycloak and lists openCG's tools

#### Scenario: Existing realm brought in line

- **WHEN** an operator runs the documented one-time step against a `production` realm imported with the old limit of 200
- **THEN** a later anonymous registration request gets `403`
