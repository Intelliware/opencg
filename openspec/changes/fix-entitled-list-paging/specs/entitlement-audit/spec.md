## ADDED Requirements

### Requirement: Entitled classification set

The `opencg.entitlement` package SHALL expose a `classification_filter` rule that, given `{principal, request}` and no candidates, returns `{classifications, package, revision}`: the sorted list of classifications the principal is permitted. It MUST be computed from the same rules as the per-candidate decision, MUST be empty for a principal with no recognised role, and MUST NOT contain an unknown classification.

#### Scenario: Reader gets public and internal

- **WHEN** the pipeline queries `classification_filter` for a principal with roles `["reader"]` under the default data
- **THEN** the result's `classifications` is `["internal", "public"]`
- **AND** the result carries `package = "opencg.entitlement"` and the current `meta.revision`

#### Scenario: A domain role adds its confidential classification

- **WHEN** the pipeline queries `classification_filter` for a principal with roles `["reader", "legal"]`
- **THEN** `classifications` is `["confidential:legal", "internal", "public"]`

#### Scenario: No recognised role gives an empty set

- **WHEN** the pipeline queries `classification_filter` for a principal with roles `["nobody"]`
- **THEN** `classifications` is an empty list

#### Scenario: A malformed answer fails closed

- **WHEN** OPA answers `classification_filter` without a `classifications` list, or with a non-string entry
- **THEN** the policy client raises `PolicyUnavailable`
- **AND** the calling route responds `503` with `code = "policy_unavailable"`

### Requirement: Entitlement depends only on classification and roles

Every `opencg.entitlement` decision SHALL depend only on the candidate's `classification` and the principal. Policy tests MUST check, over every known classification, one unknown classification and a fixed set of role combinations, that a classification is in `classification_filter` exactly when the per-candidate decision allows it, and that candidates differing only in `entity_id`, `source` or `source_uri` get the same decision.

#### Scenario: Filter and decision agree

- **WHEN** `make opa-test` runs the agreement test for roles `["reader", "legal"]` and the classification `confidential:legal`
- **THEN** the classification is in `classification_filter` and `decisions` allows a candidate with it

#### Scenario: A rule on source breaks the build

- **WHEN** a contributor adds an `opencg.entitlement` rule that denies candidates whose `source` is `wiki`
- **THEN** the source-independence test fails in `make opa-test`
