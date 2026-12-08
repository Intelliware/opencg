"""Unit tests for helpers in tests/smoke/lib.sh (run by `make test-scripts`).

lib.sh is sourced with OPENCG_ROOT pointing at an empty directory, so it never
reads the repository's .env.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent.parent / "tests" / "smoke" / "lib.sh"


def run_lib(tmp_path: Path, script: str, *args: str) -> str:
    result = subprocess.run(
        ["bash", "-c", f'source "{LIB}"; {script}', "bash", *args],
        env={
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
            "OPENCG_ROOT": str(tmp_path),
        },
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


@pytest.mark.parametrize(
    ("run_id", "token"),
    [
        ("20261202101500-4242", "smk202612021015004242"),
        ("20261202101500-4242-legal", "smk202612021015004242legal"),
        ("e2e-20261202101500-77-ui", "smke2e2026120210150077ui"),
        ("Mixed_Case-ID", "smkmixedcaseid"),
    ],
)
def test_fixture_token(tmp_path, run_id, token):
    assert run_lib(tmp_path, 'fixture_token "$1"', run_id) == token


def test_fixture_token_keeps_mixed_case_ids_apart(tmp_path):
    foo = run_lib(tmp_path, 'fixture_token "$1"', "FOO")
    bar = run_lib(tmp_path, 'fixture_token "$1"', "BAR")
    assert (foo, bar) == ("smkfoo", "smkbar")


FAKE_COMPOSE = r"""
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
if args[2] == "ingestion":
    if os.environ.get("FAKE_GIT_FAILS"):
        sys.exit(1)
    print("hint: some git chatter")
    print(os.environ["FAKE_SHA"])
"""


@pytest.mark.parametrize(
    ("script", "fixture_id"),
    [('fixture_create "$1"', "abc"), ('fixture_add_phrase "$1"', "abc-legal")],
)
def test_fixture_commits_are_registered(tmp_path, script, fixture_id):
    fake = tmp_path / "fake.py"
    fake.write_text(FAKE_COMPOSE)
    log = tmp_path / "calls.log"
    sha = "0123456789abcdef0123456789abcdef01234567"
    env = {
        "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        "OPENCG_ROOT": str(tmp_path),
        "FAKE_LOG": str(log),
        "FAKE_SHA": sha,
    }
    body = f'source "{LIB}"; COMPOSE=("{sys.executable}" "{fake}"); {script}'
    result = subprocess.run(
        ["bash", "-c", body, "bash", fixture_id],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert [c[2] for c in calls] == ["ingestion", "postgres"]
    sql = calls[1][-1]
    assert "CREATE TABLE IF NOT EXISTS opencg_smoke.fixture_copy" in sql
    assert f"VALUES ('{fixture_id}', '{sha}')" in sql

    # No commit, no registration (and the failure is reported).
    log.write_text("")
    failed = subprocess.run(
        ["bash", "-c", body, "bash", fixture_id],
        env={**env, "FAKE_GIT_FAILS": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert failed.returncode != 0
    assert [json.loads(line)[2] for line in log.read_text().splitlines()] == ["ingestion"]


FIXTURE_SH = LIB.parent / "fixture.sh"


@pytest.mark.parametrize(("sig", "code"), [(signal.SIGTERM, 143), (signal.SIGINT, 130)])
def test_fixture_prune_removes_token_files_when_interrupted(tmp_path, sig, code):
    # A fake `docker` that hangs, so the prune is still running when signalled.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "docker"
    fake.write_text("#!/bin/sh\nexec sleep 30\n")
    fake.chmod(0o755)
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    (tmp_path / "root").mkdir()
    process = subprocess.Popen(
        ["bash", str(FIXTURE_SH), "prune"],
        env={
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "OPENCG_ROOT": str(tmp_path / "root"),
            "TMPDIR": str(tmp),
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        # Its own process group, so the signal reaches it like a Ctrl-C would.
        start_new_session=True,
    )
    deadline = time.monotonic() + 10
    while not any(tmp.iterdir()) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert any(tmp.iterdir()), "auth_init made no token directory"
    os.killpg(process.pid, sig)
    assert process.wait(timeout=10) == code
    assert list(tmp.iterdir()) == []
