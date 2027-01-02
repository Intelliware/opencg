## 0. Preconditions

- [x] 0.1 (built on the PR #76 branch; confirm merged before this PR merges) Confirm `add-local-prod-profile` has shipped (and with it PR #41 `isolate-service-env` and PR #28 `restrict-dynamic-client-registration`); rebase onto `main`. Do not start otherwise. (Done: `add-local-prod-profile` (#76), `isolate-service-env` (#41) and `restrict-dynamic-client-registration` (#28) are merged into `development`, and `add-local-prod-profile` is archived in the same pull request as this change.)
- [x] 0.2 Pin exact, at-least-two-weeks-old tags for the Helm, kubeconform, kubeconform-schema and `curl` images; record them in design.md D11. Confirm the two Kubernetes versions kubeconform will check.
- [x] 0.3 Confirm each image's non-root UID and writable paths (`/tmp`, uv cache, Next.js cache) from the Dockerfiles; record them in design.md D10.

## 1. Preflight `kubernetes` target (`scripts/`)

- [x] 1.1 `scripts/check-production-env.py`: add `--target local|kubernetes` (default `local`) and `--service` (per-service required secrets that replace the app-file list from `add-local-prod-profile`; no Keycloak file; Keycloak-only refusal unchanged); the three rule differences in design D7; one line per violation, never a value.
- [x] 1.2 `scripts/tests/test_check_production_env.py`: cases for bind address, `http` issuer and public URLs, the `<secret:NAME/KEY>` marker, `--service` required secrets per service, a Keycloak-only variable refused under `--service admin-ui` with no Keycloak file, and the `local` target unchanged.

## 2. Chart skeleton and sync

- [x] 2.1 `deploy/helm/opencg/Chart.yaml` (`apiVersion: v2`, chart version `0.1.0`, `appVersion` from the repo version), `.helmignore`, `README.md` linking to `docs/KUBERNETES.md`.
- [x] 2.2 `values.yaml` and `values.schema.json` (`additionalProperties: false` throughout; `https` patterns; `{existingSecret, key}` objects; `ingestion.replicas` const 1; no secret-valued field).
- [x] 2.3 `scripts/sync-chart-files.py` and `make chart-sync` (`--check` mode): copy `infra/opa/policies` and `infra/opa/data` to `files/opa/`, write `files/env-allow.yaml` from the rendered compose `environment:` lists (design D6, D12). Commit the generated files.
- [x] 2.4 (rendered and checked by `make check-chart`, 2026-12-13) `templates/_helpers.tpl`: names, labels, image reference (fails without `global.imageRegistry`), the forced env block, the `settings` validator (design D3), the secret-ref helper.

## 3. Workloads

- [x] 3.1 (rendered and checked by `make check-chart`, 2026-12-13) OPA Deployment, Service and policy/data ConfigMaps (`opa.dataConfigMap` override), with the same `run --server` flags as compose; probes on `/health`.
- [x] 3.2 (rendered and checked by `make check-chart`, 2026-12-13) Pipeline and ingestion Deployments and ClusterIP Services: env from the helpers, secret refs (design D4), probes (pipeline readiness `/readyz`, ingestion readiness `/healthz`; design D10), `emptyDir` volumes, ingestion `Recreate` and multiprocess directory cleared at start.
- [x] 3.3 (rendered and checked by `make check-chart`, 2026-12-13) MCP server and admin UI Deployments and Services; public URLs, admin UI OIDC client and Valkey Secret refs.
- [x] 3.4 (rendered and checked by `make check-chart`, 2026-12-13) ServiceAccounts, pod and container security contexts (design D10), PodDisruptionBudgets when `replicas > 1`.
- [x] 3.5 (rendered and checked by `make check-chart`, 2026-12-13) NetworkPolicies (design D10; the MCP policy always admits the release's `helm test` Pod) and the optional Ingress with required TLS (design D5).
- [x] 3.6 (rendered and checked by `make check-chart`, 2026-12-13) Telemetry: `OTEL_EXPORTER_OTLP_ENDPOINT=none` on pipeline, ingestion and MCP server only, unless `telemetry.otlpEndpoint`; scrape annotations only with `metrics.scrapeAnnotations`.

## 4. Schema Job and registration test

- [x] 4.1 (rendered and checked by `make check-chart`, 2026-12-13) `templates/schema-job.yaml` and its script ConfigMap: hook annotations, advisory lock, `opencg_meta.schema_files`, apply-once with checksum check, skip `*.sh` (design D8); `schema.enabled` toggle.
- [x] 4.2 (rendered and checked by `make check-chart`, 2026-12-13) `templates/tests/registration-test.yaml`: discovery, anonymous registration refused (delete any client created), MCP protected-resource metadata (design D9); names and status codes only.
- [x] 4.3 Unit-test the schema script's decision logic and the test script's output with stubs in `scripts/tests/` (no database, no network).

## 5. Offline checks and CI

- [x] 5.1 (rendered and checked by `make check-chart`, 2026-12-13) `deploy/helm/opencg/ci/minimal-values.yaml` and `ci/full-values.yaml` (Ingress, OTLP, scrape annotations, replicas 2), with placeholder hosts and Secret names only.
- [x] 5.2 `scripts/render-chart-env.py`: rendered manifests to one env file per app service (pipeline, ingestion, MCP server, admin UI), `secretKeyRef` as `<secret:NAME/KEY>` (design D7).
- [x] 5.3 (rendered and checked by `make check-chart`, 2026-12-13) `scripts/check-chart.py`: no `Secret`, forced env (environment and auth mode in all four app containers; `OPENCG__AUTH__API_KEYS_FILE` and `OPENCG__MCP__HTTP_TOKEN` absent from every container, admin UI included), env names vs compose for the four app services, schema Job gets only `OPENCG__POSTGRES__URL`, OPA gets no `OPENCG__*`, managed-name list complete, hardening fields (including `readOnlyRootFilesystem`), Service types, preflight per app service with `--service`, bad fixtures fail with their expected message (design D11).
- [x] 5.4 (rendered and checked by `make check-chart`, 2026-12-13) `scripts/tests/chart-fixtures/bad-*.yaml`: one per forbidden case in the spec (plain-text secret, forced setting, API keys file, `http` issuer, Ingress without TLS, missing registry, missing issuer, unknown key, `dev-only-` value, ingestion replicas 2, a managed setting such as `OPENCG__QDRANT__URL` or `OPENCG__OPA__URL` in `settings`); `scripts/tests/test_check_chart.py` on canned manifests.
- [x] 5.5 `Makefile`: `check-chart` (in `ci-static`), `chart-sync`, `chart-package` (into `dist/`); `.PHONY` and `help`; `.gitignore` `dist/`.
- [x] 5.6 `.github/workflows/ci.yml`: `make check-chart` in `static`; `make chart-package` and artifact upload on `main`.

## 6. Docs

- [x] 6.1 `docs/KUBERNETES.md` (read `docs/STYLE.md` first): prerequisites (Kubernetes and Helm versions, Postgres extensions and grants, AGE availability on managed Postgres), building and pushing the images, creating the Secrets with placeholders, values, install, `helm test`, upgrade and schema files, Secret rotation, turning off anonymous registration per IdP, what the chart does not do.
- [x] 6.2 README Documentation table row; a pointer from `docs/OPERATIONS.md` "Connecting your own IdP"; `CHANGELOG.md`.
- [x] 6.3 The four agent guides' "Where stuff lives" (`deploy/helm/opencg/`) and the OPA gotcha (`make chart-sync` after `make opa-revision`); `make check-agent-guides`, `make check-docs`.

## 7. Verification

- [x] 7.1 (owner, needs Docker for Helm and kubeconform: `make ci-static`; offline pieces already run) `make ci-static` green, including `check-chart`, and the new unit tests. (Covered by CI run 49646261738 on `development` at `1956ec0d` (2026-12-15), which includes this change: `static` (`make ci-static`), `stack` (`make smoke`, `make e2e` and `make demo-smoke`, `oidc` mode), `observability` (`make smoke-obs`) and `observability-negative` (`make smoke-obs-negative`) all passed.)
- [ ] 7.2 (owner: needs `kind` and `helm`; sequence in the PR body: `kind create cluster --name opencg-chart`, `kind load docker-image <registry>/opencg/<service>:<tag>` for the five images, create the Secrets, `helm install opencg deploy/helm/opencg -n opencg -f <kind-values>.yaml`, `helm test opencg -n opencg`) By hand on a throwaway kind cluster (never the shared compose stack): load locally built images, run Postgres-with-AGE, Qdrant, Valkey, Ollama and Keycloak as plain test pods, create the Secrets, `helm install` with a kind values file kept out of the repo, then `helm test`. Confirm every pod is ready with read-only root filesystems, a retrieve through the MCP server succeeds with a confidential client, and the registration test fails against Keycloak with anonymous registration allowed and passes with it refused. Record results (no values) in the PR.
- [ ] 7.3 (owner: `helm upgrade opencg deploy/helm/opencg -n opencg -f <kind-values>.yaml`, then `kind delete cluster --name opencg-chart`) `helm upgrade` on the same cluster with an extra no-op init file: the Job applies only that file. Delete the kind cluster.
- [x] 7.4 `make smoke` and `make e2e` on the compose stack stay green (nothing in compose changed). (Covered by CI run 49646261738 on `development` at `1956ec0d` (2026-12-15), which includes this change: `static` (`make ci-static`), `stack` (`make smoke`, `make e2e` and `make demo-smoke`, `oidc` mode), `observability` (`make smoke-obs`) and `observability-negative` (`make smoke-obs-negative`) all passed.)

## 8. Ship

- [x] 8.1 `openspec validate add-helm-chart --strict`; commit, push, PR.
- [x] 8.2 On merge: `openspec archive add-helm-chart`, delete its `ROADMAP.md` item, keep `publish-helm-chart`. (Done: archived on 2026-12-15.)

## Disposition at archive (2026-12-15)

| Task | Disposition |
|---|---|
| 0.1 `add-local-prod-profile` shipped | `add-local-prod-profile` (#76), `isolate-service-env` (#41) and `restrict-dynamic-client-registration` (#28) are merged into `development`, and `add-local-prod-profile` is archived in the same pull request as this change |
| 7.1 `make ci-static` with `check-chart` | Covered by CI run 49646261738 |
| 7.2 `helm install` and `helm test` on kind | Carried to roadmap `run-live-stack-checks` |
| 7.3 `helm upgrade` applies only the new init file | Carried to roadmap `run-live-stack-checks` |
| 7.4 Compose smoke and e2e | Covered by CI run 49646261738 |
| 8.2 Archive (keep `publish-helm-chart`) | Done |
