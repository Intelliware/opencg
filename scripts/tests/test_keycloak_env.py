"""Tests for scripts/keycloak-env.sh (run by `make test-scripts`).

Every test runs the script against a throwaway OPENCG_ROOT with dummy values and
a stub `docker` (KEYCLOAK_ENV_DOCKER), so nothing here touches Docker or a real
`.env`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "keycloak-env.sh"
EXAMPLE = REPO / ".env.keycloak.example"

MOVED = [
    "OPENCG__DEMO__PASSWORD",
    "OPENCG__IDP__ALICE_PASSWORD",
    "OPENCG__IDP__BOB_PASSWORD",
    "OPENCG__IDP__CAROL_PASSWORD",
    "OPENCG__IDP__DAVE_PASSWORD",
    "OPENCG__KEYCLOAK__ADMIN_PASSWORD",
    "OPENCG__KEYCLOAK__DB_PASSWORD",
    "OPENCG__SMOKE_ACME__CLIENT_SECRET",
    "OPENCG__SMOKE_LEGAL__CLIENT_SECRET",
    "OPENCG__SMOKE_PRUNE__CLIENT_SECRET",
    "OPENCG__SMOKE_READER__CLIENT_SECRET",
    "OPENCG__SMOKE__CLIENT_SECRET",
]

SECRET = "dummy-secret-value-9f3c"  # must never appear in any output

STUB = """#!/usr/bin/env bash
# Stub docker: logs its arguments, prints to stdout like the real one would.
printf '%s\\n' "$*" >> "$STUB_LOG"
case "$*" in
  "compose version --short") printf '%s\\n' "${STUB_COMPOSE_VERSION:-2.30.0}" ;;
  *" ps -q postgres") printf '%s\\n' "${STUB_PG_ID:-}" ;;
  inspect*) printf '%b' "${STUB_PG_ENV:-}" ;;
  *" up -d --wait postgres") echo "stub: postgres up" ;;
  *" exec -T postgres bash -s") cat > "$STUB_LOG.stdin"; echo "stub: 015 ran" ;;
  *" exec -T postgres sh -c "*)
    n=$(( $(cat "$STUB_LOG.pg" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$STUB_LOG.pg"
    [ "$n" -gt "${STUB_PG_FAILS:-0}" ] ;;
esac
"""


@pytest.fixture
def root(tmp_path: Path) -> Path:
    shutil.copy(EXAMPLE, tmp_path / ".env.keycloak.example")
    init = tmp_path / "infra" / "postgres" / "init"
    init.mkdir(parents=True)
    shutil.copy(REPO / "infra" / "postgres" / "init" / "015_keycloak_db.sh", init)
    (tmp_path / ".env").write_text("OPENCG__ENVIRONMENT=dev\nOPENCG__AUTH__MODE=none\n")
    stub = tmp_path / "docker-stub"
    stub.write_text(STUB)
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    return tmp_path


def run(root: Path, *args: str, env: dict[str, str] | None = None, unset: tuple[str, ...] = ()):
    e = {k: v for k, v in os.environ.items() if not k.startswith(("OPENCG__", "STUB_"))}
    e.update(
        OPENCG_ROOT=str(root),
        KEYCLOAK_ENV_DOCKER=str(root / "docker-stub"),
        STUB_LOG=str(root / "docker.log"),
    )
    e.update(env or {})
    for k in unset:
        e.pop(k, None)
    return subprocess.run(
        ["bash", str(SCRIPT), *args], env=e, capture_output=True, text=True, check=False
    )


def docker_calls(root: Path) -> list[str]:
    log = root / "docker.log"
    return log.read_text().splitlines() if log.exists() else []


def parse(path: Path, name: str) -> tuple[int, str]:
    """kenv_get, through the sourced library."""
    p = subprocess.run(
        ["bash", "-c", 'source "$1"; kenv_get "$2" "$3"', "_", str(SCRIPT), str(path), name],
        capture_output=True,
        text=True,
        check=False,
    )
    return p.returncode, p.stdout


# --- the shared parser ---------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "value"),
    [
        ("A=plain", "plain"),
        ("export A=exported", "exported"),
        ("   A=indented", "indented"),
        ("export  A = spaced eq", "spaced eq"),
        ('A="dq value"', "dq value"),
        ("A='sq value'", "sq value"),
        ('A="a\\"b"', 'a"b'),
        ('A="a\\\\b"', "a\\b"),
        ("A=crlf\r", "crlf"),
        ("A=val # comment", "val"),
        ("A=x#y", "x#y"),
        ("A= spaced ", "spaced"),
        ("A=", ""),
        ('A=""', ""),
        ("A=''", ""),
        ("A=a=b", "a=b"),
        # Compose keeps a comment that directly follows `=` and spaces as the value.
        ("A= # comment", "# comment"),
        ("A=#val", "#val"),
    ],
)
def test_parser_follows_compose(tmp_path: Path, line: str, value: str) -> None:
    # Cases recorded from `docker compose config` in phase 0b (design.md).
    f = tmp_path / "e.env"
    f.write_text(line + "\n")
    assert parse(f, "A") == (0, value)


def test_parser_last_assignment_wins_and_skips_comments(tmp_path: Path) -> None:
    f = tmp_path / "e.env"
    f.write_text("A=first\n# A=commented\n  # A=indented comment\nA=second\nB=other\n")
    assert parse(f, "A") == (0, "second")
    assert parse(f, "MISSING")[0] == 1
    assert parse(tmp_path / "nope.env", "A")[0] == 1


def test_missing_name_under_errexit_returns_default(tmp_path: Path) -> None:
    # bash 3.2 (macOS /bin/bash) included: a failing kenv_get behind `|| true` must
    # not stop a `set -euo pipefail` caller.
    f = tmp_path / "e.env"
    f.write_text("PRESENT=1\n")
    script = (
        'set -euo pipefail; source "$1"; '
        'v="$(kenv_get "$2" MISSING || true)"; kenv_get "$2" MISSING2 || true; echo "end:$v"'
    )
    p = subprocess.run(
        ["bash", "-c", script, "_", str(SCRIPT), str(f)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert (p.returncode, p.stdout) == (0, "end:\n"), p.stderr


def test_preflight_missing_names_under_errexit(root: Path) -> None:
    # .env without OPENCG__ENVIRONMENT (line 144) and .env.keycloak without the
    # database password (line 178): the script must reach its own empty-password stop.
    (root / ".env").write_text("OPENCG__PIPELINE__HOST_PORT=8000\n")
    (root / ".env.keycloak").write_text("OPENCG__SMOKE__CLIENT_SECRET=x\n")
    p = run(root, "--keycloak")
    assert p.returncode == 1
    assert "OPENCG__KEYCLOAK__DB_PASSWORD is empty" in p.stderr


def test_names_come_from_the_example() -> None:
    p = subprocess.run(
        ["bash", "-c", 'source "$1"; kenv_names "$2"', "_", str(SCRIPT), str(EXAMPLE)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert p.stdout.split() == MOVED


def test_sourcing_does_not_redirect_or_exit() -> None:
    p = subprocess.run(
        ["bash", "-c", 'source "$1"; echo still-here-on-stdout', "_", str(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.returncode == 0 and p.stdout == "still-here-on-stdout\n"


# --- steps 1-2: .env and leftover lines ------------------------------------------


def test_missing_env_stops_and_creates_nothing(root: Path) -> None:
    (root / ".env").unlink()
    p = run(root, "--keycloak")
    assert p.returncode == 1
    assert "cp .env.example .env" in p.stderr
    assert not (root / ".env.keycloak").exists()
    assert docker_calls(root) == []


def test_opencg_root_is_honoured(root: Path) -> None:
    p = run(root)
    assert p.returncode == 0, p.stderr
    assert not (root / ".env.keycloak").exists()


@pytest.mark.parametrize(
    "line",
    [
        f"OPENCG__KEYCLOAK__ADMIN_PASSWORD={SECRET}",
        f"export OPENCG__SMOKE__CLIENT_SECRET={SECRET}",
        f"  OPENCG__IDP__BOB_PASSWORD = '{SECRET}'",
        "OPENCG__DEMO__PASSWORD=",
        f"OPENCG__KEYCLOAK__DB_PASSWORD={SECRET}\r",
    ],
)
def test_leftover_lines_refused_by_name_only(root: Path, line: str) -> None:
    env = root / ".env"
    env.write_text(env.read_text() + line + "\n")
    for args in ((), ("--keycloak",)):
        p = run(root, *args)
        assert p.returncode == 1
        name = line.strip().removeprefix("export ").split("=")[0].strip()
        assert f"keycloak-env: {name} still assigned in .env." in p.stderr
        assert "Moving Keycloak secrets to .env.keycloak" in p.stderr
        assert SECRET not in p.stderr + p.stdout
        assert p.stdout == ""
    assert not (root / ".env.keycloak").exists()
    assert docker_calls(root) == []


def test_commented_leftover_is_allowed(root: Path) -> None:
    env = root / ".env"
    env.write_text(env.read_text() + f"# OPENCG__KEYCLOAK__ADMIN_PASSWORD={SECRET}\n")
    assert run(root).returncode == 0


def test_all_nine_leftovers_listed(root: Path) -> None:
    env = root / ".env"
    env.write_text(env.read_text() + "".join(f"{n}={SECRET}\n" for n in MOVED))
    p = run(root)
    assert p.returncode == 1
    assert f"keycloak-env: {' '.join(MOVED)} still assigned in .env." in p.stderr
    assert SECRET not in p.stderr


# --- step 3: a missing .env.keycloak ---------------------------------------------


@pytest.mark.parametrize("environment", ["dev", "test"])
def test_copies_example_in_dev_and_test(root: Path, environment: str) -> None:
    (root / ".env").write_text(f"OPENCG__ENVIRONMENT={environment}\n")
    p = run(root, "--keycloak")
    assert p.returncode == 0, p.stderr
    kc = root / ".env.keycloak"
    assert kc.read_text() == EXAMPLE.read_text()
    assert stat.S_IMODE(kc.stat().st_mode) == 0o600
    assert "created .env.keycloak" in p.stderr
    assert p.stdout == ""


@pytest.mark.parametrize(
    "env_line", ["OPENCG__ENVIRONMENT=production\n", "OPENCG__AUTH__MODE=oidc\n"]
)
def test_stops_outside_dev_and_test(root: Path, env_line: str) -> None:
    # The second case has no OPENCG__ENVIRONMENT at all: unset means production.
    (root / ".env").write_text(env_line)
    p = run(root, "--keycloak")
    assert p.returncode == 1
    assert ".env.keycloak.example" in p.stderr
    assert not (root / ".env.keycloak").exists()
    assert docker_calls(root) == []


def test_shell_environment_wins_over_env(root: Path) -> None:
    p = run(root, "--keycloak", env={"OPENCG__ENVIRONMENT": "staging"})
    assert p.returncode == 1
    assert "OPENCG__ENVIRONMENT=staging" in p.stderr
    assert not (root / ".env.keycloak").exists()


def test_without_keycloak_flag_no_copy_and_no_docker(root: Path) -> None:
    p = run(root)
    assert p.returncode == 0
    assert not (root / ".env.keycloak").exists()
    assert docker_calls(root) == []


# --- Compose version ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("version", "ok"), [("2.16.0", False), ("v2.15.1", False), ("2.17.0", True), ("5.7.0", True)]
)
def test_compose_version_checked_when_two_env_files(root: Path, version: str, ok: bool) -> None:
    shutil.copy(EXAMPLE, root / ".env.keycloak")
    p = run(root, env={"STUB_COMPOSE_VERSION": version})
    assert (p.returncode == 0) is ok, p.stderr
    if not ok:
        assert "v2.17.0" in p.stderr


# --- step 4: Keycloak's database -----------------------------------------------------


def test_database_step(root: Path) -> None:
    p = run(root, "--keycloak")
    assert p.returncode == 0, p.stderr
    assert p.stdout == ""  # docker's own output went to stderr
    assert "stub: postgres up" in p.stderr and "stub: 015 ran" in p.stderr
    calls = docker_calls(root)
    compose_prefix = (
        f"compose -f {root}/infra/compose/docker-compose.yml "
        f"--env-file {root}/.env --env-file {root}/.env.keycloak --profile dev"
    )
    assert f"{compose_prefix} up -d --wait postgres" in calls
    assert f"{compose_prefix} exec -T postgres bash -s" in calls
    assert (root / "docker.log.stdin").read_text() == (
        REPO / "infra" / "postgres" / "init" / "015_keycloak_db.sh"
    ).read_text()
    # The password is never on a docker command line.
    assert "dev-only-keycloak-db" not in "\n".join(calls)


def test_announces_postgres_recreation_when_password_missing(root: Path) -> None:
    # An unset bare key appears as NAME with no '=': it still counts as missing.
    p = run(
        root,
        "--keycloak",
        env={
            "STUB_PG_ID": "abc123",
            "STUB_PG_ENV": "POSTGRES_USER=x\\nOPENCG__KEYCLOAK__DB_PASSWORD\\n",
        },
    )
    assert p.returncode == 0, p.stderr
    assert "recreating Postgres once" in p.stderr


def test_no_announcement_when_postgres_has_password(root: Path) -> None:
    p = run(
        root,
        "--keycloak",
        env={"STUB_PG_ID": "abc123", "STUB_PG_ENV": f"OPENCG__KEYCLOAK__DB_PASSWORD={SECRET}\\n"},
    )
    assert p.returncode == 0, p.stderr
    assert "recreating" not in p.stderr
    assert SECRET not in p.stderr + p.stdout


@pytest.mark.parametrize(
    "kc_line",
    [
        'OPENCG__KEYCLOAK__DB_PASSWORD=""',
        "OPENCG__KEYCLOAK__DB_PASSWORD=''",
        "OPENCG__KEYCLOAK__DB_PASSWORD=",
    ],
)
def test_empty_password_in_file_stops(root: Path, kc_line: str) -> None:
    (root / ".env.keycloak").write_text(f"OPENCG__KEYCLOAK__ADMIN_PASSWORD={SECRET}\n{kc_line}\n")
    p = run(root, "--keycloak")
    assert p.returncode == 1
    assert "OPENCG__KEYCLOAK__DB_PASSWORD" in p.stderr and ".env.keycloak.example" in p.stderr
    assert not any(" up " in c or " exec " in c for c in docker_calls(root))
    assert SECRET not in p.stderr


def test_exported_empty_shell_variable_wins_and_stops(root: Path) -> None:
    shutil.copy(EXAMPLE, root / ".env.keycloak")
    p = run(root, "--keycloak", env={"OPENCG__KEYCLOAK__DB_PASSWORD": ""})
    assert p.returncode == 1
    assert "OPENCG__KEYCLOAK__DB_PASSWORD" in p.stderr


def test_shell_password_used_when_file_lacks_it(root: Path) -> None:
    (root / ".env.keycloak").write_text("OPENCG__KEYCLOAK__ADMIN_PASSWORD=x\n")
    p = run(root, "--keycloak", env={"OPENCG__KEYCLOAK__DB_PASSWORD": SECRET})
    assert p.returncode == 0, p.stderr
    assert SECRET not in p.stderr + p.stdout + "\n".join(docker_calls(root))


def no_postgres_calls(root: Path) -> bool:
    return not any(" up " in c or " exec " in c or " ps " in c for c in docker_calls(root))


@pytest.mark.parametrize("environment", ["production", "staging", ""])
def test_public_database_password_refused_outside_dev(root: Path, environment: str) -> None:
    # 015_keycloak_db.sh would set the live role's password to the public value.
    (root / ".env").write_text(f"OPENCG__ENVIRONMENT={environment}\n")
    shutil.copy(EXAMPLE, root / ".env.keycloak")
    p = run(root, "--keycloak")
    assert p.returncode == 1
    assert "public dev-only- value" in p.stderr and "OPENCG__KEYCLOAK__DB_PASSWORD" in p.stderr
    assert "dev-only-keycloak-db" not in p.stderr
    assert no_postgres_calls(root)


def test_public_database_password_from_the_shell_refused_outside_dev(root: Path) -> None:
    (root / ".env.keycloak").write_text(f"OPENCG__KEYCLOAK__DB_PASSWORD={SECRET}\n")
    p = run(
        root,
        "--keycloak",
        env={"OPENCG__ENVIRONMENT": "production", "OPENCG__KEYCLOAK__DB_PASSWORD": "dev-only-x"},
    )
    assert p.returncode == 1 and "public dev-only- value" in p.stderr
    assert no_postgres_calls(root)


def test_real_database_password_accepted_in_production(root: Path) -> None:
    (root / ".env").write_text("OPENCG__ENVIRONMENT=production\n")
    (root / ".env.keycloak").write_text(f"OPENCG__KEYCLOAK__DB_PASSWORD={SECRET}\n")
    p = run(root, "--keycloak")
    assert p.returncode == 0, p.stderr
    assert SECRET not in p.stderr


def test_database_password_can_refer_to_env(root: Path) -> None:
    # Compose reads .env.keycloak after .env, so ${DB_BASE:-} sees .env's value.
    (root / ".env").write_text(f"OPENCG__ENVIRONMENT=dev\nDB_BASE={SECRET}\n")
    (root / ".env.keycloak").write_text("OPENCG__KEYCLOAK__DB_PASSWORD=${DB_BASE:-}\n")
    p = run(root, "--keycloak")
    assert p.returncode == 0, p.stderr
    assert "stub: 015 ran" in p.stderr


@pytest.mark.parametrize("flag", ["--keycloak", ""])
def test_unreadable_keycloak_file_stops_before_compose(root: Path, flag: str) -> None:
    # Compose's parse error would print the value; the preflight names the line only.
    (root / ".env.keycloak").write_text(
        f"OPENCG__KEYCLOAK__ADMIN_PASSWORD=x\nOPENCG__KEYCLOAK__DB_PASSWORD='{SECRET}\n"
    )
    p = run(root, *([flag] if flag else []))
    assert p.returncode == 1
    assert (
        "line 2 of .env.keycloak (OPENCG__KEYCLOAK__DB_PASSWORD) has a quoted value that is never closed"
        in p.stderr
    )
    assert SECRET not in p.stderr + p.stdout
    assert docker_calls(root) == []


def test_unreadable_env_stops_before_compose(root: Path) -> None:
    (root / ".env").write_text(f'OPENCG__ENVIRONMENT=dev\nOPENCG__X="{SECRET}\n')
    p = run(root, "--keycloak")
    assert p.returncode == 1
    assert "line 2 of .env (OPENCG__X) has a quoted value that is never closed" in p.stderr
    assert SECRET not in p.stderr
    assert docker_calls(root) == []
    assert not (root / ".env.keycloak").exists()


def test_waits_for_postgres_over_tcp_before_the_database_script(root: Path) -> None:
    # A fresh volume's temporary init server answers on the socket only.
    p = run(root, "--keycloak", env={"STUB_PG_FAILS": "2"})
    assert p.returncode == 0, p.stderr
    calls = docker_calls(root)
    up = next(i for i, c in enumerate(calls) if c.endswith(" up -d --wait postgres"))
    probes = [i for i, c in enumerate(calls) if " exec -T postgres sh -c " in c]
    script = next(i for i, c in enumerate(calls) if c.endswith(" exec -T postgres bash -s"))
    assert len(probes) == 3 and up < probes[0] and probes[-1] < script
    assert "pg_isready -q -h 127.0.0.1" in calls[probes[0]]


def test_gives_up_when_postgres_never_accepts_tcp(root: Path) -> None:
    p = run(root, "--keycloak", env={"STUB_PG_FAILS": "99", "KEYCLOAK_ENV_PG_WAIT": "0"})
    assert p.returncode == 1
    assert "did not accept TCP connections within 0s" in p.stderr
    assert not any(c.endswith(" exec -T postgres bash -s") for c in docker_calls(root))


def test_usage_error(root: Path) -> None:
    assert run(root, "--bogus").returncode == 1


# --- Makefile wiring (stub docker and pnpm on PATH; nothing reaches Docker) ---------

PATH_STUB = """#!/usr/bin/env bash
printf '%s %s\\n' "$(basename "$0")" "$*" >> "$STUB_LOG"
case "$*" in
  "compose version --short") echo 5.7.0 ;;
  *" exec -T postgres bash -s") cat > /dev/null ;;
esac
"""


@pytest.fixture
def make_root(root: Path) -> Path:
    shutil.copy(REPO / "Makefile", root / "Makefile")
    (root / "scripts").mkdir()
    shutil.copy(SCRIPT, root / "scripts" / "keycloak-env.sh")
    bindir = root / "bin"
    bindir.mkdir()
    for tool in ("docker", "pnpm"):
        t = bindir / tool
        t.write_text(PATH_STUB)
        t.chmod(t.stat().st_mode | stat.S_IEXEC)
    return root


def make(root: Path, *targets: str, env: dict[str, str] | None = None):
    e = {k: v for k, v in os.environ.items() if not k.startswith(("OPENCG__", "OPENCG_", "STUB_"))}
    e.update(PATH=f"{root / 'bin'}:{os.environ['PATH']}", STUB_LOG=str(root / "docker.log"))
    e.update(env or {})
    return subprocess.run(
        ["make", "-s", "-C", str(root), *targets],
        env=e,
        capture_output=True,
        text=True,
        check=False,
    )


def compose_ups(root: Path) -> list[str]:
    return [c for c in docker_calls(root) if c.startswith("docker compose") and " up" in c]


BUNDLED = "OPENCG__ENVIRONMENT=dev\nOPENCG__AUTH__MODE=oidc\nOPENCG__AUTH__OIDC__ISSUER=http://localhost:8380/realms/opencg\n"


def test_make_up_d_open_mode_needs_no_keycloak_file(make_root: Path) -> None:
    p = make(make_root, "up-d")
    assert p.returncode == 0, p.stderr
    assert not (make_root / ".env.keycloak").exists()
    assert compose_ups(make_root) == [
        "docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev up -d"
    ]


def test_make_up_d_external_issuer_needs_no_keycloak_file(make_root: Path) -> None:
    (make_root / ".env").write_text(
        "OPENCG__ENVIRONMENT=production\nOPENCG__AUTH__MODE=oidc\nOPENCG__AUTH__OIDC__ISSUER=https://idp.example.com/realms/x\n"
    )
    p = make(make_root, "up-d")
    assert p.returncode == 0, p.stderr
    assert not (make_root / ".env.keycloak").exists()
    assert [c for c in compose_ups(make_root) if "--profile idp" in c] == []


def test_make_up_d_bundled_creates_file_and_passes_it_in_the_same_run(make_root: Path) -> None:
    (make_root / ".env").write_text(BUNDLED)
    p = make(make_root, "up-d")
    assert p.returncode == 0, p.stderr
    assert (make_root / ".env.keycloak").exists()
    ups = compose_ups(make_root)
    assert ups[-1] == (
        "docker compose -f infra/compose/docker-compose.yml --env-file .env --env-file .env.keycloak "
        "--profile dev --profile idp up -d"
    )
    # The database step ran first, against Postgres only.
    assert any(c.endswith(" up -d --wait postgres") for c in ups[:-1])


def test_make_up_d_bundled_outside_dev_stops_before_compose(make_root: Path) -> None:
    (make_root / ".env").write_text(BUNDLED.replace("=dev", "=production"))
    p = make(make_root, "up-d")
    assert p.returncode != 0
    assert ".env.keycloak.example" in p.stderr
    assert compose_ups(make_root) == []


def test_make_refuses_leftover_lines_before_compose(make_root: Path) -> None:
    (make_root / ".env").write_text(
        f"OPENCG__ENVIRONMENT=dev\nOPENCG__KEYCLOAK__ADMIN_PASSWORD={SECRET}\n"
    )
    for target in ("up-d", "e2e", "ci-stack"):
        p = make(make_root, target)
        assert p.returncode != 0, target
        assert "OPENCG__KEYCLOAK__ADMIN_PASSWORD" in p.stderr
        assert SECRET not in p.stderr + p.stdout
    assert docker_calls(make_root) == []


@pytest.mark.parametrize(("mode", "creates"), [(None, True), ("oidc", True), ("none", False)])
def test_make_e2e_starts_keycloak_unless_none(
    make_root: Path, mode: str | None, creates: bool
) -> None:
    # .env is in `none` mode (BUNDLED_IDP empty): e2e still needs Keycloak by default.
    p = make(make_root, "e2e", env={"OPENCG_TEST_AUTH_MODE": mode} if mode else None)
    assert p.returncode == 0, p.stderr
    assert (make_root / ".env.keycloak").exists() is creates


def test_make_db_apply_015_goes_through_the_preflight(make_root: Path) -> None:
    p = make(make_root, "db-apply", "SQL=015_keycloak_db.sh")
    assert p.returncode == 0, p.stderr
    assert (make_root / ".env.keycloak").exists()
    calls = docker_calls(make_root)
    assert any(
        c.endswith(
            "--env-file " + str(make_root) + "/.env.keycloak --profile dev up -d --wait postgres"
        )
        for c in calls
    )


# --- CI workflow (task 4.6) ----------------------------------------------------

CI = REPO / ".github" / "workflows" / "ci.yml"


def test_ci_compose_commands_add_the_keycloak_file_only_when_it_exists() -> None:
    text = CI.read_text()
    assert ".env.keycloak.example" not in text, "CI must start from .env.example alone"
    runs = [line.strip() for line in text.splitlines()]
    compose = [
        line
        for line in runs
        if re.match(r"\$COMPOSE_(TEST|OBS|OBS_TEST)\b", line)
        or line.startswith("$COMPOSE_OBS ")
        or (line.startswith("docker compose ") and "--env-file .env" in line)
    ]
    loop_pull = [line for line in runs if "$COMPOSE_OBS" in line and " pull " in line]
    assert compose and loop_pull
    for line in compose + loop_pull:
        assert '"${extra[@]}"' in line, line
        flag = line.index('"${extra[@]}"')
        assert not re.search(r"\b(up|pull|logs|ps)\b", line[:flag]), line
    guard = "extra=(); [ -f .env.keycloak ] && extra=(--env-file .env.keycloak)"
    assert text.count(guard) == 5


def test_make_demo_up_in_dev_creates_the_file_and_passes_it(make_root: Path) -> None:
    # .env is in `none` mode: demo-up always starts the bundled Keycloak.
    (make_root / "demo").mkdir()
    p = make(make_root, "demo-up")
    assert p.returncode == 0, p.stderr
    assert (make_root / ".env.keycloak").exists()
    ups = compose_ups(make_root)
    assert any(c.endswith(" up -d --wait postgres") for c in ups[:-1])
    assert (
        "--env-file .env --env-file .env.keycloak --profile dev --profile idp up -d --wait"
        in ups[-1]
    )


def test_make_demo_up_outside_dev_stops_before_the_preflight(make_root: Path) -> None:
    (make_root / "demo").mkdir()
    (make_root / ".env").write_text("OPENCG__ENVIRONMENT=test\n")
    p = make(make_root, "demo-up")
    assert p.returncode != 0
    assert "demo tooling runs only with OPENCG__ENVIRONMENT=dev (got 'test')" in p.stderr
    assert not (make_root / ".env.keycloak").exists()
    assert docker_calls(make_root) == []


def test_make_e2e_in_production_without_the_file_stops_before_compose(make_root: Path) -> None:
    (make_root / ".env").write_text("OPENCG__ENVIRONMENT=production\n")
    p = make(make_root, "e2e")
    assert p.returncode != 0
    assert ".env.keycloak not found" in p.stderr
    assert not (make_root / ".env.keycloak").exists()
    assert compose_ups(make_root) == []
    assert not any(c.startswith("pnpm") for c in docker_calls(make_root))


# --- Makefile env_value: .env read the way Compose reads it ---------------------

PROBE = 'include Makefile\nvalue-%:\n\t@printf "%s=%s\\n" "$*" "$(call env_value,$*)"\n'
OLD_ENV_VALUE = 'sed -n "s/^[[:space:]]*$1=//p" .env 2>/dev/null | tail -n 1 | tr -d "\\"\'"'


def env_values(root: Path, *names: str, env: dict[str, str] | None = None) -> dict[str, str]:
    (root / "probe.mk").write_text(PROBE)
    e = {k: v for k, v in os.environ.items() if not k.startswith(("OPENCG__", "OPENCG_"))}
    e.update(env or {})
    p = subprocess.run(
        ["make", "-s", "-C", str(root), "-f", "probe.mk", *(f"value-{n}" for n in names)],
        env=e,
        capture_output=True,
        text=True,
        check=True,
    )
    return dict(line.split("=", 1) for line in p.stdout.splitlines())


@pytest.mark.parametrize(
    "line",
    [
        "export OPENCG__AUTH__MODE=oidc",
        "OPENCG__AUTH__MODE = oidc",
        "OPENCG__AUTH__MODE=oidc    # bundled Keycloak",
        'OPENCG__AUTH__MODE="oidc"',
        "OPENCG__AUTH__MODE='oidc'",
        "OPENCG__AUTH__MODE=oidc\r",
        "  OPENCG__AUTH__MODE=oidc",
    ],
)
def test_env_value_reads_env_like_compose(make_root: Path, line: str) -> None:
    (make_root / ".env").write_text(f"OPENCG__AUTH__MODE=none\n{line}\n")
    assert env_values(make_root, "OPENCG__AUTH__MODE") == {"OPENCG__AUTH__MODE": "oidc"}


def test_env_value_keeps_inner_quotes_and_lets_the_shell_win(make_root: Path) -> None:
    # The old reader deleted every quote character; Compose strips one outer layer.
    (make_root / ".env").write_text('OPENCG__X="it\'s"\nOPENCG__AUTH__MODE=oidc\n')
    assert env_values(make_root, "OPENCG__X") == {"OPENCG__X": "it's"}
    got = env_values(make_root, "OPENCG__AUTH__MODE", env={"OPENCG__AUTH__MODE": "none"})
    assert got == {"OPENCG__AUTH__MODE": "none"}
    (make_root / ".env").unlink()
    assert env_values(make_root, "OPENCG__AUTH__MODE") == {"OPENCG__AUTH__MODE": ""}


def test_env_value_reads_every_env_example_line_as_before(make_root: Path) -> None:
    shutil.copy(REPO / ".env.example", make_root / ".env")
    lines = [
        x for x in (REPO / ".env.example").read_text().splitlines() if x[:1].isupper() and "=" in x
    ]
    names = [x.split("=", 1)[0] for x in lines]
    old = {
        n: subprocess.run(
            ["bash", "-c", OLD_ENV_VALUE, "_", n],
            cwd=make_root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.rstrip("\n")
        for n in names
    }
    assert env_values(make_root, *names) == old


def test_make_up_d_sees_compose_forms_of_the_bundled_issuer(make_root: Path) -> None:
    # The old reader took `oidc # bundled` as the mode, so make left out the
    # bundled Keycloak while Compose started the services in oidc mode.
    (make_root / ".env").write_text(
        "OPENCG__ENVIRONMENT=dev\nexport OPENCG__AUTH__MODE = oidc # bundled\n"
        'OPENCG__AUTH__OIDC__ISSUER="http://localhost:8380/realms/opencg"\n'
    )
    p = make(make_root, "up-d")
    assert p.returncode == 0, p.stderr
    assert (make_root / ".env.keycloak").exists()
    assert compose_ups(make_root)[-1].endswith("--profile dev --profile idp up -d")


def test_make_demo_up_accepts_compose_forms_of_dev(make_root: Path) -> None:
    (make_root / "demo").mkdir()
    (make_root / ".env").write_text("export OPENCG__ENVIRONMENT=dev # local stack\n")
    p = make(make_root, "demo-up")
    assert p.returncode == 0, p.stderr


@pytest.mark.parametrize(
    ("name", "expected"),
    [("OPENCG__AUTH__MODE", ""), ("OPENCG__ENVIRONMENT", "")],
)
def test_env_value_set_but_empty_shell_variable_wins(
    make_root: Path, name: str, expected: str
) -> None:
    # Compose resolves ${OPENCG__AUTH__MODE:-none} from the set-but-empty shell
    # variable (giving the default), never from .env.
    (make_root / ".env").write_text("OPENCG__AUTH__MODE=oidc\nOPENCG__ENVIRONMENT=dev\n")
    assert env_values(make_root, name, env={name: ""}) == {name: expected}


def test_make_up_d_with_an_empty_auth_mode_leaves_keycloak_out(make_root: Path) -> None:
    (make_root / ".env").write_text(BUNDLED)
    p = make(make_root, "up-d", env={"OPENCG__AUTH__MODE": ""})
    assert p.returncode == 0, p.stderr
    assert "--profile idp" not in compose_ups(make_root)[-1]
    assert not (make_root / ".env.keycloak").exists()


@pytest.mark.parametrize(
    ("line", "shown"),
    [
        ("OPENCG__ENVIRONMENT='foo\"bar'", 'foo"bar'),
        ('OPENCG__ENVIRONMENT="$(touch PWNED)"', "$(touch PWNED)"),
        ("OPENCG__ENVIRONMENT=`touch PWNED`", "`touch PWNED`"),
        ("OPENCG__ENVIRONMENT=prod # comment", "prod"),
    ],
)
def test_make_demo_up_never_evaluates_the_environment_value(
    make_root: Path, line: str, shown: str
) -> None:
    (make_root / "demo").mkdir()
    (make_root / ".env").write_text(line + "\n")
    p = make(make_root, "demo-up")
    assert p.returncode != 0
    assert f"demo tooling runs only with OPENCG__ENVIRONMENT=dev (got '{shown}')" in p.stderr
    assert not (make_root / "PWNED").exists()
    assert docker_calls(make_root) == []


def test_make_demo_up_empty_shell_environment_is_refused(make_root: Path) -> None:
    (make_root / "demo").mkdir()
    p = make(make_root, "demo-up", env={"OPENCG__ENVIRONMENT": ""})
    assert p.returncode != 0
    assert "(got 'production')" in p.stderr
    assert docker_calls(make_root) == []


INFO_PROBE = "include Makefile\n$(info VALUE=[$(call env_value,$(NAME))])\nnoop: ;@:\n"


@pytest.mark.parametrize("value", ["a$xb", "$(error boom)", "$(shell touch PWNED)"])
def test_env_value_never_expands_a_dollar_in_a_shell_value(make_root: Path, value: str) -> None:
    # Make stores environment variables as recursive ones; $(value) keeps the raw text.
    (make_root / "info.mk").write_text(INFO_PROBE)
    e = {k: v for k, v in os.environ.items() if not k.startswith(("OPENCG__", "OPENCG_"))}
    e["OPENCG__AUTH__MODE"] = value
    p = subprocess.run(
        ["make", "-s", "-C", str(make_root), "-f", "info.mk", "noop", "NAME=OPENCG__AUTH__MODE"],
        env=e,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.returncode == 0, p.stderr
    assert f"VALUE=[{value}]" in p.stdout
    assert not (make_root / "PWNED").exists()
    p = make(make_root, "up-d", env={"OPENCG__AUTH__MODE": value})
    assert p.returncode == 0, p.stderr
    assert "--profile idp" not in compose_ups(make_root)[-1]
    assert not (make_root / "PWNED").exists()


# --- the parser against Docker Compose itself -----------------------------------

COMPOSE_CASES = json.loads((REPO / "scripts/tests/fixtures/compose-env-cases.json").read_text())[
    "cases"
]


@pytest.mark.parametrize("case", COMPOSE_CASES, ids=[c["name"] for c in COMPOSE_CASES])
def test_parser_matches_compose(tmp_path: Path, case: dict) -> None:
    paths = []
    for i, body in enumerate(case["files"]):
        path = tmp_path / f"f{i}.env"
        path.write_bytes((body + "\n").encode())
        paths.append(str(path))
    fn = "kenv_get" if len(paths) == 1 else "kenv_get_after"
    args = [paths[0], case["variable"]] if len(paths) == 1 else [*paths, case["variable"]]
    p = subprocess.run(
        ["bash", "-c", f'source "$1"; shift; {fn} "$@"', "_", str(SCRIPT), *args],
        env={"PATH": os.environ["PATH"], **case["shell"]},
        capture_output=True,
        check=False,
    )
    got = p.stdout.decode() if p.returncode == 0 else None
    assert got == case["expected"], p.stderr
    if case.get("unset"):
        assert p.returncode == 1, "unset, not an error"
    elif case["expected"] is None and len(paths) == 1:
        check = subprocess.run(
            ["bash", "-c", 'source "$1"; kenv_check "$2"', "_", str(SCRIPT), paths[0]],
            capture_output=True,
            text=True,
            check=False,
        )
        assert check.returncode == 3
        assert "dummy-secret" not in check.stdout + check.stderr
