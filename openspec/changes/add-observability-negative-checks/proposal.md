# add-observability-negative-checks

Roadmap item: [`add-observability-negative-checks`](../../../ROADMAP.md#add-observability-negative-checks)

## Why

Roadmap item `add-observability-negative-checks` (Next band, Size S, capabilities `observability` and `smoke-testing`, no dependencies; source: `add-observability-stack` task 7.3). Its problem: the overlay smoke checks were never shown to fail on a broken config.

`make smoke-obs` passes on every run, but nobody has proved that it would fail if the overlay broke. A check that cannot go red is worse than no check, because it gives false confidence. The `add-observability-stack` change deferred its task 7.3 ("confirm each new smoke check fails red against a deliberately broken config, then green") to this item.

**Why a Next item now:** the owner asked (2026-12-08) for the whole roadmap to be executed. This item touches no retrieval code and no service code, so it does not interfere with the Now band's benchmark work. It only adds test tooling around the opt-in overlay.

## What Changes

- **A fault-injection runner, `make smoke-obs-negative`.** A new script, `tests/smoke/obs-negative.sh`, runs `make smoke-obs` once per fault case with a small compose override that breaks one thing in the overlay. Each case MUST fail, and it MUST fail on the check the case targets (matched by the failure message), not on an unrelated error. After the fault cases, the runner restores the clean overlay and runs `make smoke-obs` once more, which MUST pass. The runner prints one line per case (`red as expected`, `red for the wrong reason`, `unexpectedly green`) and exits non-zero unless every case is red as expected and the final run is green.
- **Two fault cases, from the roadmap's Scope:**
  - `tempo-exporter-removed`: the collector's overlay config drops the `otlp/tempo` exporter, so traces never reach Tempo. Expected red: the Tempo trace check.
  - `ingestion-metrics-unscraped`: Prometheus scrapes ingestion on a path that serves nothing. Expected red: the Prometheus targets check. The roadmap wording says "ingestion `/metrics` unmounted". Truly unmounting the endpoint would need a test-only switch in the ingestion service, and the default smoke's own `/metrics` check would fail first, before the overlay checks run. Breaking the scrape path gives Prometheus the same signal (a down target) without touching service code (design D2).
- **One extension point in the smoke library.** `tests/smoke/lib.sh` appends the compose files listed in a new `SMOKE_COMPOSE_EXTRA` variable to its `docker compose` command. Nothing sets it except the runner. The fault files live in `tests/smoke/faults/`, never in `infra/`.
- **The stack is always restored.** The runner restores the clean overlay on exit, including on failure or Ctrl-C, so an operator is never left with a silently broken collector or Prometheus.
- **Unit tests without Docker.** A dry-run mode prints the plan, and a stub runner lets pytest check the classification logic (red as expected, wrong reason, green) and that each fault file breaks exactly what its case claims.
- **Nightly CI job.** A new `observability-negative` job runs `make smoke-obs-negative` on the nightly schedule and on manual dispatch only. It is not a required check and does not run on pull requests, because it runs the full observability smoke three times (design D5).
- **Docs.** `docs/OPERATIONS.md` (Observability: how to prove the checks can fail), `CONTRIBUTING.md`'s smoke table and CI paragraph, `make help`, the CHANGELOG, and the `tests/smoke/` line in the four agent guides.

Not in this change: a Loki fault case. Draft PR #54 (`add-log-aggregation`) adds Loki and its smoke checks, and names "scripted negative runs that break the log path" as belonging to this item. This change builds the runner so that a case is one row and one override file; if `add-log-aggregation` has merged when this change is built, the builder adds a `loki-log-export-off` case (tasks phase 4). Otherwise it stays an open question. This change also adds no new smoke checks, no alerting (`add-alerting`), and no change to what `make smoke-obs` checks.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `smoke-testing`: adds the observability negative-check runner, its fault cases, its pass rule, the restore guarantee and the compose extension point.
- `observability`: adds the nightly, non-required `observability-negative` CI job.

## Impact

- **New files:** `tests/smoke/obs-negative.sh`, `tests/smoke/faults/cases.tsv`, `tests/smoke/faults/tempo-exporter-removed.yml` (+ its collector config), `tests/smoke/faults/ingestion-metrics-unscraped.yml` (+ its Prometheus config), `scripts/tests/test_obs_negative.py`.
- **Changed files:** `tests/smoke/lib.sh` (the `SMOKE_COMPOSE_EXTRA` loop, a few lines next to the overlay block), `Makefile` (`smoke-obs-negative` target), `.github/workflows/ci.yml` (one scheduled job), docs listed above. No change to `tests/smoke/run.sh`, service code, `infra/` or the default stack.
- **Overlap with PR #54:** both touch `tests/smoke/lib.sh`, in different places (#54 appends Loki helpers at the end). Whichever lands second rebases trivially.
- **Runtime:** about three full `make smoke-obs` runs (roughly 20 to 30 minutes on CI). Never part of `make smoke`, `make smoke-obs` or a required check.
- **Dependencies:** none.
