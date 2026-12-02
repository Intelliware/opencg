"""infra/keycloak/entrypoint.sh: each missing variable points to the example file
that holds it (split-keycloak-env). The script stops in `require` before it touches
any file, so these run on the host with dummy values."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ENTRYPOINT = Path(__file__).resolve().parents[2] / "infra" / "keycloak" / "entrypoint.sh"

FULL = {
    "KC_DB_PASSWORD": "x",
    "KC_BOOTSTRAP_ADMIN_PASSWORD": "x",
    "OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET": "x",
    "OPENCG__ADMIN_UI__PUBLIC_URL": "http://localhost:3000",
}


def run(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    base = {k: v for k, v in os.environ.items() if not k.startswith(("OPENCG__", "KC_"))}
    base.update(env)
    return subprocess.run(
        ["bash", str(ENTRYPOINT)], env=base, capture_output=True, text=True, check=False
    )


@pytest.mark.parametrize(
    ("missing", "example"),
    [
        ("KC_DB_PASSWORD", ".env.keycloak.example"),
        ("KC_BOOTSTRAP_ADMIN_PASSWORD", ".env.keycloak.example"),
        ("OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET", ".env.example,"),
        ("OPENCG__ADMIN_UI__PUBLIC_URL", ".env.example,"),
    ],
)
def test_missing_variable_names_its_example_file(missing: str, example: str) -> None:
    env = {k: v for k, v in FULL.items() if k != missing}
    env["OPENCG__ENVIRONMENT"] = "production"
    p = run(env)
    assert p.returncode == 1
    assert f"{missing} must be set (see {example}" in p.stderr

