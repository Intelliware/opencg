## ADDED Requirements

### Requirement: Fixture prune service account

The committed `opencg` realm SHALL define a client-credentials service account `opencg-smoke-prune` with the realm roles `admin`, `reader` and `legal`, enabled only when the realm is imported in `dev` or `test`. Its secret SHALL come from `OPENCG__SMOKE_PRUNE__CLIENT_SECRET` in `.env.keycloak`, which is optional: when it is unset, the bundled Keycloak MUST start with a random secret for the client.

#### Scenario: The prune account carries its roles

- **WHEN** a token is requested for `opencg-smoke-prune` with the client-credentials grant in a realm imported in `dev`
- **THEN** its `roles` claim contains `admin`, `reader` and `legal`

#### Scenario: An older Keycloak env file still starts Keycloak

- **WHEN** the bundled Keycloak starts in `dev` with an `.env.keycloak` that doesn't set `OPENCG__SMOKE_PRUNE__CLIENT_SECRET`
- **THEN** Keycloak starts, and the client's secret is not a known value
