# Design: add-observability-negative-checks

## Context

`make smoke-obs` (`SMOKE_OBS=1 tests/smoke/run.sh`) applies `infra/compose/docker-compose.observability.yml` on top of the smoke overlay, runs the default smoke, then checks, each within `SMOKE_OBS_WAIT_SECONDS` (default 120):

1. Tempo `/ready`;
2. Prometheus targets `pipeline ingestion mcp-server otel-collector` are `up` (fails with `Prometheus targets not up within ...`);
3. `opencg_tokens_total` increases and `opencg_cost_usd_total` exists;
4. the traced MCP call is one complete trace in Tempo (fails with `Tempo trace for correlation_id ... not complete`);
5. Grafana lists every dashboard and refuses anonymous access.

`tests/smoke/lib.sh` builds the `COMPOSE` array (base, smoke overlay, optional oidc, e2e and observability overlays). `run.sh` brings the overlay services up with `up -d --wait`, which recreates a container whose configuration changed. The collector's overlay config is `infra/otel/otel-collector.tempo.yaml`, mounted at `/etc/otelcol-contrib/tempo.yaml`; Prometheus reads `infra/prometheus/prometheus.yml` at `/etc/prometheus/prometheus.yml`.

Draft PR #54 (`add-log-aggregation`) adds Loki, a third collector config and four Loki checks to `make smoke-obs`, and explicitly leaves negative runs for the log path to this item.

## Goals / Non-Goals

**Goals:** a repeatable, scripted proof that the Tempo-trace and Prometheus-target checks go red on a broken overlay and green on the clean one; a structure where adding a case is one row and one override file; the operator's stack is always restored.

**Non-goals:** new positive checks; changing `run.sh` or what `make smoke-obs` asserts; fault cases for the default (non-overlay) smoke; a Loki case before `add-log-aggregation` merges; making the job a required check.

## Decisions

### D1. Faults are compose override files appended through `SMOKE_COMPOSE_EXTRA`

`lib.sh` gains, after the observability overlay block:

```bash
for extra in ${SMOKE_COMPOSE_EXTRA:-}; do
  COMPOSE+=(-f "$extra")
done
```

Each fault is a compose file in `tests/smoke/faults/` that bind-mounts a broken config over the clean one at the same container path (compose merges `volumes` by target path, so the fault mount replaces the clean one). `run.sh`'s existing `up -d --wait` then recreates the affected container with the fault, and `make smoke-obs` runs unchanged.

*Alternatives:* `sed`-editing the real `infra/` files and reverting them (risks leaving the working tree dirty and is unsafe on a shared checkout); `docker exec` into running containers to change config (the Tempo image is distroless and the collector would need a reload); a test-only flag in the services (adds production code for a test). The override keeps every fault outside `infra/` and the service code.

### D2. `ingestion-metrics-unscraped` breaks the scrape path, not the endpoint

The roadmap's example is "ingestion `/metrics` unmounted". Unmounting it for real needs a switch in `services/ingestion/.../server.py`, and the default smoke checks each service's `/metrics` directly, so the run would fail there, before any overlay check, which proves nothing about the overlay. The fault Prometheus config is a copy of `infra/prometheus/prometheus.yml` whose `ingestion` job sets `metrics_path: /opencg-negative-check-missing`. Prometheus sees a 404, marks the target down, and check 2 fails. That is the same signal Prometheus would give for an unmounted endpoint.

A unit test asserts that the fault file equals the clean file except for that one key, so the copy cannot drift silently when `prometheus.yml` changes (for example when #54 adds the `loki` job).

### D3. The tempo fault keeps everything else in the collector's overlay config

`tests/smoke/faults/otel-collector.no-tempo.yaml` replaces `otel-collector.tempo.yaml` and sets the traces pipeline's exporters to `[debug]` only. It MUST keep the `telemetry.metrics` reader on `0.0.0.0:8888`, or Prometheus's `otel-collector` target goes down and the run goes red at check 2, for the wrong reason. It also leaves no `otlp/tempo` exporter defined, so the collector config still validates and its healthcheck passes. A unit test checks both.

### D4. Red means red on the targeted check, matched by message

A case passes only if `make smoke-obs` exits non-zero **and** its output contains the case's expected failure text, **and** it contains the pass line of the step just before the targeted check (proving the run reached it). `cases.tsv` holds, per case: name, override file, expected failure substring, required earlier pass substring. Classification:

| Exit | Expected failure text | Earlier pass text | Result |
|---|---|---|---|
| non-zero | present | present | `red as expected` |
| non-zero | missing, or earlier pass missing | — | `red for the wrong reason` (fails the runner) |
| zero | — | — | `unexpectedly green` (fails the runner) |

The runner keeps each case's full log under `tests/smoke/.obs-negative/<case>.log` (gitignored) and prints its last 20 lines on a wrong result.

Red runs set `SMOKE_OBS_WAIT_SECONDS=${OBS_NEGATIVE_WAIT_SECONDS:-60}`, so a case does not wait the full 120 s for a check that will never pass. The final green run uses the normal default.

### D5. Green last, restore always, nightly only

After the fault cases the runner runs `make smoke-obs` with no `SMOKE_COMPOSE_EXTRA`; its `up -d --wait` recreates the collector and Prometheus with the clean configs. A `trap ... EXIT INT TERM` also runs that clean `up -d --wait otel-collector prometheus` if the runner stops early, so the stack is never left broken.

Three full observability smokes take about 20 to 30 minutes on CI. The conservative default is a separate `observability-negative` job on `schedule` and `workflow_dispatch` only, not required by the ruleset, with the same image cache and failure-evidence upload as `observability`. Its value is catching a check that has quietly become unable to fail, which a nightly cadence covers.

*Alternatives:* run it on every PR (doubles the slowest job for a rarely changing property); run it only by hand (it would rot like task 7.3 did).

### D6. Testable without Docker

`OBS_NEGATIVE_DRY_RUN=1` prints, per case, the compose files it would add and the expected texts, then exits 0. `OBS_NEGATIVE_SMOKE_CMD` (default `make smoke-obs`) lets `scripts/tests/test_obs_negative.py` replace the smoke with a stub that prints canned output and exits with a chosen code, so pytest covers all three classifications and the final-green rule. The restore command is overridable the same way (`OBS_NEGATIVE_RESTORE_CMD`) so tests never call Docker.

## Risks / Trade-offs

- **Matching on failure text couples the runner to `run.sh`'s messages.** Rewording a `fail` line breaks the runner nightly, loudly ("red for the wrong reason"), with the log attached. The cases file is the single place to update. Acceptable.
- **The fault copy of `prometheus.yml` can drift.** Covered by the equality test in D2; #54's `loki` job addition will make that test fail until the fault copy is refreshed, which is the intended behaviour.
- **Shared stack.** Running the runner against a shared developer stack temporarily breaks the collector and Prometheus for others. Documented in OPERATIONS; the trap restores them.
- **Flaky reds.** A red caused by a slow machine (Tempo not ready) would be classified "wrong reason", not "as expected", so flakiness surfaces as a runner failure rather than a false pass.

## Migration Plan

Additive. No service, config or default-stack change. Rollback is deleting the runner, the fault directory, the Make target, the CI job and the four `lib.sh` lines.

## Open Questions

1. **Loki case.** If `add-log-aggregation` (#54) has merged when this is built, add `loki-log-export-off` (an override setting `OPENCG__TELEMETRY__EXPORT_LOGS=false` on the services, expected red: `Loki lines for correlation_id`). If not, should this change wait for #54, or ship with two cases and leave a roadmap note? Default: ship with two cases; phase 4 is skipped and the proposal's "Not in this change" stands.
   **Resolved:** the change first shipped with two cases; `add-log-aggregation` then merged, and task 4.1 added `loki-log-export-off` as a third row. Its override (`tests/smoke/faults/loki-log-export-off.yml`) sets `OPENCG__TELEMETRY__EXPORT_LOGS: "false"` on the four services the overlay turns it on for (a unit test keeps the two lists equal). It must fail with `Loki lines for correlation_id ...: no lines from`, so a Loki that answers no query counts as red for the wrong reason, after the Tempo trace check's pass text `one trace_id, correlation_id on every span` (the span list before it can grow). Because the case changes the services' environment, the default restore (D5) now also recreates `pipeline`, `ingestion`, `mcp-server` and `admin-ui`; on a normal exit they already match the clean config, so compose leaves them alone. The fault Prometheus copy already carried the `loki` job, and its equality test now also asserts the job is present.
2. **CI cadence.** Nightly and manual only, not required (default). The owner may prefer it also on PRs that touch `infra/otel/`, `infra/prometheus/`, `infra/tempo/` or `tests/smoke/`.
3. **More cases.** Grafana dashboard provisioning and the token-increase check are not in the roadmap's Scope; adding them is one row each and can be a follow-up.
