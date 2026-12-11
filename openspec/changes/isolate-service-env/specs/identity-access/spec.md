## ADDED Requirements

### Requirement: No shared env file for any service

The compose files MUST NOT give any service an `env_file`. The `pipeline`, `ingestion`, `mcp-server` and `admin-ui` services SHALL each get their settings from an explicit `environment:` list.

#### Scenario: Shared env file reintroduced

- **WHEN** a compose file gives `pipeline` an `env_file: ../../.env`
- **THEN** `make check-service-env` exits non-zero naming the file and `pipeline`

### Requirement: Each openCG service receives only the settings it reads

The `environment:` list of each openCG service SHALL hold every `OPENCG__*` and `OTEL_*` setting its code reads, other than the names assigned in `.env.keycloak.example`, and no setting its code doesn't read. A setting with no compose default SHALL be a bare key, so that it reaches the container only when the shell or an env file Compose reads sets it, and the service otherwise uses its `opencg.yaml` value or code default.

#### Scenario: Chat key reaches only ingestion

- **WHEN** `.env` sets `OPENCG__PROVIDERS__CHAT__API_KEY` and an operator runs `make up-d`
- **THEN** the `ingestion` container's environment contains `OPENCG__PROVIDERS__CHAT__API_KEY`
- **AND** the `pipeline`, `mcp-server` and `admin-ui` containers' environments do not

#### Scenario: Admin UI client secret reaches no other openCG service

- **WHEN** the stack starts from `.env.example` and `.env.keycloak.example` copies with the bundled Keycloak
- **THEN** the `admin-ui` and `keycloak` containers' environments contain `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET`
- **AND** the `pipeline`, `ingestion` and `mcp-server` containers' environments do not

#### Scenario: A documented override still reaches its reader

- **WHEN** `.env` sets `OPENCG__RETRIEVAL__BASICS__ENGLISH_FTS=false` and the stack starts
- **THEN** the `pipeline` container's environment contains `OPENCG__RETRIEVAL__BASICS__ENGLISH_FTS=false`
- **AND** the `mcp-server` and `admin-ui` containers' environments do not contain it

#### Scenario: An unset setting passes nothing

- **WHEN** neither the shell nor any env file sets `OPENCG__QDRANT__COLLECTION_PREFIX` and the stack starts
- **THEN** no container's environment contains an `OPENCG__QDRANT__COLLECTION_PREFIX=` entry
- **AND** the pipeline uses the `opencg.yaml` value

#### Scenario: Shell value wins

- **WHEN** `.env` sets `OPENCG__RETRIEVAL__DEFAULT_TOP_K=20` and the shell running `make up-d` exports `OPENCG__RETRIEVAL__DEFAULT_TOP_K=7`
- **THEN** the `pipeline` container's environment contains `OPENCG__RETRIEVAL__DEFAULT_TOP_K=7`

### Requirement: Names a service reads only to refuse them

No openCG service SHALL receive a name assigned in `.env.keycloak.example`. Each service that refuses `OPENCG__ADMIN_UI__PASSWORD` or `OPENCG__MCP__OAUTH_PASSWORD` at startup SHALL receive that name when it is set, so the refusal still applies under compose.

#### Scenario: Removed stopgap still refused under compose

- **WHEN** `.env` sets `OPENCG__ADMIN_UI__PASSWORD` and an operator runs `make up-d`
- **THEN** `make up-d` exits non-zero, and the `pipeline` container has a non-zero exit code and the message that the shared-password stopgap was removed in its log
- **AND** the `admin-ui` container, started on its own without its dependencies, has a non-zero exit code and the same message in its log

#### Scenario: Keycloak secret never passed

- **WHEN** the shell running `make up-d` exports `OPENCG__KEYCLOAK__ADMIN_PASSWORD`
- **THEN** none of the `pipeline`, `ingestion`, `mcp-server` and `admin-ui` containers' environments contains it

### Requirement: Static check runs offline in CI

The repository SHALL provide `make check-service-env`, part of `make ci-static` and CI's `static` job. It SHALL run without Docker or a running stack, and MUST NOT read `.env` or `.env.keycloak`.

#### Scenario: Repository passes

- **WHEN** `make check-service-env` runs on a clean checkout
- **THEN** it exits 0

### Requirement: Static check compares each service's settings with its code

`make check-service-env` SHALL derive the settings each openCG service reads from its source code. It SHALL exit non-zero, naming the file, the service and the setting, when the service's `environment:` in any compose file has a key the service doesn't read or a name from `.env.keycloak.example`, or when the base compose file doesn't give it an `OPENCG__*` or `OTEL_*` setting it reads, other than the names assigned in `.env.keycloak.example`.

#### Scenario: A setting given to a service that doesn't read it

- **WHEN** `OPENCG__PROVIDERS__CHAT__API_KEY` is added to the `mcp-server` service's `environment:`
- **THEN** the check exits non-zero naming `mcp-server` and `OPENCG__PROVIDERS__CHAT__API_KEY`

#### Scenario: A setting the code reads but compose doesn't give

- **WHEN** the admin UI's code starts reading `OPENCG__ADMIN_UI__NEW_SETTING` and the compose file is unchanged
- **THEN** the check exits non-zero naming `admin-ui` and `OPENCG__ADMIN_UI__NEW_SETTING`

#### Scenario: A configuration section a Python service reads

- **WHEN** the ingestion code reads `cfg.providers.chat` and the `ingestion` service's `environment:` lacks `OPENCG__PROVIDERS__CHAT__MODEL`
- **THEN** the check exits non-zero naming `ingestion` and `OPENCG__PROVIDERS__CHAT__MODEL`

#### Scenario: Keycloak secret given to a service

- **WHEN** `OPENCG__KEYCLOAK__ADMIN_PASSWORD` is added to the `ingestion` service's `environment:`
- **THEN** the check exits non-zero naming `ingestion` and `OPENCG__KEYCLOAK__ADMIN_PASSWORD`

### Requirement: Every env template line reaches a reader

`make check-service-env` SHALL exit non-zero when a name `.env.example` assigns, in an active or a commented-out line, is not a key in any service's `environment:`, is not substituted in any compose file, and is not read by a host-side tool the check lists.

#### Scenario: Template line that reaches nothing

- **WHEN** `.env.example` gains `# OPENCG__UNUSED__SETTING=x` and nothing reads or substitutes it
- **THEN** the check exits non-zero naming `.env.example` and `OPENCG__UNUSED__SETTING`

#### Scenario: Host-side setting

- **WHEN** `.env.example` assigns `SMOKE_CHAT_MODE`, which no service receives and `tests/smoke/run.sh` reads
- **THEN** the check passes that line

### Requirement: Python configuration visible to the check

`make check-service-env` SHALL exit non-zero when a module a Python service loads holds its `opencg.yaml` configuration in a variable not named `cfg`, or reads a configuration path that the configuration model doesn't define and the check doesn't list.

#### Scenario: Configuration under another name

- **WHEN** a pipeline module assigns `load_config()` to a variable named `settings`
- **THEN** the check exits non-zero naming the module and asking for the name `cfg`

#### Scenario: Unknown configuration path

- **WHEN** an ingestion module reads `cfg.providers.rerank`, which the configuration model doesn't define
- **THEN** the check exits non-zero naming the module and `providers.rerank`

### Requirement: Smoke checks every container's environment against the compose file

Smoke SHALL, in both test auth modes, compare the container environment of each running service in the compose configuration it ran under with that configuration. It SHALL fail when a container holds a variable name, other than `HOSTNAME`, that its image doesn't set and its compose `environment:` doesn't give a value, or when its compose `environment:` gives a value for a name the container lacks. It MUST read names only and MUST NOT print any value.

#### Scenario: Smoke passes on a stack started by the tooling

- **WHEN** `make smoke` runs, in `oidc` or `none` mode, on a stack started by `make up-d`
- **THEN** the container environment check passes for every running service and prints no value

#### Scenario: Docker's host name is not a leak

- **WHEN** a running container's recorded environment holds `HOSTNAME` and its image doesn't set it
- **THEN** the container environment check passes for that container

#### Scenario: Smoke catches an extra variable

- **WHEN** a container of the `pipeline` service holds a variable its compose `environment:` and its image don't set
- **THEN** smoke fails naming `pipeline` and the variable, without its value

#### Scenario: Smoke catches a variable that is no longer set

- **WHEN** `.env` no longer sets `OPENCG__OLLAMA__API_KEY` and a running `pipeline` container still holds it from before
- **THEN** smoke fails naming `pipeline` and `OPENCG__OLLAMA__API_KEY`

#### Scenario: Smoke skips an orphan container

- **WHEN** a Grafana container from an earlier `make up-obs` is running and smoke runs without the observability overlay
- **THEN** the container environment check doesn't judge the `grafana` container

#### Scenario: Smoke catches a stale container

- **WHEN** the compose configuration gives `admin-ui` a value for `OPENCG__VALKEY__URL` and the running `admin-ui` container lacks it
- **THEN** smoke fails naming `admin-ui` and `OPENCG__VALKEY__URL`

### Requirement: Smoke's container check never passes on nothing

The container environment check SHALL fail when it can't list the running services or read the compose configuration, or when the services it judges don't include `pipeline`, `ingestion`, `mcp-server` and `admin-ui`.

#### Scenario: openCG service not running

- **WHEN** smoke's container environment check runs while the `mcp-server` service isn't running
- **THEN** it fails naming `mcp-server`
