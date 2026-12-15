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

The pipeline SHALL expose `POST /entities/lookup`, which takes `{ids}` (1 to 200 entity IDs) and returns `{items}`: for each ID that exists in the caller's tenant and that the caller may see, `entity_id`, `title`, `description`, `source`, `source_uri`, `classification`, `updated_at` and `tombstoned_at`, in request order. It MUST be authorized as `entity.read`, MUST NOT write audit rows, and MUST answer `422` for an empty list or more than 200 IDs.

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

### Requirement: Chunk context on entity list items

Each `GET /entities` item SHALL include `parent_entity_id`, `parent_title` and `heading_path`: for a chunk, its parent document's ID and title and the Markdown headings in force at its start; for a document, or a chunk with no headings, `null` for the fields that don't apply. The fields MUST be read without scanning body text.

#### Scenario: A chunk names its document and section

- **WHEN** a client lists entities including a Markdown chunk under "Fees › Wire transfers"
- **THEN** that item's `parent_title` is the document's title and its `heading_path` lists "Fees" and "Wire transfers"
- **AND** a document's item has all three fields `null`

### Requirement: Concepts by source entity

`GET /graph/concepts` SHALL accept `source_entity_id` and then list only concepts with a current source row from that entity or its chunks, through the same entitled projection as other graph reads. When the caller may not see the entity, or it doesn't exist, it MUST answer an empty page, exactly as for an entity with no concepts. The route keeps its `graph.read` action.

#### Scenario: Concepts of a document come from its chunks

- **WHEN** a reader calls `GET /graph/concepts?source_entity_id=<document>` for a document whose two chunks yielded three concepts
- **THEN** the response lists those three concepts

#### Scenario: A hidden entity looks like one with no concepts

- **WHEN** a principal with roles `["reader"]` calls it for a `confidential:legal` document with concepts, and for an ID that doesn't exist
- **THEN** both responses are an empty page with the same shape

#### Scenario: Concepts without an entitled source are omitted

- **WHEN** a concept's only current sources are entities the caller may not see
- **THEN** it is not listed, even if the requested entity is visible

## MODIFIED Requirements

### Requirement: Entitlement on entity routes

`GET /entities`, `GET /entities/{id}` and `POST /entities/lookup` SHALL apply the same `opencg.entitlement` rules as `/retrieve`: a row the caller may not retrieve MUST NOT be listed or returned, `GET /entities/{id}` MUST respond `404` for it, as for a missing entity, and the lookup MUST omit it exactly as it omits a missing ID. `GET /entities` MUST take the caller's entitled classifications from one OPA call and filter in Postgres, so each page and `total` hold only visible rows. Policy unavailability MUST respond `503 policy_unavailable`.

#### Scenario: Reader cannot open a confidential entity by id

- **WHEN** a principal with roles `["reader"]` requests `GET /entities/{id}` for a `confidential:legal` entity
- **THEN** the response is `404` and contains none of the entity's text

#### Scenario: An all-hidden first page is filled with visible rows

- **WHEN** the 50 newest entities are `confidential:compliance` and a principal with roles `["reader"]` calls `GET /entities?limit=50`
- **THEN** the response holds the 50 newest `public` or `internal` entities

#### Scenario: Total counts visible rows only

- **WHEN** the catalogue holds 5,600 `public` or `internal` entities and 2,040 confidential ones, and a principal with roles `["reader"]` calls `GET /entities?limit=50&offset=100`
- **THEN** `total` is 5,600

#### Scenario: One policy call per list request

- **WHEN** a principal calls `GET /entities?limit=200`
- **THEN** the pipeline sends exactly one request to OPA's entitlement package

#### Scenario: Lookup hides a confidential entity like a missing one

- **WHEN** a principal with roles `["reader"]` calls `POST /entities/lookup` with an `internal` entity, a `confidential:legal` entity and an ID that doesn't exist
- **THEN** the response lists only the `internal` entity, and nothing in it tells the other two apart

#### Scenario: One policy decision per lookup

- **WHEN** a client looks up 50 IDs
- **THEN** the pipeline sends exactly one request to the OPA entitlement endpoint
