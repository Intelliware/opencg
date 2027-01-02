# Tasks: add-alerting

Each phase is one builder session. Run the named tests at the end of each phase. Never add Prometheus, Tempo, Grafana, Loki or Alertmanager to `infra/compose/docker-compose.yml` or the CI `stack` job.

## 1. Policy-unavailable counter

- [x] 1.1 Add `POLICY_UNAVAILABLE = Counter("opencg_policy_unavailable_total", ..., labelnames=("service", "action"))` and `record_policy_unavailable(service, action)` to `packages/shared-py/src/opencg_shared/metrics.py`.
- [x] 1.2 Add one pipeline helper (in `services/pipeline/src/opencg_pipeline/security.py`) that records the counter and returns the 503 `policy_unavailable` `HTTPException`; use it at every site: inside `make_guard` with its `service` argument (every non-retrieve action, in both the pipeline and the ingestion service), `/retrieve` in `app.py` (both the early `request.state.policy_unavailable` path and the entitlement-stage `except PolicyUnavailable`), and `_allowed_ids` in `admin_routes.py` (entities and `POST /search/vector`). `action` is `ROUTE_ACTIONS[(request.method, route.path)]` for the request, never `_allowed_ids`' `tool` argument; keep the existing audit rows and response bodies unchanged.
- [x] 1.3 Confirm the ingestion service's fail-closed path is covered by the shared guard (`make_guard("ingestion", ROUTE_ACTIONS)` in `services/ingestion/src/opencg_ingestion/server.py`); add an ingestion test that a `PolicyUnavailable` increments `{service="ingestion"}` (counters are multiprocess-safe).
- [x] 1.4 Tests: `packages/shared-py/tests/` (family defined, labels), `services/pipeline/tests/` (each site, including both `/retrieve` branches and `POST /search/vector`, increments once with the right `action` using the fake OPA from `opencg_shared.testing`; an allowed request does not). Run `uv run pytest -q packages/shared-py services/pipeline`.
- [x] 1.5 Add `opencg_policy_unavailable_total` to the metric catalogue in `docs/OPERATIONS.md` (Observability → Metric catalogue).

## 2. Alert rules and offline tests

- [x] 2.1 Write `infra/prometheus/rules/opencg.rules.yml`: group `opencg`, the eight alerts of design D3 with the labels, `for` durations, `severity` and `summary` / `description` / `runbook` annotations, each threshold commented. Expressions aggregate with `sum by (...)` over allowlisted labels only (design D5).
- [x] 2.2 Write `infra/prometheus/rules/opencg.rules.test.yml` (`rule_files: [opencg.rules.yml]`, `evaluation_interval: 15s`): for each alert, a firing case with exact `exp_labels` and `exp_annotations`, and (except the watchdog) a silent case; include the low-traffic guards for `OpencgRequestErrors` and `OpencgToolLatencyHigh`, a counter reset for `OpencgDailyCostHigh`, and input series that carry extra labels (`instance`, `tenant`) to prove aggregation drops them.
- [x] 2.3 Run both by hand: `docker run --rm --entrypoint promtool -v "$PWD/infra/prometheus/rules:/r:ro" prom/prometheus:v3.15.1 test rules /r/opencg.rules.test.yml` (a plain `docker run`, not the compose stack).

## 3. `make check-alerts`

- [x] 3.1 Factor the metric-name discovery and the pinned-image lookup in `scripts/check-dashboards.py` into helpers both scripts can import (keep `check-dashboards.py`'s behaviour and tests unchanged).
- [x] 3.2 Write `scripts/check-alerts.py` per design D8: static checks (defined metrics incl. histogram suffixes, allowlist `up` and the `vector()` function; severity values; three annotations; runbook anchors resolve against `docs/OPERATIONS.md` headings; template labels allowlisted; every alert has a firing test; `exp_labels` keys allowlisted), then `promtool check rules`, `promtool test rules` and `amtool check-config infra/alertmanager/alertmanager.yml` in the images read from the overlay compose file. Skip the tool steps without Docker unless `CI` is set, then fail.
- [x] 3.3 `scripts/tests/test_check_alerts.py` with fixtures under `scripts/tests/fixtures/`: unknown metric, missing runbook anchor, `$labels.tenant` in a template, alert without a test, disallowed `exp_labels` key, CI-without-Docker failure, and a clean pass. Run `uv run pytest -q scripts/tests/test_check_alerts.py scripts/tests/test_check_dashboards.py`.
- [x] 3.4 `Makefile`: `check-alerts` target with a `##` help line; add it to `ci-static`. `.github/workflows/ci.yml`: make sure the `static` job runs it with Docker available.
- [x] 3.5 The runbook anchors exist only after phase 5; until then, stub the alert headings in `docs/OPERATIONS.md` so the check passes, and fill them in phase 5.

## 4. Alertmanager, Prometheus wiring and Grafana

- [x] 4.1 Write `infra/alertmanager/alertmanager.yml` (design D6): `default` and `watchdog` receivers with no integrations, route grouping and timings, the watchdog's own route. Add `infra/alertmanager/*.local.yml` to `.gitignore`.
- [x] 4.2 `infra/compose/docker-compose.observability.yml`: `alertmanager` service (pinned `prom/alertmanager` tag per design D7, config mounted from `${OPENCG__ALERTMANAGER__CONFIG:-../alertmanager/alertmanager.yml}`, `alertmanager-data` volume, loopback port `${OPENCG__ALERTMANAGER__HOST_PORT:-9093}`, `/-/ready` healthcheck, profile `dev`); Prometheus mounts `${OPENCG__PROMETHEUS__RULES_DIR:-../prometheus/rules}` read-only at `/etc/prometheus/rules` and depends on Alertmanager; Grafana depends on Alertmanager.
- [x] 4.3 `infra/prometheus/prometheus.yml`: `rule_files: [/etc/prometheus/rules/*.rules.yml]`, `alerting.alertmanagers` → `alertmanager:9093`, scrape job `alertmanager`. Confirm `make check-dashboards` (which runs `promtool check config` on the mounted directory) still passes.
- [x] 4.4 `infra/grafana/provisioning/datasources/datasources.yaml`: Alertmanager datasource, UID `opencg-alertmanager`, `implementation: prometheus`, `handleGrafanaManagedAlerts: false`.
- [x] 4.5 `Makefile`: update `up-obs`, `down-v` and `smoke-obs` help text to name Alertmanager. `.env.example`: `OPENCG__ALERTMANAGER__HOST_PORT`, `OPENCG__ALERTMANAGER__CONFIG`, `OPENCG__PROMETHEUS__RULES_DIR`, commented, in the observability block.
- [x] 4.6 Validate offline: `docker compose -f infra/compose/docker-compose.yml -f infra/compose/docker-compose.observability.yml --profile dev config -q` with a throwaway project name (`-p opencg-alerting-check`), and `make check-alerts`. Do not start anything.

## 5. Smoke and docs

- [x] 5.1 `tests/smoke/lib.sh`: helpers for Alertmanager readiness, the rules API, the Alertmanagers API, the alerts API and the Grafana datasource lookup (next to the existing overlay helpers, not where `add-observability-negative-checks` adds `SMOKE_COMPOSE_EXTRA`).
- [x] 5.2 `tests/smoke/run.sh` (overlay block only): the checks of the smoke-testing spec, including the content check against the smoke's query text and `Bearer `. `.github/workflows/ci.yml` `observability` job: pull the Alertmanager image and include Alertmanager's logs in the failure evidence.
- [x] 5.3 `docs/OPERATIONS.md` (read `docs/STYLE.md` first): an "Alerts" part in Observability with one heading per alert matching its `runbook` anchor (what it means, likely causes, first steps), receivers with secrets in files (example using `url_file`), silencing in Alertmanager or Grafana, changing thresholds and the rules override, rolling-day cost, ports, retention and RAM; extend troubleshooting (rule group missing, Alertmanager not active).
- [x] 5.4 README observability line, `CONTRIBUTING.md` (smoke table and `check-alerts`), `CHANGELOG.md` (with the Alertmanager tag), and the four agent guides (`AGENTS.md`, `CLAUDE.md`, `.cursor/rules/opencg.mdc`, `.github/copilot-instructions.md`): stack-table observability row, a convention line ("alert rules query only shared metric families, allowlisted labels only; `make check-alerts`"), and `infra/alertmanager/`, `infra/prometheus/rules/` in "Where stuff lives". Run `make check-agent-guides check-docs`.

## 6. Verify and archive

- [x] 6.1 `make ci-static` passes (includes `check-alerts`, `check-dashboards`, `check-docs`, `check-roadmap`, `openspec-validate`). (Covered by CI run 49646261738 on `development` at `1956ec0d` (2026-12-15), which includes this change: `static` (`make ci-static`), `stack` (`make smoke`, `make e2e` and `make demo-smoke`, `oidc` mode), `observability` (`make smoke-obs`) and `observability-negative` (`make smoke-obs-negative`) all passed.)
- [ ] 6.2 Owner, against the live stack: `make up-d && make smoke && make e2e` (no Alertmanager or Prometheus container started), then `make up-obs && make smoke-obs` (alert checks green). Confirm the watchdog is visible in Grafana's alert list via `opencg-alertmanager`.
- [ ] 6.3 Owner: with OPA stopped briefly on a non-shared stack, confirm `OpencgPolicyUnavailable` fires after about two minutes and resolves after OPA returns.
- [x] 6.4 When the change ships: `openspec archive add-alerting` and delete the `add-alerting` item from `ROADMAP.md` in the same PR. (Done: archived on 2026-12-15.)

## Disposition at archive (2026-12-15)

| Task | Disposition |
|---|---|
| 6.1 `make ci-static` | Covered by CI run 49646261738 |
| 6.2 Smoke, e2e, `smoke-obs`; watchdog in Grafana | Smoke, e2e and `smoke-obs` (alert checks) covered by CI run 49646261738; the Grafana watchdog look is carried to roadmap `run-live-stack-checks` |
| 6.3 `OpencgPolicyUnavailable` fires and resolves with OPA stopped | Carried to roadmap `run-live-stack-checks` |
| 6.4 Archive | Done |
