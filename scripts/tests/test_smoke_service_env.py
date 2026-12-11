"""check_service_env in tests/smoke/lib.sh (isolate-service-env, design D4).

A stub `docker` on PATH answers `compose config`, `compose ps` and the two
`inspect` calls from environment variables; nothing reaches Docker, and every
value is a dummy.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SECRET = "dummy-secret-value-4b1d"

DOCKER_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$STUB_LOG"
case "$*" in
  *" config --format json") printf '%s' "$STUB_CONFIG"; exit "${STUB_CONFIG_EXIT:-0}" ;;
  *" ps --services --status running") printf '%b' "$STUB_SERVICES"; exit "${STUB_PS_EXIT:-0}" ;;
  *" ps -q "*) echo "id-${@: -1}" ;;
  "inspect --format {{.Image}} "*) echo "img-${@: -1}" ;;
  "image inspect "*) id="${@: -1}"; var="STUB_IMG_${id//-/_}"; printf '%b' "${!var:-}"; exit "${STUB_IMG_EXIT:-0}" ;;
  "inspect "*) id="${@: -1}"; var="STUB_ENV_${id//-/_}"; printf '%b' "${!var:-}" ;;
esac
"""

APP = ("pipeline", "ingestion", "mcp-server", "admin-ui")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / ".env").write_text("OPENCG__ENVIRONMENT=dev\n")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "docker"
    stub.write_text(DOCKER_STUB)
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    return tmp_path


def config(**services: dict[str, str | None]) -> str:
    return json.dumps({"services": {k: {"environment": v} for k, v in services.items()}})


def key(service: str) -> str:
    return service.replace("-", "_")


def good() -> dict[str, str]:
    """A matching stack: each app service has one valued setting, one unset bare key
    and an image that sets PATH; qdrant has no environment at all."""
    services = {s: {"OPENCG__ENVIRONMENT": "dev", "OPENCG__UNSET__BARE": None} for s in APP}
    services["admin-ui"]["OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET"] = SECRET
    env = {
        "STUB_CONFIG": config(**services, qdrant={}),
        "STUB_SERVICES": "\\n".join([*APP, "qdrant"]) + "\\n",
    }
    for s in (*APP, "qdrant"):
        env[f"STUB_IMG_img_id_{key(s)}"] = "PATH=/usr/bin\\n"
        env[f"STUB_ENV_id_{key(s)}"] = "PATH=/usr/bin\\n"
    for s in APP:
        env[f"STUB_ENV_id_{key(s)}"] += "OPENCG__ENVIRONMENT=dev\\nOPENCG__UNSET__BARE\\n"
    env["STUB_ENV_id_admin_ui"] += f"OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET={SECRET}\\n"
    return env


def run(root: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    e = {k: v for k, v in os.environ.items() if not k.startswith(("OPENCG__", "OPENCG_", "STUB_"))}
    e.update(
        OPENCG_ROOT=str(root),
        PATH=f"{root / 'bin'}:{os.environ['PATH']}",
        STUB_LOG=str(root / "docker.log"),
        **env,
    )
    script = f'set -euo pipefail; source "{REPO}/tests/smoke/lib.sh"; check_service_env'
    return subprocess.run(
        ["bash", "-c", script], env=e, capture_output=True, text=True, check=False
    )


def test_passes_on_a_matching_stack(root: Path) -> None:
    p = run(root, good())
    assert p.returncode == 0, p.stderr
    assert SECRET not in p.stdout + p.stderr
    log = (root / "docker.log").read_text()
    assert "config --format json" in log and "ps --services --status running" in log


def test_catches_an_extra_variable(root: Path) -> None:
    env = good()
    env["STUB_ENV_id_pipeline"] += f"OPENCG__PROVIDERS__CHAT__API_KEY={SECRET}\\n"
    p = run(root, env)
    assert p.returncode == 1
    assert "pipeline holds variables" in p.stderr and "OPENCG__PROVIDERS__CHAT__API_KEY" in p.stderr
    assert SECRET not in p.stdout + p.stderr


def test_a_variable_compose_no_longer_sets_is_extra(root: Path) -> None:
    # OPENCG__UNSET__BARE is an unset bare key in compose; a container holding a
    # value for it was created before the line left .env.
    env = good()
    env["STUB_ENV_id_ingestion"] += f"OPENCG__UNSET__BARE={SECRET}\\n"
    p = run(root, env)
    assert p.returncode == 1
    assert "ingestion holds variables" in p.stderr and "OPENCG__UNSET__BARE" in p.stderr
    assert SECRET not in p.stdout + p.stderr


def test_a_variable_the_image_sets_is_allowed(root: Path) -> None:
    env = good()
    env["STUB_IMG_img_id_admin_ui"] += "NODE_ENV=production\\n"
    env["STUB_ENV_id_admin_ui"] += "NODE_ENV=production\\n"
    assert run(root, env).returncode == 0


def test_hostname_is_not_a_leak(root: Path) -> None:
    env = good()
    env["STUB_ENV_id_mcp_server"] += "HOSTNAME=abc123\\n"
    assert run(root, env).returncode == 0


def test_a_hostname_compose_gives_must_be_held(root: Path) -> None:
    env = good()
    services = json.loads(env["STUB_CONFIG"])["services"]
    services["pipeline"]["environment"]["HOSTNAME"] = "pipeline"
    env["STUB_CONFIG"] = json.dumps({"services": services})
    p = run(root, env)
    assert p.returncode == 1 and "pipeline lacks variables" in p.stderr and "HOSTNAME" in p.stderr
    env["STUB_ENV_id_pipeline"] += "HOSTNAME=pipeline\\n"
    assert run(root, env).returncode == 0


def test_catches_a_stale_container(root: Path) -> None:
    env = good()
    env["STUB_ENV_id_admin_ui"] = "PATH=/usr/bin\\nOPENCG__ENVIRONMENT=dev\\n"
    p = run(root, env)
    assert p.returncode == 1
    assert "admin-ui lacks variables" in p.stderr
    assert "OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET" in p.stderr


def test_skips_an_orphan_service(root: Path) -> None:
    env = good()
    env["STUB_SERVICES"] += "grafana\\n"
    env["STUB_ENV_id_grafana"] = f"GF_SECURITY_ADMIN_PASSWORD={SECRET}\\n"
    p = run(root, env)
    assert p.returncode == 0, p.stderr
    assert "id-grafana" not in (root / "docker.log").read_text()


def test_fails_when_an_opencg_service_is_not_running(root: Path) -> None:
    env = good()
    env["STUB_SERVICES"] = "pipeline\\ningestion\\nadmin-ui\\nqdrant\\n"
    p = run(root, env)
    assert p.returncode == 1
    assert "mcp-server is not running" in p.stderr


def test_fails_when_nothing_is_running(root: Path) -> None:
    env = good()
    env["STUB_SERVICES"] = ""
    p = run(root, env)
    assert p.returncode == 1
    assert all(f"{s} is not running" in p.stderr for s in APP)


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"STUB_CONFIG_EXIT": "1"}, "could not read the compose configuration"),
        ({"STUB_CONFIG": "not json"}, "could not read the compose configuration"),
        ({"STUB_PS_EXIT": "1"}, "could not list the running services"),
        ({"STUB_IMG_EXIT": "1"}, "could not read the image environment of"),
    ],
)
def test_fails_when_docker_fails(root: Path, override: dict[str, str], message: str) -> None:
    env = {**good(), **override}
    p = run(root, env)
    assert p.returncode == 1
    assert message in p.stderr
    assert SECRET not in p.stdout + p.stderr
