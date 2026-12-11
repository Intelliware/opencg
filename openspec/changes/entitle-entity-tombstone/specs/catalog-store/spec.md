## ADDED Requirements

### Requirement: Classification-guarded tombstone

The catalogue tombstone operation SHALL accept an optional expected classification. When one is given, the operation MUST change the row only if its current `classification` equals it, and MUST otherwise change nothing and report the row as not found. The idempotency rule of the baseline tombstone requirement still applies.

#### Scenario: Reclassified entity is not tombstoned

- **WHEN** an entity is reclassified from `internal` to `confidential:legal` after the policy judged it as `internal`, and the tombstone is called with expected classification `internal`
- **THEN** the row is unchanged and the operation returns not found
- **AND** the route answers `404` and writes no `allow` row

#### Scenario: Matching classification tombstones as before

- **WHEN** the tombstone is called with the entity's current classification
- **THEN** `tombstoned_at` is set (or kept, if already set) and the row is returned

### Requirement: Entitlement fields lookup

The catalogue SHALL expose a lookup that returns an entity's `entity_id`, `classification`, `source` and `source_uri` for a tenant and ID, including tombstoned rows, and `None` when no row exists. It MUST NOT return the title or body.

#### Scenario: Tombstoned entity is found

- **WHEN** the lookup is called for an entity that is already tombstoned
- **THEN** it returns the four fields

#### Scenario: Missing entity

- **WHEN** the lookup is called for an ID with no row in the tenant
- **THEN** it returns `None`
