# Running openCG on Kubernetes

This guide shows you how to install openCG on a Kubernetes cluster with the Helm chart in `deploy/helm/opencg/`. It is for operators who already run a cluster and want openCG's pipeline, ingestion service, MCP server, admin UI and policy engine there. To try openCG on one machine instead, use the [Quickstart](../README.md#quickstart) or [`docs/OPERATIONS.md`](./OPERATIONS.md).

## What the chart does and doesn't do

The chart deploys the five openCG workloads: the pipeline, the ingestion service, the MCP server, the admin UI and OPA, the policy engine. It also runs a schema Job before each install and upgrade, and a `helm test` Pod that checks your identity provider.

You bring everything else:

- **PostgreSQL 16 with Apache AGE**, which holds the catalogue, the audit log and the graph.
- **Qdrant**, the vector store.
- **Valkey**, which holds admin UI sessions.
- **An Ollama-compatible endpoint** for embeddings.
- **An OpenID Connect identity provider**, such as Keycloak, Entra ID, Okta or Auth0.
- **A TLS-terminating Ingress controller**, if you want the chart to publish the MCP server and admin UI.

The chart never creates a `Secret`. It also never turns on API keys or the legacy MCP bearer token: it always runs with `OPENCG__ENVIRONMENT=production` and `OPENCG__AUTH__MODE=oidc`, and refuses to render if you try to change them. It doesn't restrict egress, back up your data stores or publish images (the registry and tag are yours to choose).

```mermaid
flowchart LR
  client[AI tool or browser] -->|https| ing[Ingress]
  ing --> mcp[MCP server]
  ing --> ui[Admin UI]
  mcp --> pipe[Pipeline]
  ui --> pipe
  pipe --> opa[OPA]
  pipe --> ingest[Ingestion]
  ingest --> opa
  pipe -.-> pg[(PostgreSQL + AGE)]
  pipe -.-> qd[(Qdrant)]
  ui -.-> vk[(Valkey)]
  mcp -.-> idp[Identity provider]
```

Solid lines are workloads the chart deploys. Dotted lines are services you run.

## Prerequisites

1. Kubernetes 1.29 or later, and Helm 3.17 or later (the offline checks use 3.17.3).
2. A PostgreSQL 16 database with the Apache AGE extension. The schema Job needs a role that can create the extensions `age`, `pg_trgm`, `unaccent` and `uuid-ossp` and the `opencg` schema. `010_extensions.sql` and `050_graph_audit.sql` also run `LOAD 'age'`, which needs a superuser unless `age` is in `shared_preload_libraries` (or `session_preload_libraries`). Managed Postgres differs: AGE is available on some offerings and not others. If your role can't do this, create the extensions yourself, apply the files in `infra/postgres/init/` as a DBA and install with `--set schema.enabled=false`.
3. A reachable Qdrant, Valkey and Ollama-compatible endpoint.
4. An OIDC issuer with an `https` URL, an API or resource whose audience your access tokens carry, and a confidential client for the admin UI. [`docs/OPERATIONS.md`](./OPERATIONS.md#connecting-your-own-idp-entra-id-okta-auth0-keycloak) lists what to register.
5. A container registry your cluster can pull from, and a namespace to install into.

## Build and push the images

The chart has no default registry. Build the five images from the repository root and push them to yours, using `<registry>` for your registry host and `<tag>` for the version:

```bash
docker build -t <registry>/opencg/pipeline:<tag> -f services/pipeline/Dockerfile .
docker build -t <registry>/opencg/ingestion:<tag> -f services/ingestion/Dockerfile .
docker build -t <registry>/opencg/mcp-server:<tag> -f services/mcp-server/Dockerfile .
docker build -t <registry>/opencg/admin-ui:<tag> -f services/admin-ui/Dockerfile .
docker build -t <registry>/opencg/postgres:<tag> infra/postgres
docker push <registry>/opencg/pipeline:<tag>
docker push <registry>/opencg/ingestion:<tag>
docker push <registry>/opencg/mcp-server:<tag>
docker push <registry>/opencg/admin-ui:<tag>
docker push <registry>/opencg/postgres:<tag>
```

The `postgres` image only supplies the init SQL files to the schema Job; the Job connects to your database, not to a pod running that image. If you build for a different CPU architecture than your workstation's, add `--platform` to each `docker build`.

## Create the Secrets

Every secret reaches a pod through a Secret that you create. Connection URLs count as secrets because they carry credentials. Create one Secret per value, replacing each `<PLACEHOLDER>` with your own:

```bash
kubectl create namespace opencg
kubectl -n opencg create secret generic opencg-postgres --from-literal=url='<POSTGRES_URL>'
kubectl -n opencg create secret generic opencg-qdrant --from-literal=url='<QDRANT_URL>'
kubectl -n opencg create secret generic opencg-valkey --from-literal=url='<VALKEY_URL>'
kubectl -n opencg create secret generic opencg-admin-ui-oidc --from-literal=secret='<ADMIN_UI_CLIENT_SECRET>'
```

`<POSTGRES_URL>` looks like `postgresql://<user>:<password>@<host>:5432/<database>`. If your embeddings endpoint or extraction model needs an API key, create a Secret for each and name it under `embeddings.apiKeySecret` or `extraction.apiKeySecret`. You can create these Secrets any way you like, including with the External Secrets Operator, Sealed Secrets or a CSI driver. The chart only needs the names. A pod whose Secret is missing stays pending instead of starting without it.

## Write your values

Copy the defaults and fill in the required fields. Keep this file out of git if it names anything you'd rather not publish. It holds no secret values, only the Secret names.

```yaml
global:
  imageRegistry: <registry>
  imageTag: <tag>
oidc:
  issuer: https://idp.example.com/realms/opencg
  audience: opencg
postgres:
  urlSecret: { existingSecret: opencg-postgres, key: url }
qdrant:
  urlSecret: { existingSecret: opencg-qdrant, key: url }
valkey:
  urlSecret: { existingSecret: opencg-valkey, key: url }
embeddings:
  baseUrl: http://ollama.example.svc:11434
  model: nomic-embed-text
mcpServer:
  publicUrl: https://opencg-mcp.example.com
adminUi:
  publicUrl: https://opencg-admin.example.com
  oidc:
    clientId: opencg-admin-ui
    clientSecret: { existingSecret: opencg-admin-ui-oidc, key: secret }
ingress:
  enabled: true
  className: nginx
  tls:
    secretName: opencg-tls
```

Save it as `my-values.yaml`. Every value, with its default, is in `deploy/helm/opencg/values.yaml`, and `values.schema.json` rejects unknown keys. Three rules shape what you can set:

- The issuer and both public URLs must start with `https://`. The chart refuses to render otherwise.
- With `ingress.enabled`, `ingress.tls.secretName` is required. Without an Ingress, the chart only creates ClusterIP Services and you publish them yourself, still over TLS.
- `settings` takes non-secret tuning per service (`pipeline`, `ingestion`, `mcpServer`, `adminUi`), keyed by `OPENCG__*` name. It can't set a name the chart manages (the environment, the auth mode, the Postgres, Qdrant and OPA addresses and similar) or a `dev-only-` value.

Ingestion always runs one replica, because its job runner and metrics directory assume a single process tree. The pipeline, MCP server and admin UI can scale with `<service>.replicas`. A PodDisruptionBudget appears once a service has more than one replica.

## Install

1. Check what the chart will render, without touching the cluster:

   ```bash
   helm template opencg deploy/helm/opencg -n opencg -f my-values.yaml > /dev/null
   ```

   Success is no output. A forbidden or missing value stops here with its name, not its value.

2. Install:

   ```bash
   helm install opencg deploy/helm/opencg -n opencg -f my-values.yaml
   ```

   The schema Job runs first. Success is `kubectl -n opencg get pods` showing every pod `Running` and ready, and the Job `Completed`.

3. Run the release's tests:

   ```bash
   helm test opencg -n opencg
   ```

   Success is the test Pod finishing with `Succeeded`. It checks that your issuer's discovery document matches `oidc.issuer`, that the issuer doesn't allow anonymous client registration, and that the MCP server publishes your issuer in `/.well-known/oauth-protected-resource`. It prints names and status codes, never tokens.

If a test fails, read its Pod log with `kubectl -n opencg logs opencg-registration-test`. See [Turn off anonymous registration](#turn-off-anonymous-registration) for the most common failure.

## Upgrade, and add schema files

Upgrade with the same values file:

```bash
helm upgrade opencg deploy/helm/opencg -n opencg -f my-values.yaml
```

The schema Job runs before the new pods start. It records each applied file in `opencg_meta.schema_files` with a checksum and applies a file only once, so an upgrade applies just the files that are new. Init files are append-only: if you edit a file that was already applied, the Job fails and names it. Add a new, higher-numbered file instead. Shell scripts in `infra/postgres/init/` are skipped, because they set up the bundled Keycloak.

If the Job fails, the release doesn't roll out and the old pods keep running. Read the Job's log with `kubectl -n opencg logs job/opencg-schema`, fix the cause and upgrade again.

When you change OPA policies in `infra/opa/`, run `make opa-revision && make opa-test` and then `make chart-sync`. That command copies the policy and data files, and the list of allowed environment variables, into `deploy/helm/opencg/files/`. `make check-chart` fails when they're stale. To use your own policy data without editing the repository, put your `data.json` in a ConfigMap and set `opa.dataConfigMap` to its name.

## Rotate a Secret

Pods read Secrets when they start, so rotation needs a rollout. Update the Secret, then restart the workloads that use it:

```bash
kubectl -n opencg create secret generic opencg-postgres --from-literal=url='<NEW_POSTGRES_URL>' --dry-run=client -o yaml | kubectl apply -f -
kubectl -n opencg rollout restart deployment/opencg-pipeline deployment/opencg-ingestion
```

Success is `kubectl -n opencg rollout status deployment/opencg-pipeline` reporting a successful rollout. Restart `opencg-admin-ui` for the Valkey URL and the admin UI client secret, and run `helm upgrade` for the schema Job to pick up a new Postgres URL.

## Turn off anonymous registration

The registration test fails when your identity provider lets anyone register an OAuth client. Anyone who reaches the provider could then create a client and ask your users to approve it. Turn the feature off at the provider, or restrict who can use it:

- **Keycloak**: set the realm's anonymous client registration policies so that Max Clients Limit is 0, and delete any anonymous clients you didn't create. [`docs/OPERATIONS.md`](./OPERATIONS.md) has the steps for the bundled Keycloak, and they apply to your own.
- **Entra ID**: nothing to turn off. Entra ID has no dynamic client registration, so you pre-register an app registration for each kind of MCP client.
- **Okta**: leave dynamic client registration off, or require an initial access token, in the authorization server's settings.
- **Auth0**: leave Dynamic Client Registration off in the tenant settings.

Then run `helm test opencg -n opencg` again. Pre-register the MCP clients you need as described in [`docs/MCP.md`](./MCP.md).

## Limits of the first release

- The chart runs from a checkout of this repository. It isn't published to a chart repository or OCI registry yet.
- NetworkPolicies restrict traffic into the OPA, pipeline and ingestion pods, but not egress. The MCP server and admin UI accept traffic from any pod in the cluster unless you narrow them with `networkPolicy.ingressFrom`.
- If you turn on `metrics.scrapeAnnotations`, list your Prometheus pods in `networkPolicy.metricsFrom`; otherwise the policies block them from reading `/metrics` on the pipeline and ingestion pods.
- The registration test checks one identity provider by hand. CI renders the chart and checks its output, but never installs it.
- The chart doesn't run databases, a model server or an identity provider, and it doesn't back anything up.
