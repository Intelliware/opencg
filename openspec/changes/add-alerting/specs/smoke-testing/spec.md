## ADDED Requirements

### Requirement: Alerting smoke checks

When `SMOKE_OBS=1`, the smoke SHALL check that Alertmanager is ready, that Prometheus has loaded the `opencg` rule group with every rule healthy and has an active Alertmanager, that `OpencgAlertingWatchdog` reaches Alertmanager, and that Grafana provisions `opencg-alertmanager`. `make smoke` without the overlay MUST NOT run these checks.

#### Scenario: Alert path verified

- **WHEN** an operator runs `make smoke-obs` on a healthy overlay stack
- **THEN** the smoke reports the rule group loaded, Alertmanager active and the watchdog alert received

#### Scenario: Missing rule group fails

- **WHEN** Prometheus starts without the rules mount and an operator runs `make smoke-obs`
- **THEN** the smoke fails naming the missing `opencg` rule group

### Requirement: Alert content smoke check

The observability smoke SHALL fetch every active alert from Alertmanager and fail if any label or annotation contains the smoke's query text or a bearer token.

#### Scenario: Alerts carry no content

- **WHEN** `make smoke-obs` has run its traced MCP call and fetched Alertmanager's alerts
- **THEN** no alert contains the smoke's query text or the string `Bearer `
