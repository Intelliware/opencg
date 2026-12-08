"""Anonymous dynamic client registration in the bundled Keycloak
(restrict-dynamic-client-registration): the realm placeholder, what the
entrypoint sets and logs per environment, the one-time remediation script and
the production check's isolation. Everything runs on the host with stubs and
dummy values; the Keycloak behaviour itself is checked by `make idp-prod-check`
and the smoke."""

from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
REALM = REPO / "infra" / "keycloak" / "realm-opencg.json"
ENTRYPOINT = REPO / "infra" / "keycloak" / "entrypoint.sh"
RESTRICT = REPO / "infra" / "keycloak" / "restrict-registration.sh"
PROD_CHECK = REPO / "tests" / "smoke" / "idp-prod-check.sh"
OPERATIONS = REPO / "docs" / "OPERATIONS.md"
POLICY = "org.keycloak.services.clientregistration.policy.ClientRegistrationPolicy"
PLACEHOLDER = "${OPENCG_KEYCLOAK_DCR_MAX_CLIENTS}"
# What a fresh import of the committed realm creates in Keycloak 26.8.1 (task 1.1).
EXPECTED_CLIENTS = [
    "account",
    "account-console",
    "admin-cli",
    "broker",
    "opencg-admin-ui",
    "opencg-smoke",
    "opencg-smoke-legal",
    "opencg-smoke-reader",
    "realm-management",
    "security-admin-console",
]


def executable(path: Path, text: str) -> Path:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def clean_env(**extra: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("OPENCG__", "OPENCG_", "KC_", "COMPOSE_", "IDP_", "FAKE_"))
    }
    env.update(extra)
    return env


# --- realm --------------------------------------------------------------------


def policies(sub_type: str) -> list[dict]:
    realm = json.loads(REALM.read_text())
    return [p for p in realm["components"][POLICY] if p["subType"] == sub_type]


def test_anonymous_max_clients_is_the_placeholder() -> None:
    limits = [p for p in policies("anonymous") if p["providerId"] == "max-clients"]
    assert len(limits) == 1
    assert limits[0]["config"]["max-clients"] == [PLACEHOLDER]
    assert REALM.read_text().count(PLACEHOLDER) == 1


def test_other_registration_policies_unchanged() -> None:
    anonymous = {p["providerId"]: p for p in policies("anonymous")}
    assert anonymous["trusted-hosts"]["config"] == {
        "trusted-hosts": ["localhost", "127.0.0.1", "host.docker.internal"],
        "host-sending-registration-request-must-match": ["false"],
        "client-uris-must-match": ["true"],
    }
    assert {"consent-required", "scope", "allowed-client-templates"} <= anonymous.keys()
    assert "max-clients" not in {p["providerId"] for p in policies("authenticated")}


# --- entrypoint ---------------------------------------------------------------

BASE_ENV = {
    "KC_DB_PASSWORD": "x",
    "KC_BOOTSTRAP_ADMIN_PASSWORD": "x",
    "OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET": "x",
    "OPENCG__ADMIN_UI__PUBLIC_URL": "http://localhost:3000",
}
DEV_ENV = {
    name: "x"
    for name in (
        "OPENCG__SMOKE__CLIENT_SECRET",
        "OPENCG__SMOKE_READER__CLIENT_SECRET",
        "OPENCG__SMOKE_LEGAL__CLIENT_SECRET",
        "OPENCG__IDP__ALICE_PASSWORD",
        "OPENCG__IDP__BOB_PASSWORD",
        "OPENCG__IDP__CAROL_PASSWORD",
    )
}


def run_entrypoint(tmp_path: Path, environment: str | None) -> subprocess.CompletedProcess[str]:
    """The entrypoint with its container paths pointed into tmp_path and a fake
    kc.sh that prints what Keycloak would receive."""
    src = tmp_path / "src"
    src.mkdir()
    for name in ("realm-opencg.json", "realm-opencg-dev-users.json"):
        (src / name).write_text((REPO / "infra" / "keycloak" / name).read_text())
    (tmp_path / "uuid").write_text("00000000-0000-4000-8000-000000000000\n")
    executable(
        tmp_path / "kc.sh",
        '#!/bin/bash\necho "kc.sh $*"\n'
        'echo "DCR=${OPENCG_KEYCLOAK_DCR_MAX_CLIENTS-unset}"\n'
        'echo "TEST_CLIENTS=${OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED-unset}"\n',
    )
    script = (
        ENTRYPOINT.read_text()
        .replace("/opt/opencg/keycloak", str(src))
        .replace("/opt/keycloak/data/import", str(tmp_path / "import"))
        .replace("/opt/keycloak/bin/kc.sh", str(tmp_path / "kc.sh"))
        .replace("/proc/sys/kernel/random/uuid", str(tmp_path / "uuid"))
    )
    entrypoint = executable(tmp_path / "entrypoint.sh", script)
    env = clean_env(**BASE_ENV)
    if environment in ("dev", "test"):
        env.update(DEV_ENV)
    if environment is not None:
        env["OPENCG__ENVIRONMENT"] = environment
    return subprocess.run(
        ["bash", str(entrypoint)], env=env, capture_output=True, text=True, check=False
    )


FIRST_IMPORT_NOTE = (
    "(applies on first import only; an existing realm keeps its stored policy, "
    "see docs/OPERATIONS.md)"
)


@pytest.mark.parametrize(
    ("environment", "limit", "setting", "mode"),
    [
        ("dev", "200", "on for local URIs, max 200 clients", "start-dev"),
        ("test", "200", "on for local URIs, max 200 clients", "start-dev"),
        ("staging", "0", "off", "start"),
        ("production", "0", "off", "start"),
        (None, "0", "off", "start"),
    ],
)
def test_entrypoint_sets_and_logs_registration(
    tmp_path: Path, environment: str | None, limit: str, setting: str, mode: str
) -> None:
    p = run_entrypoint(tmp_path, environment)
    assert p.returncode == 0, p.stderr
    assert f"kc.sh {mode} --import-realm" in p.stdout
    assert f"DCR={limit}" in p.stdout
    assert (
        f"keycloak-entrypoint: realm import sets anonymous client registration {setting} "
        f"{FIRST_IMPORT_NOTE}"
    ) in p.stdout
    assert (tmp_path / "import" / "opencg-realm.json").read_text() == REALM.read_text()


def test_entrypoint_still_refuses_dev_only_values_in_production(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    env = clean_env(**BASE_ENV, OPENCG__ENVIRONMENT="production")
    env["KC_BOOTSTRAP_ADMIN_PASSWORD"] = "dev-only-keycloak-admin"
    script = ENTRYPOINT.read_text().replace("/opt/keycloak/data/import", str(tmp_path / "i"))
    script = script.replace("/opt/opencg/keycloak", str(REPO / "infra" / "keycloak"))
    p = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, check=False)
    assert p.returncode == 1
    assert "KC_BOOTSTRAP_ADMIN_PASSWORD still set" in p.stderr
    assert "realm import sets" not in p.stdout
