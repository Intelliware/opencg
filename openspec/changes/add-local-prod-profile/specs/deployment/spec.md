## ADDED Requirements

### Requirement: Local production profile

The repository SHALL provide a `local-prod` profile, started with `make up-local-prod` and stopped with `make down-local-prod`. It MUST run as its own compose project with its own volumes, use images built from the repository with no source mounts, and read its settings only from `.env.local-prod` and `.env.local-prod.keycloak`, never from `.env` or `.env.keycloak`. The openCG services MUST start only after Keycloak is healthy, and `make up-local-prod` MUST wait until the stack is healthy.

#### Scenario: Services wait for Keycloak

- **WHEN** an operator runs `make up-local-prod` on fresh volumes
- **THEN** the pipeline, ingestion, MCP server and admin UI start only after Keycloak reports healthy, and the command returns once every service is healthy

#### Scenario: Dev settings do not reach local-prod

- **WHEN** `.env` sets `OPENCG__AUTH__API_KEYS_FILE` and a `dev-only-*` secret, and an operator runs `make up-local-prod`
- **THEN** no `local-prod` container's environment holds either value

#### Scenario: Separate volumes

- **WHEN** a `dev` stack and a `local-prod` stack have both been started
- **THEN** `docker volume ls` shows separate Postgres, Qdrant, Valkey and Ollama volumes for each project

### Requirement: Production guards are forced

The `local-prod` overlay MUST set, as literals, `OPENCG__ENVIRONMENT=production` and `OPENCG__AUTH__MODE=oidc` against the bundled Keycloak on the pipeline, ingestion, MCP server and admin UI, and empty `OPENCG__AUTH__API_KEYS_FILE` and `OPENCG__MCP__HTTP_TOKEN` on the pipeline, ingestion and MCP server only. Keycloak MUST receive `OPENCG__ENVIRONMENT=production`. No env file or shell variable SHALL change these values.

#### Scenario: Shell cannot turn the guards off

- **WHEN** the shell exports `OPENCG__ENVIRONMENT=dev` and `OPENCG__AUTH__MODE=none`, and the profile's config is rendered
- **THEN** every openCG service and Keycloak still has `OPENCG__ENVIRONMENT=production`, and every openCG service has `OPENCG__AUTH__MODE=oidc`

#### Scenario: API keys are refused

- **WHEN** a request to the running `local-prod` MCP server carries an API key instead of an OIDC token
- **THEN** the request is refused with `401`

### Requirement: No dev users or anonymous client registration in local-prod

The `local-prod` Keycloak SHALL import its realm in production mode, with no dev users. Anonymous dynamic client registration MUST be refused on every registration endpoint the realm exposes.

#### Scenario: Dev users absent

- **WHEN** the `local-prod` realm's users are looked up by name through the Keycloak admin API
- **THEN** no dev user such as `alice` exists

#### Scenario: Anonymous registration refused

- **WHEN** an unauthenticated client posts a registration to the `local-prod` realm's OpenID Connect registration endpoint
- **THEN** Keycloak refuses it and no client is created

### Requirement: Restricted ports in local-prod

In `local-prod`, only the admin UI, the MCP server and Keycloak SHALL publish a host port, each bound to `${OPENCG__BIND_ADDRESS:-127.0.0.1}` on its `OPENCG__<SERVICE>__HOST_PORT`. Postgres, Qdrant, Valkey, Ollama, the OTel collector, OPA, the pipeline and ingestion MUST NOT publish any port.

#### Scenario: Data stores unreachable from the host

- **WHEN** the `local-prod` stack is running
- **THEN** `docker compose port` reports no published port for Postgres, Qdrant, Valkey, Ollama, the OTel collector, OPA, the pipeline or ingestion

#### Scenario: Side by side with dev

- **WHEN** an operator starts `local-prod` from the template's host ports while a `dev` stack runs on its defaults
- **THEN** both stacks start without a port collision

### Requirement: No observability services in local-prod

The `local-prod` profile MUST NOT include Prometheus, Tempo, Grafana or any other observability-overlay service.

#### Scenario: Rendered config has no observability services

- **WHEN** the `local-prod` config is rendered
- **THEN** it contains no `prometheus`, `tempo` or `grafana` service

### Requirement: Production env preflight

`scripts/check-production-env.py` SHALL take env file paths, not compose files, and print one line per violation. It MUST refuse a missing or git-tracked file, an `OPENCG__ENVIRONMENT` other than `production`, an auth mode other than `oidc`, a set API-keys file, legacy MCP bearer or removed stopgap setting, a Keycloak-only variable in the app file, and a non-loopback bind address.

#### Scenario: Keycloak-only variable in the app file refused

- **WHEN** `.env.local-prod` sets `OPENCG__KEYCLOAK__ADMIN_PASSWORD`
- **THEN** the preflight names the setting, does not print its value, and exits non-zero

#### Scenario: Wrong environment refused

- **WHEN** `.env.local-prod` sets `OPENCG__ENVIRONMENT=dev` and an operator runs `make up-local-prod`
- **THEN** the preflight names the setting, exits non-zero, and no container is started

#### Scenario: Works without compose

- **WHEN** the check is run on an env file written by another tool
- **THEN** it reports the same violations as for `.env.local-prod`

### Requirement: Preflight checks what Compose reads

The preflight MUST refuse any non-Keycloak-only variable in the Keycloak env file, which Compose reads after the app file and lets override it. With `--compose` it MUST apply the same rules to the shell's `OPENCG__*` variables, which Compose prefers to both env files, and refuse a required secret exported empty.

#### Scenario: Keycloak file can't override the app file

- **WHEN** `.env.local-prod.keycloak` sets `OPENCG__BIND_ADDRESS=0.0.0.0` or `OPENCG__POSTGRES__PASSWORD=`
- **THEN** the preflight names the setting as not Keycloak-only and exits non-zero

#### Scenario: Shell override refused

- **WHEN** the shell exports `OPENCG__BIND_ADDRESS=0.0.0.0` or `OPENCG__POSTGRES__PASSWORD=opencg` and an operator runs `make up-local-prod`
- **THEN** the preflight names the shell setting, does not print its value, exits non-zero, and no container is started

### Requirement: Preflight refuses known and missing secrets

The preflight MUST refuse any value starting `dev-only-`, any secret left at its value in `.env.example` or `.env.keycloak.example`, and any required secret that is unset or empty. Required secrets are per file: the app file needs the Postgres password and admin UI client secret; the Keycloak file, checked only when passed, needs its database and admin passwords. It MUST name the setting and never print its value.

#### Scenario: App file alone is enough

- **WHEN** the preflight is run on an app env file only, with every app secret set
- **THEN** it reports no missing Keycloak secret

#### Scenario: Default Postgres password refused

- **WHEN** `.env.local-prod` sets `OPENCG__POSTGRES__PASSWORD=opencg`
- **THEN** the preflight names `OPENCG__POSTGRES__PASSWORD`, does not print the value, and exits non-zero

### Requirement: Local production env files are generated safely

`make local-prod-init` SHALL write `.env.local-prod` and `.env.local-prod.keycloak` from their committed templates, with a fresh random value for every secret and file mode `600`. It MUST NOT overwrite an existing file or print a secret, and both files MUST be gitignored.

#### Scenario: Existing file kept

- **WHEN** `.env.local-prod` already exists and an operator runs `make local-prod-init`
- **THEN** the file is unchanged and the command says why

#### Scenario: Fresh files pass the preflight

- **WHEN** an operator runs `make local-prod-init` and then the preflight
- **THEN** the preflight reports no violations

### Requirement: Static local-prod check in CI

`make check-local-prod` SHALL render the `local-prod` config with the committed templates and fail if any service has an `env_file` or a source bind mount, a service outside the allowed three publishes a port, a forced setting differs, or an observability service is present. It MUST run in `make ci-static` and CI's `static` job.

#### Scenario: Published data store fails the check

- **WHEN** a change to the overlay leaves Postgres publishing a host port
- **THEN** `make check-local-prod` fails and names the service and port

### Requirement: Live local-prod check

`make smoke-local-prod` SHALL check a running `local-prod` stack: the forced settings in each container, no published port for the eight unpublished services, the dev users absent from the realm, refusal of requests without a token or with an API key, refusal of anonymous registration, and a successful MCP retrieve with a temporary client it creates and always deletes.

#### Scenario: Temporary client removed

- **WHEN** `make smoke-local-prod` finishes, whether it passes or fails
- **THEN** the realm holds no client created by the check

### Requirement: Opt-in hot reload for dev

`make up-hot` SHALL start the `dev` profile with each openCG service's source mounted read-only and served by a file watcher, so a saved change reloads without an image rebuild. `make up-d`, smoke, e2e, CI and the benchmark MUST keep using built images.

#### Scenario: Pipeline reloads on save

- **WHEN** the stack runs under `make up-hot` and a file in `services/pipeline/src` is saved
- **THEN** the pipeline restarts and serves the change without `docker compose build`

#### Scenario: Default dev unchanged

- **WHEN** an operator runs `make up-d`
- **THEN** no service has a source bind mount

### Requirement: Deployment documentation

`docs/OPERATIONS.md` SHALL document the `local-prod` profile (what it forces, its env files, ports, preflight and checks, and how it differs from a real deployment) and hot reload, and the agent guides SHALL list the new files and targets.

#### Scenario: Operator finds the profile

- **WHEN** a reader opens `docs/OPERATIONS.md`
- **THEN** it has a section on the production-shaped local stack with the commands to initialise, start, check and stop it
