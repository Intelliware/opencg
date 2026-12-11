## ADDED Requirements

### Requirement: Ingestion writes into one named tenant

An ingestion run SHALL write every catalogue row, Qdrant point payload and graph row into one tenant: the caller's tenant for `POST /run/git`, and the `--tenant` option (default the configured tenant) for the CLI `git` and `re-extract` commands. A `--tenant` value not in the tenant list MUST be refused before any work starts.

#### Scenario: HTTP run by a second tenant

- **WHEN** an `acme` admin calls `POST /run/git`
- **THEN** every entity and Qdrant point the run writes has tenant `acme`, and no `default` row changes

#### Scenario: Unlisted CLI tenant

- **WHEN** an operator runs `re-extract --tenant globex` and `globex` is not listed
- **THEN** the command exits non-zero before reading any chunk

### Requirement: Run history per tenant

The ingestion service SHALL record each run's tenant, and `GET /runs/recent` MUST return only runs of the caller's tenant.

#### Scenario: Runs list across tenants

- **WHEN** a `default` run and an `acme` run have finished and an `acme` caller calls `GET /runs/recent`
- **THEN** only the `acme` run is listed
