## ADDED Requirements

### Requirement: Projection of a vector search neighbourhood

The pipeline SHALL expose `POST /search/vector/projection` taking `query`, `top_k` (1–100, default 50) and optional `filters`. It MUST return 2D coordinates in [-1, 1] for the query and for each hit `POST /search/vector` would return for the same input, each point carrying that hit's fields plus `x`, `y` and its rank.

#### Scenario: A neighbourhood as a map

- **WHEN** an admin posts `{query: "fee schedule", top_k: 20}` and the search finds 20 visible hits
- **THEN** the response has a `query_point` and 20 `points`, each with `entity_id`, `title`, `score`, `rank`, `x` and `y` between -1 and 1

#### Scenario: Unauthenticated caller

- **WHEN** a request without valid credentials posts to `/search/vector/projection`
- **THEN** the pipeline responds `401` and calls neither the embedding provider nor the projector

### Requirement: The projection shows only entitled hits

The projection route MUST select its points with the same code that filters `POST /search/vector` hits for tombstones and entitlement. It MUST NOT return an entity ID, title, score or coordinate for a hit the caller may not read, and MUST read stored vectors only for hits that passed both filters.

#### Scenario: A reader sees only what they may read

- **WHEN** a caller without the `legal` role projects a query whose nearest points include `confidential:legal` entities
- **THEN** no point in the response has a `confidential:legal` entity ID or title
- **AND** the points' entity IDs equal, in order, the hits `POST /search/vector` returns for the same caller and input

#### Scenario: No hidden vector is read

- **WHEN** the search returns ten points and the policy denies four of them
- **THEN** the pipeline requests stored vectors from Qdrant for the six allowed IDs only

#### Scenario: Nothing visible

- **WHEN** every hit is denied or tombstoned
- **THEN** the response is `200` with an empty `points` list, and the projector is not called

### Requirement: Projector sidecar contract

A compose-internal `projector` service SHALL expose `POST /project` taking only a list of vectors and an optional seed, and return one 2D coordinate per vector in input order with the method used. It MUST use UMAP with a cosine metric for 10 or more vectors and PCA below that, and MUST return identical coordinates for identical input and seed.

#### Scenario: Deterministic map

- **WHEN** the same 30 vectors are posted twice with the same seed
- **THEN** both responses have `method = "umap"` and equal coordinates

#### Scenario: Small input

- **WHEN** 6 vectors are posted
- **THEN** the response has `method = "pca"` and 6 coordinates

#### Scenario: Invalid input refused

- **WHEN** a request has 202 vectors, mixed dimensions or a non-finite value
- **THEN** the projector responds `422` and computes nothing

### Requirement: The projector holds no catalogue data

The pipeline MUST send the projector vectors only, never entity IDs, titles, payload or caller identity. The projector SHALL have no host port in compose and no data store.

#### Scenario: Request body to the sidecar

- **WHEN** the pipeline projects a neighbourhood
- **THEN** the body it posts to the projector has only the keys `vectors` and `seed`

### Requirement: Projection failure is isolated

When the projector is unreachable, times out or errors, the projection route SHALL respond `503` with `code = "projection_unavailable"` and a message that reveals no hit count. When policy is unavailable it MUST respond `503` with `code = "policy_unavailable"`. `POST /search/vector` MUST NOT depend on the projector.

#### Scenario: Sidecar down

- **WHEN** the projector is stopped and an admin posts a projection
- **THEN** the route responds `503` with `code = "projection_unavailable"`
- **AND** `POST /search/vector` with the same input still returns its hits

#### Scenario: Policy down

- **WHEN** OPA is unavailable
- **THEN** the projection route responds `503` with `code = "policy_unavailable"` and the projector is not called

### Requirement: Projection accounting and metrics

The projection route SHALL record its embedding call as stage `vector_projection`, in the OTel span and in `opencg_tokens_total`. The projector SHALL serve `/metrics` with `opencg_projection_requests_total{method,outcome}` and `opencg_projection_seconds{method}`.

#### Scenario: Tokens counted per stage

- **WHEN** a projection embeds a query of 5 tokens
- **THEN** `opencg_tokens_total{stage="vector_projection",direction="in"}` increases by 5

#### Scenario: Projector metrics

- **WHEN** the projector serves one UMAP request successfully
- **THEN** `opencg_projection_requests_total{method="umap",outcome="ok"}` increases by 1
