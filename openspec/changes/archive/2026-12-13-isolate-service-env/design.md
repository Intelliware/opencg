## Context

`infra/compose/docker-compose.yml` gives the four openCG services their settings in two ways:

1. **`env_file: ../../.env`** on `pipeline` (`:245`), `mcp-server` (`:272`), `ingestion` (`:291`) and `admin-ui` (`:335`). It copies every line of `.env` into the container.
2. **`environment:`**, with the `x-opencg-auth-env` anchor (`:18-33`) merged into all four, plus a few per-service keys (`OPENCG__POSTGRES__URL`, `OPENCG__MCP__PUBLIC_URL`, `PROMETHEUS_MULTIPROC_DIR`, the admin UI's client settings). These win over `env_file`.

The infrastructure services (`postgres`, `keycloak`, `ollama`, the observability overlay's Grafana) already get only named settings, by substitution. `split-keycloak-env` moved the Keycloak-only secrets into `.env.keycloak`, which no `env_file` loads, and added a smoke check that the four openCG containers hold none of them (`tests/smoke/lib.sh:113-142`).

What remains is the leak through `env_file`. The services read their settings in three ways:

- **The Python config loader** (`packages/shared-py/src/opencg_shared/config.py:287-306`) maps every `OPENCG__<SECTION>__<KEY>` variable onto `opencg.yaml`'s structure, so any setting in the model can be overridden from the environment. `docs/OPERATIONS.md` documents overrides beyond `.env.example`, such as `OPENCG__RETRIEVAL__BASICS__<SWITCH>` and `OPENCG__EMBEDDINGS__PROFILE__*`, and benchmark ablation rows set `OPENCG__RETRIEVAL__BASICS__*` the same way. The harness also reads some of these overrides from `.env` and assumes the services see them (`bench/src/opencg_bench/settings.py:120-128`: `OPENCG__RETRIEVAL__TOKENS_PER_CHAR`, `OPENCG__QDRANT__COLLECTION_PREFIX` and others).
- **Direct reads** in Python: the auth settings (`opencg_shared/auth.py:165-201`), OPA (`authz.py:78-79`), the OTLP endpoint (`otel.py:55`), the ingestion URL (`opencg_pipeline/app.py:83`) and the multiprocess directory (`metrics.py`).
- **Direct reads** in the two Node services: `services/mcp-server/src/config.ts` and `telemetry.ts`; `services/admin-ui/src/lib/auth/config.ts`, `src/lib/api.ts` and `src/proxy.ts`.

Each service also scans its whole environment for leftover or `dev-only-` values (`auth.py:214-274`, `config.ts`), but those scans read no particular setting.

## Goals / Non-Goals

**Goals:**
- Each openCG container receives exactly the settings its code reads, and nothing else from `.env`.
- Every setting an operator can set today and that a service reads still reaches that service, with the same default.
- A check that runs offline in CI's `static` job keeps the compose file and the code in step, in both directions.
- Smoke proves that the running containers match the compose file.

**Non-Goals:**
- Docker or compose `secrets:` (files under `/run/secrets`). As in `split-keycloak-env`, values stay in the environment.
- Narrowing what the infrastructure services receive. They already get only named settings.
- Changing a setting's name, default or meaning, or how the config loader works.
- Production packaging (`add-local-prod-profile`, `add-helm-chart`).
- Warning about lines in an operator's `.env` that reach nothing (see Open questions).

## Decisions

### D1. An explicit `environment:` list per service, and no `env_file` anywhere

Each of the four services lists every setting it reads:
- **Existing entries keep their values.** Every `${NAME:-default}` entry stays as it is, including the derived `OPENCG__POSTGRES__URL` and `OPENCG__ENVIRONMENT`'s `production` default.
- **Everything else is a bare key**, `NAME:` with no value. Compose passes a bare key through only when it is set in the shell or in an `--env-file` (`.env`, and `.env.keycloak` when it exists); otherwise the container has no such variable and the service falls back to `opencg.yaml` or its code default, as it does today when `.env` lacks the line. The existing anchor already relies on this (`docker-compose.yml:17`), and `split-keycloak-env` checked it for Postgres's bare key (its design, phase 0b finding 2).
- **Shared groups are anchors.** `x-opencg-auth-env` keeps the auth settings all four read. A new `x-opencg-python-env` holds what the pipeline and ingestion both read (the rest of the auth settings, OPA, the shared `opencg.yaml` sections). Each service merges the anchors it needs (`<<: [*a, *b]`) and adds its own keys.

No compose file gives any service an `env_file`, so a setting reaches a container only if a compose file names it for that service.

**Alternatives.** Keep `env_file` and filter: Compose has no way to load only some lines of a file. One `env_file` per service (`.env.pipeline` and so on): it splits one operator file into four, duplicates shared settings and breaks every existing checkout. Rejected for both reasons.

### D2. What a service "reads" is computed from its code

The check (D3) derives each service's set of read settings from source, so nobody maintains a second list that could drift:

- **Node services (`mcp-server`, `admin-ui`):** every complete UPPER_SNAKE name in the service's `src/` (an underscore inside it, a letter or digit at each end, so prefixes such as `"OPENCG__"` and `"KC_"` in the leftover scans are not names), excluding `*.test.ts(x)`, `*.stories.tsx` and test helpers (`test-*.ts`), that appears as a whole quoted string (`"NAME"`, `'NAME'` or `` `NAME` ``) or as a property read (`env.NAME`, `process.env.NAME`). Block comments (`/* … */`, JSDoc included) and whole-line `//` comments are removed first, so a name a comment mentions is not a read; neither is a name inside a longer message string, such as `"OPENCG__AUTH__MODE=oidc requires …"`.
- **Python services (`pipeline`, `ingestion`):** the modules each service can load, found by following `opencg_pipeline`, `opencg_ingestion` and `opencg_shared` imports from its entry points (`opencg_pipeline.app`; `opencg_ingestion.server` and `opencg_ingestion.cli`, which `docker compose exec` runs in the same container). In those modules:
  - every quoted complete UPPER_SNAKE name, as above (`"OPENCG__OPA__URL"`, `"PROMETHEUS_MULTIPROC_DIR"`): direct reads, and constant lists such as `REMOVED_STOPGAP_VARIABLES`. This includes `config.py`'s `"OPENCG_CONFIG"`, the path of `opencg.yaml` inside the container;
  - every `opencg.yaml` path the source reads through a variable named `cfg` (`cfg.retrieval.basics`, `request.app.state.cfg.qdrant.url`) or through `load_config()`. A path names a whole sub-tree or one leaf: `cfg.providers.chat` reads all four `OPENCG__PROVIDERS__CHAT__*` leaves, while `cfg.ingestion.git.local_roots` reads only that one. The leaves come from walking the pydantic model in `opencg_shared.config`. Lists of scalars count, because each accepts a comma-separated value: the loader splits `roles` and `repos` (`config.py:302`), and a pydantic validator splits `allowed_hosts` and `local_roots` (`config.py:217-222`); lists of objects (`observability.pricing`) don't, because no environment variable can set them;
  - derived members. A property or method of a sub-model reads that sub-model: `cfg.embeddings.profile.document_fingerprint` (a property on `EmbeddingProfileCfg`, read at `opencg_ingestion/pipeline_runner.py:239`) reads all four `OPENCG__EMBEDDINGS__PROFILE__*` leaves. A method on `openCGConfig` itself would read too much that way, so the check lists each one with the paths it reads; today that is only `embeddings_endpoint()` (`ollama.*` and `providers.embeddings.provider`). A `cfg.` path that is neither a field, nor a member of a sub-model, nor a listed top-level method fails the check, so a new method or a renamed field can't go unseen.
- **Refused names:** the names `.env.keycloak.example` assigns are read only to refuse them (`split-keycloak-env`). They are excluded from "reads" and must never be given.
- **The removed stopgap names are reads.** `OPENCG__ADMIN_UI__PASSWORD` and `OPENCG__MCP__OAUTH_PASSWORD` are read by every service that refuses them (the Python services and the admin UI both; the MCP server only its own). They are therefore given, as bare keys, and the baseline requirement "Removed stopgap settings are refused" keeps working under compose. Not giving them would let a stack that still sets one start open without a word, which that requirement exists to prevent.

The variable-name rule (`cfg`) is what makes the Python scan sound. The check enforces it: a variable annotated `openCGConfig`, or assigned `load_config()`, `cfg` or an attribute ending in `.cfg` (such as `request.app.state.cfg`), under any other name fails the check. Every service follows it today.

**Alternatives.** A hand-written manifest of each service's settings: easy to read, but it can drift from the code, and then the check proves only that two hand-kept lists agree. Rejected. Recording reads at run time (wrapping `os.environ`): the config loader iterates the whole environment, so every variable looks read. Rejected.

### D3. The check, `scripts/check-service-env.py`

It runs with `uv run --package opencg-shared python scripts/check-service-env.py`, like `check-dashboards`, because it imports `opencg_shared.config` to walk the model. `make check-service-env` runs it; `make ci-static` and CI's `static` job include it. It reads the base compose file and every overlay in `infra/compose/` with PyYAML's safe loader, which resolves anchors and applies `<<` merge keys, a single mapping or a list of them (`yaml.safe_load` of the current base file gives `pipeline` an `OPENCG__AUTH__MODE` key and no `<<` key). An `environment:` written as a list (`- NAME=value` or `- NAME`) gives the names before each `=`, so every rule sees both forms. It prints one line per problem, naming the file, the service and the setting and what to do, then exits 1; on success it prints one `✓` line.

Rules, for the four openCG services:

| Rule | Fails when |
|---|---|
| No `env_file` | any service in any compose file has `env_file` |
| Given only what it reads | a key in the service's `environment:`, in the base file or an overlay, is not in its read set |
| Gets what it reads | an `OPENCG__*` or `OTEL_*` name in the read set, other than a refused name, or a wiring name the table lists for the service, is not a key in the base file's `environment:` |
| Never a Keycloak secret | a name from `.env.keycloak.example` is a key in any `environment:` of the service |
| Named `cfg` | a Python module in the read scan holds an `openCGConfig` under another name |

The "gets what it reads" rule covers `OPENCG__*` and `OTEL_*` names, the settings operators set, plus a short table of fixed container wiring a service can't start without: today `PROMETHEUS_MULTIPROC_DIR` for ingestion, whose compose `command` needs it (`docker-compose.yml:310`) and which no image sets. Other names in the read set, such as `PROMETHEUS_MULTIPROC_DIR` for the pipeline (quoted in `opencg_shared/metrics.py`, so in both Python services' read sets), need not be given; the "given only what it reads" rule still requires that a service reads any such name it is given.

**And for `.env.example`:** every name it assigns, as an active line or a commented-out `# NAME=` example, must reach something: a key in some service's `environment:`, a `${NAME` substitution in some compose file, or a host-side reader listed in the check (`ANTHROPIC_API_KEY` for `bench/`; `SMOKE_CHAT_MODE` and `SMOKE_TIMEOUT_SECONDS` for `tests/smoke/run.sh`), whose file the check confirms mentions the name. A template line that reaches nothing misleads the reader, and after this change nothing else would catch it. Today three lines fail it: `OTEL_SERVICE_NAMESPACE` and `OPENCG__ADMIN_UI__URL` (no code reads either) and the commented `OTEL_LOG_LEVEL` (neither openCG nor the OpenTelemetry packages it installs read it). They are removed.

The check never reads `.env` or `.env.keycloak`, only the committed templates.

### D4. Smoke checks every running container against the compose file

`split-keycloak-env` added `container_env_names` and `check_keycloak_secret_isolation` to `tests/smoke/lib.sh`. This change adds `check_service_env`, defined after them, and `run.sh` calls it right after the Keycloak check, in both auth modes (the Keycloak check stays `oidc` only).

For every service of the configuration that is running (`"${COMPOSE[@]}" ps --services --status running`, kept only if `config` lists it, so an orphan from an earlier overlay, such as Grafana after `make up-obs`, is skipped rather than misjudged):
- **expected names:** the keys of the service's `environment` in `"${COMPOSE[@]}" config --format json` that have a value (not `null`), read by a stdlib `python3` filter that prints only `service<TAB>name` lines. An unset bare key is `null` and counts as not given: a container that still holds it was created when it was set, and is stale;
- **image names:** the `NAME=` entries of the image the container was created from (`docker inspect --format '{{.Image}}'`, then `docker image inspect`), so a later rebuild can't change the answer;
- **container names:** `container_env_names`, as today (`NAME=` entries only), less `HOSTNAME`. Docker sets `HOSTNAME` in the process when the container starts, not in its recorded environment (the running `mcp-server`, `pipeline` and `qdrant` containers' `Config.Env` holds no `HOSTNAME`; the admin UI's image sets it itself), but a Docker version that recorded it must not fail smoke, and it is never a secret.

It fails when `ps` or `config` fails, or when the running services it judges don't include all four openCG services, so it can never pass on nothing. It also fails when a container holds a name that neither Compose (with a value) nor its image gives it, for example a secret removed from `.env` since the container was created, and when Compose gives a service a value but its container lacks that name. Both mean the container doesn't match the configuration. It prints the service and the names, never a value. Because smoke passes its compose files explicitly, no untracked override file is in the configuration, and the static check has already shown those files to be free of `env_file`. So a match here means each container holds only what the code reads.

`config --format json` prints resolved values, including secrets. They go only into the filter's stdin; the filter prints names and its errors name no value. The filter takes the JSON on stdin rather than in a shell variable, so values never sit in the shell.

**Alternative:** have smoke call `check-service-env.py` for the expected names. Smoke runs on the host with plain `python3`, which has no PyYAML (CI's `stack` job doesn't install the uv environment). Rejected.

### D5. Template, messages and docs

- **`.env.example`:** each section's comment says which services read it, for example "read by the pipeline and ingestion". The Keycloak note keeps its rule but drops "because compose loads `.env` into every service", and the admin UI client secret's note (`:59-61`) says the admin UI and Keycloak, not every service, refuse its `dev-only-` value outside `dev` and `test`. The three dead lines go (D3).
- **Messages:** the header comment of `scripts/keycloak-env.sh` (`:4-6`), its leftover refusal (`:698`) and the Keycloak-only message in `auth.py:282-294`, `mcp-server/src/config.ts` and `admin-ui/src/lib/auth/config.ts` give "compose loads `.env` into every service" as their reason. They now say the secrets belong in `.env.keycloak`, which only Keycloak and Postgres read. Rules, names and the migration link stay the same.
- **`docs/OPERATIONS.md`, Configuration:** replace "the compose stack mounts `.env` into every service" with how settings reach services now; say that the code decides which service reads what and the check enforces it; say that a shell variable wins over `.env`; and give the steps to add a setting (read it in code, add it to the service's list, run `make check-service-env`). Add a troubleshooting row for "a setting in `.env` has no effect". In the Keycloak sections, fix the sentences that say `.env` reaches every openCG service: the migration intro (`:165`), the plain-compose note (`:89`, a leftover line no longer reaches any service) and the troubleshooting row for `… reached this service` (`:571`, now only custom orchestration can cause it).
- **Agent guides:** a "Compose environment" convention next to "Compose ports"; the Secrets bullet's reason; `check-service-env.py` in Where stuff lives.

## Measurement

This item is in the Now band but is not a benchmark row: it doesn't change retrieval, entitlement or answers. It is kept when:
- `make check-service-env` passes on the branch and fails on each rule's counter-example in its tests;
- on a stack started by `make up-d`, `make smoke` passes in `oidc` and `none` mode, and `make e2e`, `make demo-smoke` and `make smoke-obs` pass, with `check_service_env` reporting every service;
- `docker inspect` shows `OPENCG__PROVIDERS__CHAT__API_KEY` (when `.env` sets it) only in the ingestion container, and `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` only in the admin UI and Keycloak.

## Risks / Trade-offs

- **A setting that only an image or library reads no longer arrives.** Examples are an extra `OTEL_*` SDK setting (`OTEL_EXPORTER_OTLP_HEADERS`) or `NODE_OPTIONS` set in `.env`. With `env_file` they reached every service; now they reach none, silently. → OPERATIONS says so and shows how to add one: add it to the service's list in the compose file. The check then requires the code to read it, so a setting only a library reads needs the service's code to name it as a quoted string or an `env.NAME` read (a comment doesn't count), for example in a list of settings it passes on, which also documents it. This is deliberate: the item's rule is that a container gets only what the service reads.
- **The shell now wins over `.env` for every setting.** With `env_file`, a value in `.env` beat an exported shell variable for any key not in `environment:`. Now every key resolves shell first, as the auth settings already did. A developer shell that exports `OPENCG__*` (for example while running the benchmark) would reach the containers. → OPERATIONS says so. Smoke already relies on it (`OPENCG__AUTH__MODE=none` in `tests/smoke/lib.sh:57`).
- **The Python scan is conservative but not a proof.** A setting read through an object passed under another name, after `cfg.x` was taken, is already covered by the `cfg.x` prefix. A config read through a new helper method fails the check until the method is added to the table. The `cfg`-name rule fails the check on any other name. A setting read by code outside the scanned modules (a new entry point) would be missed → the entry points are listed in the check, and a new service process means a new compose service anyway.
- **`OPENCG_CONFIG` stays the image's.** It is in both Python services' read sets, but it isn't an `OPENCG__*` setting, so the check doesn't require it and the compose file doesn't give it. Each Python image sets it to `/app/opencg.yaml`, a path inside the image (`services/pipeline/Dockerfile:30`, `services/ingestion/Dockerfile:27`); `.env.example` never set it, and a host path in `.env` would break the service. An `.env` that sets it no longer changes it, and OPERATIONS says how to mount another file instead (mount it at `/app/opencg.yaml`).
- **Bare unset keys show in `docker inspect` as `NAME` without `=`.** Docker treats them as unset, and the smoke checks read `NAME=` entries only (as `split-keycloak-env` found).
- **`make up-d` recreates the four services once**, because their configuration changes. Nothing else restarts.
- **The lists are long** (about 40 keys for the pipeline). The anchors keep the shared part in one place, and the check names any key that is missing or extra.

## Migration plan

1. Pull the change and run `make up-d`. Compose recreates the four openCG services with their new lists. Nothing needs editing for a stack whose `.env` came from `.env.example`.
2. If `.env` sets something openCG doesn't document (a library's `OTEL_*` setting, for example), check whether you still need it; see OPERATIONS "Configuration" for how to give it to a service.
3. Optionally delete `OTEL_SERVICE_NAMESPACE` and `OPENCG__ADMIN_UI__URL` from `.env`; nothing ever read them.

Rollback: revert the change and run `make up-d`; the services get `env_file` back.

## Open questions

Decided by default, pending the owner's review at merge:

1. **Warn about `.env` lines that reach nothing.** The preflight could list names in the operator's `.env` that no service, substitution or host script reads. Default: not built. The roadmap Scope doesn't ask for it, it would mean reading the operator's `.env` for a new purpose, and the OPERATIONS troubleshooting row covers the symptom. It can be a follow-up.
2. **Stopgap names keep reaching the services.** Default: yes, as bare keys (D2), because the baseline refusal requirement depends on it. The alternative, dropping them, would need that requirement changed.
3. **Removing three dead template lines.** Default: remove them (D3). An operator's `.env` that still has them is harmless; they reach nothing, as before.
