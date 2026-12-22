"""Tests for the stage runner in tests/smoke/run.sh (run by `make test-scripts`).

run.sh does its work when run, so it can't be sourced. These tests take the
real `say`/`pass`/`fail`, `reap_stage_leader`, `stop_stage` and `run_timed`
definitions out of it by name and drive them from a small harness: the
deadline cap, the stage timeout, the resume hint, and that a stopped stage
leaves no process behind (its children, a TERM-ignoring child, the timer's
sleep), including when the runner itself is interrupted.
"""

from __future__ import annotations

import os
import random
import re
import signal
import subprocess
import time
from pathlib import Path

import pytest

RUN_SH = Path(__file__).resolve().parent.parent.parent / "tests" / "smoke" / "run.sh"


def _definitions() -> str:
    text = RUN_SH.read_text()
    parts = []
    for name in ("say", "pass", "fail"):
        match = re.search(rf"^{name}\(\) \{{.*\}}$", text, flags=re.M)
        assert match, f"{name} not found in run.sh"
        parts.append(match.group(0))
    for name in (
        "in_runner",
        "stop_timer",
        "reap_stage_leader",
        "stop_stage",
        "interrupted_stage",
        "run_timed",
    ):
        match = re.search(rf"^{name}\(\) \{{\n.*?\n\}}$", text, flags=re.M | re.S)
        assert match, f"{name} not found in run.sh"
        parts.append(match.group(0))
    return "\n\n".join(parts)


HARNESS = """set -euo pipefail
SMOKE_TIMEOUT_SECONDS="${{SMOKE_TIMEOUT_SECONDS:-60}}"
START_SECONDS=$SECONDS
ACTIVE_PID="" ACTIVE_NAME="" ACTIVE_HINT="" ACTIVE_STARTED=0 STAGE_TIMER="" STAGE_LOG=""
{definitions}
# As run.sh's cleanup() and traps.
trap 'if in_runner; then interrupted_stage; stop_stage; if [ -n "$STAGE_LOG" ]; then rm -f "$STAGE_LOG"; fi; fi' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
{body}
"""


def harness(tmp_path: Path, body: str) -> Path:
    script = tmp_path / "harness.sh"
    script.write_text(HARNESS.format(definitions=_definitions(), body=body))
    return script


def run(script: Path, *, budget: int = 60, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(script)],
        env={**os.environ, "SMOKE_TIMEOUT_SECONDS": str(budget)},
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A zombie still answers kill(0); it is gone for our purposes.
    stat = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False
    )
    return "Z" not in stat.stdout and stat.stdout.strip() != ""


def child_stage(tmp_path: Path, *, ignore_term: bool = False) -> tuple[str, Path]:
    """A stage function that starts a long-running Python child and records its PID."""
    pid_file = tmp_path / "child.pid"
    handler = "signal.signal(signal.SIGTERM, signal.SIG_IGN); " if ignore_term else ""
    code = f"import os, signal, time; {handler}open({str(pid_file)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
    return f"stage() {{ python3 -c {code!r}; }}", pid_file


def wait_for(path: Path, seconds: float = 10) -> None:
    deadline = time.monotonic() + seconds
    while not (path.exists() and path.read_text()) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert path.exists() and path.read_text(), f"{path} never written"


def test_success_prints_the_log_and_passes(tmp_path):
    result = run(harness(tmp_path, 'run_timed quick 10 echo "stage output"\necho after'))
    assert result.returncode == 0, result.stderr
    assert "stage output" in result.stdout
    assert "quick completed in" in result.stdout
    assert result.stdout.rstrip().endswith("after")


def test_timeout_stops_the_stage_and_its_child(tmp_path):
    stage, pid_file = child_stage(tmp_path)
    started = time.monotonic()
    result = run(harness(tmp_path, f'{stage}\nrun_timed --hint "resume me" slow 1 stage'))
    assert result.returncode == 1
    assert "slow failed after" in result.stderr and "(exit 143)" in result.stderr
    assert "to resume: resume me" in result.stderr
    # TERM reaches the whole group at once: no 5 s wait for the KILL fallback.
    assert time.monotonic() - started < 4
    assert not alive(int(pid_file.read_text()))


def test_deadline_is_capped_at_the_overall_budget(tmp_path):
    stage, pid_file = child_stage(tmp_path)
    started = time.monotonic()
    # The stage asks for 30 s, but only 2 s of the overall budget are left.
    result = run(harness(tmp_path, f"{stage}\nrun_timed capped 30 stage"), budget=2)
    assert result.returncode == 1
    assert "(exit 143)" in result.stderr
    assert time.monotonic() - started < 8
    assert not alive(int(pid_file.read_text()))


def test_no_budget_left_fails_at_once_with_the_hint(tmp_path):
    marker = tmp_path / "ran"
    result = run(
        harness(tmp_path, f'run_timed --hint "resume me" late 10 touch {marker}'), budget=0
    )
    assert result.returncode == 1
    assert "late: no time left in the 0s overall budget" in result.stderr
    assert "to resume: resume me" in result.stderr
    assert not marker.exists()


def test_a_term_ignoring_child_is_killed_after_the_grace(tmp_path):
    stage, pid_file = child_stage(tmp_path, ignore_term=True)
    result = run(harness(tmp_path, f"{stage}\nrun_timed stubborn 1 stage"), timeout=30)
    assert result.returncode == 1
    assert "(exit 143)" in result.stderr
    assert "still running after KILL" not in result.stderr
    assert not alive(int(pid_file.read_text()))


@pytest.mark.parametrize(("sig", "code"), [(signal.SIGTERM, 143), (signal.SIGINT, 130)])
def test_interrupting_the_runner_stops_the_stage(tmp_path, sig, code):
    stage, pid_file = child_stage(tmp_path)
    script = harness(tmp_path, f"{stage}\nrun_timed long 30 stage")
    process = subprocess.Popen(
        ["bash", str(script)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,  # like a terminal: the signal reaches the runner's group
    )
    wait_for(pid_file)
    child = int(pid_file.read_text())
    if sig == signal.SIGINT:
        os.killpg(process.pid, sig)  # Ctrl-C reaches the runner's group, not the stage's
    else:
        process.send_signal(sig)
    signalled = time.monotonic()
    assert process.wait(timeout=15) == code
    # The stage's group gets TERM at once: no 5 s wait for the KILL fallback.
    assert time.monotonic() - signalled < 4
    assert not alive(child)


def test_an_interrupted_stage_prints_its_log_and_resume_hint(tmp_path):
    # What the overall deadline does: TERM to the runner while a stage runs.
    marker = tmp_path / "started"
    body = (
        f'stage() {{ echo "pruned 3 of 9 copies"; touch {marker}; sleep 30; }}\n'
        'run_timed --hint "tests/smoke/fixture.sh prune" "Prune earlier smoke runs" 30 stage'
    )
    process = subprocess.Popen(
        ["bash", str(harness(tmp_path, body))],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    wait_for_file = time.monotonic() + 10
    while not marker.exists() and time.monotonic() < wait_for_file:
        time.sleep(0.05)
    assert marker.exists()
    process.send_signal(signal.SIGTERM)
    _, stderr = process.communicate(timeout=15)
    assert process.returncode == 143
    assert "pruned 3 of 9 copies" in stderr
    assert "to resume: tests/smoke/fixture.sh prune" in stderr
    assert "✗ Prune earlier smoke runs interrupted after" in stderr


def test_a_finished_stage_is_not_reported_as_interrupted(tmp_path):
    result = run(harness(tmp_path, 'run_timed --hint "resume me" quick 10 true\nexit 143'))
    assert result.returncode == 143
    assert "interrupted" not in result.stderr and "resume me" not in result.stderr


def test_no_timer_sleep_is_left_behind(tmp_path):
    # A quick stage with a long, run-unique deadline: its timer's sleep must go
    # with it. The deadline is unique so a sleep left by another run can't match.
    deadline = 1000 + random.randrange(9000)
    # The stage runs for half a second, so the timer has started its sleep.
    # A budget above the deadline, so run_timed doesn't cap the timer's sleep.
    result = run(
        harness(tmp_path, f"run_timed quick {deadline} sleep 0.5\nsleep 0.3"), budget=deadline + 100
    )
    assert result.returncode == 0, result.stderr
    leftover = subprocess.run(
        ["pgrep", "-f", f"^sleep {deadline}$"], capture_output=True, text=True, check=False
    )
    if leftover.stdout.strip():  # don't leak it past the test
        subprocess.run(["pkill", "-f", f"^sleep {deadline}$"], check=False)
    assert leftover.stdout.strip() == "", f"orphaned timer sleep: {leftover.stdout}"


def test_instant_stages_leave_no_timer_sleep(tmp_path):
    # A stage that ends at once races its timer's fork of `sleep`: a group TERM
    # sent during the fork can miss the new child. Many instant stages make
    # that race likely; none may leave its timer's sleep behind.
    deadline = 1000 + random.randrange(9000)
    body = f"for n in $(seq 1 40); do run_timed quick {deadline} true >/dev/null; done"
    result = run(harness(tmp_path, body), budget=deadline + 100, timeout=120)
    assert result.returncode == 0, result.stderr
    leftover = subprocess.run(
        ["pgrep", "-f", f"^sleep {deadline}$"], capture_output=True, text=True, check=False
    )
    if leftover.stdout.strip():  # don't leak them past the test
        subprocess.run(["pkill", "-f", f"^sleep {deadline}$"], check=False)
    assert leftover.stdout.strip() == "", f"orphaned timer sleeps: {leftover.stdout.split()}"


def test_each_stage_log_is_removed_before_the_next(tmp_path):
    body = 'run_timed one 10 true\nfirst="$STAGE_LOG"\nrun_timed two 10 true\necho "first=$first second=$STAGE_LOG"'
    result = run(harness(tmp_path, body))
    assert result.returncode == 0, result.stderr
    first, second = re.search(r"first=(\S+) second=(\S+)", result.stdout).groups()
    assert first != second
    assert not Path(first).exists()


def test_a_fork_is_never_the_runner_even_before_bash_counts_it(tmp_path):
    probe = subprocess.run(
        ["bash", "-c", "echo ${BASHPID:-}"], capture_output=True, text=True, check=False
    )
    if not probe.stdout.strip():
        pytest.skip("bash without BASHPID (3.2): in_runner falls back to BASH_SUBSHELL")
    # A fork that gets a trap before bash bumps BASH_SUBSHELL still reads 0 there.
    # Simulate it: the fork's own pid must say it is not the runner.
    body = (
        "( BASH_SUBSHELL=0; if in_runner; then echo fork=runner; else echo fork=other; fi )\n"
        "if in_runner; then echo main=runner; fi"
    )
    result = run(harness(tmp_path, body))
    assert result.returncode == 0, result.stderr
    assert "fork=other" in result.stdout and "main=runner" in result.stdout
