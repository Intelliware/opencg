## ADDED Requirements

### Requirement: Anonymous client registration only in dev and test

When the bundled Keycloak imports the `opencg` realm with `OPENCG__ENVIRONMENT` set to `staging` or `production`, or unset, the realm SHALL refuse every anonymous registration request on all three of its registration endpoints (OpenID Connect, Keycloak's native one and the SAML entity-descriptor one), whatever URIs or grant types the request declares, and a refused request MUST create no client.

#### Scenario: Anonymous registration refused in production

- **WHEN** the bundled Keycloak imports the realm with `OPENCG__ENVIRONMENT=production` and an anonymous registration request declares the redirect URI `http://localhost:33418/callback`
- **THEN** the realm returns `403` and its client count is unchanged

#### Scenario: Client-credentials registration refused in production

- **WHEN** the bundled Keycloak imports the realm with `OPENCG__ENVIRONMENT=production` and an anonymous registration request declares no URIs and the `client_credentials` grant type
- **THEN** the realm returns `403`, its client count is unchanged, and no new service account exists that could obtain a token with audience `opencg`

#### Scenario: Native registration endpoint refused in production

- **WHEN** the bundled Keycloak imports the realm with `OPENCG__ENVIRONMENT=production` and an anonymous request to `/realms/opencg/clients-registrations/default` declares no URIs and `serviceAccountsEnabled: true`
- **THEN** the realm returns `403` and its client count is unchanged

#### Scenario: SAML registration endpoint refused in production

- **WHEN** the bundled Keycloak imports the realm with `OPENCG__ENVIRONMENT=production` and an anonymous request to `/realms/opencg/clients-registrations/saml2-entity-descriptor` posts a SAML entity descriptor whose assertion consumer service is on `localhost`
- **THEN** the realm returns `403` and its client count is unchanged

#### Scenario: Unset environment refuses registration

- **WHEN** the bundled Keycloak imports the realm with no `OPENCG__ENVIRONMENT` set and an anonymous registration request arrives
- **THEN** the realm returns `403` and its client count is unchanged, as in `production`

### Requirement: Registration setting applies at first import and is logged

The registration setting SHALL take effect when the realm is first imported; a realm that already exists keeps its stored policies until an operator changes them. In every environment the Keycloak entrypoint MUST log what the import sets and that an existing realm keeps its stored policy.

#### Scenario: Entrypoint reports the import setting in production

- **WHEN** the bundled Keycloak starts with `OPENCG__ENVIRONMENT=production`
- **THEN** the entrypoint logs that the realm import sets anonymous client registration off, that this applies on first import only, and that an existing realm keeps its stored policy

#### Scenario: Entrypoint reports the import setting in dev

- **WHEN** the bundled Keycloak starts with `OPENCG__ENVIRONMENT=dev`
- **THEN** the entrypoint logs that the realm import sets anonymous client registration on for local URIs, that this applies on first import only, and that an existing realm keeps its stored policy

#### Scenario: Production realm imported before this change keeps its policy

- **WHEN** a realm imported with `OPENCG__ENVIRONMENT=production` before this change is restarted with the new entrypoint, without recreating the `keycloak` database
- **THEN** an anonymous registration with a `localhost` redirect URI still gets `201`, until an operator applies the documented one-time step

### Requirement: Development registration limits

When the realm is imported with `OPENCG__ENVIRONMENT` set to `dev` or `test`, it SHALL keep accepting anonymous registration for MCP clients on the developer's machine while the realm holds fewer than 200 clients: a client whose declared URIs are all on `localhost`, `127.0.0.1` or `host.docker.internal` MUST be accepted, and a client declaring any other URI MUST be refused.

#### Scenario: Local MCP client registers itself in dev

- **WHEN** the bundled Keycloak's realm was imported with `OPENCG__ENVIRONMENT=dev` and an anonymous registration request declares the redirect URI `http://localhost:33418/callback`
- **THEN** the realm returns `201` with a `client_id` and a registration access token

#### Scenario: Non-local redirect URI refused in dev

- **WHEN** the bundled Keycloak's realm was imported with `OPENCG__ENVIRONMENT=dev` and an anonymous registration request declares the redirect URI `https://registration-check.invalid/cb`
- **THEN** the realm returns `403` with no `client_id`

#### Scenario: Dev registration stops at the client limit

- **WHEN** the bundled Keycloak's realm was imported with `OPENCG__ENVIRONMENT=dev` and already holds 200 clients, counting its built-in ones, and an anonymous registration request declares only `localhost` URIs
- **THEN** the realm returns `403` from the Max Clients Limit

### Requirement: Administrators register clients in every environment

A realm administrator SHALL be able to register clients through the Keycloak admin console, the admin API or an initial access token in every environment, including when anonymous registration is off. The anonymous client limit MUST NOT apply to these registrations.

#### Scenario: Administrator registers an MCP client in production

- **WHEN** a realm administrator creates a public client with PKCE through the Keycloak admin API in a realm imported with `OPENCG__ENVIRONMENT=production`, and a user holding only the `reader` role exists
- **THEN** the client is created with PKCE method `S256`, and that user, through an MCP client configured with its client ID, completes the authorization-code flow and calls `/mcp` with the token it receives

#### Scenario: Initial access token registration in production

- **WHEN** an administrator creates an initial access token in a realm imported with `OPENCG__ENVIRONMENT=production` and a registration request presents it
- **THEN** the realm returns `201` with a `client_id`

### Requirement: MCP client registration is documented

`docs/OPERATIONS.md` SHALL give numbered steps for registering an MCP client with the bundled Keycloak by hand: a public client for local tools or a confidential one for claude.ai, standard flow only, PKCE `S256`, full scope off, and their redirect URIs, plus creating users when the realm has none. It MUST explain a `403` during MCP sign-in. `docs/MCP.md` MUST say that clients register themselves only in `dev` and `test`, and that claude.ai always needs a pre-registered client.

#### Scenario: Pre-registered Claude Code client signs in

- **WHEN** an operator of a `production` stack follows the documented steps to create a user holding only `reader` and a client for Claude Code, and runs `claude mcp add --transport http --client-id <client-id> --callback-port <port> opencg <mcp-url>`
- **THEN** that user signs in through the bundled Keycloak, Claude Code lists openCG's tools, and a `retrieve_for_context` call returns results

#### Scenario: Hand-made client's roles claim

- **WHEN** a user holding only the `reader` role signs in through a client created with the documented steps
- **THEN** the access token's `roles` claim is `["reader"]`, without `default-roles-opencg` or `offline_access`

#### Scenario: Hand-made client refuses the password grant

- **WHEN** a client created with the documented steps sends a token request with `grant_type=password`
- **THEN** Keycloak refuses it, because direct access grants are off

### Requirement: Existing realm remediation is documented

`docs/OPERATIONS.md` SHALL give a one-time step, copy-pasteable from the repository root, that turns anonymous registration off in an `opencg` realm imported for `staging` or `production` before this behaviour existed, and a review that removes clients registered anonymously while it was on. It MUST say that a realm imported in `dev` is not fixed this way and its `keycloak` database must be recreated.

#### Scenario: Existing realm brought in line

- **WHEN** an operator runs the documented one-time step from the repository root against a `production` realm imported with the old limit of 200
- **THEN** a later anonymous registration request gets `403`
- **AND** the documented client review leaves only the expected client IDs recorded from a fresh import and the clients the operator registered on purpose

#### Scenario: Remediation fails loudly

- **WHEN** the documented command finds no anonymous Max Clients Limit component in the realm
- **THEN** it exits non-zero and names the missing component, and changes nothing

#### Scenario: Remediation refuses to pass a dev-imported realm

- **WHEN** the documented command runs against a realm that still holds any enabled smoke client (`opencg-smoke`, `opencg-smoke-reader` or `opencg-smoke-legal`) or any seeded dev user (a user named `alice`, `bob` or `carol`, or one whose email is `alice@example.com`, `bob@example.com` or `carol@example.com`, even if the other was edited), even with `opencg-smoke` itself disabled
- **THEN** it sets the anonymous limit to 0, then exits non-zero, names each one it found, and says the `keycloak` database must be recreated

#### Scenario: A hostile client name can't hide in the review

- **WHEN** a client was registered with a `clientId` or internal ID containing a line break, a terminal escape or other non-printable characters, for example `account\nbroker`
- **THEN** the review lists that client by its internal ID, and everything it prints is printable ASCII
- **AND** two clients whose names or internal IDs differ, for example `audit-é` and `audit-ñ`, print differently, each byte outside printable ASCII written as a reversible escape
