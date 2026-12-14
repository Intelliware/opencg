"""tests/smoke/local-prod.sh with stub `docker` and `curl`: nothing reaches Docker
or the network (the MCP step dials a closed loopback port). Checks the temporary
client is always deleted, the output, and that no secret is printed."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SECRET = "dummy-admin-secret-4d2e"

DOCKER_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$STUB_LOG"
case "$*" in
  *" ps -q "*) echo "id-${@: -1}" ;;
  "inspect "*)
    printf 'OPENCG__ENVIRONMENT=production\\nOPENCG__AUTH__MODE=oidc\\nOPENCG__AUTH__API_KEYS_FILE=\\nOPENCG__MCP__HTTP_TOKEN=\\n' ;;
esac
exit 0
"""

CURL_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$STUB_LOG"
args="$*"
case "$args" in
  *"-X DELETE"*) exit 0 ;;
  *"realms/master/protocol"*) echo '{"access_token":"admin-token-value"}' ;;
  *"users?username="*) echo '[]' ;;
  *"/mcp"*) printf '401' ;;
  *"clients-registrations"*) printf '403' ;;
  *"service-account-user"*) echo '{"id":"sa-1"}' ;;
  *"roles/reader"*) echo '{"name":"reader"}' ;;
  *"clients?clientId="*) echo '[{"id":"client-uuid-1"}]' ;;
  *"/admin/realms/opencg/clients"*"-X POST"*|*"-X POST"*"/admin/realms/opencg/clients"*) ;;
  *"/admin/realms/opencg/clients"*) echo '[]' ;;
  *"realms/opencg/protocol/openid-connect/token"*) echo '{"access_token":"client-token-value"}' ;;
esac
exit 0
"""


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "scripts").mkdir()
    shutil.copy(REPO / "scripts" / "keycloak-env.sh", tmp_path / "scripts")
    (tmp_path / ".env.local-prod").write_text(
        "OPENCG__BIND_ADDRESS=127.0.0.1\nOPENCG__MCP__HOST_PORT=1\nOPENCG__KEYCLOAK__HOST_PORT=8580\n"
    )
    (tmp_path / ".env.local-prod.keycloak").write_text(
        f"OPENCG__KEYCLOAK__ADMIN_PASSWORD={SECRET}\n"
    )
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, text in (("docker", DOCKER_STUB), ("curl", CURL_STUB)):
        (bindir / name).write_text(text)
        (bindir / name).chmod(0o755)
    return tmp_path


def run(root: Path) -> tuple[subprocess.CompletedProcess[str], str]:
    log = root / "stub.log"
    log.write_text("")
    env = {
        **os.environ,
        "OPENCG_ROOT": str(root),
        "STUB_LOG": str(log),
        "LOCAL_PROD_DOCKER": str(root / "bin" / "docker"),
        "LOCAL_PROD_CURL": str(root / "bin" / "curl"),
    }
    r = subprocess.run(
        ["bash", str(REPO / "tests/smoke/local-prod.sh")],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=120,
    )
    return r, log.read_text()


def test_temporary_client_deleted_even_when_a_check_fails(root: Path):
    r, log = run(root)
    out = r.stdout + r.stderr
    assert r.returncode == 1  # the MCP step dials a closed port
    assert "MCP retrieve with the temporary client failed" in out
    assert "temporary client" in out and "deleted" in out
    assert "-X DELETE" in log and "clients/client-uuid-1" in log
    for line in (
        "MCP without a token: 401",
        "MCP with an API key: 401",
        "anonymous client registration: 403, no client created",
        "dev user alice is absent",
        "pipeline: OPENCG__AUTH__MODE is oidc",
        "postgres: container port 5432 is not published",
    ):
        assert line in out


def test_no_secret_is_printed(root: Path):
    r, log = run(root)
    out = r.stdout + r.stderr
    for secret in (SECRET, "admin-token-value", "client-token-value"):
        assert secret not in out
        assert secret not in log


def test_published_port_is_a_failure(root: Path):
    (root / "bin" / "docker").write_text(
        DOCKER_STUB.replace("exit 0", 'case "$*" in *" port "*) echo 0.0.0.0:5432;; esac; exit 0')
    )
    r, _ = run(root)
    assert r.returncode == 1
    assert "is published on the host" in r.stderr


def test_missing_env_files_stop_early(root: Path):
    (root / ".env.local-prod").unlink()
    r, log = run(root)
    assert r.returncode == 1
    assert "make local-prod-init" in r.stderr
    assert log == ""


def test_admin_password_read_like_compose_with_private_files(root: Path):
    # Read the way Compose does: app file visible to interpolation, quotes removed.
    with (root / ".env.local-prod").open("a") as f:
        f.write("KC_BASE=from-app\n")
    (root / ".env.local-prod.keycloak").write_text(
        'OPENCG__KEYCLOAK__ADMIN_PASSWORD="${KC_BASE}-pw"\n'
    )
    capture = root / "seen"
    (root / "bin" / "curl").write_text(
        CURL_STUB.replace(
            'args="$*"\n',
            'args="$*"\nfor a in "$@"; do case "$a" in password@*) f="${a#password@}"; '
            'cat "$f" > "$SEEN"; stat -c %a "$f" 2>/dev/null >> "$SEEN.mode" '
            '|| stat -f %Lp "$f" >> "$SEEN.mode";; esac; done\n',
        )
    )
    log = root / "stub.log"
    log.write_text("")
    env = {
        **os.environ,
        "OPENCG_ROOT": str(root),
        "STUB_LOG": str(log),
        "SEEN": str(capture),
        "LOCAL_PROD_DOCKER": str(root / "bin" / "docker"),
        "LOCAL_PROD_CURL": str(root / "bin" / "curl"),
    }
    subprocess.run(
        ["bash", str(REPO / "tests/smoke/local-prod.sh")],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=120,
    )
    assert capture.read_text() == "from-app-pw"
    assert (root / "seen.mode").read_text().split()[0] == "600"


def test_temp_files_created_under_umask_077():
    text = (REPO / "tests/smoke/local-prod.sh").read_text()
    assert text.index("umask 077") < text.index("client.json")
