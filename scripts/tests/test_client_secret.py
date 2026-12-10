"""demo/scripts/client-secret.sh refuses to print a secret to a terminal (run by
`make test-scripts`). Only the refusal is exercised: past it the script needs Keycloak."""

from __future__ import annotations

import os
import pty
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "demo" / "scripts" / "client-secret.sh"


def test_refuses_a_terminal_before_reading_anything(tmp_path: Path) -> None:
    leader, follower = pty.openpty()
    try:
        out = subprocess.run(
            [str(SCRIPT), "opencg-demo-reader"],
            stdout=follower,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
            check=False,
            # not dev mode: without the terminal check the script stops at the dev check
            # (with another message), never reaching kcadm
            env={**os.environ, "OPENCG__ENVIRONMENT": "production"},
            cwd=tmp_path,
        )
    finally:
        os.close(follower)
        os.close(leader)
    assert out.returncode != 0
    assert "not a terminal" in out.stderr


def test_a_pipe_passes_the_terminal_check(tmp_path: Path) -> None:
    # without dev mode the script stops at the next check, never reaching kcadm
    out = subprocess.run(
        [str(SCRIPT), "opencg-demo-reader"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env={**os.environ, "OPENCG__ENVIRONMENT": "production"},
        cwd=tmp_path,
    )
    assert out.returncode != 0
    assert "not a terminal" not in out.stderr
    assert "OPENCG__ENVIRONMENT=dev" in out.stderr
