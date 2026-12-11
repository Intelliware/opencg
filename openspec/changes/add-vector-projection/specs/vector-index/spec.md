## ADDED Requirements

### Requirement: Projection of a vector search neighbourhood

The pipeline SHALL expose `POST /search/vector/projection` taking `query`, `top_k` (1–100, default 50) and `filters`. It MUST return `method`, `query_point`, `points`, `model`, `provider`, `tokens_in`, `cost_usd` and `usage`, with finite [-1, 1] coordinates for the query and each hit `POST /search/vector` returns. Each point MUST carry `entity_id`, `score`, `source`, `source_uri`, `title`, `classification`, `snippet`, `collection`, `parent_entity_id`, `chunk_index`, `rank`, `x` and `y`.

#### Scenario: A neighbourhood as a map

- **WHEN** an admin posts `{query: "fee schedule", top_k: 20}` and the search finds 20 visible hits
- **THEN** the response has `method = "umap"`, a `query_point` and 20 `points`, each with every point field and `x` and `y` between -1 and 1
- **AND** it has `model`, `provider`, `tokens_in` and `cost_usd` as `POST /search/vector` does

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

- **WHEN** every hit is denied or tombstoned, or no kept hit still has a stored vector
- **THEN** the response is `200` with `method = "none"`, an empty `points` list and the query at the origin, and the projector is not called

### Requirement: Projector sidecar contract

A compose-internal `projector` service SHALL expose `POST /project` taking only a list of vectors and an optional seed, and return one 2D coordinate per vector in input order with the method used. `method` MUST be `umap` (cosine metric) for 10 or more vectors, `pca` for 3 to 9 or when UMAP fails, and `none` for 1 or 2. Coordinates MUST be finite, including for zero-norm or identical vectors, and identical for identical input and seed.

#### Scenario: Deterministic map

- **WHEN** the same 30 vectors are posted twice with the same seed
- **THEN** both responses have `method = "umap"` and equal coordinates

#### Scenario: Small input

- **WHEN** 6 vectors are posted
- **THEN** the response has `method = "pca"` and 6 coordinates

#### Scenario: One or two vectors

- **WHEN** 2 vectors are posted
- **THEN** the response has `method = "none"` and the coordinates `(-1, 0)` and `(1, 0)`

#### Scenario: Degenerate input

- **WHEN** 12 identical vectors, or vectors that include a zero-norm vector, are posted
- **THEN** every returned coordinate is finite, and identical vectors map to the origin

#### Scenario: Invalid input refused

- **WHEN** a request has no vectors, 202 vectors, mixed dimensions or a non-finite value
- **THEN** the projector responds `422` and computes nothing

### Requirement: The projector holds no catalogue data

The pipeline MUST send the projector vectors only, never entity IDs, titles, payload or caller identity. The projector SHALL have no host port in compose, no data store and no `env_file`; its environment is only explicit OpenTelemetry settings and `OPENCG__ENVIRONMENT`.

#### Scenario: Request body to the sidecar

- **WHEN** the pipeline projects a neighbourhood
- **THEN** the body it posts to the projector has only the keys `vectors` and `seed`

#### Scenario: No secrets in the sidecar

- **WHEN** the compose file is rendered
- **THEN** the `projector` service has no host port and no `env_file`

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

The projection route SHALL record its embedding call as stage `vector_projection`, in the OTel span and in `opencg_tokens_total`. The pipeline SHALL count each projection in `opencg_projection_calls_total{outcome}` (`ok`, `empty`, `unavailable`). The projector SHALL serve `/metrics` with `opencg_projection_requests_total{method,outcome}` and `opencg_projection_seconds{method}`, scraped as job `projector`.

#### Scenario: Tokens counted per stage

- **WHEN** a projection embeds a query of 5 tokens
- **THEN** `opencg_tokens_total{stage="vector_projection",direction="in"}` increases by 5

#### Scenario: Projector metrics

- **WHEN** the projector serves one UMAP request successfully
- **THEN** `opencg_projection_requests_total{method="umap",outcome="ok"}` increases by 1

#### Scenario: Unreachable sidecar is counted by the pipeline

- **WHEN** the projector is stopped and a projection is requested
- **THEN** the pipeline's `opencg_projection_calls_total{outcome="unavailable"}` increases by 1
