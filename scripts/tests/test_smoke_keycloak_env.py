"""tests/smoke/lib.sh, run.sh and fixture.sh with the Keycloak env file
(split-keycloak-env). A stub `docker` on PATH logs every call; nothing reaches
Docker, and every file is a throwaway with dummy values."""

from __future__ import annotations

import os
import re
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
  *" ps -q "*) echo "id-${@: -1}" ;;
  "inspect "*)
    id="${@: -1}"; var="STUB_ENV_${id//-/_}"; printf '%b' "${!var:-}" ;;
  *" exec -T postgres bash -s") cat > /dev/null ;;
esac
"""


@pytest.fixture
def root(tmp_path: Path) -> Path:
    shutil.copy(REPO / ".env.keycloak.example", tmp_path)
    init = tmp_path / "infra" / "postgres" / "init"
    init.mkdir(parents=True)
    shutil.copy(REPO / "infra" / "postgres" / "init" / "015_keycloak_db.sh", init)
    (tmp_path / ".env").write_text("OPENCG__ENVIRONMENT=dev\nOPENCG__PIPELINE__HOST_PORT=8000\n")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "docker"
    stub.write_text(DOCKER_STUB)
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    return tmp_path


def bash(root: Path, script: str, env: dict[str, str] | None = None, args: tuple[str, ...] = ()):
    e = {k: v for k, v in os.environ.items() if not k.startswith(("OPENCG__", "OPENCG_", "STUB_"))}
    e.update(
        OPENCG_ROOT=str(root),
        PATH=f"{root / 'bin'}:{os.environ['PATH']}",
        STUB_LOG=str(root / "docker.log"),
    )
    e.update(env or {})
    return subprocess.run(
        ["bash", "-c", script, "_", *args], env=e, capture_output=True, text=True, check=False
    )


LIB = f'set -euo pipefail; source "{REPO}/tests/smoke/lib.sh"; '


def calls(root: Path) -> list[str]:
    log = root / "docker.log"
    return log.read_text().splitlines() if log.exists() else []


def test_cfg_reads_shell_then_keycloak_file_then_env(root: Path) -> None:
    (root / ".env").write_text("A_FROM_ENV=env\nBOTH=env\n")
    (root / ".env.keycloak").write_text("export BOTH='kc'\nKC_ONLY=\"kc only\"\r\n")
    p = bash(
        root,
        LIB
        + 'printf "%s|%s|%s|%s" "$(cfg A_FROM_ENV d)" "$(cfg BOTH d)" "$(cfg KC_ONLY d)" "$(cfg NOPE d)"',
    )
    assert p.stdout == "env|kc|kc only|d", p.stderr
    p = bash(root, LIB + 'printf "%s" "$(cfg BOTH d)"', env={"BOTH": "shell"})
    assert p.stdout == "shell"


@pytest.mark.parametrize(
    ("line", "value"),
    [
        ("export OPENCG__X__HOST_PORT=8001", "8001"),
        ("OPENCG__X__HOST_PORT = 8002", "8002"),
        ("OPENCG__X__HOST_PORT=8003    # moved off 8000", "8003"),
        ('OPENCG__X__HOST_PORT="8004"', "8004"),
        ("OPENCG__X__HOST_PORT=8005\r", "8005"),
    ],
)
def test_cfg_reads_env_like_compose(root: Path, line: str, value: str) -> None:
    (root / ".env").write_text(f"OPENCG__X__HOST_PORT=1\n{line}\n")
    p = bash(root, LIB + 'printf "%s" "$(cfg OPENCG__X__HOST_PORT d)"')
    assert p.stdout == value, p.stderr


def test_cfg_reads_every_env_example_line_as_written(root: Path) -> None:
    # Each active line in .env.example is a plain NAME=value, so reading .env
    # like Compose gives the same values the old `sed s/^NAME=//` reader did.
    lines = [
        x for x in (REPO / ".env.example").read_text().splitlines() if re.match(r"[A-Z_]+=", x)
    ]
    expected = {k: v for k, _, v in (x.partition("=") for x in lines)}
    shutil.copy(REPO / ".env.example", root / ".env")
    script = LIB + 'for k in "$@"; do printf "%s=%s\\n" "$k" "$(cfg "$k" "")"; done'
    p = bash(root, script, args=tuple(expected))
    assert p.returncode == 0, p.stderr
    assert dict(x.split("=", 1) for x in p.stdout.splitlines()) == expected


def test_cfg_missing_name_under_errexit(root: Path) -> None:
    # LIB runs under `set -euo pipefail` (bash 3.2 on macOS): a name in neither
    # file must give the default, called in a substitution and bare.
    (root / ".env.keycloak").write_text("OPENCG__SMOKE__CLIENT_SECRET=x\n")
    p = bash(root, LIB + 'q="$(cfg MISSING_NAME 5)"; cfg MISSING2 3; echo " end:$q"')
    assert (p.returncode, p.stdout) == (0, "3 end:5\n"), p.stderr


def test_compose_gets_the_keycloak_file_only_when_it_exists(root: Path) -> None:
    script = LIB + 'printf "%s\\n" "${COMPOSE[@]}"'
    assert str(root / ".env.keycloak") not in bash(root, script).stdout
    (root / ".env.keycloak").write_text("X=1\n")
    assert str(root / ".env.keycloak") in bash(root, script).stdout


def test_sourcing_runs_no_preflight(root: Path) -> None:
    (root / ".env").write_text(f"OPENCG__KEYCLOAK__ADMIN_PASSWORD={SECRET}\n")
    p = bash(root, LIB + "echo sourced")
    assert p.returncode == 0 and p.stdout == "sourced\n"
    assert calls(root) == []
    assert not (root / ".env.keycloak").exists()


def test_smoke_preflight_oidc_creates_file_and_adds_it(root: Path) -> None:
    p = bash(root, LIB + 'smoke_preflight; printf "%s\\n" "${COMPOSE[@]}"')
    assert p.returncode == 0, p.stderr
    assert (root / ".env.keycloak").exists()
    assert p.stdout.splitlines().count(str(root / ".env.keycloak")) == 1
    assert "created .env.keycloak" in p.stderr
    assert any(c.endswith("up -d --wait postgres") for c in calls(root))


def test_smoke_preflight_adds_the_file_once(root: Path) -> None:
    (root / ".env.keycloak").write_text("OPENCG__KEYCLOAK__DB_PASSWORD=x\n")
    p = bash(root, LIB + 'smoke_preflight; smoke_preflight; printf "%s\\n" "${COMPOSE[@]}"')
    assert p.returncode == 0, p.stderr
    assert p.stdout.splitlines().count(str(root / ".env.keycloak")) == 1


def test_smoke_preflight_none_mode_creates_nothing(root: Path) -> None:
    p = bash(root, LIB + "smoke_preflight", env={"OPENCG_TEST_AUTH_MODE": "none"})
    assert p.returncode == 0, p.stderr
    assert not (root / ".env.keycloak").exists()
    assert calls(root) == []


def test_smoke_preflight_refuses_leftovers(root: Path) -> None:
    (root / ".env").write_text(
        f"OPENCG__ENVIRONMENT=dev\nexport OPENCG__SMOKE__CLIENT_SECRET={SECRET}\n"
    )
    for mode in ("oidc", "none"):
        p = bash(root, LIB + "smoke_preflight", env={"OPENCG_TEST_AUTH_MODE": mode})
        assert p.returncode != 0
        assert "OPENCG__SMOKE__CLIENT_SECRET" in p.stderr
        assert SECRET not in p.stderr + p.stdout


def test_run_sh_dry_run_runs_no_preflight(root: Path) -> None:
    (root / ".env").write_text(f"OPENCG__KEYCLOAK__ADMIN_PASSWORD={SECRET}\n")
    p = subprocess.run(
        [str(REPO / "tests" / "smoke" / "run.sh")],
        env={
            **{k: v for k, v in os.environ.items() if not k.startswith(("OPENCG__", "OPENCG_"))},
            "OPENCG_ROOT": str(root),
            "SMOKE_DRY_RUN": "1",
            "PATH": f"{root / 'bin'}:{os.environ['PATH']}",
            "STUB_LOG": str(root / "docker.log"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.returncode == 0, p.stderr
    assert p.stdout.startswith("mode=stub")
    assert calls(root) == []


@pytest.mark.parametrize(
    "env_text",
    [
        f"OPENCG__ENVIRONMENT=dev\nOPENCG__IDP__ALICE_PASSWORD={SECRET}\n",
        "OPENCG__ENVIRONMENT=production\n",
    ],
    ids=["leftover-lines", "missing-file-in-production"],
)
def test_run_sh_refused_preflight_runs_no_compose_or_cleanup(root: Path, env_text: str) -> None:
    (root / ".env").write_text(env_text)
    p = subprocess.run(
        [str(REPO / "tests" / "smoke" / "run.sh")],
        env={
            **{
                k: v
                for k, v in os.environ.items()
                if not k.startswith(("OPENCG__", "OPENCG_", "STUB_"))
            },
            "OPENCG_ROOT": str(root),
            "PATH": f"{root / 'bin'}:{os.environ['PATH']}",
            "STUB_LOG": str(root / "docker.log"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.returncode != 0
    assert "keycloak-env" in p.stderr
    assert SECRET not in p.stderr + p.stdout
    assert calls(root) == []
    assert not (root / ".env.keycloak").exists()


def fixture_sh(root: Path, *args: str, env: dict[str, str] | None = None):
    e = {k: v for k, v in os.environ.items() if not k.startswith(("OPENCG__", "OPENCG_", "STUB_"))}
    e.update(
        OPENCG_ROOT=str(root),
        PATH=f"{root / 'bin'}:{os.environ['PATH']}",
        STUB_LOG=str(root / "docker.log"),
    )
    e.update(env or {})
    return subprocess.run(
        [str(REPO / "tests" / "smoke" / "fixture.sh"), *args],
        env=e,
        capture_output=True,
        text=True,
        check=False,
    )


def test_fixture_sql_runs_no_preflight_and_keeps_stdout_clean(root: Path) -> None:
    p = fixture_sh(root, "sql", "select 1")
    assert p.returncode == 0, p.stderr
    assert p.stdout == ""  # only the (stubbed) psql rows would be here
    assert not (root / ".env.keycloak").exists()
    assert not any("postgres bash -s" in c for c in calls(root))


def test_fixture_restore_without_keycloak_file(root: Path) -> None:
    p = fixture_sh(root, "restore", env={"OPENCG_TEST_AUTH_MODE": "none"})
    assert p.returncode == 0, p.stderr
    assert not any(".env.keycloak" in c for c in calls(root))


def test_fixture_restore_with_keycloak_file(root: Path) -> None:
    (root / ".env.keycloak").write_text("X=1\n")
    p = fixture_sh(root, "restore")
    assert p.returncode == 0, p.stderr
    ups = [c for c in calls(root) if " up -d --wait pipeline" in c]
    assert ups and all(f"--env-file {root}/.env.keycloak" in c for c in ups)


def test_fixture_up_runs_the_preflight(root: Path) -> None:
    p = fixture_sh(root, "up")
    assert p.returncode == 0, p.stderr
    assert (root / ".env.keycloak").exists()
    overlay_up = [c for c in calls(root) if "up -d --wait smoke-chat" in c]
    assert overlay_up and f"--env-file {root}/.env.keycloak" in overlay_up[-1]


# --- the container check (design D7) ---------------------------------------------------

GOOD = {
    "STUB_ENV_id_pipeline": "PATH=/x\\nOPENCG__ENVIRONMENT=dev\\n",
    "STUB_ENV_id_ingestion": "OPENCG__ENVIRONMENT=dev\\n",
    "STUB_ENV_id_mcp_server": "OPENCG__ENVIRONMENT=dev\\n",
    "STUB_ENV_id_admin_ui": "OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET=v\\n",
    "STUB_ENV_id_postgres": "POSTGRES_USER=x\\nOPENCG__KEYCLOAK__DB_PASSWORD=v\\n",
}


def isolation(root: Path, **overrides: str):
    return bash(root, LIB + "check_keycloak_secret_isolation", env={**GOOD, **overrides})


def test_isolation_passes_on_a_correct_split(root: Path) -> None:
    p = isolation(root)
    assert p.returncode == 0, p.stderr


def test_isolation_refuses_an_empty_example(root: Path) -> None:
    (root / ".env.keycloak.example").write_text("# no assignments\n")
    p = isolation(root)
    assert p.returncode == 1
    assert ".env.keycloak.example assigns no variables" in p.stderr


def test_isolation_catches_a_leak_in_a_service(root: Path) -> None:
    p = isolation(root, STUB_ENV_id_ingestion=f"OPENCG__IDP__BOB_PASSWORD={SECRET}\\n")
    assert p.returncode == 1
    assert "ingestion" in p.stderr and "OPENCG__IDP__BOB_PASSWORD" in p.stderr
    assert SECRET not in p.stderr + p.stdout


def test_isolation_requires_admin_ui_client_secret(root: Path) -> None:
    p = isolation(root, STUB_ENV_id_admin_ui="OPENCG__ENVIRONMENT=dev\\n")
    assert p.returncode == 1 and "OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET" in p.stderr


@pytest.mark.parametrize(
    "pg_env",
    [
        "POSTGRES_USER=x\\nOPENCG__KEYCLOAK__DB_PASSWORD\\n",  # unset bare key: no '='
        "POSTGRES_USER=x\\n",
        "OPENCG__KEYCLOAK__DB_PASSWORD=v\\nOPENCG__KEYCLOAK__ADMIN_PASSWORD=v\\n",
    ],
)
def test_isolation_postgres_needs_exactly_the_database_password(root: Path, pg_env: str) -> None:
    p = isolation(root, STUB_ENV_id_postgres=pg_env)
    assert p.returncode == 1 and "postgres" in p.stderr


def test_cfg_reads_the_keycloak_file_after_env(root: Path) -> None:
    # Compose reads .env.keycloak after .env, so it may refer to .env's variables.
    (root / ".env").write_text("SMOKE_BASE=from-env\n")
    (root / ".env.keycloak").write_text("OPENCG__SMOKE__CLIENT_SECRET=${SMOKE_BASE:-x}-kc\n")
    p = bash(root, LIB + 'printf "%s" "$(cfg OPENCG__SMOKE__CLIENT_SECRET d)"')
    assert p.stdout == "from-env-kc", p.stderr
