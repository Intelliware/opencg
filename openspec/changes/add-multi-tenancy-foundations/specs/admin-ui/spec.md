## ADDED Requirements

### Requirement: Signed-in caller's tenant is shown

The admin UI SHALL map the tenant claim named by `OPENCG__AUTH__OIDC__TENANT_CLAIM` (else the deployment tenant) from the signed-in user's token, and the sidebar and the vectors page MUST show that tenant instead of the deployment tenant reported by `/readyz`. In `none` mode (no session), the UI SHALL continue to show the deployment tenant reported by `/readyz`.

#### Scenario: Second-tenant admin sees its own tenant

- **WHEN** an admin whose token's tenant claim is `acme` signs in while the deployment tenant is `default`
- **THEN** the sidebar and the vectors page show tenant `acme`
