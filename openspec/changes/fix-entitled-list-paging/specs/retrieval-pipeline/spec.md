## MODIFIED Requirements

### Requirement: Entitlement on entity routes

`GET /entities` and `GET /entities/{id}` SHALL apply the same `opencg.entitlement` rules as `/retrieve`: a row the caller may not retrieve MUST NOT be listed, and `GET /entities/{id}` MUST respond `404` for it, as for a missing entity. `GET /entities` MUST take the caller's entitled classifications from one OPA call and filter in Postgres, so each page and `total` hold only visible rows. Policy unavailability MUST respond `503 policy_unavailable`.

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

### Requirement: Vector search HTTP endpoint

The pipeline service SHALL expose `POST /search/vector` accepting `{query, top_k?: 1..100, filters?}`. It MUST embed the query with the retrieve path's embeddings client and return `{hits: [{entity_id, score, source, source_uri, title, classification, snippet}], model, provider, tokens_in}`. It MUST NOT return tombstoned or non-entitled hits, MUST NOT write an audit row, and MUST emit an OTel span and count tokens as "Per-stage token accounting" requires.

#### Scenario: Vector search end-to-end

- **WHEN** a client calls `POST /search/vector` with `{"query":"prompt caching","top_k":10}`
- **THEN** the response contains up to 10 hits ordered by `score` desc
- **AND** the response carries the embedding `model`, `provider`, and `tokens_in`
- **AND** no row is written to `opencg.audit_log`

#### Scenario: Vector search top_k cap

- **WHEN** a client sends `top_k = 500`
- **THEN** the request is rejected with `400 Bad Request` and a message naming the 100 cap

#### Scenario: Tombstoned entities are not returned

- **WHEN** an entity is tombstoned and a client then searches with a query and filter that matched it before
- **THEN** no hit carries that `entity_id`
- **AND** the span's `tombstoned_filtered` attribute counts it

#### Scenario: Filtering keeps up to top_k live hits

- **WHEN** a client requests `top_k = 10`, 3 of the first 10 vector hits are tombstoned, and the first 20 vector hits include at least 10 live ones
- **THEN** the response contains 10 live hits, in score order

#### Scenario: Entitlement filters vector hits

- **WHEN** a principal without the `legal` role searches with a query that matches a `confidential:legal` entity
- **THEN** no hit carries that `entity_id`

## ADDED Requirements

### Requirement: Vector search fills top_k with visible hits

`POST /search/vector` SHALL take the caller's entitled classifications from one OPA call before embedding and pass them to the vector-search wrapper. It MUST drop hits that are tombstoned, missing, or whose catalogue classification is outside the set, and MUST query again with twice the limit until it has `top_k` hits, the index has no more matches, or 1,000 points were scanned. Policy unavailability MUST respond `503 policy_unavailable`.

#### Scenario: A reader gets a full result

- **WHEN** a principal with roles `["reader"]` requests `top_k = 20` and at least 20 live `public` or `internal` points match the query
- **THEN** the response contains 20 hits, in score order, none of them confidential

#### Scenario: Tombstones trigger a refill

- **WHEN** a client requests `top_k = 10` and 25 of the first 40 matching points are tombstoned
- **THEN** the route queries again with a larger limit and returns 10 live hits, in score order
- **AND** the span records `scan_rounds = 2`

#### Scenario: A stale payload is caught by the catalogue

- **WHEN** a point's Qdrant payload says `internal` but its catalogue row is `confidential:legal`, and a principal without the `legal` role searches
- **THEN** no hit carries that `entity_id`
- **AND** the span's `entitlement_filtered` attribute counts it

#### Scenario: No entitled classification means no embedding

- **WHEN** a principal with no recognised role calls `POST /search/vector`
- **THEN** the response has no hits and the embeddings client is not called

### Requirement: Entity source counts endpoint

The pipeline SHALL expose `GET /entities/sources`, mapped to the `entity.read` action, returning `{items: [{source, count}], total}`: the caller's visible entity counts per source, sorted by count descending then source, and their sum. It MUST take the entitled classifications from one OPA call, count the same rows as an unfiltered `GET /entities` for that caller, and respond `503 policy_unavailable` when policy is unavailable.

#### Scenario: Counts match the list total

- **WHEN** a principal with roles `["reader"]` calls `GET /entities/sources` and `GET /entities`
- **THEN** the sources response's `total` equals the list response's `total`

#### Scenario: The route has an action

- **WHEN** the route-coverage unit test runs
- **THEN** `("GET", "/entities/sources")` maps to `entity.read`

### Requirement: Entitled reads reveal nothing about hidden rows

Responses from `GET /entities`, `GET /entities/sources` and `POST /search/vector` SHALL be the same whether or not rows hidden from the caller exist: no count, field or status MUST depend on hidden rows. When policy is unavailable, the `503` body MUST be the generic `{"code": "policy_unavailable", "message": "access policy unavailable"}`, with the policy client's error only in the log and the span.

#### Scenario: A hidden classification filter looks like no match

- **WHEN** a principal with roles `["reader"]` calls `GET /entities?classification=confidential:legal` on a catalogue with legal entities
- **THEN** the response is `200` with no items and `total` 0, the same as for `?classification=confidential:none`

#### Scenario: Policy outage gives the generic body

- **WHEN** OPA is unreachable and a client calls `GET /entities`, `GET /entities/sources` or `POST /search/vector`
- **THEN** each response is `503` with the generic `policy_unavailable` body and names no entity
