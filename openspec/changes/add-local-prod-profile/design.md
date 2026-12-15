# Design: add-local-prod-profile

## Context

The compose stack (`infra/compose/docker-compose.yml`) has two profiles: `dev` (every service) and `idp` (the bundled Keycloak, added by the Makefile in `oidc` mode). The services already fail safe on their own (`packages/shared-py/src/opencg_shared/auth.py` `startup_checks`, and the Node mirrors): an unset `OPENCG__ENVIRONMENT` means `production`; outside `dev` and `test` they refuse `dev-only-*` values, Keycloak-only variables and API keys, and `none` mode refuses a non-loopback bind. The Keycloak entrypoint imports dev users only in `dev` and `test`. What is missing is a way to run all of these together, as production does, and see the result.

Three in-flight or merged changes shape this one:

- `split-keycloak-env` (merged): Keycloak's secrets live in `.env.keycloak`; Compose reads it only to fill in variables, and no openCG service receives them.
- `isolate-service-env` (draft PR #41): replaces `env_file: ../../.env` with an explicit `environment:` list per service and adds `make check-service-env`.
- `restrict-dynamic-client-registration` (PR #28, open, not yet on `main`): sets the realm's anonymous Max Clients Limit to 0 when the realm is imported in `staging` or `production`. On `main` today the limit is 200 in every environment.

The realm's smoke service accounts (`opencg-smoke*`) are enabled only in `dev` and `test`, so a production-mode realm has no ready-made client for a live check.

## Goals and non-goals

Goals: a local profile that is production-shaped and fails safe whatever its env file says; a preflight that explains every refusal before anything starts; static and live checks; opt-in hot reload for `dev`; a seam `add-helm-chart` can reuse.

Non-goals: TLS termination, external Postgres/Qdrant/Valkey/IdP, image publishing, container hardening (read-only root filesystems, dropped capabilities), Valkey or Qdrant authentication, and anything Kubernetes. These are listed under Open questions or belong to `add-helm-chart`.

## Decisions

### D1. `local-prod` is an overlay plus its own compose project, not a compose profile on duplicated services

Compose profiles select services; they can't give the same service different settings. A `local-prod` profile on duplicated services (`pipeline-prod`, …) would double the compose file and drift. So `local-prod` is the base file plus `docker-compose.local-prod.yml`, started with `--profile dev --profile idp`, under the project name `opencg-local-prod`. The separate project gives it its own volumes, so its Keycloak database is always imported fresh in production mode and never inherits a dev realm, users or registered clients.

*Alternatives:* a separate full compose file (drifts from the base); the same project name (would share the dev volumes and the dev realm, which `restrict-dynamic-client-registration` says must be recreated, not switched).

### D2. The profile depends on `isolate-service-env` and `restrict-dynamic-client-registration`

While the base file has `env_file: ../../.env`, every service in any project built from it loads the developer's `.env`, including API-keys paths and `dev-only-*` secrets. An overlay could `!reset` it, but that duplicates `isolate-service-env`'s work and its check. And until the realm's anonymous limit depends on the environment, a production-mode Keycloak still accepts 200 anonymous registrations, which breaks the guard the owner set for this profile. So both are hard dependencies, recorded in the roadmap item, and the build starts after both merge.

### D3. Guards are forced by the overlay, and checked by the preflight

The overlay sets literals, scoped to the services that read each name so `isolate-service-env`'s `check-service-env` stays green:

- pipeline, ingestion and MCP server: `OPENCG__ENVIRONMENT: production`, `OPENCG__AUTH__MODE: oidc`, `OPENCG__AUTH__API_KEYS_FILE: ""`, `OPENCG__MCP__HTTP_TOKEN: ""`, and the bundled Keycloak's issuer and internal URL;
- admin UI: `OPENCG__ENVIRONMENT: production`, `OPENCG__AUTH__MODE: oidc`, and the bundled Keycloak's issuer and internal URL (it reads neither API keys nor the MCP bearer);
- Keycloak: `OPENCG__ENVIRONMENT: production` only.

No env file or shell variable can change them.

The base file doesn't make any service depend on Keycloak, and a fresh realm import takes 30 seconds or more, so the overlay adds `depends_on: keycloak: condition: service_healthy` to the pipeline, ingestion, MCP server and admin UI, and `make up-local-prod` runs `up -d --wait`. The preflight then refuses an env file that *tries* to set something else, so an operator learns their file is wrong instead of having it silently ignored. The services' own startup checks remain the last line.

*Alternative:* rely on the services' checks only. They already refuse most of this, but they can't refuse an `OPENCG__ENVIRONMENT=dev` that turns them off, and their errors arrive one container at a time.

### D4. Its own env files, never `.env`

`make up-local-prod` passes `--env-file .env.local-prod --env-file .env.local-prod.keycloak` and never `.env` or `.env.keycloak`. The split mirrors `split-keycloak-env`: services receive settings by name from the first file only; Keycloak and Postgres receive the Keycloak secrets by name from the second. `make local-prod-init` fills both from templates with fresh random secrets (Python `secrets.token_urlsafe`), writes them mode `600`, refuses to overwrite, and never prints a value. `.gitignore` names both files.

*Alternative:* reuse `.env` with an override. A dev `.env` holds `dev-only-*` values and often an API-keys path, so one forgotten line would leak dev settings into the profile.

### D5. Restricted ports with `!reset`

The overlay uses Compose's `ports: !reset []` on Postgres, Qdrant, Valkey, Ollama, the OTel collector, OPA, the pipeline and ingestion. Only the admin UI, MCP server and Keycloak keep a port, still as `${OPENCG__BIND_ADDRESS:-127.0.0.1}:${OPENCG__<SERVICE>__HOST_PORT:-default}`. The templates set `OPENCG__ADMIN_UI__HOST_PORT=3300`, `OPENCG__MCP__HOST_PORT=8481` and `OPENCG__KEYCLOAK__HOST_PORT=8580`, so `local-prod` runs beside a `dev` stack. Ingestion's CLI still works through `docker compose exec`. `!reset` needs Compose v2.24.0; the preflight checks the version and says so.

### D6. The preflight is deployment-agnostic

`scripts/check-production-env.py <env-file> [<keycloak-env-file>]` reads env files as Compose does (reusing the parser `split-keycloak-env` added) and returns one line per violation. It knows the rules, not compose. Its rule table (names that must be unset, names that must not keep their `.env.example` value, required secrets) lives at the top of the script. The app file must not hold any `KEYCLOAK_ONLY_VARIABLES` name (from `split-keycloak-env`, `packages/shared-py/src/opencg_shared/auth.py`). Required secrets are listed per file: the app file needs `OPENCG__POSTGRES__PASSWORD` and `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET`; the Keycloak file, checked only when it is passed, needs `OPENCG__KEYCLOAK__DB_PASSWORD` and `OPENCG__KEYCLOAK__ADMIN_PASSWORD`. So `add-helm-chart` with an external IdP passes only the app file. Compose reads the Keycloak file after the app file and lets it override it, so the Keycloak file may hold only Keycloak-only names, and it is parsed with the app file visible to its interpolation. Compose also prefers shell variables to both files, so `--compose` (the `make up-local-prod` path) applies the same rules to the shell's `OPENCG__*` variables. This is the seam for `add-helm-chart`: its CI can render the chart's settings to an env file and run the same check.

### D7. Hot reload is an opt-in overlay, and `dev` stays on built images

The roadmap scope says "a source-mounted `dev` profile with hot reload". Making the default `dev` source-mounted would change what smoke, e2e, CI, the benchmark and the shared live stack run, and hide image build failures. So hot reload is `docker-compose.hot-reload.yml`, added by `make up-hot` to the same `dev` profile and project:

- pipeline and ingestion: mount `services/<svc>/src` and `packages/shared-py/src` read-only and run uvicorn with `--reload` and `--reload-dir`; ingestion keeps its multiprocess-directory cleanup;
- MCP server and admin UI: build the Dockerfile's `build` stage (which has dev dependencies and a built `packages/shared/dist`), mount only `services/mcp-server/src` and `services/admin-ui/src` read-only, and run `tsx watch` and `next dev -H 0.0.0.0 -p 3000` (the build stage doesn't set `HOSTNAME=0.0.0.0`, so the host must be explicit). `packages/shared` is not mounted: its `package.json` exports `./dist/index.js`, so a mount would shadow the built `dist/` and nothing would rebuild it. Edits to `@opencg/shared` need `docker compose build`, as the docs will say;
- file watchers poll (`WATCHFILES_FORCE_POLLING`, `WATCHPACK_POLLING`, `CHOKIDAR_USEPOLLING`), because bind-mount events don't reach Linux containers on macOS.

`check-service-env` forbids overlay settings a service's code doesn't read; it gains an allow-list for these three watcher variables in the hot-reload overlay only.

### D8. Static check renders the real config

`scripts/check-local-prod.py` runs `docker compose … config --format json` with both placeholder templates and asserts the D3 and D5 properties, no `env_file`, no source bind mounts, and no `prometheus`, `tempo`, `grafana` or other observability service. It runs in the `static` CI job, which has Docker. Rendering, rather than parsing the YAML, resolves `!reset`, anchors and merges exactly as `up` will.

### D9. Live check creates and removes its own client

Smoke service accounts are disabled outside `dev` and `test`, and dev users are never imported. `tests/smoke/local-prod.sh` therefore uses the Keycloak admin credentials from `.env.local-prod.keycloak` to create a temporary confidential client with a service account holding the `opencg` reader role, fetches a token, calls MCP `retrieve` through the published port, and deletes the client in a trap. It prints names and status codes, never values. It runs by hand, not in CI: a full stack with an Ollama model pull is too slow for every pull request, and `idp-prod-check` (from PR #28) already covers the Keycloak half on Keycloak changes.

The admin API calls the script makes (task 0.2; read from `infra/keycloak/realm-opencg.json` and checked against the stubbed script test, and confirmed live in task 7.2): `POST /realms/master/protocol/openid-connect/token` (`admin-cli`, password grant); `GET /admin/realms/opencg/users?username=<name>&exact=true` for the dev users; `GET /admin/realms/opencg/clients` before and after the anonymous registration; `POST /admin/realms/opencg/clients` with `serviceAccountsEnabled` and `fullScopeAllowed: false`; `GET /clients/{id}/service-account-user`; `GET /roles/reader` and `POST /users/{id}/role-mappings/realm`; `DELETE /clients/{id}` in the trap. The realm's `opencg` default scope maps `admin`, `reader` and `legal` and adds the audience and roles claims, so a new client with the `reader` role gets a usable token. The realm's smoke clients stay disabled in production (`OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED`).

## Risks and trade-offs

- **Keycloak production mode over plain HTTP.** `start` with `KC_HTTP_ENABLED=true` and an `http://localhost` hostname works; `idp-prod-check` in PR #28 already runs it. A non-loopback bind would send tokens in clear, which is why the preflight refuses it (Open question 2).
- **Secure cookies over HTTP.** `secureCookie()` (`services/admin-ui/src/lib/auth/session.ts`) ignores `NODE_ENV`: it marks cookies `Secure` only when the public URL is `https:` or the request (or `x-forwarded-proto`) is HTTPS. On `http://localhost` the session cookie is therefore not `Secure`, which is acceptable only because the preflight keeps the bind on loopback. A real deployment needs TLS so the flag is set.
- **Hot reload diverges from the images.** A change that works under `next dev` can fail `next build`. `make up-d`, CI and the e2e suite still build images, so this shows before merge.
- **Compose version.** `!reset` raises the minimum Compose version for `local-prod` only, to v2.24.0. `dev` keeps v2.17.0.
- **Dependency timing.** If `restrict-dynamic-client-registration` slips, this change waits; shipping without it would publish a production-shaped stack with open registration.

## Migration plan

Nothing migrates. `dev` is unchanged. A developer runs `make local-prod-init` once, then `make up-local-prod`. `make down-local-prod` stops it; `make down-local-prod V=1` also deletes its volumes. Rollback is deleting the new files and targets.

## Open questions

1. **Hot reload as an overlay or as the default `dev`.** Default taken: an opt-in overlay (`make up-hot`), so CI, smoke and the benchmark keep running built images. The owner may prefer the roadmap's literal wording.
2. **LAN access.** Default taken: the preflight refuses a non-loopback `OPENCG__BIND_ADDRESS`, because `local-prod` has no TLS. Allowing it would need a TLS proxy, which is `add-helm-chart` territory.
3. **External IdP.** Default taken: `local-prod` always uses the bundled Keycloak. Pointing it at an external issuer is left to `add-helm-chart`.
4. **Valkey and Qdrant authentication.** Default taken: none, since neither publishes a port and both sit on the compose network. Turning on `requirepass` and a Qdrant API key would change the services' settings and is a separate item.
5. **A live CI job.** Default taken: none; `make smoke-local-prod` runs by hand before release. A nightly job could follow if the owner wants it.
6. **Staging.** Default taken: the profile forces `production` only. A `staging` variant would differ only in that value.
