# Tasks: add-observability-negative-checks

## 1. Fault cases and the compose extension point

- [x] 1.1 `tests/smoke/lib.sh`: after the observability overlay block, append each file in `SMOKE_COMPOSE_EXTRA` to `COMPOSE` (design D1); no change when unset
- [x] 1.2 `tests/smoke/faults/otel-collector.no-tempo.yaml`: traces exporters `[debug]` only; keep the `telemetry.metrics` pull reader on `0.0.0.0:8888` (D3)
- [x] 1.3 `tests/smoke/faults/tempo-exporter-removed.yml`: compose override mounting 1.2 at `/etc/otelcol-contrib/tempo.yaml` on `otel-collector`
- [x] 1.4 `tests/smoke/faults/prometheus.ingestion-unscraped.yml`: copy of `infra/prometheus/prometheus.yml` with the `ingestion` job's `metrics_path: /opencg-negative-check-missing` (D2); `tests/smoke/faults/ingestion-metrics-unscraped.yml` mounts it at `/etc/prometheus/prometheus.yml`
- [x] 1.5 `tests/smoke/faults/cases.tsv`: one row per case (name, override file, expected failure text, earlier pass text), with a header comment pointing at the `fail`/`pass` lines in `run.sh` they match (D4)

## 2. Runner, Make target and unit tests

- [x] 2.1 `tests/smoke/obs-negative.sh`: for each case run `SMOKE_COMPOSE_EXTRA=<file> SMOKE_OBS_WAIT_SECONDS=${OBS_NEGATIVE_WAIT_SECONDS:-60} ${OBS_NEGATIVE_SMOKE_CMD:-make smoke-obs}`, log to `tests/smoke/.obs-negative/<case>.log`, classify per D4, print the last 20 lines on a wrong result; then the clean run; exit non-zero unless every case is red as expected and the clean run is green
- [x] 2.2 `trap` on EXIT/INT/TERM runs the restore (`${OBS_NEGATIVE_RESTORE_CMD}`, default: the lib.sh compose command without extras, `up -d --wait otel-collector prometheus`) (D5)
- [x] 2.3 `OBS_NEGATIVE_DRY_RUN=1` prints the plan and exits 0 (D6); gitignore `tests/smoke/.obs-negative/`
- [x] 2.4 `Makefile`: `smoke-obs-negative` target with a `##` help line; add to `.PHONY`
- [x] 2.5 `scripts/tests/test_obs_negative.py`: dry run lists every case; stub smoke covers `red as expected`, `red for the wrong reason` (missing failure text; missing earlier pass text), `unexpectedly green`, a red clean run, and that the restore command runs on failure; fault Prometheus config equals the clean one except the `ingestion` `metrics_path`; fault collector config has no `otlp/tempo` in traces exporters and keeps port 8888
- [ ] 2.6 `make test-scripts` and `shellcheck tests/smoke/obs-negative.sh tests/smoke/lib.sh` pass

## 3. CI and docs

- [x] 3.1 `.github/workflows/ci.yml`: `observability-negative` job, `needs: static`, `if:` schedule or workflow_dispatch only, same image cache, pull and stack start as `observability`, `make smoke-obs-negative`, upload `tests/smoke/.obs-negative/` on failure; do NOT add it to `.github/rulesets/main-branch-protection.json`
- [x] 3.2 `docs/OPERATIONS.md` § Observability: "Proving the checks can fail" (what the runner does, that it briefly breaks the collector and Prometheus on the stack it runs against, how to add a case); read `docs/STYLE.md` first
- [x] 3.3 `CONTRIBUTING.md`: smoke table row and the CI paragraph; `CHANGELOG.md` entry
- [x] 3.4 Agent guides: mention `tests/smoke/obs-negative.sh` and `tests/smoke/faults/` in "Where stuff lives" in `AGENTS.md`, `CLAUDE.md`, `.cursor/rules/opencg.mdc` and `.github/copilot-instructions.md`; `make check-agent-guides`, `make check-docs`

## 4. Loki case (only if add-log-aggregation has merged)

- [ ] 4.1 If `infra/otel/otel-collector.loki.yaml` exists on the base: add `loki-log-export-off` (override sets `OPENCG__TELEMETRY__EXPORT_LOGS=false` on pipeline, ingestion, mcp-server and admin-ui; expected failure text `Loki lines for correlation_id`; earlier pass text from the Tempo trace check), refresh the fault Prometheus copy for the `loki` job, and extend 2.5. Otherwise skip this phase and leave design Open question 1 open

## 5. Live-stack verification and archive

- [ ] 5.1 `make up-obs`, then `make smoke-obs-negative`: every case `red as expected`, clean run green, collector and Prometheus back on the clean config afterwards (`docker compose ... config` shows no fault mount)
- [ ] 5.2 Interrupt a run mid-case and confirm the restore ran
- [ ] 5.3 `make smoke` and `make e2e` still pass
- [ ] 5.4 Trigger the `observability-negative` job by `workflow_dispatch` once and record the run link in the PR
- [ ] 5.5 Mark `add-observability-stack` task 7.3's follow-up as done in the PR description; `openspec archive add-observability-negative-checks` and delete its `ROADMAP.md` item in the same PR
