# Design: add-alerting

## Context

The opt-in observability overlay (`make up-obs`) runs Prometheus `v3.15.1`, Tempo, Grafana and, after `add-log-aggregation`, Loki. Prometheus scrapes the pipeline, the ingestion service, the MCP server, the collector, Tempo and Loki every 15 seconds and already sets `evaluation_interval: 15s`, but it loads no rules and knows no Alertmanager. Grafana has six dashboards and no alerting configuration.

The metric families an alert needs already exist, except one: when OPA can't decide, the services answer 503 `policy_unavailable` from four places and record nothing in Prometheus: the shared `make_guard` dependency in `security.py` for every non-retrieve action (the pipeline builds it with `make_guard("pipeline", ...)`, the ingestion service with `make_guard("ingestion", ...)` in `services/ingestion/src/opencg_ingestion/server.py`); `/retrieve` in `app.py`, twice (the early `request.state.policy_unavailable` path set by the guard, and the entitlement stage's `except PolicyUnavailable`); and `_allowed_ids` in `admin_routes.py`, which serves `GET /entities`, `GET /entities/{id}` and `POST /search/vector`.

The project's rules constrain the design:

- The overlay is opt-in. The default `dev` stack and the CI `stack` job must start no Prometheus, Tempo, Grafana, Loki or Alertmanager.
- Every `opencg_*` metric a dashboard queries must be defined in the shared metrics module, and `make check-dashboards` enforces it. Alert rules need the same discipline.
- Metric labels never hold query text, principals, entity IDs or correlation IDs. Logs never hold content or secrets (`add-log-aggregation`). Notifications leave the machine, so they need a rule at least as strict.
- Rules must be testable offline.

## Goals / Non-Goals

**Goals:** alerts on scrape targets, request errors, provider errors, policy unavailability, latency and cost; rules tested offline in `make ci-static`; a notification path that is safe by default and easy to point at a real receiver; an end-to-end check in `make smoke-obs`.

**Non-Goals:** log-based alerts; alerting on Postgres, Qdrant, Valkey or OPA internals; per-tenant budgets; SLO burn-rate alerting; Grafana-managed rules; shipping a preconfigured paging integration; fault-injection runs for the alert path.

## Decisions

### D1. Prometheus evaluates; Alertmanager routes; Grafana shows

Rules live in a Prometheus rule file. Prometheus sends firing alerts to an Alertmanager in the overlay, which groups, silences and routes them to receivers. Grafana gets an Alertmanager datasource so operators can see and silence alerts beside the dashboards.

*Why:* Prometheus rule files are plain YAML that `promtool test rules` can unit-test without a running stack, which is the offline-testability requirement. Grafana-managed rules live in Grafana's database or in provisioning files whose evaluation can only be tested against a running Grafana. Alertmanager is the standard receiver for Prometheus rules, small (tens of MB of RAM) and validated offline by `amtool check-config`.

*Alternatives:* (a) Grafana-managed rules and contact points, as the roadmap item words it: no offline tests, and contact-point secrets would sit in Grafana provisioning. (b) Prometheus rules with Grafana's built-in Alertmanager as the receiver: Grafana requires sign-in, so Prometheus would need Grafana credentials, and the path is less common and harder to test. (c) Rules only, no Alertmanager: Prometheus can't notify anyone by itself. The roadmap item's Scope is reworded in this PR.

### D2. Count policy-unavailable responses with one new counter

`opencg_policy_unavailable_total{service,action}`, a counter in `opencg_shared.metrics`, incremented once per response answered with `policy_unavailable`. `service` is `make_guard`'s `service` argument (`pipeline` or `ingestion`), and `pipeline` at the `app.py` and `admin_routes.py` sites. `action` is always `ROUTE_ACTIONS[(request.method, route.path)]` for the request being answered (`retrieve` for `/retrieve`, `search.vector` for `POST /search/vector`, the entities read action for `/entities`), never the OPA `tool` argument such as `entity.list`, so it is bounded and matches the guard's own decision.

*Why:* it is the only alert signal with no metric. Counting responses, not OPA client errors, matches what users experience, and counting at the response sites is exact. Counting inside `make_guard` covers the ingestion service with no ingestion code change, and a counter is safe in its multiprocess mode.

*Alternatives:* (a) scrape OPA's own metrics: OPA isn't scraped, and OPA being up doesn't mean the policy is loaded (`OPA returned no result` is one of the failure modes). (b) Count inside `OpaClient`: one request can call OPA several times, and the entitlement stage raises after a partial answer, so the count would not equal failed responses. (c) Derive it from `opencg_requests_total{outcome="error"}`: admin routes aren't counted there, and `error` mixes causes.

### D3. Eight alerts in one group

All in group `opencg` in `infra/prometheus/rules/opencg.rules.yml`. Defaults:

| Alert | Expression (shape) | For | Severity | Labels kept |
|---|---|---|---|---|
| `OpencgTargetDown` | `up{job=~"pipeline\|ingestion\|mcp-server"} == 0` | 2m | critical | `job` |
| `OpencgRequestErrors` | error share of `opencg_requests_total` by `tool` over 10m > 5%, with at least 10 requests | 10m | warning | `tool` |
| `OpencgProviderErrors` | `sum by (provider, error_code) (increase(opencg_provider_errors_total[10m])) >= 5` | 5m | warning | `provider`, `error_code` |
| `OpencgPolicyUnavailable` | `sum by (action) (increase(opencg_policy_unavailable_total[5m])) > 0` | 2m | critical | `action` |
| `OpencgToolLatencyHigh` | p95 of `opencg_stage_latency_seconds{stage="mcp"}` over 10m > 10 s, with at least 10 calls | 15m | warning | none |
| `OpencgDailyCostHigh` | `sum(increase(opencg_cost_usd_total[24h])) > 20` | 5m | warning | none |
| `OpencgUnpricedTokens` | `sum by (provider, model) (increase(opencg_cost_unpriced_tokens_total[1h])) > 0` | 15m | info | `provider`, `model` |
| `OpencgAlertingWatchdog` | `vector(1)` | none | none | none |

Every alert carries a `severity` label and `summary`, `description` and `runbook` annotations; `runbook` is `docs/OPERATIONS.md#<anchor>`.

*Why these:* the roadmap's four signals (provider errors, policy unavailable, latency, daily cost) plus two that keep the others honest. Without `OpencgTargetDown`, a crashed pipeline stops producing the series every other alert reads, so nothing fires. Without `OpencgRequestErrors`, a failing tool with healthy providers is silent. `OpencgUnpricedTokens` exists because the cost alert is blind to tokens the price table can't price. The watchdog always fires so the smoke and operators can see the delivery path works; its receiver sends nothing by default.

*Volume guards:* the ratio and latency alerts require a minimum number of requests so one failed call on an idle system doesn't page anyone. The latency threshold of 10 s is a histogram bucket edge.

*Daily means rolling:* `increase(...[24h])` is a rolling 24-hour window, not a calendar day; it handles counter resets on restart. The docs say so.

*Alternatives:* SLO burn-rate alerts (better at scale, but openCG has no agreed SLOs yet); one alert per pipeline stage (noisy; the MCP stage already times the whole call); per-tenant cost (puts tenant IDs in notifications; see D5).

### D4. Thresholds are constants in the rule file

Each threshold is written in the expression, with a comment and a row in the docs' alert table. An operator changes one by editing the file, or by pointing `OPENCG__PROMETHEUS__RULES_DIR` at their own rules directory (default `../prometheus/rules`).

*Why:* Prometheus rule files have no variables. Templating them at start-up would need an entrypoint script and would make `promtool test rules` test something other than what runs. The override directory keeps local edits out of git.

*Alternative:* thresholds from `opencg.yaml` exported as a gauge and compared in PromQL (`> on() opencg_alert_threshold{...}`): flexible, but it adds a metric, couples rules to service config and makes the rules harder to read. Revisit if operators ask.

### D5. Notifications carry only allowlisted labels

The only labels an alert may carry are `alertname`, `severity` and the allowlist `job`, `tool`, `stage`, `provider`, `model`, `error_code`, `action`. Every expression aggregates with `sum by (...)` (or selects `up` by `job`) so no other label survives. Annotation templates may reference only allowlisted labels (`{{ $labels.provider }}`) and `{{ $value }}` with a humanize function. `tenant`, `service` and `instance` are deliberately not on the list: tenant IDs can name a client, and instance names leak hostnames.

*Enforcement:* the `promtool` tests pin each alert's exact `exp_labels` and `exp_annotations`, so an aggregation change that lets a label through fails a test. `check-alerts.py` checks that every tested label key is on the allowlist and that annotation templates reference only allowlisted labels. The metric-label requirement already keeps query text, principals and correlation IDs out of every series, so the allowlist is a second line of defence. Alertmanager's default notification templates render only labels, annotations and the alert's generator URL (a Prometheus graph link holding the PromQL, which contains no content).

### D6. Safe-by-default receivers, operator-owned secrets

The shipped `infra/alertmanager/alertmanager.yml` has a `default` receiver and a `watchdog` receiver, both with no integrations. Routes group by `alertname` and `severity`; `group_wait` 30s, `group_interval` 5m, `repeat_interval` 4h; the watchdog routes to its own receiver with a 12h repeat. Nothing leaves the machine until the operator acts.

To notify for real, the operator sets `OPENCG__ALERTMANAGER__CONFIG` to the path of their own config file (default `../alertmanager/alertmanager.yml`). The docs show an example with a webhook or Slack receiver using Alertmanager's `*_file` fields (`url_file`, `api_url_file`, `auth_password_file`), with secrets in a file the operator mounts and never commits. `.gitignore` ignores `infra/alertmanager/*.local.yml` so a local copy beside the shipped one can't be committed by accident.

*Why:* any real receiver needs a secret. Shipping none means the repository never holds one, and the smoke never sends anything outward.

*Alternative:* an entrypoint that renders receivers from environment variables: more code, and secrets would sit in `.env`, which is broader than a single secrets file.

### D7. Alertmanager placement, ports and retention

`prom/alertmanager`, pinned to an exact tag (the newest stable release at build time that is at least two weeks old; recorded in the CHANGELOG). Published on `127.0.0.1:${OPENCG__ALERTMANAGER__HOST_PORT:-9093}` only, whatever `OPENCG__BIND_ADDRESS` says, because Alertmanager has no authentication and its API can create silences. Named volume `alertmanager-data` for silences and the notification log, with Alertmanager's default 120h retention. A healthcheck on `/-/ready`. Profile `dev`, overlay file only.

Prometheus: `rule_files: [/etc/prometheus/rules/*.rules.yml]` (the glob doesn't match the test file `opencg.rules.test.yml`), `alerting.alertmanagers` pointing at `alertmanager:9093`, and a scrape job for Alertmanager. The Prometheus service gains a read-only mount of the rules directory and `depends_on: alertmanager`.

Grafana: an Alertmanager datasource (`type: alertmanager`, `jsonData.implementation: prometheus`, UID `opencg-alertmanager`, `handleGrafanaManagedAlerts: false`). Grafana's own alert evaluation is left at its default; no Grafana rules or contact points are provisioned. `check-dashboards.py` needs no change because no dashboard queries the new datasource.

### D8. `make check-alerts`, offline, in `ci-static`

`scripts/check-alerts.py` runs in two parts:

1. **Static (always, no Docker):** parse the rule and test files; every `opencg_*` metric name in an expression (including `_bucket`, `_count` and `_sum` suffixes of histograms) must be defined in `opencg_shared.metrics`, reusing `check-dashboards.py`'s metric discovery; any other metric must be on a short list (`up`, `vector`); each alert has `severity` in {`critical`, `warning`, `info`, `none`}, the three annotations, and a `runbook` whose anchor is a heading in `docs/OPERATIONS.md`; annotation templates use only allowlisted labels; every alert appears in at least one test with non-empty `exp_alerts`; every `exp_labels` key is allowlisted.
2. **Tools (Docker):** `promtool check rules` and `promtool test rules` in the pinned `prom/prometheus` image, and `amtool check-config` in the pinned `prom/alertmanager` image, both read from the overlay compose file so the check and the stack can't drift. Without Docker the script prints "skipped" locally, as `check-dashboards.py` does; when `CI` is set it fails instead, so CI can't silently skip the tests.

*Why a separate script:* `check-dashboards.py` is about dashboards; a second script with shared helpers keeps each one small and lets its test file stay focused.

### D9. Smoke checks prove the path, not every alert

`make smoke-obs` adds: Alertmanager `/-/ready`; Prometheus `/api/v1/rules` lists group `opencg` with eight rules, all `health: ok`; `/api/v1/alertmanagers` lists one active Alertmanager; `OpencgAlertingWatchdog` appears in Alertmanager's `/api/v2/alerts` within two evaluation cycles; no alert body from Alertmanager contains the smoke's query text or a `Bearer ` token; Grafana's datasource API lists `opencg-alertmanager`. The smoke does not try to make real alerts fire: the offline tests cover each alert's logic, and forcing provider or OPA failures on a shared stack would be slow and disruptive.

## Risks / Trade-offs

- **Noisy or silent defaults.** Thresholds are guesses until the benchmark programme and real use produce numbers. → Volume guards, conservative `for` durations, documented defaults, the override directory, and Open question 1.
- **Watchdog noise.** An always-firing alert confuses an operator who adds a receiver to the default route. → It routes to its own `watchdog` receiver; the docs explain it as a dead-man's switch.
- **`check-alerts` needs Docker in CI's `static` job.** → GitHub-hosted runners have Docker; the images are small and the pull is cached by digest. Locally it skips, with a message.
- **Counter placement drift.** A new route that answers `policy_unavailable` without recording the counter would be invisible. → A unit test sends a `PolicyUnavailable` through each site; every site (the guard, both `/retrieve` branches, `_allowed_ids`) uses one helper in `security.py` that records the counter and builds the 503, so a new caller gets both.
- **Rolling 24-hour cost lags.** A spike stays above threshold for 24 hours after it stops. → Documented; the alert's `for` is short and it resolves itself.
- **Prometheus restarts lose `for` state.** → Prometheus 3 doesn't restore `for` state by default, so a pending alert's timer resets on restart and a firing alert waits its `for` again. That is acceptable for the opt-in overlay.

## Migration Plan

1. Build in the phase order of `tasks.md`; the counter ships first and is harmless in the default stack.
2. Operators upgrading with `make up-obs` get Alertmanager and the rules on the next start; no data migration.
3. Rollback: revert the PR; `make down-v` removes the `alertmanager-data` volume.

## Open Questions

1. **Threshold values.** The defaults (5% error share, 5 provider errors in 10 minutes, p95 10 s, USD 20 per rolling day) are conservative guesses. The owner may want different numbers, or a daily budget per deployment. Default: ship these and revisit after the benchmark programme's runs.
2. **Shipping a receiver example as a file.** This proposal documents example receivers in `docs/OPERATIONS.md` only. The owner may prefer a commented `infra/alertmanager/alertmanager.example.yml`. Default: docs only, so there is one home for the example.
3. **Per-tenant cost alerts.** Excluded because tenant IDs could name a client in a notification. If wanted, a later change could add them with tenant IDs mapped to opaque aliases.
4. **Log-based alerts.** Loki has a ruler, but no log signal is needed for the four roadmap signals. Default: none; a later item if a need appears.
