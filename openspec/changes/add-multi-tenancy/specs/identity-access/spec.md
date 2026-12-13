## MODIFIED Requirements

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

### Requirement: Development realm contents

The committed `opencg` realm SHALL define realm roles `admin`, `reader` and `legal`. Users `alice` (`admin`, `reader`, `tenant = "default"`), `bob` (`reader`, `tenant = "default"`), `carol` (`reader`, `legal`, `tenant = "default"`) and `dave` (`admin`, `reader`, `tenant = "acme"`) SHALL be imported only when `OPENCG__ENVIRONMENT` is `dev` or `test`. A client scope MUST add audience `opencg`, a flat `roles` claim and the user's `tenant` attribute as a `tenant` claim to every token the realm issues.

#### Scenario: Roles reach the token

- **WHEN** `bob` signs in to the admin UI through the dev realm
- **THEN** his access token's `roles` claim is `["reader"]` and `tenant` claim is `"default"`

#### Scenario: Second-tenant dev user carries acme tenant

- **WHEN** `dave` signs in to the admin UI through the dev realm
- **THEN** his access token's `roles` claim includes `"admin"` and `"reader"` and `tenant` claim is `"acme"`

### Requirement: Development realm clients

The committed `opencg` realm SHALL define `opencg-admin-ui` (confidential, auth code + PKCE); service accounts `opencg-smoke` (`admin`, `reader`), `opencg-smoke-reader` (`reader`) and `opencg-smoke-legal` (`reader`, `legal`) with attribute `tenant = "default"`, plus an `acme` smoke service account (`admin`, `reader`, `tenant = "acme"`); a protocol mapper emitting `tenant` onto access tokens; and anonymous dynamic client registration limited to trusted local hosts.

#### Scenario: Service accounts carry their roles

- **WHEN** a token is requested for `opencg-smoke` or `opencg-smoke-legal` with the client-credentials grant
- **THEN** its access token carries `tenant = "default"` alongside its roles and is accepted by both the pipeline and MCP server when `OPENCG__AUTH__OIDC__TENANT_CLAIM=tenant`

#### Scenario: Second-tenant smoke client carries its tenant

- **WHEN** a token is requested for the `acme` smoke client with the client-credentials grant
- **THEN** its access token carries `tenant = "acme"` and its roles

#### Scenario: MCP clients can register themselves

- **WHEN** an MCP client on `localhost` sends a dynamic client registration request to the dev realm
- **THEN** the realm registers it and returns a `client_id`

## ADDED Requirements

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
