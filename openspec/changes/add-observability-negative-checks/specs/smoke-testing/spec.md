## ADDED Requirements

### Requirement: Observability negative-check runner

The repository SHALL provide `make smoke-obs-negative`, which runs `make smoke-obs` once per fault case listed in `tests/smoke/faults/cases.tsv`, each with that case's compose override applied, and then once more with no override. It MUST NOT change `tests/smoke/run.sh`, the files under `infra/`, or what `make smoke-obs` checks.

#### Scenario: One run per case, then a clean run

- **WHEN** an operator runs `make smoke-obs-negative` with two cases listed
- **THEN** `make smoke-obs` runs three times: once with each case's override, then once with none
- **AND** no file under `infra/` or `tests/smoke/run.sh` is modified

### Requirement: Fault cases target named checks

The runner SHALL ship at least two cases: `tempo-exporter-removed`, which drops the collector's Tempo trace exporter while keeping its metrics endpoint, and `ingestion-metrics-unscraped`, which points Prometheus's `ingestion` job at a path that serves nothing. Each case MUST name the failure text of the check it targets and the pass text of the step before it.

#### Scenario: Tempo exporter removed

- **WHEN** the `tempo-exporter-removed` case runs
- **THEN** the smoke fails with the Tempo trace check's failure message
- **AND** the Prometheus targets check, including `otel-collector`, passed earlier in the same run

#### Scenario: Ingestion scrape broken

- **WHEN** the `ingestion-metrics-unscraped` case runs
- **THEN** the smoke fails with the Prometheus targets check's failure message naming `ingestion`

#### Scenario: Fault files break only what they claim

- **WHEN** the unit tests compare the fault Prometheus config with `infra/prometheus/prometheus.yml`
- **THEN** they differ only in the `ingestion` job's `metrics_path`
- **AND** the fault collector config has no Tempo exporter in its traces pipeline and still serves collector metrics on port 8888

### Requirement: Red only for the targeted reason

A fault case SHALL count as passing only when the smoke exits non-zero, its output contains the case's expected failure text, and it contains the case's earlier pass text. A case that exits zero MUST be reported as `unexpectedly green`, and any other non-zero run as `red for the wrong reason`; either MUST make the runner exit non-zero.

#### Scenario: Unrelated failure is not accepted

- **WHEN** a fault run exits non-zero but its output lacks the expected failure text
- **THEN** the runner prints `red for the wrong reason` for that case with the last 20 lines of its log
- **AND** the runner exits non-zero

#### Scenario: Fault not detected

- **WHEN** a fault run exits zero
- **THEN** the runner prints `unexpectedly green` for that case and exits non-zero

### Requirement: Green after red, stack restored

After the fault cases, the runner SHALL require the clean `make smoke-obs` run to pass, and MUST exit non-zero otherwise. On every exit, including failure and interrupt, it MUST bring the collector and Prometheus back up with the clean overlay configuration.

#### Scenario: Clean run passes

- **WHEN** every case is red as expected and the clean run exits zero
- **THEN** the runner prints a pass line per case and for the clean run, and exits zero

#### Scenario: Interrupted run restores the stack

- **WHEN** the operator interrupts the runner during a fault case
- **THEN** the runner recreates the collector and Prometheus without any fault override before exiting

### Requirement: Compose extension point for smoke runs

`tests/smoke/lib.sh` SHALL append each file listed in `SMOKE_COMPOSE_EXTRA` to its compose command, after the other overlays. When the variable is unset or empty, the compose command MUST be unchanged.

#### Scenario: Unset variable changes nothing

- **WHEN** `make smoke` or `make smoke-obs` runs without `SMOKE_COMPOSE_EXTRA`
- **THEN** the compose command has the same files as before this change

### Requirement: Negative-check runner testable without Docker

The runner SHALL support a dry run (`OBS_NEGATIVE_DRY_RUN=1`) that prints each case's override and expected texts and exits zero, and SHALL let the smoke and restore commands be replaced, so unit tests cover every classification without Docker.

#### Scenario: Stubbed classification

- **WHEN** the unit tests run the runner with a stub smoke command that exits non-zero and prints a case's expected texts
- **THEN** the runner reports that case as `red as expected` without calling Docker
