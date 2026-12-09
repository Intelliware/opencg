## ADDED Requirements

### Requirement: Graph entitlement smoke assertions

In `oidc` mode the smoke suite SHALL check graph entitlement against the `confidential:legal` fixture copy. A client without the `legal` role MUST find none of the legal run's concepts, get `404` for one by ID and by traversal, see no edge citing a legal entity, and get `404` plus an `item_not_entitled` deny row when promoting a legal-only edge. A client with the `legal` role MUST get that concept and its edges. In `none` mode the checks MUST be skipped with a reason.

#### Scenario: Reader cannot see the legal copy's concepts

- **WHEN** `make smoke` runs in `oidc` mode
- **THEN** the client without the `legal` role finds none of the legal run's concepts and gets `404` for one by ID and by traversal
- **AND** the client with the `legal` role finds that concept and its edges

#### Scenario: Open mode skips graph entitlement

- **WHEN** `OPENCG_TEST_AUTH_MODE=none make smoke` runs
- **THEN** the graph entitlement checks are reported as skipped with a reason
