"""Offline tests for tests/smoke/obs-negative.sh, lib.sh SMOKE_COMPOSE_EXTRA and fault configs."""

from __future__ import annotations

import copy
import os
import signal
import subprocess
import time
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER = REPO_ROOT / "tests/smoke/obs-negative.sh"
CASES_TSV = REPO_ROOT / "tests/smoke/faults/cases.tsv"
FAULTS_DIR = REPO_ROOT / "tests/smoke/faults"
PROM_CLEAN = REPO_ROOT / "infra/prometheus/prometheus.yml"
PROM_FAULT = FAULTS_DIR / "prometheus.ingestion-unscraped.yml"
OTEL_FAULT = FAULTS_DIR / "otel-collector.no-tempo.yaml"
LOKI_FAULT = FAULTS_DIR / "loki-log-export-off.yml"
OBS_OVERLAY = REPO_ROOT / "infra/compose/docker-compose.observability.yml"


def _cases() -> list[tuple[str, str, str, str]]:
    rows = []
    for raw in CASES_TSV.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, override, fail_pat, pass_text = raw.split("\t")
        rows.append((name, override, fail_pat, pass_text))
    return rows


def _run_runner(tmp_path: Path, env_overrides: dict[str, str]) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "OBS_NEGATIVE_LOG_DIR": str(tmp_path / "logs"),
        **env_overrides,
    }
    return subprocess.run(
        ["bash", str(RUNNER)],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_dry_run_lists_every_case_without_calling_restore(tmp_path: Path):
    marker = tmp_path / "restored"
    result = _run_runner(
        tmp_path,
        {
            "OBS_NEGATIVE_DRY_RUN": "1",
            "OBS_NEGATIVE_RESTORE_CMD": f"touch '{marker}'",
        },
    )
    assert result.returncode == 0, result.stderr
    for name, override, fail_pat, pass_text in _cases():
        assert name in result.stdout
        assert override in result.stdout
        assert fail_pat in result.stdout
        assert pass_text in result.stdout
    assert "final=clean" in result.stdout
    assert not marker.exists()


def test_stubbed_classification_all_red_as_expected_and_clean_green(tmp_path: Path):
    restore_marker = tmp_path / "restored"
    seen_env = tmp_path / "seen.txt"
    stub = tmp_path / "stub-smoke.sh"
    stub.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
printf '%s|%s|%s\n' "$OBS_NEGATIVE_CASE" "${{SMOKE_COMPOSE_EXTRA:-}}" "${{SMOKE_OBS_WAIT_SECONDS:-}}" >> '{seen_env}'
case "$OBS_NEGATIVE_CASE" in
  tempo-exporter-removed)
    echo "✓ Prometheus targets up: pipeline ingestion mcp-server otel-collector"
    echo "✗ Tempo trace for correlation_id cid-123 not complete: search found 0 traces" >&2
    exit 1
    ;;
  ingestion-metrics-unscraped)
    echo "✓ Tempo is ready"
    echo "✗ Prometheus targets not up within 60s: ingestion" >&2
    exit 1
    ;;
  loki-log-export-off)
    echo "✓ Tempo trace 0af7651916cd43dd8448eb211c80319c spans=6 has mcp.retrieve_for_context, one trace_id, correlation_id on every span"
    echo "✗ Loki lines for correlation_id cid-123: no lines from ['opencg-mcp-server', 'opencg-pipeline'] (found [])" >&2
    exit 1
    ;;
  clean)
    echo "Observability smoke PASSED"
    exit 0
    ;;
  *)
    exit 2
    ;;
esac
"""
    )
    stub.chmod(0o755)

    result = _run_runner(
        tmp_path,
        {
            "OBS_NEGATIVE_SMOKE_CMD": str(stub),
            "OBS_NEGATIVE_RESTORE_CMD": f"touch '{restore_marker}'",
        },
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "✓ tempo-exporter-removed: red as expected" in result.stdout
    assert "✓ ingestion-metrics-unscraped: red as expected" in result.stdout
    assert "✓ loki-log-export-off: red as expected" in result.stdout
    assert "✓ clean: green as expected" in result.stdout
    assert restore_marker.exists()

    seen = seen_env.read_text().splitlines()
    assert seen == [
        "tempo-exporter-removed|tests/smoke/faults/tempo-exporter-removed.yml|60",
        "ingestion-metrics-unscraped|tests/smoke/faults/ingestion-metrics-unscraped.yml|60",
        "loki-log-export-off|tests/smoke/faults/loki-log-export-off.yml|60",
        "clean||",
    ]


def test_missing_failure_text_reports_red_for_wrong_reason_and_restores(tmp_path: Path):
    restore_marker = tmp_path / "restored"
    stub = tmp_path / "stub-smoke.sh"
    stub.write_text(
        """#!/usr/bin/env bash
if [ "$OBS_NEGATIVE_CASE" = "clean" ]; then
  exit 0
fi
echo "✓ Prometheus targets up: pipeline ingestion mcp-server otel-collector"
echo "✓ Tempo is ready"
for i in $(seq 1 25); do
  echo "filler line $i"
done
echo "✗ unrelated timeout error" >&2
exit 1
"""
    )
    stub.chmod(0o755)

    result = _run_runner(
        tmp_path,
        {
            "OBS_NEGATIVE_SMOKE_CMD": str(stub),
            "OBS_NEGATIVE_RESTORE_CMD": f"touch '{restore_marker}'",
        },
    )
    assert result.returncode != 0
    assert "red for the wrong reason" in result.stderr
    assert "✗ unrelated timeout error" in result.stderr
    assert "filler line 25" in result.stderr
    assert restore_marker.exists()


def test_missing_earlier_pass_text_reports_red_for_wrong_reason(tmp_path: Path):
    restore_marker = tmp_path / "restored"
    stub = tmp_path / "stub-smoke.sh"
    stub.write_text(
        """#!/usr/bin/env bash
case "$OBS_NEGATIVE_CASE" in
  tempo-exporter-removed)
    echo "✗ Tempo trace for correlation_id cid-123 not complete: search found 0 traces" >&2
    exit 1
    ;;
  ingestion-metrics-unscraped)
    echo "✓ Tempo is ready"
    echo "✗ Prometheus targets not up within 60s: ingestion" >&2
    exit 1
    ;;
  loki-log-export-off)
    echo "✓ Tempo trace 0af7651916cd43dd8448eb211c80319c spans=6 has mcp.retrieve_for_context, one trace_id, correlation_id on every span"
    echo "✗ Loki lines for correlation_id cid-123: no lines from ['opencg-mcp-server', 'opencg-pipeline'] (found [])" >&2
    exit 1
    ;;
  clean)
    exit 0
    ;;
esac
"""
    )
    stub.chmod(0o755)

    result = _run_runner(
        tmp_path,
        {
            "OBS_NEGATIVE_SMOKE_CMD": str(stub),
            "OBS_NEGATIVE_RESTORE_CMD": f"touch '{restore_marker}'",
        },
    )
    assert result.returncode != 0
    assert "tempo-exporter-removed: red for the wrong reason" in result.stderr
    assert "✓ ingestion-metrics-unscraped: red as expected" in result.stdout
    assert "✓ loki-log-export-off: red as expected" in result.stdout
    assert restore_marker.exists()


def test_zero_exit_on_fault_case_reports_unexpectedly_green(tmp_path: Path):
    restore_marker = tmp_path / "restored"
    stub = tmp_path / "stub-smoke.sh"
    stub.write_text("#!/usr/bin/env bash\necho 'all green'\nexit 0\n")
    stub.chmod(0o755)

    result = _run_runner(
        tmp_path,
        {
            "OBS_NEGATIVE_SMOKE_CMD": str(stub),
            "OBS_NEGATIVE_RESTORE_CMD": f"touch '{restore_marker}'",
        },
    )
    assert result.returncode != 0
    assert "unexpectedly green" in result.stderr
    assert restore_marker.exists()


def test_red_clean_run_fails_and_runs_restore(tmp_path: Path):
    restore_marker = tmp_path / "restored"
    stub = tmp_path / "stub-smoke.sh"
    stub.write_text(
        """#!/usr/bin/env bash
case "$OBS_NEGATIVE_CASE" in
  tempo-exporter-removed)
    echo "✓ Prometheus targets up: pipeline ingestion mcp-server otel-collector"
    echo "✗ Tempo trace for correlation_id cid-123 not complete: search found 0 traces" >&2
    exit 1
    ;;
  ingestion-metrics-unscraped)
    echo "✓ Tempo is ready"
    echo "✗ Prometheus targets not up within 60s: ingestion" >&2
    exit 1
    ;;
  loki-log-export-off)
    echo "✓ Tempo trace 0af7651916cd43dd8448eb211c80319c spans=6 has mcp.retrieve_for_context, one trace_id, correlation_id on every span"
    echo "✗ Loki lines for correlation_id cid-123: no lines from ['opencg-mcp-server', 'opencg-pipeline'] (found [])" >&2
    exit 1
    ;;
  clean)
    echo "✗ stack stayed broken" >&2
    exit 1
    ;;
esac
"""
    )
    stub.chmod(0o755)

    result = _run_runner(
        tmp_path,
        {
            "OBS_NEGATIVE_SMOKE_CMD": str(stub),
            "OBS_NEGATIVE_RESTORE_CMD": f"touch '{restore_marker}'",
        },
    )
    assert result.returncode != 0
    assert "✓ tempo-exporter-removed: red as expected" in result.stdout
    assert "✓ ingestion-metrics-unscraped: red as expected" in result.stdout
    assert "✓ loki-log-export-off: red as expected" in result.stdout
    assert "✗ clean: failed" in result.stderr
    assert restore_marker.exists()


def test_interrupted_run_restores_stack(tmp_path: Path):
    started_marker = tmp_path / "started"
    restore_marker = tmp_path / "restored"
    stub = tmp_path / "stub-smoke.sh"
    stub.write_text(f"#!/usr/bin/env bash\ntouch '{started_marker}'\nsleep 30\n")
    stub.chmod(0o755)

    env = {
        **os.environ,
        "OBS_NEGATIVE_LOG_DIR": str(tmp_path / "logs"),
        "OBS_NEGATIVE_SMOKE_CMD": str(stub),
        "OBS_NEGATIVE_RESTORE_CMD": f"touch '{restore_marker}'",
    }
    proc = subprocess.Popen(
        ["bash", str(RUNNER)],
        cwd=REPO_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 10.0
    while not started_marker.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert started_marker.exists(), "stub smoke never started"
    proc.send_signal(signal.SIGINT)
    proc.communicate(timeout=10)
    assert proc.returncode != 0
    assert restore_marker.exists()


def test_lib_sh_smoke_compose_extra_appends_files_and_keeps_unset_unchanged():
    def read_compose(extra: str | None) -> list[str]:
        env = {**os.environ, "SMOKE_OBS": "1", "OPENCG_TEST_AUTH_MODE": "none"}
        if extra is None:
            env.pop("SMOKE_COMPOSE_EXTRA", None)
        else:
            env["SMOKE_COMPOSE_EXTRA"] = extra
        proc = subprocess.run(
            ["bash", "-c", 'source tests/smoke/lib.sh && printf "%s\n" "${COMPOSE[@]}"'],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return proc.stdout.splitlines()

    base = read_compose(None)
    empty = read_compose("")
    assert base == empty

    with_extra = read_compose("tests/smoke/faults/tempo-exporter-removed.yml")
    obs_idx = with_extra.index(str(REPO_ROOT / "infra/compose/docker-compose.observability.yml"))
    extra_idx = with_extra.index(str(REPO_ROOT / "tests/smoke/faults/tempo-exporter-removed.yml"))
    assert extra_idx == obs_idx + 2
    assert with_extra[extra_idx - 1] == "-f"


def test_fault_prometheus_config_differs_only_in_ingestion_metrics_path():
    clean = yaml.safe_load(PROM_CLEAN.read_text())
    fault = yaml.safe_load(PROM_FAULT.read_text())

    mutated = copy.deepcopy(fault)
    ingestion_jobs = [j for j in mutated["scrape_configs"] if j["job_name"] == "ingestion"]
    assert len(ingestion_jobs) == 1
    assert ingestion_jobs[0].pop("metrics_path") == "/opencg-negative-check-missing"
    assert mutated == clean
    assert "loki" in {j["job_name"] for j in fault["scrape_configs"]}


def test_loki_fault_turns_off_log_export_on_every_service_the_overlay_turns_on():
    overlay = yaml.safe_load(OBS_OVERLAY.read_text())
    exporting = {
        name
        for name, svc in overlay["services"].items()
        if (svc.get("environment") or {}).get("OPENCG__TELEMETRY__EXPORT_LOGS") == "true"
    }
    assert exporting == {"pipeline", "ingestion", "mcp-server", "admin-ui"}

    fault = yaml.safe_load(LOKI_FAULT.read_text())
    assert set(fault["services"]) == exporting
    for name, svc in fault["services"].items():
        assert svc == {"environment": {"OPENCG__TELEMETRY__EXPORT_LOGS": "false"}}, name


def test_loki_case_rejects_a_loki_that_answers_no_query(tmp_path: Path):
    restore_marker = tmp_path / "restored"
    stub = tmp_path / "stub-smoke.sh"
    stub.write_text(
        """#!/usr/bin/env bash
case "$OBS_NEGATIVE_CASE" in
  loki-log-export-off)
    echo "✓ Tempo trace 0af7651916cd43dd8448eb211c80319c spans=6 has mcp.retrieve_for_context, one trace_id, correlation_id on every span"
    echo "✗ Loki lines for correlation_id cid-123: Loki query failed" >&2
    exit 1
    ;;
  clean)
    exit 0
    ;;
  *)
    exit 1
    ;;
esac
"""
    )
    stub.chmod(0o755)

    result = _run_runner(
        tmp_path,
        {
            "OBS_NEGATIVE_SMOKE_CMD": str(stub),
            "OBS_NEGATIVE_RESTORE_CMD": f"touch '{restore_marker}'",
        },
    )
    assert result.returncode != 0
    assert "loki-log-export-off: red for the wrong reason" in result.stderr
    assert restore_marker.exists()


def test_fault_collector_config_drops_tempo_and_keeps_8888():
    cfg = yaml.safe_load(OTEL_FAULT.read_text())
    exporters = cfg.get("exporters") or {}
    assert "otlp/tempo" not in exporters
    traces_exporters = cfg["service"]["pipelines"]["traces"]["exporters"]
    assert "otlp/tempo" not in traces_exporters
    assert traces_exporters == ["debug"]

    readers = cfg["service"]["telemetry"]["metrics"]["readers"]
    prom_readers = [r["pull"]["exporter"]["prometheus"] for r in readers if "pull" in r]
    assert {"host": "0.0.0.0", "port": 8888} in prom_readers


def test_cases_override_files_and_mounted_fault_files_exist():
    for name, override, _, _ in _cases():
        override_path = REPO_ROOT / override
        assert override_path.is_file(), f"missing override for {name}"
        compose = yaml.safe_load(override_path.read_text())
        for svc in compose["services"].values():
            for volume in svc.get("volumes", []):
                host_rel = volume.split(":", 1)[0]
                assert (
                    REPO_ROOT / "infra/compose" / host_rel
                ).is_file(), f"missing mounted file {host_rel}"
