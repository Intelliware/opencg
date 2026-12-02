"""Unit tests for helpers in tests/smoke/lib.sh (run by `make test-scripts`).

lib.sh is sourced with OPENCG_ROOT pointing at an empty directory, so it never
reads the repository's .env.
"""

from __future__ import annotations

import subprocess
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
