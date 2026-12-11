## MODIFIED Requirements

### Requirement: Ingestion HTTP surface

The ingestion service SHALL expose `/healthz`, `/readyz`, `/connectors`, `POST /run/git` (writing into the caller's tenant with `classification` validation), and `GET /runs/recent` on port `8100`. In `oidc` mode every endpoint except `/healthz` and `/readyz` MUST require a valid token and OPA authorization (`ingestion.read` / `ingestion.run`) with denials audited. `GET /runs/recent` MUST return only the caller's tenant's most recent 100 runs, with in-memory history capped at 100 runs per tenant so one tenant cannot evict another's.

#### Scenario: Health endpoints

- **WHEN** the ingestion service is up
- **THEN** `GET /healthz` returns `200` with `{"status":"ok"}`
- **AND** `GET /readyz` returns `200` only when the storage backends are reachable

#### Scenario: Connectors enumeration

- **WHEN** a client calls `GET /connectors`
- **THEN** the response contains `git` with `supported = true`
- **AND** the response contains `confluence`, `custom-api`, and `web` with `supported = false` and a `reason` field

#### Scenario: Run lifecycle observable via /runs/recent

- **WHEN** a `POST /run/git` triggers a background run that eventually succeeds
- **THEN** `GET /runs/recent` for that tenant shows the run progressing through `queued → running → succeeded`
- **AND** the final entry carries the populated `parents` and `chunks` counts

#### Scenario: Run failure surfaces error

- **WHEN** a `POST /run/git` triggers a background run that fails (e.g. unreachable repo)
- **THEN** the `/runs/recent` entry for that run reaches `status = failed`
- **AND** the entry carries a non-empty `error` string

#### Scenario: Classified run

- **WHEN** a client with `ingestion.run` permission posts `{"repo_url": "<fixture>", "classification": "confidential:legal"}`
- **THEN** every entity created by the run has `classification = "confidential:legal"` in the catalogue and in its Qdrant payload

#### Scenario: Invalid classification is rejected

- **WHEN** a client posts `{"repo_url": "<fixture>", "classification": "Top Secret"}`
- **THEN** the response is `400` and no run is queued

#### Scenario: Direct call without permission is refused

- **WHEN** in `oidc` mode a reader-only principal calls `POST /run/git` on port 8100 directly
- **THEN** the response is `403`, no run is queued, and an `access_audit_log` row records the denial

#### Scenario: Runs list is isolated and capped per tenant

- **WHEN** `default` runs 105 jobs after an `acme` run finishes and an `acme` caller calls `GET /runs/recent`
- **THEN** only the `acme` run is returned and it was not evicted by `default`'s runs

## ADDED Requirements

### Requirement: Ingestion writes into one named tenant

An ingestion run SHALL write every catalogue row, Qdrant point payload and graph row into one tenant: the caller's tenant for `POST /run/git`, and the `--tenant` option (default the configured tenant) for the CLI `git` and `re-extract` commands. A `--tenant` value not in the tenant list MUST be refused before any work starts.

#### Scenario: HTTP run by a second tenant

- **WHEN** an `acme` admin calls `POST /run/git`
- **THEN** every entity and Qdrant point the run writes has tenant `acme`, and no `default` row changes

#### Scenario: Unlisted CLI tenant

- **WHEN** an operator runs `re-extract --tenant globex` and `globex` is not listed
- **THEN** the command exits non-zero before reading any chunk
