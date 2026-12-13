"""demo/scripts/common.sh with the Keycloak env file (split-keycloak-env).

The scripts are copied into a throwaway tree with dummy values and a stub
`docker`. No test lets a demo script get past its dev check or preflight: the
next steps would call the stack's published ports."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SECRET = "dummy-secret-value-9f3c"

DOCKER_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$STUB_LOG"
case "$*" in
  "compose version --short") echo 5.7.0 ;;
  *" exec -T postgres bash -s") cat > /dev/null ;;
esac
"""


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    shutil.copytree(REPO / "demo" / "scripts", tmp_path / "demo" / "scripts")
    (tmp_path / "scripts").mkdir()
    shutil.copy(REPO / "scripts" / "keycloak-env.sh", tmp_path / "scripts")
    shutil.copy(REPO / ".env.keycloak.example", tmp_path)
    init = tmp_path / "infra" / "postgres" / "init"
    init.mkdir(parents=True)
    shutil.copy(REPO / "infra" / "postgres" / "init" / "015_keycloak_db.sh", init)
    (tmp_path / ".env").write_text("OPENCG__ENVIRONMENT=dev\n")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "docker"
    stub.write_text(DOCKER_STUB)
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    return tmp_path


def run(tree: Path, script: str):
    e = {k: v for k, v in os.environ.items() if not k.startswith(("OPENCG__", "OPENCG_", "STUB_"))}
    e.update(PATH=f"{tree / 'bin'}:{os.environ['PATH']}", STUB_LOG=str(tree / "docker.log"))
    return subprocess.run(
        ["bash", "-c", script], env=e, capture_output=True, text=True, check=False
    )


def calls(tree: Path) -> list[str]:
    log = tree / "docker.log"
    return log.read_text().splitlines() if log.exists() else []


def src(tree: Path) -> str:
    return f'source "{tree}/demo/scripts/common.sh"; '


def test_sourcing_runs_no_preflight(tree: Path) -> None:
    (tree / ".env").write_text(
        f"OPENCG__ENVIRONMENT=dev\nOPENCG__KEYCLOAK__ADMIN_PASSWORD={SECRET}\n"
    )
    p = run(tree, src(tree) + "echo sourced")
    assert p.returncode == 0, p.stderr
    assert p.stdout == "sourced\n"
    assert not (tree / ".env.keycloak").exists()
    assert not any(c.startswith("compose") for c in calls(tree))


def test_cfg_reads_the_demo_password_from_the_keycloak_file(tree: Path) -> None:
    (tree / ".env.keycloak").write_text("export OPENCG__DEMO__PASSWORD='kc-demo'\n")
    p = run(tree, src(tree) + 'printf "%s" "$(cfg OPENCG__DEMO__PASSWORD "")"')
    assert p.stdout == "kc-demo", p.stderr


@pytest.mark.parametrize(
    ("line", "value"),
    [
        ("export OPENCG__DEMO__X=exported", "exported"),
        ("OPENCG__DEMO__X = spaced", "spaced"),
        ("OPENCG__DEMO__X=val    # inline comment", "val"),
        ("OPENCG__DEMO__X='quoted'", "quoted"),
        ("OPENCG__DEMO__X=crlf\r", "crlf"),
    ],
)
def test_cfg_reads_env_like_compose(tree: Path, line: str, value: str) -> None:
    (tree / ".env").write_text(f"OPENCG__ENVIRONMENT=dev\nOPENCG__DEMO__X=first\n{line}\n")
    p = run(tree, src(tree) + 'printf "%s" "$(cfg OPENCG__DEMO__X "")"')
    assert p.stdout == value, p.stderr


def test_require_dev_accepts_compose_forms(tree: Path) -> None:
    (tree / ".env").write_text("export OPENCG__ENVIRONMENT = dev # local stack\n")
    p = run(tree, src(tree) + "require_dev; echo ok")
    assert (p.returncode, p.stdout) == (0, "ok\n"), p.stderr


def test_require_dev_empty_shell_value_means_production(tree: Path) -> None:
    # Compose resolves ${OPENCG__ENVIRONMENT:-production} with the empty shell
    # value, never .env's, so the demo stack would run as production.
    p = run(tree, "export OPENCG__ENVIRONMENT=; " + src(tree) + "require_dev; echo ok")
    assert p.returncode != 0 and "ok" not in p.stdout
    assert "(got 'production')" in p.stderr


def test_require_dev_shell_value_wins_over_env(tree: Path) -> None:
    (tree / ".env").write_text("OPENCG__ENVIRONMENT=production\n")
    p = run(tree, "export OPENCG__ENVIRONMENT=dev; " + src(tree) + "require_dev; echo ok")
    assert (p.returncode, p.stdout) == (0, "ok\n"), p.stderr


def test_cfg_missing_name_under_errexit(tree: Path) -> None:
    # common.sh sets `set -euo pipefail` itself (bash 3.2 on macOS): a name in
    # neither file must give the default, called in a substitution and bare.
    (tree / ".env.keycloak").write_text("OPENCG__DEMO__PASSWORD=x\n")
    p = run(tree, src(tree) + 'q="$(cfg MISSING_NAME 5)"; cfg MISSING2 3; echo " end:$q"')
    assert (p.returncode, p.stdout) == (0, "3 end:5\n"), p.stderr


def test_compose_gets_the_keycloak_file_only_when_it_exists(tree: Path) -> None:
    script = src(tree) + 'printf "%s\\n" "${COMPOSE[@]}"'
    assert str(tree / ".env.keycloak") not in run(tree, script).stdout
    (tree / ".env.keycloak").write_text("X=1\n")
    assert str(tree / ".env.keycloak") in run(tree, script).stdout


def test_demo_preflight_creates_file_and_adds_it(tree: Path) -> None:
    p = run(tree, src(tree) + 'demo_preflight; printf "%s\\n" "${COMPOSE[@]}"')
    assert p.returncode == 0, p.stderr
    assert (tree / ".env.keycloak").exists()
    assert p.stdout.splitlines().count(str(tree / ".env.keycloak")) == 1
    assert "created .env.keycloak" in p.stderr


def test_demo_preflight_adds_the_file_once(tree: Path) -> None:
    (tree / ".env.keycloak").write_text("OPENCG__KEYCLOAK__DB_PASSWORD=x\n")
    p = run(tree, src(tree) + 'demo_preflight; demo_preflight; printf "%s\\n" "${COMPOSE[@]}"')
    assert p.returncode == 0, p.stderr
    assert p.stdout.splitlines().count(str(tree / ".env.keycloak")) == 1


def test_demo_preflight_refuses_leftovers(tree: Path) -> None:
    (tree / ".env").write_text(f"OPENCG__ENVIRONMENT=dev\nOPENCG__DEMO__PASSWORD={SECRET}\n")
    p = run(tree, src(tree) + "demo_preflight; echo after")
    assert p.returncode != 0 and "after" not in p.stdout
    assert "OPENCG__DEMO__PASSWORD" in p.stderr and SECRET not in p.stderr


@pytest.mark.parametrize("environment", ["test", "production"])
def test_demo_smoke_outside_dev_touches_nothing(tree: Path, environment: str) -> None:
    (tree / ".env").write_text(f"OPENCG__ENVIRONMENT={environment}\n")
    p = run(tree, f'"{tree}/demo/scripts/smoke.sh"')
    assert p.returncode != 0
    assert "demo tooling runs only with OPENCG__ENVIRONMENT=dev" in p.stderr
    assert not (tree / ".env.keycloak").exists()
    assert not any(c.startswith("compose") for c in calls(tree))


def test_client_token_runs_no_preflight(tree: Path) -> None:
    # Outside dev, client-token.sh stops at require_dev; it must never have run
    # the preflight (its stdout is a bare token for corpus.py).
    (tree / ".env").write_text("OPENCG__ENVIRONMENT=production\n")
    p = run(tree, f'"{tree}/demo/scripts/client-token.sh" opencg-demo-x')
    assert p.returncode != 0
    assert p.stdout == ""
    assert not (tree / ".env.keycloak").exists()


def test_cfg_reads_the_keycloak_file_after_env(tree: Path) -> None:
    # Compose reads .env.keycloak after .env, so it may refer to .env's variables.
    (tree / ".env").write_text("OPENCG__ENVIRONMENT=dev\nDEMO_PW=from-env\n")
    (tree / ".env.keycloak").write_text("OPENCG__DEMO__PASSWORD=${DEMO_PW}-kc\n")
    p = run(tree, src(tree) + 'printf "%s" "$(cfg OPENCG__DEMO__PASSWORD "")"')
    assert p.stdout == "from-env-kc", p.stderr
