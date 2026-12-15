# add-helm-chart

Roadmap item: [`add-helm-chart`](../../../ROADMAP.md#add-helm-chart)

Status: approved for implementation under the owner's instruction to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-helm-chart` (Next band, size L; source: auto-ontology evaluation, 2026-11-27). openCG runs only under Docker Compose. Banks and other enterprises that trial it run their services on Kubernetes, with their own managed Postgres, Qdrant, Valkey and identity provider, and they will not adopt a stack they have to translate from a compose file by hand. A hand translation also loses the guards: `local-prod` (from `add-local-prod-profile`) proves the services run safely together in production mode, but nothing carries that shape to Kubernetes.

The item is L. This change is its **first slice**: a chart you can install from the repository, checked offline in CI. Publishing the openCG images and the chart to a registry moves to a new roadmap item, `publish-helm-chart` (design D1). This change does not add a benchmark row; the benchmark runs in `dev` and is unaffected.

## What Changes

- **A Helm chart at `deploy/helm/opencg/`** that runs the pipeline, ingestion, the MCP server, the admin UI and OPA, plus a schema Job, against services you already run:
  - **External, required:** Postgres 16 with Apache AGE, `pg_trgm`, `unaccent` and `uuid-ossp`; Qdrant; Valkey; an Ollama-compatible embedding endpoint; and an OpenID Connect issuer. The chart deploys none of them, and it deploys no identity provider.
  - **In the chart:** OPA, with the repository's policies and data, reachable only from openCG pods.
  - **Optional, off by default:** an Ingress for the admin UI and the MCP server, which requires TLS; an OTLP endpoint for traces; Prometheus scrape annotations. Prometheus, Tempo and Grafana are never part of the chart.
- **Fail-safe settings the values cannot change.** Every openCG container gets `OPENCG__ENVIRONMENT=production` and `OPENCG__AUTH__MODE=oidc` as literals, and never an API-keys file, a legacy MCP bearer, a removed stopgap setting or a `dev-only-*` value. The issuer and every public URL must be `https`. Rendering fails, naming the setting, when a values file tries to set one of these or puts a secret in plain text.
- **Secrets only by reference.** Database and cache URLs, client secrets and provider API keys come from Kubernetes Secrets that you create, or that an external secret operator creates, named in values as `existingSecret` and key. The chart creates no Secret and its values schema has no field that holds a secret value.
- **No anonymous client registration.** The MCP server only advertises your issuer. A `helm test` hook, run by hand after install, reads the issuer's discovery document and fails if it accepts an anonymous dynamic client registration (and deletes any client it manages to create).
- **A schema Job** (Helm pre-install and pre-upgrade hook) that applies `infra/postgres/init/` from the openCG Postgres image to the external database, in order, recording each applied file so upgrades apply only new ones.
- **Hardened pods:** non-root, no privilege escalation, all capabilities dropped, `RuntimeDefault` seccomp, read-only root filesystems with `emptyDir` scratch space, resource requests and limits, liveness and readiness probes, and NetworkPolicies on by default.
- **Offline CI checks, `make check-chart`,** in `make ci-static` and CI's `static` job, using pinned Helm and kubeconform container images and no cluster: `helm lint`, `helm template` with the committed example values, kubeconform in strict mode against two Kubernetes versions, the env names each app service's container gets (pipeline, ingestion, MCP server, admin UI) checked against that service's compose `environment:` list, the schema Job and OPA checked to get only the database URL and no openCG settings respectively, and `scripts/check-production-env.py --target kubernetes --service <name>` run on each app service's rendered settings. Negative fixtures prove that each forbidden values file fails to render.
- **`scripts/check-production-env.py` gains a `--target kubernetes` mode:** it allows a non-loopback bind address (pods must listen on all interfaces) but requires `https` issuer and public URLs, and accepts a secret given by reference. A `--service` option replaces the app file's required-secrets list with the secrets that service reads; no Keycloak file is passed, since the chart uses an external IdP, and the refusal of Keycloak-only variables still applies to every file. The default `local` target, with no `--service`, keeps the per-file lists unchanged.
- **`make chart-package`** writes a versioned chart archive to `dist/`, which CI uploads as a build artifact. Nothing is pushed to a registry.
- **Docs:** a new `docs/KUBERNETES.md` (prerequisites, Secrets, values, install, upgrade, `helm test`, what the chart does not do), a row in the README's Documentation table, a short chart `README.md` that links to it, `CHANGELOG.md`, and "Where stuff lives" in the four agent guides.

## Capabilities

### New Capabilities

None. `deployment` is created by `add-local-prod-profile`, which this change depends on.

### Modified Capabilities

- `deployment`: adds the Kubernetes chart, its forced settings, secret handling, external dependencies, schema Job, registration test, offline CI checks and the preflight's `kubernetes` target. The `local-prod` requirements are unchanged.

## Impact

- **New files:** `deploy/helm/opencg/` (`Chart.yaml`, `values.yaml`, `values.schema.json`, `templates/`, `ci/` example values, `README.md`), `scripts/check-chart.py`, `scripts/render-chart-env.py`, `scripts/sync-chart-files.py`, chart fixtures and tests in `scripts/tests/`, `docs/KUBERNETES.md`.
- **Changed files:** `scripts/check-production-env.py` (the `--target` option), `Makefile` (`check-chart` in `ci-static`, `chart-package`, `chart-sync`), `.github/workflows/ci.yml` (one `static` step and the artifact upload), `.gitignore` (`dist/` only; the chart's synced `files/` are committed, design D12), `README.md`, `CHANGELOG.md`, the four agent guides.
- **No change** to service code, the compose files, OPA policies, the Keycloak realm or the `dev` and `local-prod` behaviour.
- **Roadmap:** the item goes to `proposed`, and its Scope narrows to this slice. A new Next item, `publish-helm-chart`, takes image and chart publishing (design D1).
- **Neighbouring items and PRs:**
  - `add-local-prod-profile` (proposal, base of this branch): provides `deployment` and `scripts/check-production-env.py`. This change builds after it ships.
  - `isolate-service-env` (PR #41) and `restrict-dynamic-client-registration` (PR #28): reached through `add-local-prod-profile`. The chart reuses #41's per-service `environment:` lists as the source of truth for which settings each container may get.
  - `add-log-aggregation` (PR #54), `add-alerting`, `add-observability-negative-checks`: untouched; the chart only offers an OTLP endpoint and scrape annotations, both off by default.
  - `add-connector-framework` (PR #46) and later connectors: they add settings to ingestion; the env-name check makes the chart's ingestion settings follow compose.
