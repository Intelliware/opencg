# Design: add-helm-chart

## Context

openCG ships as a compose stack: four openCG services (pipeline, ingestion, MCP server, admin UI), OPA, an OTel collector, and the data stores and model server they need (Postgres with Apache AGE, Qdrant, Valkey, Ollama), plus Keycloak under the `idp` profile. The change this branch is based on, `add-local-prod-profile`, adds a production-shaped local profile and a deployment-agnostic preflight, `scripts/check-production-env.py`, which it leaves for this item. It also leaves external identity providers to this item.

Facts that shape the chart:

- **Schema.** The database schema exists only as `infra/postgres/init/*.sql`, run by the Postgres image's `docker-entrypoint-initdb.d` on an empty volume. The files are not all idempotent (`010_extensions.sql` calls `create_graph`), and `015_keycloak_db.sh` creates the bundled Keycloak's database. The openCG Postgres image (`infra/postgres/Dockerfile`, from `apache/age`) contains the files and `psql`.
- **Settings.** After `isolate-service-env` (PR #41), each service's compose `environment:` list names exactly the settings its code reads, and `make check-service-env` enforces it.
- **Guards.** The services refuse API keys, Keycloak-only variables and `dev-only-*` values outside `dev` and `test`, and refuse `none` mode on a non-loopback bind. They accept a non-loopback bind in `oidc` mode.
- **Registration.** The MCP server's protected-resource metadata lists only the issuer (`services/mcp-server/src/http-app.ts`); it never proxies client registration. Whether anonymous registration is possible is the identity provider's setting.
- **Telemetry.** The Python services disable OTLP export when `OTEL_EXPORTER_OTLP_ENDPOINT` is `none` or empty (`packages/shared-py/src/opencg_shared/otel.py`).
- **Images.** No openCG image is published anywhere. CI builds them only to run the stack.

## Goals and non-goals

Goals: a chart that installs openCG on Kubernetes against external Postgres, Qdrant, Valkey, an embedding endpoint and an OIDC issuer; that cannot be configured into an unsafe state; whose rendered output CI checks with no cluster; and that reuses the local-prod preflight.

Non-goals for this slice: publishing images or the chart (D1); running any data store, Ollama, an OTel collector or an identity provider in the chart; Prometheus, Tempo or Grafana; autoscaling; multi-tenant installs in one release; a live-cluster CI job; operators or CRDs of any kind.

## Decisions

### D1. First slice: install from the repository; publishing is a separate item

The roadmap Scope ends "published from CI". Publishing well means pushing five images and the chart to a registry on a release tag, with provenance and signatures, a versioning policy shared by the chart and the images, and a decision about which registry and which namespace the project owns. Each of those is an owner decision and a public, hard-to-reverse act. The chart itself is already L. So this change ships the chart, its checks and a chart archive uploaded as a CI build artifact, and the roadmap gains `publish-helm-chart` (Next, depends on `add-helm-chart`) for registry publishing. This change narrows `add-helm-chart`'s Scope to match.

Until then, operators build the images with the existing Dockerfiles and push them to their own registry. The chart therefore has no default image registry: `global.imageRegistry` is required, and rendering fails without it (D3). `publish-helm-chart` will give it a default.

*Alternatives:* publish to GHCR now (an outward-facing act the owner has not chosen, and it doubles the change); give the chart a default registry that does not exist yet (pods would fail with `ImagePullBackOff` instead of a clear render error).

### D2. External data stores, embeddings and identity; OPA in the chart

The chart deploys only openCG's own workloads and OPA. Postgres, Qdrant, Valkey, the embedding endpoint and the OIDC issuer are external and required. Enterprises run these as managed services with their own backup, high availability and patching, and a chart that bundled them would either duplicate mature charts badly or invite a production install on an unbacked-up in-cluster database.

OPA is different: it holds openCG's policy, not data, and the services call it on every request. It runs as a Deployment and ClusterIP Service in the release, with the repository's `infra/opa/policies` and `infra/opa/data` in ConfigMaps, and a NetworkPolicy that admits only the release's pipeline and ingestion pods. `opa.dataConfigMap` lets an operator replace the bundled data with their own ConfigMap.

Ollama is external because the roadmap Scope does not list it and an in-cluster model server needs GPUs or a large node and a model pull at start. `embeddings.baseUrl` is required. Open question 2.

*Alternatives:* subchart dependencies on community Postgres, Qdrant and Valkey charts (pulls in their release cadence and defaults, and Postgres needs AGE, which those charts don't ship); OPA as a sidecar in each pod (more copies of the policy to keep in step, for no gain at this scale).

### D3. Forced settings are template literals, and forbidden values fail rendering

A shared helper writes the forced env block into every openCG container: `OPENCG__ENVIRONMENT=production`, `OPENCG__AUTH__MODE=oidc`, and `OPENCG__BIND_ADDRESS=0.0.0.0`. The pipeline, ingestion and MCP server containers also get `OTEL_EXPORTER_OTLP_ENDPOINT=none` unless `telemetry.otlpEndpoint` is set; those are the services whose code reads it (`otel.py`, `services/mcp-server/src/telemetry.ts`), and the admin UI does not, so it never gets it (D6). There is no value that changes them. Settings that must never be set (`OPENCG__AUTH__API_KEYS_FILE`, `OPENCG__MCP__HTTP_TOKEN`, `OPENCG__MCP__OAUTH_PASSWORD` and the other removed stopgaps, `OPENCG__ADMIN_UI__PASSWORD`, the caller-identity settings `OPENCG__IDENTITY__*`, and anything `KC_*` or `KEYCLOAK_*`) are simply never emitted. This matches `add-local-prod-profile` per service: there the overlay forces `OPENCG__ENVIRONMENT` and `OPENCG__AUTH__MODE` on all four app services, and empty `OPENCG__AUTH__API_KEYS_FILE` and `OPENCG__MCP__HTTP_TOKEN` on the pipeline, ingestion and MCP server only, because an env file could otherwise supply them. The chart has no env file, so leaving the two names out is the same as forcing them empty, and the admin UI, which doesn't read them, gets neither in either deployment. There is no Keycloak container in the chart, so nothing like local-prod's forced `OPENCG__ENVIRONMENT` on Keycloak applies; the external issuer is the operator's.

Two layers refuse bad values files, both at render time so `helm install`, `helm template` and CI all see the same error:

- **`values.schema.json`** with `additionalProperties: false` everywhere, so a misspelt or invented key fails; URL fields that must be `https` have a `pattern`; there is no field that can hold a secret.
- **`settings`** is the one free-form map, for the many non-secret tuning settings (retrieval, extraction, git allow-list). A template helper fails, naming the key, if a key is forced or forbidden above, is managed by a first-class value (`OPENCG__AUTH__OIDC__ISSUER`, `OPENCG__MCP__PUBLIC_URL`, `OPENCG__ADMIN_UI__PUBLIC_URL`, `OPENCG__ADMIN_UI__OIDC__CLIENT_ID`, `OPENCG__OPA__URL`, `OPENCG__PIPELINE__URL`, `OPENCG__INGESTION__URL`, `OPENCG__OLLAMA__BASE_URL`, `OTEL_EXPORTER_OTLP_ENDPOINT`, or any name the chart sets from a Secret in D4), so `settings` can never override a checked or secret-backed entry, does not start with `OPENCG__`, is not read by the target service (D6 checks this in CI against compose; at render time the helper keeps a small per-service allow-list generated by `make chart-sync`), or looks like a secret (`*PASSWORD*`, `*SECRET*`, `*TOKEN*`, `*API_KEY*`, `OPENCG__POSTGRES__URL`, `OPENCG__QDRANT__URL`, `OPENCG__VALKEY__URL`). The managed list lives in one helper next to the forced block, and `check-chart` fails if a name the templates set is missing from it. Any value starting `dev-only-` fails too.

`settings` is keyed by service (`settings.pipeline`, `settings.ingestion`, `settings.mcpServer`, `settings.adminUi`) so a setting reaches only the container that reads it, as in compose after PR #41.

*Alternatives:* an `extraEnv` list (no way to stop it overriding the forced block, since Kubernetes keeps the last duplicate); only a JSON schema (it can't express "no key matching `*SECRET*`" over a map clearly, and its errors don't name the rule).

### D4. Secrets only by reference

Every secret is a `secretKeyRef` to a Secret the chart does not create. Values name it with `{existingSecret, key}` pairs:

| Value | Env name | Containers |
|---|---|---|
| `postgres.urlSecret` | `OPENCG__POSTGRES__URL` | pipeline, ingestion, schema Job |
| `valkey.urlSecret` | `OPENCG__VALKEY__URL` | admin UI (the only service that reads it) |
| `qdrant.urlSecret` | `OPENCG__QDRANT__URL` | pipeline, ingestion |
| `adminUi.oidc.clientSecret` | `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` | admin UI |
| `embeddings.apiKeySecret` (optional) | `OPENCG__OLLAMA__API_KEY` | pipeline, ingestion |
| `extraction.apiKeySecret` (optional) | `OPENCG__PROVIDERS__CHAT__API_KEY` | ingestion |

URLs are secrets because they carry credentials. A Secret can be made by hand, by the External Secrets Operator, by Sealed Secrets or by a CSI driver; the chart doesn't care, and `docs/KUBERNETES.md` shows `kubectl create secret` with placeholders such as `<POSTGRES_URL>`. The chart creates no `Secret` object, which `make check-chart` asserts. Pods use `optional: false`, so a missing Secret stops the pod from starting rather than starting without it. Rotating a Secret needs a rollout; the docs say so (Open question 5).

*Alternative:* let the chart create Secrets from values (the common pattern, and exactly what puts secrets in values files and in Helm's release history).

### D5. TLS is required on every public URL; the chart adds an Ingress only on request

`oidc.issuer`, `mcpServer.publicUrl` and `adminUi.publicUrl` must be `https` (schema pattern, and the preflight's `kubernetes` target). The admin UI sets secure cookies in production, and tokens cross these URLs. `ingress.enabled` is false by default; when true, it creates one Ingress for the admin UI and the MCP server with `ingress.className`, hosts from the public URLs, and a required `ingress.tls.secretName`. Pipeline, ingestion and OPA are ClusterIP only and never exposed by the chart. Operators with a gateway or service mesh keep `ingress.enabled=false` and route to the two Services.

### D6. Settings each container gets follow compose

`scripts/check-chart.py` renders the chart, and for each of the four app services' Deployments (pipeline, ingestion, MCP server, admin UI) it compares the container's env names with the same service's `environment:` list in the rendered compose config (the source of truth after PR #41). Compose has no schema service and its `opa` and `postgres` services don't list openCG settings, so those two are checked separately: the schema Job container gets exactly `OPENCG__POSTGRES__URL`, and the OPA container gets no `OPENCG__*` name. A name the chart sets that compose doesn't list fails the check; so does a forbidden name (D3). A name compose lists that the chart leaves unset is fine (it falls back to the service's default). `make chart-sync` writes the per-service allow-list the render-time helper uses (D3) from the same compose lists into `deploy/helm/opencg/files/env-allow.yaml`, and `check-chart` fails if it is stale, like `check-agent-guides`.

### D7. The local-prod preflight gets a `kubernetes` target

`scripts/render-chart-env.py` turns each of the four app services' rendered containers into an env file: literal values as they are, a `secretKeyRef` as the marker `<secret:NAME/KEY>`. `check-chart` runs `scripts/check-production-env.py --target kubernetes --service <name>` on each file. `add-local-prod-profile` D6 lists required secrets per file: the app file needs `OPENCG__POSTGRES__PASSWORD` and `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET`, and the Keycloak file, checked only when passed, needs its database and admin passwords. No single pod holds the app file's whole set, and pods get connection URLs from Secrets rather than the compose Postgres password, so `--service` (pipeline, ingestion, mcp-server, admin-ui) replaces the app-file list with that service's own (pipeline and ingestion: Postgres and Qdrant URLs; admin UI: Valkey URL and OIDC client secret; MCP server: none). With an external IdP there is no Keycloak file, so `check-chart` never passes one and no Keycloak secret is required. The shared rules (forced environment and auth mode, forbidden names, the refusal of `KEYCLOAK_ONLY_VARIABLES` names in an app file, `dev-only-*`) apply to every rendered file. Without `--service` the per-file lists are unchanged, as `local` uses them. The schema Job and OPA are not preflighted: they carry no `OPENCG__ENVIRONMENT` or auth mode, and D6 already pins their env. The `kubernetes` target differs from the default `local` target in three rules only:

- a non-loopback `OPENCG__BIND_ADDRESS` is allowed (pods must listen on the pod IP; TLS ends at the Ingress or gateway);
- `OPENCG__AUTH__OIDC__ISSUER` and every `*__PUBLIC_URL` must be `https`;
- a value of the form `<secret:NAME/KEY>` satisfies "required secret set" and is never compared with `.env.example` defaults.

Every other rule (forced environment and auth mode, forbidden names, Keycloak-only names, `dev-only-*`) is shared. This keeps one rule table for both deployments, as `add-local-prod-profile` D6 intended.

### D8. The schema Job applies init files once each, from the Postgres image

A `pre-install,pre-upgrade` hook Job runs the openCG Postgres image (`<registry>/opencg/postgres`) with a short script from a ConfigMap. The script connects with `OPENCG__POSTGRES__URL`, takes a session advisory lock, creates `opencg_meta.schema_files(name, sha256, applied_at)` if missing, then applies each `/docker-entrypoint-initdb.d/*.sql` not yet recorded, each in one transaction with `ON_ERROR_STOP`, and records it. It skips `*.sh` files (`015_keycloak_db.sh` is for the bundled Keycloak). A recorded file whose checksum changed fails the Job with its name: init files are append-only, so an edited one needs a new file instead. Hooks keep the release from rolling out on a failed schema.

The database role needs rights to create the extensions in `010_extensions.sql` and the `opencg` schema. `010_extensions.sql` and `050_graph_audit.sql` also run `LOAD 'age'`, which needs a superuser unless `age` is in `shared_preload_libraries` (or `session_preload_libraries`); the docs tell the operator to preload it, or to run those files as a DBA with `schema.enabled=false`. Managed Postgres differs here (AGE is available on some managed offerings and not others), so `docs/KUBERNETES.md` lists the extensions and grants and tells the operator to pre-create extensions if the app role cannot. `schema.enabled=false` lets a DBA apply the files instead.

*Alternatives:* copy the SQL into the chart (two homes for the schema); a migration tool such as Alembic (a new dependency and a rewrite of the init files, out of scope); apply all files every time (`create_graph` and other non-idempotent statements fail on the second run).

This tracking table exists only for chart installs. The compose stack keeps using `docker-entrypoint-initdb.d`. If the project later adopts one migration mechanism for both, it replaces this Job (Open question 4).

### D9. A `helm test` checks the identity provider, by hand

The chart cannot configure an external identity provider, so it checks one. `templates/tests/registration-test.yaml` is a `helm.sh/hook: test` Pod (pinned `curl` image, same hardening as D10) that:

1. fetches `<issuer>/.well-known/openid-configuration` and fails if it is unreachable or its `issuer` differs from `oidc.issuer`;
2. if the document has a `registration_endpoint`, posts an anonymous registration and fails if the response is `201`; when it does get a client, it deletes it with the returned `registration_client_uri` and token before failing;
3. calls the MCP server's `/healthz` and `/.well-known/oauth-protected-resource` and fails unless the metadata lists exactly `oidc.issuer`.

It prints names and status codes, never tokens. It runs with `helm test <release>` against a live install; CI never runs it. `docs/KUBERNETES.md` gives the settings that turn off anonymous registration in the providers the docs already cover (Keycloak, Entra ID, Okta, Auth0).

### D10. Pod hardening on by default

Every pod: `runAsNonRoot`, the image's non-root UID, `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]`, `seccompProfile: RuntimeDefault`, `readOnlyRootFilesystem: true`, `automountServiceAccountToken: false`, and a dedicated ServiceAccount. Writable paths are `emptyDir` volumes: `/tmp` everywhere; ingestion's Prometheus multiprocess directory (`medium: Memory`, cleared at start as in compose) and its clone directory; the admin UI's Next.js cache. Which other paths each image writes (uv caches, Next.js) is confirmed in the manual kind check (tasks 7); if a service cannot run read-only, the builder records why here and turns it off for that service only.

NetworkPolicies are on by default: OPA, pipeline and ingestion accept traffic only from the release's own pods (the MCP server and admin UI to the pipeline; the pipeline to ingestion; the pipeline and ingestion to OPA). The MCP server and admin UI accept traffic from anywhere in the cluster, since the Ingress controller's namespace varies; `networkPolicy.ingressFrom` narrows it. The MCP server's policy always also admits the release's `helm test` Pod (by its release and component labels), whatever `ingressFrom` says, so D9 step 3 works on a narrowed install. Egress is not restricted in this slice (the external endpoints vary too much); Open question 6.

Replicas default to 1. The pipeline, MCP server and admin UI may scale (`replicas`); ingestion is fixed at 1 with a `Recreate` strategy, because its job runner and Prometheus multiprocess directory assume one process tree. Each workload has requests and limits, liveness probes on its existing `/healthz` (admin UI `/api/healthz`; OPA `/health`, the only path `infra/opa/policies/system_authz.rego` allows) and readiness probes on `/readyz` for the pipeline and MCP server, `/api/healthz` for the admin UI and `/health` for OPA. Ingestion's readiness uses `/healthz`, not `/readyz`, because its `/readyz` embeds a test string on every call (`services/ingestion/src/opencg_ingestion/server.py`). Each workload also has a PodDisruptionBudget when `replicas > 1`.

### D11. Offline checks with pinned container images

`make check-chart` runs Helm and kubeconform from pinned container images (`docker run --rm`), so developers and CI use the same versions and need no local install. The `static` CI job already has Docker. Steps:

Pins (recorded in task 0.2; existence of each tag is an owner step, since this was written offline): Helm `alpine/helm:3.17.3`, kubeconform `ghcr.io/yannh/kubeconform:v0.6.7` (its built-in schema location, pinned by the image tag), `curlimages/curl:8.11.1`; Kubernetes versions `1.29.0` and `1.33.0`. All are well over two weeks old.

1. `make chart-sync --check` (generated files current);
2. `helm lint --strict` with each `ci/*-values.yaml`;
3. `helm template` with each example, piped to kubeconform `-strict` against Kubernetes 1.29 (oldest supported) and the newest minor kubeconform's schemas cover, with `-ignore-missing-schemas` off. kubeconform downloads JSON schemas, which is network access but no cluster; the schema location is pinned to a tag;
4. `scripts/check-chart.py`: no `Secret` object, forced env present in every openCG container, env names vs compose for the four app services plus the schema Job and OPA rules (D6), every chart-set name in the managed list (D3), hardening fields present, no Service of type `LoadBalancer` or `NodePort`, and the preflight on each app service (D7);
5. each `scripts/tests/chart-fixtures/bad-*.yaml` must fail `helm template` with the message the fixture names.

`make chart-package` runs `helm package` into `dist/`; CI uploads it as an artifact on `main`.

### D12. Chart files outside the chart directory are synced, not duplicated

Helm can only read files inside the chart directory. OPA's policies and data, and the env allow-list (D6), are copied into `deploy/helm/opencg/files/` by `make chart-sync` (`scripts/sync-chart-files.py`). The copies are committed, so `helm template` works from a fresh clone, and `make check-chart` fails if they differ from `infra/opa/` and compose, so there stays one source of truth. `make opa-revision` already exists for policy changes; the docs and the OPA section of the agent guides add `make chart-sync` after it.

*Alternative:* generate them at package time only (then `helm template` from the repository silently renders an OPA with no policy).

### D10 addendum: UIDs and writable paths (from the Dockerfiles)

| Image | UID | Writable paths (`emptyDir`) |
|---|---|---|
| pipeline, ingestion | 10001 (`opencg`) | `/tmp`; the chart sets `HOME=/tmp` and `UV_CACHE_DIR=/tmp/uv-cache` so `uv run` has a cache; ingestion also its multiprocess and clone directories |
| MCP server | 1000 (`node`) | `/tmp` |
| admin UI | 1000 (`node`) | `/tmp`; the Next.js cache under `/app/services/admin-ui/.next/cache` |
| schema Job (`apache/age`) | 999 (`postgres`) | `/tmp` |

`HOME` and `UV_CACHE_DIR` are runtime variables, not openCG settings, so the D6 comparison with compose ignores names without the `OPENCG__` prefix that are on a short allow-list in `check-chart.py`. Whether these paths are enough is still confirmed in the manual kind check.

## Risks and trade-offs

- **No live-cluster check in CI.** Rendering, schema and kubeconform catch structure, not behaviour. The manual kind check (tasks 7) and `helm test` cover behaviour. A nightly kind job could follow (Open question 7).
- **Managed Postgres without AGE.** Some managed services don't offer Apache AGE. The chart cannot fix this; the docs say so plainly and list the extensions up front.
- **Read-only root filesystems** may break a service in a way only a running pod shows. D10 keeps a per-service escape with a recorded reason.
- **Schema tracking diverges from compose.** Compose never writes `opencg_meta.schema_files`. A database first created by compose and later used by the chart would re-run files. The docs say to start chart installs on an empty database or pre-populate the table with the given SQL.
- **The env-name check depends on PR #41.** If #41 changes shape before merge, D6 follows its final form.
- **Helm 3 and 4.** The chart uses `apiVersion: v2` and nothing version-specific, so it works with Helm 3.15+ and Helm 4; CI pins one.

## Migration plan

Nothing migrates; compose is unchanged. A first install follows `docs/KUBERNETES.md`: build and push the images, create the Secrets, write a values file, `helm install`, then `helm test`. Rollback is `helm rollback`, except the schema Job, which only adds; a failed upgrade's schema files stay applied, as with any forward-only migration. Removing the chart is `helm uninstall`; the external stores and their data are untouched.

## Open questions

1. **Publishing.** Default taken: no registry push in this change; `publish-helm-chart` (new Next item) owns images, chart, registry, signing and versioning.
2. **In-cluster Ollama.** Default taken: external embedding endpoint required. An optional Ollama Deployment for trials could follow.
3. **Staging.** Default taken: the chart forces `production` only, like `local-prod`.
4. **One migration mechanism.** Default taken: the schema Job tracks applied files only for chart installs; a shared migration tool is a separate item.
5. **Secret rotation.** Default taken: the chart cannot see Secret values, so after rotating one the operator runs `kubectl rollout restart`; the docs say so. Reloader-style automation is left to the operator.
6. **Egress NetworkPolicies.** Default taken: ingress only. Egress needs the external endpoints' addresses, which vary by install.
7. **A live CI job.** Default taken: none, as the owner asked. A nightly kind install could follow if wanted.
8. **Valkey and Qdrant authentication.** Default taken: the URL Secrets can carry credentials (`rediss://user:pass@…`, Qdrant URL); a separate Qdrant API-key setting would change service code and is out of scope.
