# add-alerting

Roadmap item: [`add-alerting`](../../../ROADMAP.md#add-alerting)

Status: proposed. Implementation waits for the owner's approval.

## Why

Roadmap item `add-alerting` (Next band, Size M, capability `observability`, depends on `add-log-aggregation`; source: `add-observability-stack` non-goals and the README's "Not in v0" list). Its problem: dashboards exist, but nothing alerts on errors, latency or cost.

Today an operator learns that openCG is failing only by looking at a Grafana panel or hearing from a user. The overlay already scrapes every service, so the signals exist:

- **Provider errors** are counted in `opencg_provider_errors_total{provider,error_code}`.
- **Request errors** are counted in `opencg_requests_total{tool,outcome}`.
- **Latency** is in the `opencg_stage_latency_seconds{stage}` histogram; `stage="mcp"` times a whole MCP tool call.
- **Cost** is in `opencg_cost_usd_total{provider,model,tenant}`, and tokens the price table can't price are in `opencg_cost_unpriced_tokens_total{provider,model}`.
- **Policy-unavailable responses are not counted.** When OPA can't give a decision, the pipeline fails closed with HTTP 503 `policy_unavailable` and writes an audit row, but no metric records it. So the one outage that blocks every user at once is the one Prometheus can't see.

**Why a Next item now:** the owner asked (2026-12-08) for the whole roadmap to be executed, each pull request merged in order. This change touches no retrieval logic: one counter in the pipeline's fail-closed paths, and configuration in the opt-in overlay. It builds on `add-log-aggregation` (draft PR #54) because both edit the overlay compose file, `prometheus.yml`, the Grafana datasources and the Observability section of `docs/OPERATIONS.md`.

## What Changes

- **One new metric family.** `opencg_policy_unavailable_total{service,action}` counts responses answered with `policy_unavailable`. It is defined in `packages/shared-py/src/opencg_shared/metrics.py` and incremented at every fail-closed site: inside the shared `make_guard` dependency with its `service` argument (so both the pipeline and the ingestion service count every non-retrieve action), at both `/retrieve` branches in `app.py` (the early `request.state.policy_unavailable` path and the entitlement-stage `except PolicyUnavailable`), and in the admin entity filter `_allowed_ids` (which also serves `POST /search/vector`). `action` is always `ROUTE_ACTIONS[(method, route)]` for the request, so it is bounded.
- **Prometheus alert rules as code.** `infra/prometheus/rules/opencg.rules.yml` holds one rule group with eight alerts: scrape target down, request error ratio, provider errors, policy unavailable, MCP tool-call p95 latency, rolling 24-hour cost, unpriced tokens, and an always-firing watchdog that proves the alert path works. Thresholds are constants in the file with documented defaults (design D4).
- **Offline rule tests.** `infra/prometheus/rules/opencg.rules.test.yml` is a `promtool test rules` file. Every alert has at least one case that fires with its exact labels and annotations, and one healthy case that stays silent.
- **A static check, `make check-alerts`, in `make ci-static`.** `scripts/check-alerts.py` fails when a rule queries an `opencg_*` metric the shared module doesn't define, an alert lacks a severity, summary, description or runbook link, a runbook anchor is missing from `docs/OPERATIONS.md`, an annotation template uses a label outside the allowlist, an alert has no firing test, or a tested alert's labels fall outside the allowlist. It then runs `promtool check rules`, `promtool test rules` and `amtool check-config` through the pinned overlay images. It skips the Docker steps locally when Docker is missing, but fails in CI.
- **Alertmanager in the overlay only.** `infra/compose/docker-compose.observability.yml` adds Alertmanager at a pinned tag, on loopback port 9093 (`OPENCG__ALERTMANAGER__HOST_PORT`), with a named volume. Prometheus loads the rules and sends alerts to it. The shipped `infra/alertmanager/alertmanager.yml` routes everything to receivers with no integrations, so nothing leaves the machine until the operator adds one. An operator points `OPENCG__ALERTMANAGER__CONFIG` at their own config file to add email, Slack or webhook receivers, keeping secrets in files outside the repository.
- **Alerts in Grafana.** A provisioned Alertmanager datasource with the fixed UID `opencg-alertmanager` lets operators see, silence and inspect alerts in Grafana. Prometheus evaluates the rules; Grafana does not evaluate any (design D1).
- **Notifications carry no content.** Alert labels and annotations come only from bounded metric labels on an allowlist (`job`, `tool`, `stage`, `provider`, `model`, `error_code`, `action`) and the alert's value. No query text, document text, tenant, principal, correlation ID or secret can reach a receiver.
- **End-to-end check in `make smoke-obs`.** After the existing overlay checks, the smoke checks that Alertmanager is ready, that Prometheus has loaded the `opencg` rule group with every rule healthy and Alertmanager as an active target, that the watchdog alert reaches Alertmanager, that no alert in Alertmanager carries the smoke's query text or a bearer token, and that Grafana provisions the Alertmanager datasource. The CI `observability` job pulls the Alertmanager image.
- **Docs.** `docs/OPERATIONS.md` gains an "Alerts" part in Observability (what each alert means and what to do, one anchor per alert; adding a receiver; silencing; changing a threshold; ports and RAM), plus `.env.example`, `make help`, the README's observability line, `CONTRIBUTING.md`, the CHANGELOG and the four agent guides.

Not in this change: log-based alerts in Loki (no Loki ruler); alerting on OPA, Postgres, Qdrant or Valkey internals (they aren't scraped); per-tenant budgets; Grafana-managed alert rules or contact points; paging integrations shipped preconfigured; fault-injection runs that break the alert path and confirm smoke goes red (that is the `add-observability-negative-checks` runner's job, which can gain a case later); anything in the default `dev` stack or the CI `stack` job.

**Roadmap Scope adjustment.** The item says "Grafana contact points". This change routes notifications through Alertmanager receivers instead, and adds four alerts the scope doesn't name: `OpencgTargetDown` and `OpencgRequestErrors`, because without them a dead service or a failing tool raises no alert at all; `OpencgUnpricedTokens`, because the cost alert is blind to tokens the price table can't price; and `OpencgAlertingWatchdog`, which always fires to prove the delivery path works. All are within the item's Problem ("errors, latency or cost"). The roadmap item's Scope is updated in this PR to match (design D1, D3).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `observability`: adds the policy-unavailable metric family, the alert rules and their content rule, offline rule tests and the `check-alerts` lint, Alertmanager in the overlay with its ports, retention and receiver configuration, the Grafana Alertmanager datasource, and the alerting docs.
- `smoke-testing`: the observability smoke also verifies the rule group, the Prometheus-to-Alertmanager path, the watchdog alert, alert content and the Grafana datasource.

## Impact

- **Python:** `opencg_shared/metrics.py` gains `POLICY_UNAVAILABLE` and `record_policy_unavailable(service, action)`; `services/pipeline/src/opencg_pipeline/security.py` (inside `make_guard`, which the ingestion service also uses), `app.py` and `admin_routes.py` call it where they answer 503 `policy_unavailable`. The ingestion service needs no code change. New `scripts/check-alerts.py` and `scripts/tests/test_check_alerts.py`.
- **Infra:** new `infra/prometheus/rules/opencg.rules.yml`, `infra/prometheus/rules/opencg.rules.test.yml`, `infra/alertmanager/alertmanager.yml`; changed `infra/prometheus/prometheus.yml` (`rule_files`, `alerting`, an `alertmanager` scrape job), the overlay compose file (Alertmanager service and volume, the rules mount), `infra/grafana/provisioning/datasources/datasources.yaml`. The base compose file and `infra/otel/` are unchanged.
- **Checks and CI:** `Makefile` (`check-alerts`, added to `ci-static`; `up-obs`, `down-v` and `help` texts), `.github/workflows/ci.yml` (`static` runs `make check-alerts` with Docker; `observability` pulls the Alertmanager image), `tests/smoke/run.sh` and `tests/smoke/lib.sh`.
- **Behaviour change for operators:** with the overlay on, Prometheus evaluates alerts and Alertmanager holds them; nothing is sent anywhere until the operator configures a receiver. The overlay needs about 30 to 50 MB more RAM. The default stack gains only the new counter on the pipeline's `/metrics`.
- **No database, API, MCP tool or policy change.** No model calls, so no token accounting is involved.
- **Overlap with in-flight work:** PR #54 (`add-log-aggregation`) is the base. `add-observability-negative-checks` is a later neighbour (its proposal is on its own branch, not in flight here); its only overlap is the smoke runner, where it touches `tests/smoke/lib.sh` in a different place. No other open PR touches `metrics.py`, `infra/prometheus`, `infra/grafana` or the overlay.
- **Rollback:** revert the change. The `alertmanager-data` volume is deleted by `make down-v`.
