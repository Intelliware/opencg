## ADDED Requirements

### Requirement: Audit search filters

The pipeline SHALL expose `GET /audit/search`, which lists retrieval audit rows from `opencg.audit_log` in the caller's tenant, newest first by `(created_at, id)`, running only `SELECT` statements. It MUST accept these optional filters, combined with AND: `correlation_id`, `principal` and `tool` (exact matches), `entity_id` (rows whose `candidate_ids` contain it), `since` (inclusive) and `until` (exclusive).

#### Scenario: Filters combine

- **WHEN** an admin calls `GET /audit/search?principal=alice&tool=retrieve_for_context&since=2026-12-01T00:00:00Z&until=2026-12-02T00:00:00Z`
- **THEN** every returned row has `principal = "alice"`, `tool = "retrieve_for_context"` and a `created_at` on 1 December 2026 (UTC), in the caller's tenant, newest first

#### Scenario: Entity filter finds denied and returned candidates

- **WHEN** one retrieval returned entity `E1` and another had `E1` denied by policy, and an admin who may read `E1` calls `GET /audit/search?entity_id=E1`
- **THEN** both rows are returned, and only the first lists `E1` in `final_entity_ids`

#### Scenario: Another tenant's rows are not found

- **WHEN** an admin in tenant `acme` searches by the correlation ID of a row written in tenant `default`
- **THEN** the response has no items

#### Scenario: Search route is not shadowed

- **WHEN** a client calls `GET /audit/search`
- **THEN** it is handled by the search route and authorised as `audit.search`, not as `GET /audit/{audit_id}`

### Requirement: Audit search paging and fields

`GET /audit/search` SHALL accept `limit` (1 to 200, default 50) and `before` (an opaque keyset cursor) and return `{items, next_cursor}`, where `next_cursor` is `null` on the last page. Each item MUST carry `GET /audit/recent`'s fields, except that `candidate_ids` is replaced by `candidate_count` and `final_entity_ids` is filtered as the withholding requirement says, plus `final_count`, `legal_hold` and `query_withheld`.

#### Scenario: Pages are stable while rows arrive

- **WHEN** an admin reads a first page with `limit=2`, three new retrievals are audited, and the admin reads again with `before=<next_cursor>`
- **THEN** the second page starts with the row after the last row of the first page, and no row appears on both pages

#### Scenario: Last page has no cursor

- **WHEN** a search matches three rows and the admin calls it with `limit=50`
- **THEN** the response has three items and `next_cursor` is `null`

#### Scenario: Items carry the hold flag

- **WHEN** a search returns a row that is under legal hold
- **THEN** that item has `legal_hold = true`

### Requirement: Audit search input validation

`GET /audit/search` MUST answer `422`, without querying the audit log, for an `entity_id` that is not a UUID, a `since` or `until` without a timezone offset, a `since` not earlier than `until`, an empty text filter, a `limit` outside 1 to 200, or a malformed cursor.

#### Scenario: Invalid parameters are refused

- **WHEN** an admin calls `GET /audit/search` with `entity_id=abc`, or `since=2026-12-01T00:00:00` (no offset), or `since=2026-12-02T00:00:00Z&until=2026-12-01T00:00:00Z`, or `principal=` (empty), or `limit=500`, or `before=not-a-cursor`
- **THEN** the response is `422` and no audit query runs

### Requirement: Audit search authorisation

`GET /audit/search` SHALL be authorised as the action `audit.search`, which the default policy grants only to `admin`. An allowed search is a read and MUST NOT write an `access_audit_log` row.

#### Scenario: Readers may not search

- **WHEN** a principal with roles `["reader"]` calls `GET /audit/search`
- **THEN** the response is `403` with `code = "forbidden"`
- **AND** an `access_audit_log` row records `action = "audit.search"` and `decision = "deny"`

#### Scenario: Allowed audit search is not recorded

- **WHEN** an admin calls `GET /audit/search` and is allowed
- **THEN** no `access_audit_log` row is written for the search

### Requirement: Audit search withholds queries

`GET /audit/search` MUST NOT return document text. For each page it SHALL make at most one `opencg.entitlement` decision, as the searcher, over the distinct `final_entity_ids` of its rows found in the catalogue (tombstoned included), and none when there are none. A row's `query` MUST be returned only when every entity in its `final_entity_ids` is allowed; otherwise `query` MUST be `null` and `query_withheld` `true`. An entity absent from the catalogue MUST count as not allowed.

#### Scenario: No decision when no row returned anything

- **WHEN** every row on a page has empty `final_entity_ids`
- **THEN** the pipeline makes no `opencg.entitlement` call for that page

#### Scenario: Query from a retrieval that returned a restricted document is withheld

- **WHEN** a principal with roles `["reader","legal"]` retrieved a `confidential:legal` entity, and an admin without the `legal` role finds that row through `GET /audit/search`
- **THEN** the row's `query` is `null` and `query_withheld` is `true`
- **AND** the same row searched by an admin who holds `legal` shows the query with `query_withheld = false`

#### Scenario: Query from a retrieval of readable documents is shown

- **WHEN** every entity in a row's `final_entity_ids` is `internal` and the searcher holds `admin`
- **THEN** the row's `query` is the original text and `query_withheld` is `false`

#### Scenario: Query of a retrieval that returned nothing is shown

- **WHEN** a row has empty `final_entity_ids`
- **THEN** the row's `query` is the original text and `query_withheld` is `false`

#### Scenario: Entity missing from the catalogue withholds the query

- **WHEN** a row's `final_entity_ids` holds an ID with no `opencg.entity` row in the caller's tenant
- **THEN** the row's `query` is `null` and `query_withheld` is `true`

### Requirement: Audit search lists only readable entity IDs

Each `GET /audit/search` item's `final_entity_ids` SHALL list only the entities the page's entitlement decision allowed, with `final_count` giving the full count. Items MUST NOT carry `candidate_ids`; they carry `candidate_count` instead.

#### Scenario: Hidden entity IDs are not listed

- **WHEN** a row's final context holds an `internal` entity `E1` and a `confidential:legal` entity `E2`, and an admin without the `legal` role finds it through `GET /audit/search` with no `entity_id` filter
- **THEN** the item's `final_entity_ids` is `["E1"]`, `final_count` is `2`, and the item has `candidate_count` but no `candidate_ids` field

### Requirement: Audit search entity gate and policy failure

When `entity_id` is set and the searcher may not read that entity, or it does not exist, `GET /audit/search` SHALL answer `{items: [], next_cursor: null}` without querying the audit log. When an entitlement decision cannot be made, it MUST answer `503` with `code = "policy_unavailable"` and no rows. These rules and the withholding rule govern `GET /audit/search` only: `GET /audit/recent` and `GET /audit/{audit_id}` keep returning full records under `audit.read`.

#### Scenario: Entity filter on a hidden entity looks like no match

- **WHEN** an admin without the `legal` role calls `GET /audit/search?entity_id=<a confidential:legal entity>`
- **THEN** the response is `{items: [], next_cursor: null}`, the same as for an entity no retrieval touched

#### Scenario: Policy failure returns no rows

- **WHEN** OPA is unreachable while the pipeline decides a search page's entities
- **THEN** the response is `503` with `code = "policy_unavailable"` and contains no audit rows

### Requirement: Legal hold on retrieval audit rows

The pipeline SHALL expose `POST /audit/{audit_id}/legal-hold`, which sets `legal_hold = true` on that `opencg.audit_log` row in the caller's tenant, changing no other column, and answers `200` with `{id, legal_hold: true, changed}`, where `changed` is `false` when the row was already held. A row that does not exist, or belongs to another tenant, MUST answer `404` and change nothing. No API SHALL clear a legal hold.

#### Scenario: Admin places a hold

- **WHEN** an admin calls `POST /audit/42/legal-hold` for an unheld row in their tenant
- **THEN** the response is `200` with `{"id": 42, "legal_hold": true, "changed": true}`
- **AND** row 42 has `legal_hold = true` and every other column unchanged

#### Scenario: Holding a held row changes nothing

- **WHEN** an admin calls `POST /audit/42/legal-hold` for a row that is already held
- **THEN** the response is `200` with `changed = false` and the row is unchanged

#### Scenario: Missing or foreign row

- **WHEN** an admin in tenant `acme` calls `POST /audit/42/legal-hold` for a row of tenant `default`
- **THEN** the response is `404` and the row is unchanged
- **AND** no `access_audit_log` allow row is written

#### Scenario: Holds cannot be cleared

- **WHEN** any code path attempts `UPDATE opencg.audit_log SET legal_hold = FALSE` on a held row
- **THEN** the database raises an error and the row stays held

### Requirement: Legal hold authorisation and record

`POST /audit/{audit_id}/legal-hold` SHALL be authorised as the state-changing action `audit.legal_hold`, which the default policy grants only to `admin`. The allowed `access_audit_log` row MUST be written in the same transaction as the hold, so a failed insert leaves the row unheld.

#### Scenario: The hold records its actor

- **WHEN** a principal `alice` with role `admin` places a hold on row 42
- **THEN** an `access_audit_log` row records `principal = "alice"`, `action = "audit.legal_hold"`, `resource = "42"` and `decision = "allow"`

#### Scenario: Reader may not place a hold

- **WHEN** a principal with roles `["reader"]` calls `POST /audit/42/legal-hold`
- **THEN** the response is `403`, row 42 is unchanged, and an `access_audit_log` row records `action = "audit.legal_hold"` and `decision = "deny"`

#### Scenario: A failed access audit write leaves no hold

- **WHEN** the hold's `access_audit_log` insert fails inside the transaction
- **THEN** the response is `500` and the row's `legal_hold` is unchanged

## MODIFIED Requirements

### Requirement: What the access audit log records

A row SHALL be written to `access_audit_log` for every `deny` and for every `allow` of a state-changing action (`entity.tombstone`, `graph.write`, `vocab.write`, `ingestion.run`, `audit.legal_hold`), in the same transaction as the action when the action writes to Postgres. Any other allow row MUST be written before the response is sent, so a failed write fails the request instead of returning success. Allowed read actions and authentication failures MUST NOT be written to this table.

#### Scenario: Denied tombstone is recorded

- **WHEN** a principal with roles `["reader"]` calls `DELETE /entities/{id}`
- **THEN** the response is `403` and the entity is unchanged
- **AND** an `access_audit_log` row records the principal, `action = "entity.tombstone"`, `resource = <id>`, `decision = "deny"` and the policy's reason

#### Scenario: Allowed write is recorded with the real actor

- **WHEN** a principal `alice` with role `admin` promotes a candidate edge
- **THEN** an `access_audit_log` row records `principal = "alice"`, `action = "graph.write"`, `decision = "allow"`

#### Scenario: Failed audit write fails the request

- **WHEN** an admin's allowed `vocab.write` succeeds but its `access_audit_log` insert fails
- **THEN** the response is `500`, not `200`

#### Scenario: Reads and bad tokens are not recorded

- **WHEN** a reader lists entities, and separately a client sends an expired token
- **THEN** no `access_audit_log` row is written for either request

#### Scenario: Allowed legal hold is recorded

- **WHEN** an admin places a legal hold on an audit row
- **THEN** an `access_audit_log` row records `action = "audit.legal_hold"` and `decision = "allow"`, written in the hold's transaction
