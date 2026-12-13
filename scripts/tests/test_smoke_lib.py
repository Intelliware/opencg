"""Unit tests for helpers in tests/smoke/lib.sh (run by `make test-scripts`).

lib.sh is sourced with OPENCG_ROOT pointing at an empty directory, so it never
reads the repository's .env.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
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


def _sha10(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:10]


@pytest.mark.parametrize(
    ("run_id", "folded"),
    [
        ("20261202101500-4242", "202612021015004242"),
        ("20261202101500-4242-legal", "202612021015004242legal"),
        ("e2e-20261202101500-77-ui", "e2e2026120210150077ui"),
        ("Mixed_Case-ID", "mixedcaseid"),
    ],
)
def test_fixture_token(tmp_path, run_id, folded):
    assert run_lib(tmp_path, 'fixture_token "$1"', run_id) == f"smk{folded}{_sha10(run_id)}"


def test_fixture_token_keeps_ids_that_fold_alike_apart(tmp_path):
    ids = ["FOO", "BAR", "foo", "Foo", "AB", "A-B", "A_B", "ab", "a-b", "a_b"]
    tokens = run_lib(
        tmp_path, 'for id in "$@"; do fixture_token "$id"; echo; done', *ids
    ).splitlines()
    assert len(set(tokens)) == len(ids), dict(zip(ids, tokens, strict=True))
    assert all(re.fullmatch(r"smk[a-z0-9]+", t) for t in tokens), tokens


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
