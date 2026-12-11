## ADDED Requirements

### Requirement: Policy-unavailable responses are counted

The shared metrics module SHALL define `opencg_policy_unavailable_total{service,action}`. A service SHALL increment it by one each time it answers a request with `policy_unavailable`, whatever the route. `action` MUST be the route's action from `ROUTE_ACTIONS`, so the label stays bounded.

#### Scenario: Retrieve fails closed

- **WHEN** OPA is unreachable and a client calls `/retrieve`
- **THEN** the response is HTTP 503 with code `policy_unavailable`
- **AND** `opencg_policy_unavailable_total{service="pipeline",action="retrieve"}` increases by one

#### Scenario: Admin route fails closed

- **WHEN** OPA returns no result and a client calls an admin route that needs a policy decision
- **THEN** the response is HTTP 503 with code `policy_unavailable`
- **AND** `opencg_policy_unavailable_total` increases by one for that route's action

#### Scenario: Ingestion route fails closed

- **WHEN** OPA is unreachable and a client calls an ingestion route
- **THEN** the response is HTTP 503 with code `policy_unavailable`
- **AND** `opencg_policy_unavailable_total{service="ingestion"}` increases by one for that route's action

#### Scenario: Allowed request not counted

- **WHEN** OPA is healthy and allows a `/retrieve` call
- **THEN** `opencg_policy_unavailable_total` does not change

### Requirement: Alert rules as code

The repository SHALL ship Prometheus alert rules in `infra/prometheus/rules/opencg.rules.yml`, in one group named `opencg`, alerting on: a scraped openCG service down, request error share, provider errors, policy-unavailable responses, MCP tool-call p95 latency, rolling 24-hour estimated cost, unpriced tokens, and an always-firing watchdog.

#### Scenario: Rule group loaded with the overlay

- **WHEN** the overlay stack is healthy
- **THEN** Prometheus's rules API lists the group `opencg` with eight alerting rules, each with health `ok`

#### Scenario: Default stack has no rules

- **WHEN** an operator runs `make up-d`
- **THEN** no Prometheus or Alertmanager container is started and no rule is evaluated

### Requirement: Alert metadata

Every alert SHALL carry a `severity` label of `critical`, `warning`, `info` or `none`, and `summary`, `description` and `runbook` annotations. `runbook` MUST name an anchor in `docs/OPERATIONS.md` that exists.

#### Scenario: Missing runbook anchor rejected

- **WHEN** an alert's `runbook` annotation names an anchor that is not a heading in `docs/OPERATIONS.md`
- **THEN** `make check-alerts` exits non-zero naming the alert and the anchor

### Requirement: Alerts query only defined metrics

Every `opencg_*` metric an alert expression queries, including a histogram's `_bucket`, `_count` and `_sum` series, SHALL be defined in `packages/shared-py/src/opencg_shared/metrics.py`. Any other metric MUST be on the check's short allowlist (`up`).

#### Scenario: Unknown metric rejected

- **WHEN** a rule queries `opencg_not_a_metric_total`
- **THEN** `make check-alerts` exits non-zero naming the rule and the metric

### Requirement: Alert notifications carry no content or secrets

An alert's labels MUST be limited to `alertname`, `severity` and the allowlist `job`, `tool`, `stage`, `provider`, `model`, `error_code`, `action`. Annotation templates MUST reference only those labels and the alert's value. No alert MAY carry query text, document text, a tenant, a principal, a correlation ID or a secret.

#### Scenario: Disallowed label in a template rejected

- **WHEN** an annotation template references `{{ $labels.tenant }}`
- **THEN** `make check-alerts` exits non-zero naming the alert and the label

#### Scenario: Aggregation keeps only allowlisted labels

- **WHEN** the rule tests feed `opencg_provider_errors_total` series that also carry `instance` and `job` labels
- **THEN** the firing `OpencgProviderErrors` alert carries exactly `alertname`, `severity`, `provider` and `error_code`

### Requirement: Offline alert rule tests

The repository SHALL ship `promtool` unit tests in `infra/prometheus/rules/opencg.rules.test.yml`. Every alert MUST have at least one test where it fires with exact labels and annotations, and every alert except the watchdog MUST have one where healthy series keep it silent.

#### Scenario: Provider errors fire

- **WHEN** the test feeds six provider errors for one provider and error code within ten minutes
- **THEN** `OpencgProviderErrors` fires for that provider and error code after its `for` duration

#### Scenario: Low traffic does not page

- **WHEN** the test feeds one failed request and no successful ones in ten minutes
- **THEN** `OpencgRequestErrors` does not fire

#### Scenario: Alert without a test rejected

- **WHEN** an alert is added to the rule file with no firing test case
- **THEN** `make check-alerts` exits non-zero naming the alert

### Requirement: Alert check in static CI

`make check-alerts` SHALL run the static checks, then `promtool check rules`, `promtool test rules` and `amtool check-config` in the images pinned in the overlay compose file. It SHALL be part of `make ci-static`. Without Docker it MAY skip the tool steps locally, but MUST fail when the `CI` variable is set.

#### Scenario: Failing rule test fails CI

- **WHEN** a pull request changes a threshold so a firing test no longer fires
- **THEN** the `static` job fails at `make check-alerts`

#### Scenario: No silent skip in CI

- **WHEN** `CI=true` and Docker is not available
- **THEN** `make check-alerts` exits non-zero saying the tool steps could not run

### Requirement: Alertmanager in the overlay only

The overlay SHALL add Alertmanager at a pinned image tag, and Prometheus SHALL load the rule files and send alerts to it. The default `dev` stack and the CI `stack` job MUST NOT start Alertmanager. `make down` SHALL remove its container and `make down-v` its named volume.

#### Scenario: Prometheus sends to Alertmanager

- **WHEN** the overlay stack is healthy
- **THEN** Prometheus's Alertmanagers API lists one active Alertmanager

#### Scenario: Teardown removes Alertmanager

- **WHEN** an operator runs `make down-v` after `make up-obs`
- **THEN** no Alertmanager container or `alertmanager-data` volume remains

### Requirement: Alertmanager stays on loopback

Alertmanager MUST publish only on `127.0.0.1:${OPENCG__ALERTMANAGER__HOST_PORT:-9093}`, whatever `OPENCG__BIND_ADDRESS` is, and Prometheus SHALL scrape it.

#### Scenario: Non-loopback bind ignored

- **WHEN** `.env` sets `OPENCG__BIND_ADDRESS=0.0.0.0` and an operator runs `make up-obs`
- **THEN** Alertmanager is published only on `127.0.0.1`

### Requirement: Safe default receivers

The shipped Alertmanager config SHALL route every alert to receivers with no integrations, so nothing is sent off the machine. `OPENCG__ALERTMANAGER__CONFIG` SHALL select another config file. The repository MUST NOT contain a receiver secret.

#### Scenario: Nothing sent by default

- **WHEN** the overlay runs with the shipped config and an alert fires
- **THEN** the alert is visible in Alertmanager and no notification is sent to any integration

#### Scenario: Operator config used

- **WHEN** `.env` sets `OPENCG__ALERTMANAGER__CONFIG` to a valid config file with a webhook receiver
- **THEN** Alertmanager loads that file and routes alerts to the webhook

### Requirement: Watchdog alert

The rules SHALL include `OpencgAlertingWatchdog`, which always fires with severity `none` and routes to its own receiver, so an operator can see that evaluation and delivery work.

#### Scenario: Watchdog reaches Alertmanager

- **WHEN** the overlay has run for two evaluation intervals
- **THEN** Alertmanager's alerts API lists `OpencgAlertingWatchdog` as active

### Requirement: Alerts visible in Grafana

Grafana SHALL provision an Alertmanager datasource with the fixed UID `opencg-alertmanager`. Grafana MUST NOT be provisioned with alert rules or contact points of its own.

#### Scenario: Datasource provisioned

- **WHEN** the overlay stack starts
- **THEN** Grafana's datasource API lists `opencg-alertmanager` pointing at the overlay's Alertmanager

### Requirement: Alerting documented

`docs/OPERATIONS.md` SHALL describe each alert with what it means and what to do, under one anchor per alert, plus adding a receiver with secrets kept in files, silencing, changing a threshold, ports and RAM. `.env.example` and `make help` SHALL name the new settings.

#### Scenario: Runbook covers every alert

- **WHEN** a reviewer follows each alert's `runbook` annotation
- **THEN** it lands on a section of `docs/OPERATIONS.md` that explains the alert and the first steps to take
