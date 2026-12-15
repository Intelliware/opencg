# deployment Specification

## Purpose
Run openCG the way it must run in production, locally and on Kubernetes: a production-shaped Compose profile with every production guard forced on, opt-in hot reload for the `dev` profile, a Helm chart whose rendered settings are checked against the same production contract, and the static and live checks that keep them honest.

## Requirements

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

### Requirement: Helm chart for Kubernetes

The repository SHALL provide a Helm chart at `deploy/helm/opencg/` that runs the pipeline, ingestion, the MCP server, the admin UI and OPA. It MUST NOT deploy Postgres, Qdrant, Valkey, Ollama, an OTel collector, an identity provider, Prometheus, Tempo or Grafana.

#### Scenario: Only openCG workloads and OPA are rendered

- **WHEN** the chart is rendered with `ci/minimal-values.yaml`
- **THEN** the output has Deployments for exactly the pipeline, ingestion, MCP server, admin UI and OPA, and no StatefulSet or workload for any other service

### Requirement: External dependencies are required

The chart MUST fail to render, naming the missing value, unless values give the image registry, the OIDC issuer, the MCP server and admin UI public URLs, the embedding endpoint, and Secret references for the Postgres, Qdrant and Valkey URLs and the admin UI client secret.

#### Scenario: Missing issuer

- **WHEN** a values file omits `oidc.issuer` and the chart is rendered
- **THEN** rendering fails and the error names `oidc.issuer`

#### Scenario: Missing image registry

- **WHEN** a values file omits `global.imageRegistry`
- **THEN** rendering fails and the error names `global.imageRegistry`

### Requirement: Chart forces production and OIDC

Every openCG container the chart renders MUST have `OPENCG__ENVIRONMENT=production` and `OPENCG__AUTH__MODE=oidc` as literal values, and MUST NOT have `OPENCG__AUTH__API_KEYS_FILE`, `OPENCG__MCP__HTTP_TOKEN`, a removed stopgap setting, an `OPENCG__IDENTITY__*` setting or a `KC_*` or `KEYCLOAK_*` setting; the chart omits these names rather than setting them empty. No value SHALL change this.

#### Scenario: Values cannot select another environment

- **WHEN** a values file sets `settings.pipeline.OPENCG__ENVIRONMENT: dev`
- **THEN** rendering fails and names `OPENCG__ENVIRONMENT` as a forced setting

#### Scenario: API keys cannot be configured

- **WHEN** a values file sets `settings.mcpServer.OPENCG__AUTH__API_KEYS_FILE`
- **THEN** rendering fails and names the setting

### Requirement: Chart settings are checked at render time

The values schema MUST reject unknown keys. A `settings` entry MUST fail rendering, naming the key, if it does not start with `OPENCG__`, is not read by its target service, is set by a first-class value (issuer, public URLs, internal service URLs, OIDC client ID, embedding endpoint), looks like a secret (`PASSWORD`, `SECRET`, `TOKEN`, `API_KEY`, or the Postgres, Qdrant or Valkey URL), or has a value starting `dev-only-`.

#### Scenario: Plain-text secret refused

- **WHEN** a values file sets `settings.ingestion.OPENCG__PROVIDERS__CHAT__API_KEY` to any value
- **THEN** rendering fails, names the setting and says to use `extraction.apiKeySecret`, and does not print the value

#### Scenario: Managed setting cannot be overridden

- **WHEN** a values file sets `settings.pipeline.OPENCG__QDRANT__URL` or `settings.mcpServer.OPENCG__AUTH__OIDC__ISSUER`
- **THEN** rendering fails, names the setting and the value that manages it, and does not print the value

#### Scenario: Unknown key refused

- **WHEN** a values file sets a top-level key the schema does not define
- **THEN** rendering fails with a schema error naming the key

### Requirement: Secrets only by reference

The chart MUST NOT render a Kubernetes `Secret` object, and its values schema MUST have no field that holds a secret value. Every secret a container needs SHALL come from a `secretKeyRef` to an operator-provided Secret named by `existingSecret` and `key`, with `optional: false`.

#### Scenario: No Secret in the output

- **WHEN** the chart is rendered with any committed example values file
- **THEN** the output contains no object of kind `Secret`

#### Scenario: Postgres URL comes from a Secret

- **WHEN** the chart is rendered with `postgres.urlSecret` set to Secret `opencg-db`, key `url`
- **THEN** the pipeline, ingestion and schema Job containers get `OPENCG__POSTGRES__URL` from a `secretKeyRef` to `opencg-db`/`url`, and no container has it as a literal

### Requirement: Public URLs use TLS

`oidc.issuer`, `mcpServer.publicUrl` and `adminUi.publicUrl` MUST be `https` URLs. When `ingress.enabled` is true, the Ingress MUST have TLS with `ingress.tls.secretName`. The chart MUST NOT render a Service of type `LoadBalancer` or `NodePort`.

#### Scenario: Plain HTTP issuer refused

- **WHEN** a values file sets `oidc.issuer: http://idp.example.com/realms/opencg`
- **THEN** rendering fails and names `oidc.issuer`

#### Scenario: Ingress without TLS refused

- **WHEN** a values file sets `ingress.enabled: true` without `ingress.tls.secretName`
- **THEN** rendering fails and names `ingress.tls.secretName`

### Requirement: Internal services are not exposed

The pipeline, ingestion and OPA Services MUST be `ClusterIP` and never in the Ingress. With `networkPolicy.enabled` (the default), each MUST accept traffic only from the release's own pods that call it. The MCP server's policy MUST always admit the release's `helm test` Pod, even when `networkPolicy.ingressFrom` is set.

#### Scenario: OPA reachable only from pipeline and ingestion

- **WHEN** the chart is rendered with default network policy settings
- **THEN** the OPA NetworkPolicy admits ingress only from pods labelled as this release's pipeline or ingestion

#### Scenario: Narrowed MCP policy still admits the test

- **WHEN** the chart is rendered with `networkPolicy.ingressFrom` set to one namespace selector
- **THEN** the MCP server NetworkPolicy admits that selector and the release's `helm test` Pod, and nothing else

### Requirement: Observability is optional and off by default

By default, the pipeline, ingestion and MCP server containers MUST get `OTEL_EXPORTER_OTLP_ENDPOINT=none`, the admin UI container MUST NOT get it, and no pod SHALL carry Prometheus scrape annotations. `telemetry.otlpEndpoint` and `metrics.scrapeAnnotations` SHALL turn each on.

#### Scenario: Defaults export nothing

- **WHEN** the chart is rendered with `ci/minimal-values.yaml`
- **THEN** the pipeline, ingestion and MCP server containers have `OTEL_EXPORTER_OTLP_ENDPOINT=none`, the admin UI container does not have it, and no pod has a `prometheus.io/scrape` annotation

### Requirement: Hardened pods

Every pod the chart renders MUST run as non-root with `allowPrivilegeEscalation: false`, all capabilities dropped, `RuntimeDefault` seccomp, `readOnlyRootFilesystem: true` with `emptyDir` volumes for writable paths, no automounted service account token, resource requests and limits, and liveness and readiness probes for long-running containers. OPA's probes MUST use `/health`, and ingestion's readiness MUST NOT use `/readyz`.

#### Scenario: Hardening present in every pod

- **WHEN** `make check-chart` inspects the rendered output
- **THEN** it fails, naming the workload, if any pod lacks one of these fields

#### Scenario: OPA probed on its allowed path

- **WHEN** the chart is rendered with `ci/minimal-values.yaml`
- **THEN** the OPA container's liveness and readiness probes use `GET /health`

### Requirement: Ingestion runs as one replica

The ingestion Deployment MUST have exactly one replica and the `Recreate` strategy. The pipeline, MCP server and admin UI SHALL take a `replicas` value and get a PodDisruptionBudget when it is above one.

#### Scenario: Ingestion replicas cannot be raised

- **WHEN** a values file sets `ingestion.replicas: 2`
- **THEN** rendering fails with a schema error

### Requirement: Schema Job applies init files once

A pre-install and pre-upgrade hook Job SHALL apply each `infra/postgres/init/*.sql` file from the openCG Postgres image not yet recorded in `opencg_meta.schema_files`, in name order, each in one transaction, under an advisory lock, and record its checksum. It MUST skip `*.sh` files and MUST fail, naming the file, if a recorded file's checksum changed.

#### Scenario: Upgrade applies only new files

- **WHEN** the database records every init file up to `080_retrieval_fts.sql` and the Job runs with an image that adds `090_grants.sql`
- **THEN** the Job applies only `090_grants.sql` and records it

#### Scenario: Edited init file stops the upgrade

- **WHEN** a recorded init file's content differs from its recorded checksum
- **THEN** the Job fails naming the file, and the release does not roll out

### Requirement: Registration test for the identity provider

The chart SHALL include a `helm test` Pod that fails if the issuer's discovery document is unreachable or names another issuer, if an anonymous dynamic client registration succeeds, or if the MCP server's protected-resource metadata lists any authorization server other than the issuer. It MUST delete any client it creates and never print a token.

#### Scenario: Open registration fails the test

- **WHEN** `helm test` runs against an issuer that accepts an anonymous registration
- **THEN** the test deletes the client it created, reports the registration endpoint and status code, and fails

#### Scenario: Locked-down issuer passes

- **WHEN** `helm test` runs against an issuer that refuses anonymous registration
- **THEN** the registration step passes

### Requirement: Preflight kubernetes target

`scripts/check-production-env.py` SHALL take `--target local|kubernetes` (default `local`, unchanged) and `--service <name>`, which replaces the app file's required secrets with that service's own; no Keycloak file is passed. The `kubernetes` target MUST allow a non-loopback bind address, require `https` for the issuer and every `*__PUBLIC_URL`, and accept a `<secret:NAME/KEY>` marker as a set secret. All other rules, including the Keycloak-only refusal, stay the same.

#### Scenario: Kubernetes bind address allowed

- **WHEN** an env file with `OPENCG__BIND_ADDRESS=0.0.0.0` and `https` URLs is checked with `--target kubernetes`
- **THEN** the check reports no bind-address violation

#### Scenario: HTTP public URL refused

- **WHEN** an env file with `OPENCG__MCP__PUBLIC_URL=http://mcp.example.com` is checked with `--target kubernetes`
- **THEN** the check names `OPENCG__MCP__PUBLIC_URL` and exits non-zero

#### Scenario: Per-service required secrets

- **WHEN** an MCP server env file with no Postgres, Qdrant or Valkey URL is checked with `--target kubernetes --service mcp-server`
- **THEN** the check reports no missing-secret violation, while the same file checked with `--service pipeline` names `OPENCG__POSTGRES__URL`

#### Scenario: Keycloak-only variable refused per service

- **WHEN** an admin UI env file that sets `OPENCG__KEYCLOAK__ADMIN_PASSWORD` is checked with `--target kubernetes --service admin-ui`
- **THEN** the check names the setting without printing its value and exits non-zero, and reports no missing Keycloak secret

### Requirement: Offline chart checks in CI

`make check-chart` SHALL run without a cluster, using pinned Helm and kubeconform images: `helm lint --strict`, `helm template` of each example values file validated by kubeconform in strict mode against two Kubernetes versions, the preflight's `kubernetes` target on each of the pipeline, ingestion, MCP server and admin UI with its `--service`, and each bad fixture failing with its expected message. It MUST run in `make ci-static` and CI's `static` job.

#### Scenario: Bad fixture that renders fails the check

- **WHEN** a template change lets `scripts/tests/chart-fixtures/bad-plaintext-secret.yaml` render
- **THEN** `make check-chart` fails and names the fixture

### Requirement: Chart env follows compose

`make check-chart` MUST fail, naming the service and setting, if a pipeline, ingestion, MCP server or admin UI container gets an env name that service's compose `environment:` list lacks, if the schema Job gets any env name but `OPENCG__POSTGRES__URL`, if OPA gets any `OPENCG__*` name, or if the chart's synced OPA policies, OPA data or env allow-list differ from their sources.

#### Scenario: Stale OPA policy copy

- **WHEN** a policy in `infra/opa/policies/` changes and `make chart-sync` has not been run
- **THEN** `make check-chart` fails and names the stale file

### Requirement: Chart package artifact

`make chart-package` SHALL write a versioned chart archive to `dist/`, and CI SHALL upload it as a build artifact on `main`. This change MUST NOT push images or the chart to any registry.

#### Scenario: Package built

- **WHEN** `make chart-package` runs
- **THEN** `dist/opencg-<version>.tgz` exists and `helm lint` passes on it
