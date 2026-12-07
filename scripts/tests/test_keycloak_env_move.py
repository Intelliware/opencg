"""Tests for `scripts/keycloak-env.sh --move` (run by `make test-scripts`).

Every test works on a throwaway OPENCG_ROOT holding dummy values; a stub
`docker` records any call (there must be none)."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "keycloak-env.sh"
EXAMPLE = REPO / ".env.keycloak.example"
MARK = "dummy-secret"  # in every value below; must never appear in any output

ORIGINAL = (
    b"OPENCG__ENVIRONMENT=dev\n"
    b'export OPENCG__KEYCLOAK__ADMIN_PASSWORD="dummy-secret-admin value"\n'
    b"# OPENCG__IDP__CAROL_PASSWORD=dummy-secret-commented\n"
    b"OPENCG__SMOKE__CLIENT_SECRET = 'dummy-secret-smoke'\r\n"
    b"OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET=dummy-secret-ui\n"
    b"  OPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret-db-1\n"
    b"OPENCG__PIPELINE__HOST_PORT=8000\n"
    b"OPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret-db-2 # second wins\n"
)
MOVED = (
    b'export OPENCG__KEYCLOAK__ADMIN_PASSWORD="dummy-secret-admin value"\n'
    b"OPENCG__SMOKE__CLIENT_SECRET = 'dummy-secret-smoke'\r\n"
    b"  OPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret-db-1\n"
    b"OPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret-db-2 # second wins\n"
)
KEPT = (
    b"OPENCG__ENVIRONMENT=dev\n"
    b"# OPENCG__IDP__CAROL_PASSWORD=dummy-secret-commented\n"
    b"OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET=dummy-secret-ui\n"
    b"OPENCG__PIPELINE__HOST_PORT=8000\n"
)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "checkout"
    r.mkdir()
    shutil.copy(EXAMPLE, r / ".env.keycloak.example")
    env = r / ".env"
    env.write_bytes(ORIGINAL)
    env.chmod(0o640)
    stub = tmp_path / "docker-stub"
    stub.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "$STUB_LOG"\n')
    stub.chmod(0o755)
    return r


def move(root: Path, *args: str):
    e = {k: v for k, v in os.environ.items() if not k.startswith(("OPENCG__", "OPENCG_", "STUB_"))}
    e.update(
        OPENCG_ROOT=str(root),
        KEYCLOAK_ENV_DOCKER=str(root.parent / "docker-stub"),
        STUB_LOG=str(root.parent / "docker.log"),
    )
    p = subprocess.run(
        ["bash", str(SCRIPT), *(args or ("--move",))],
        env=e,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.stdout == "", "everything goes to stderr"
    assert MARK not in p.stderr, "no value in any message"
    if args[:1] in ((), ("--move",)):
        assert not (root.parent / "docker.log").exists(), "--move never calls docker"
    assert not list(root.glob(".env.bak-keycloak-split.tmp-*")), "no temporary file left"
    return p


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def snapshot(root: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}


def test_moves_the_lines_word_for_word(root: Path) -> None:
    p = move(root)
    assert p.returncode == 0, p.stderr
    kc, env, bak = root / ".env.keycloak", root / ".env", root / ".env.bak-keycloak-split"
    assert kc.read_bytes() == MOVED
    assert mode(kc) == 0o600
    assert env.read_bytes() == KEPT
    assert mode(env) == 0o640
    assert bak.read_bytes() == ORIGINAL
    assert mode(bak) == 0o640
    assert (
        "moved to .env.keycloak (mode 600): OPENCG__KEYCLOAK__ADMIN_PASSWORD "
        "OPENCG__KEYCLOAK__DB_PASSWORD OPENCG__SMOKE__CLIENT_SECRET\n" in p.stderr
    )
    assert f"The previous .env is {bak}, with the same permissions" in p.stderr
    assert (
        "not in .env, so not moved: OPENCG__DEMO__PASSWORD OPENCG__IDP__ALICE_PASSWORD" in p.stderr
    )
    # The preflight now finds no leftover lines.
    assert move(root, "").returncode == 0


def test_rerun_after_success_changes_nothing(root: Path) -> None:
    assert move(root).returncode == 0
    before = snapshot(root)
    p = move(root)
    assert p.returncode == 0, p.stderr
    assert (
        "nothing to move: .env assigns none of the Keycloak secrets, and .env.keycloak exists."
        in p.stderr
    )
    assert snapshot(root) == before


def test_finishes_a_run_interrupted_after_writing_the_keycloak_file(root: Path) -> None:
    # The state a run killed between creating .env.keycloak and rewriting .env leaves.
    shutil.copy2(root / ".env", root / ".env.bak-keycloak-split")
    (root / ".env.keycloak").write_bytes(MOVED)
    p = move(root)
    assert p.returncode == 0, p.stderr
    assert (root / ".env").read_bytes() == KEPT
    assert (root / ".env.keycloak").read_bytes() == MOVED
    assert mode(root / ".env.keycloak") == 0o600


def test_reuses_a_backup_identical_to_env(root: Path) -> None:
    # The state a run killed right after the backup leaves.
    shutil.copy2(root / ".env", root / ".env.bak-keycloak-split")
    assert move(root).returncode == 0
    assert (root / ".env.bak-keycloak-split").read_bytes() == ORIGINAL


def test_refuses_a_missing_env(root: Path) -> None:
    (root / ".env").unlink()
    p = move(root)
    assert p.returncode == 1
    assert ".env not found. Run `cp .env.example .env` first." in p.stderr
    assert sorted(snapshot(root)) == [".env.keycloak.example"]


def test_refuses_an_existing_different_keycloak_file(root: Path) -> None:
    (root / ".env.keycloak").write_text("OPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret-other\n")
    before = snapshot(root)
    p = move(root)
    assert p.returncode == 1
    assert (
        ".env.keycloak already exists, and .env still assigns OPENCG__KEYCLOAK__ADMIN_PASSWORD "
        "OPENCG__KEYCLOAK__DB_PASSWORD OPENCG__SMOKE__CLIENT_SECRET. Merge them by hand" in p.stderr
    )
    assert "Nothing was changed." in p.stderr
    assert snapshot(root) == before


def test_refuses_an_existing_different_backup(root: Path) -> None:
    (root / ".env.bak-keycloak-split").write_text("OPENCG__ENVIRONMENT=dev\n")
    before = snapshot(root)
    p = move(root)
    assert p.returncode == 1
    assert "already exists and differs from .env" in p.stderr
    assert "Move it aside, then run --move again. Nothing was changed." in p.stderr
    assert snapshot(root) == before


def test_refuses_a_read_only_directory(root: Path) -> None:
    before = snapshot(root)
    root.chmod(0o555)
    try:
        p = move(root)
    finally:
        root.chmod(0o755)
    assert p.returncode == 1
    assert "is not writable, so .env.keycloak and the backup can't be created there" in p.stderr
    assert snapshot(root) == before


def test_refuses_a_symlinked_env_and_names_the_real_checkout(root: Path, tmp_path: Path) -> None:
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (worktree / ".env").symlink_to(Path("..") / "checkout" / ".env")
    p = move(worktree)
    assert p.returncode == 1
    assert f"is a symlink to {root.resolve() / '.env'}. Run --move" in p.stderr
    assert f"OPENCG_ROOT={root.resolve()} scripts/keycloak-env.sh --move" in p.stderr
    assert (root / ".env").read_bytes() == ORIGINAL
    assert sorted(x.name for x in worktree.iterdir()) == [".env"]


def test_nothing_to_move_creates_nothing(root: Path) -> None:
    (root / ".env").write_bytes(KEPT)
    p = move(root)
    assert p.returncode == 0, p.stderr
    assert "nothing to move: .env assigns none of the Keycloak secrets." in p.stderr
    assert sorted(snapshot(root)) == [".env", ".env.keycloak.example"]


def test_a_checkout_without_the_example_uses_the_scripts_own(root: Path) -> None:
    # The owner's main checkout predates this change: no .env.keycloak.example.
    (root / ".env.keycloak.example").unlink()
    p = move(root)
    assert p.returncode == 0, p.stderr
    assert (root / ".env.keycloak").read_bytes() == MOVED


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def test_refuses_when_git_would_not_ignore_the_keycloak_file(root: Path) -> None:
    # A checkout older than this change: .gitignore covers .env.bak* but not .env.keycloak.
    git(root, "init", "-q")
    (root / ".gitignore").write_text(".env\n.env.bak*\n")
    before = snapshot(root)
    p = move(root)
    assert p.returncode == 1
    assert "does not ignore .env.keycloak, so it could be committed" in p.stderr
    assert ".git/info/exclude" in p.stderr
    assert snapshot(root) == before


def test_info_exclude_is_enough(root: Path) -> None:
    git(root, "init", "-q")
    (root / ".gitignore").write_text(".env\n.env.bak*\n")
    with (root / ".git" / "info" / "exclude").open("a") as f:
        f.write(".env.keycloak\n")
    p = move(root)
    assert p.returncode == 0, p.stderr
    assert (root / ".env.keycloak").read_bytes() == MOVED


def test_usage_names_move(root: Path) -> None:
    p = move(root, "--bogus")
    assert p.returncode == 1
    assert "usage: scripts/keycloak-env.sh [--keycloak | --move]" in p.stderr
