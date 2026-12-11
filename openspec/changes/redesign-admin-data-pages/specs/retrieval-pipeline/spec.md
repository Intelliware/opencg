## ADDED Requirements

### Requirement: Entity title search

`GET /entities` SHALL accept an optional `q` of 3 to 200 characters and list only entities whose title contains it, ignoring case, combined with the other filters and ordered by `updated_at DESC`. `%`, `_` and `\` in `q` MUST match literally, and a `q` outside the length limits MUST answer `422`.

#### Scenario: Title search combines with filters

- **WHEN** a client calls `GET /entities?q=Fee&source=git&limit=50&offset=0`
- **THEN** every returned row has `source = git` and a title containing `fee` in any case, newest first

#### Scenario: Wildcards are literal

- **WHEN** a client calls `GET /entities?q=100%25_off`
- **THEN** only titles containing the literal text `100%_off` are returned

#### Scenario: Too-short search is refused

- **WHEN** a client calls `GET /entities?q=ab`
- **THEN** the response is `422`

### Requirement: Entity lookup endpoint

The pipeline SHALL expose `POST /entities/lookup`, which takes `{ids}` (1 to 200 entity IDs) and returns `{items}`: for each ID that exists in the caller's tenant and that the caller may see, `entity_id`, `title`, `source`, `source_uri`, `classification`, `updated_at` and `tombstoned_at`, in request order. It MUST be authorized as `entity.read`, MUST NOT write audit rows, and MUST answer `422` for an empty list or more than 200 IDs.

#### Scenario: Visible entities in request order

- **WHEN** a reader calls `POST /entities/lookup` with IDs `[C, A, B]`, all `internal`, where `B` is tombstoned
- **THEN** the response lists `C`, `A` and `B` in that order, with `B`'s `tombstoned_at` set

#### Scenario: Too many IDs

- **WHEN** a client sends 201 IDs
- **THEN** the response is `422`

#### Scenario: The route is mapped to an action

- **WHEN** the route-coverage unit test runs
- **THEN** `POST /entities/lookup` maps to `entity.read`

### Requirement: Query log paging and filters

`GET /audit/recent` SHALL accept `limit` (1 to 200, default 50), `before` (an opaque cursor), `q` (query text contains, ignoring case, 3 to 200 characters), `principal`, `outcome` and `correlation_id`, and return `{items, next_cursor}`, newest first by `(created_at, id)`, within the caller's tenant. `next_cursor` MUST be `null` on the last page, and a malformed cursor MUST answer `422`.

#### Scenario: Pages don't repeat when rows arrive

- **WHEN** a client reads the first page with `limit=50`, five new retrievals are audited, and it reads again with `before=<next_cursor>`
- **THEN** the second page starts at the 51st row of the first read, with no row from the first page

#### Scenario: Filters combine

- **WHEN** a client calls `GET /audit/recent?outcome=error&principal=alice&q=fee`
- **THEN** every returned row has `outcome = error`, `principal = alice` and query text containing `fee` in any case

#### Scenario: Last page

- **WHEN** the rows remaining after a cursor are fewer than `limit`
- **THEN** the response's `next_cursor` is `null`

#### Scenario: Limit is capped

- **WHEN** a client calls `GET /audit/recent?limit=500`
- **THEN** the response is `422`

## MODIFIED Requirements

### Requirement: Entitlement on entity routes

`GET /entities`, `GET /entities/{id}` and `POST /entities/lookup` SHALL apply the same `opencg.entitlement` decision as `/retrieve`: a row the caller may not retrieve MUST NOT be listed or returned, `GET /entities/{id}` MUST respond `404` for it, exactly as for a missing entity, and the lookup MUST omit it exactly as it omits a missing ID. Policy unavailability MUST respond `503 policy_unavailable`.

#### Scenario: Reader cannot open a confidential entity by id

- **WHEN** a principal with roles `["reader"]` requests `GET /entities/{id}` for a `confidential:legal` entity
- **THEN** the response is `404` and contains none of the entity's text

#### Scenario: Lookup hides a confidential entity like a missing one

- **WHEN** a principal with roles `["reader"]` calls `POST /entities/lookup` with an `internal` entity, a `confidential:legal` entity and an ID that doesn't exist
- **THEN** the response lists only the `internal` entity, and nothing in it tells the other two apart

#### Scenario: One policy decision per lookup

- **WHEN** a client looks up 50 IDs
- **THEN** the pipeline sends exactly one request to the OPA entitlement endpoint
