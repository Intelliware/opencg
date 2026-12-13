## 0. Roadmap and approval

- [x] 0.1 Set the `isolate-service-env` item in `ROADMAP.md` to `proposed`
- [x] 0.2 Proposal passes blind review; record the approval and set the item to `in-progress`

## 1. The static check

- [x] 1.1 `scripts/check-service-env.py` (design D2, D3): load every compose file in `infra/compose/` with PyYAML's safe loader; compute each openCG service's read set (Node: quoted names and `env.NAME` reads in non-test `src/`; Python: import closure from the entry points, quoted UPPER_SNAKE names, `cfg.` and `load_config().` paths expanded to `OPENCG__…` leaves by walking `opencg_shared.config.openCGConfig`, a sub-model's property or method reading that sub-model, the table of top-level methods with `embeddings_endpoint()`); apply the five service rules (with the wiring table: `PROMETHEUS_MULTIPROC_DIR` for ingestion) and the `.env.example` rule; print one line per problem and exit 1, or one `✓` line
- [x] 1.2 `scripts/tests/test_check_service_env.py`, the read-set and parsing tests on small synthetic trees: configuration paths (a leaf path reads one setting, a sub-tree path all of them, a sub-model's property its sub-model, lists of objects none, unknown paths fail); `<<` merges, single and listed, and list-form `environment:`; `.env.example` assignments, active and commented, and prose that is not one; Node reads (quoted, `env.NAME`, `process.env.NAME`) and mentions that are not reads (messages, prefixes such as `"OPENCG__"`, block and whole-line comments, tests, stories, `test-*.ts`); the Python import closure, `cfg.` paths and the `cfg` name rule
- [x] 1.2b The rule tests, which need the compose change to pass first, land with phase 2: each rule fails on a counter-example built in a temporary copy of the compose files, template or sources (env_file, an extra key in the base file and in an overlay, a missing key, ingestion without `PROMETHEUS_MULTIPROC_DIR`, a refused name, a missing sub-tree leaf, a dead template line, a host-side name whose reader no longer mentions it, a config variable not named `cfg`, an unknown `cfg.` path); the read-set rules (a name inside a message is not a read; a quoted prefix such as `"OPENCG__"` is not a name; a name in a block or whole-line comment is not a read; a config held as `x = request.app.state.cfg` or `x = cfg` fails the name rule; a setting given only through `<<: *anchor` or `<<: [*a, *b]` counts as given; a list-form `environment:` is read like a mapping; tests, stories and `test-*.ts` are skipped; a leaf path reads one setting, a sub-tree path all of them; lists of objects give no setting); the check never opens `.env` or `.env.keycloak`
- [x] 1.3 `Makefile`: `check-service-env` target (`uv run --package opencg-shared python scripts/check-service-env.py`), in `.PHONY` and `ci-static`
- [x] 1.4 `.github/workflows/ci.yml`: `make check-service-env` in the `static` job, after `make check-dashboards`

## 2. Compose and template

- [x] 2.1 `infra/compose/docker-compose.yml` (design D1): remove the four `env_file` lines; keep every existing `${NAME:-default}` entry; add each read setting as a bare key, through `x-opencg-auth-env` (what all four read), a new `x-opencg-python-env` (what the pipeline and ingestion share) and per-service keys; update the header comments
- [x] 2.2 `.env.example` (design D5): each section's comment names the services that read it; remove `OTEL_SERVICE_NAMESPACE`, `OPENCG__ADMIN_UI__URL` and `# OTEL_LOG_LEVEL`; the Keycloak note drops "because compose loads `.env` into every service", and the client secret's note says only the admin UI and Keycloak refuse its `dev-only-` value
- [x] 2.3 `make check-service-env` passes, and a test asserts the real repository passes; check the overlays (`oidc`, `smoke`, `e2e`, `demo`, `observability`) need no change
- [x] 2.4 `.github/workflows/ci.yml`: the stack job's bake comment no longer mentions `env_file`

## 3. Smoke

- [x] 3.1 `tests/smoke/lib.sh`: `check_service_env`, defined after `check_keycloak_secret_isolation` (design D4): running services from `ps --services --status running` that `config` lists; expected names with a value from `config --format json` through a stdlib `python3` filter on stdin that prints names only; image names from the container's image ID; fail on an extra or a missing name, naming the service and the names only; fail when `ps` or `config` fails or the four openCG services aren't all running
- [x] 3.2 `tests/smoke/run.sh`: call it right after the Keycloak check, in both auth modes, with a `pass` line
- [x] 3.3 `scripts/tests/test_smoke_service_env.py`, with a stub `docker` as in `test_smoke_keycloak_env.py`: passes on a matching stack; an extra name; a name set by the image; a missing valued name (stale container); `HOSTNAME` in the container but not the image passes; a bare key with no value missing is fine, but held by the container fails; an orphan service not in the configuration is skipped; a failing `ps` and a stack without one of the four openCG services fail; no value from the stubbed `config` output or `inspect` reaches stdout or stderr; a failing `config` fails the check

## 4. Messages

- [x] 4.1 Reword the reason in `scripts/keycloak-env.sh`'s header comment and leftover refusal and in the Keycloak-only message of `packages/shared-py/src/opencg_shared/auth.py`, `services/mcp-server/src/config.ts` and `services/admin-ui/src/lib/auth/config.ts` (design D5); rules, names and links unchanged. Update any test asserting the old wording

## 5. Docs and agent guides

- [x] 5.1 `docs/OPERATIONS.md`, Configuration: how settings reach each service, where that is decided, the shell winning over `.env`, the steps to add a setting, and a troubleshooting row for a setting with no effect; fix the sentences in the Keycloak sections that say `.env` reaches every openCG service (`:89`, `:165`, the `… reached this service` troubleshooting row)
- [x] 5.2 `AGENTS.md` and its three mirrors: a "Compose environment" convention after "Compose ports"; the Secrets bullet's reason; `check-service-env.py` in Where stuff lives. Run `make check-agent-guides`
- [x] 5.3 `CONTRIBUTING.md`: `make check-service-env` next to the other checks
- [x] 5.4 `CHANGELOG.md`: an Unreleased entry with the behaviour changes (design Risks) and the migration
- [x] 5.5 `make check-docs`

## 6. Verify offline

- [x] 6.1 `make lint typecheck`, `make test` (including `test-scripts`), `make check-agent-guides check-docs check-dashboards check-roadmap check-bench-workflows check-service-env`
- [x] 6.2 `openspec validate isolate-service-env --strict`; the secret grep in AGENTS.md over the branch's diff

## 7. Verify on the live stack (owner or CI)

- [x] 7.1 `make up-d`, then `make smoke` (oidc, the default) and `OPENCG_TEST_AUTH_MODE=none make smoke`: both pass, including `check_service_env` for every running service (Done: covered by the combined `development` stack, which includes this change. `make smoke` and `make e2e` passed in `oidc` and `none` modes (`add-mcp-connect-page` task 4.3, 2026-12-13), and smoke, e2e and smoke again passed after `make down-v` (`fix-legal-fixture-prune` task 3.3, 2026-12-12). Smoke's `check_service_env` runs for every running service.)
- [ ] 7.2 `make e2e`, `make demo-up && make demo-smoke`, and `make up-obs && make smoke-obs`: all pass
- [ ] 7.3 With `OPENCG__PROVIDERS__CHAT__API_KEY` set in `.env`: `docker inspect` shows the name (names only, for example `docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' <container> | sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p'`, which lists set names only) in the ingestion container only; `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` only in `admin-ui` and `keycloak`
- [ ] 7.4 With `OPENCG__ADMIN_UI__PASSWORD=x` added to `.env`: `make up-d` exits non-zero, and `docker inspect --format '{{.State.ExitCode}}' opencg-pipeline-1` is non-zero with the stopgap message in `docker logs opencg-pipeline-1`; `docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev up --no-deps --exit-code-from admin-ui admin-ui` exits non-zero with the admin UI's stopgap message; remove the line and `make up-d` again
- [ ] 7.5 CI `static`, `stack`, `observability` and `dependency-review` pass on the pull request

## 8. Finish

- [x] 8.1 After `split-keycloak-env` is archived (this delta refers to `.env.keycloak.example`, which it adds to `identity-access`), run `openspec archive isolate-service-env` and delete the item from `ROADMAP.md` in the same pull request (Done: `split-keycloak-env` was archived on 2026-12-10; this change was archived on 2026-12-13.)

## Disposition at archive (2026-12-13)

| Task | Disposition |
|---|---|
| 7.1 Smoke in both auth modes | Covered by the combined `development` stack runs (smoke and e2e, both auth modes) |
| 7.2 `demo-smoke` and `smoke-obs` (e2e is covered) | Carried to roadmap `run-live-stack-checks` |
| 7.3 Chat API key reaches only the services that read it | Carried to roadmap `run-live-stack-checks` |
| 7.4 Admin UI password stopgap refusal | Carried to roadmap `run-live-stack-checks` |
| 7.5 CI checks | Carried to roadmap `run-live-stack-checks`: `stack` and `observability` are skipped on pull requests into `development` |
| 8.1 Archive | Done |
