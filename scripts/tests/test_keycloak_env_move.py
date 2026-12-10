"""Tests for `scripts/keycloak-env.sh --move` (run by `make test-scripts`).

Every test works on a throwaway OPENCG_ROOT holding dummy values; a stub
`docker` records any call (there must be none). After a refusal or a failure,
every entry's type, mode and bytes (or link target) must be as before."""

from __future__ import annotations

import grp
import os
import shutil
import signal
import stat
import subprocess
import time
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
    b"OPENCG__DEMO__PASSWORD=\n"
    b"OPENCG__PIPELINE__HOST_PORT=8000\n"
    b"OPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret-db-2 # second wins\n"
)
MOVED = (
    b'export OPENCG__KEYCLOAK__ADMIN_PASSWORD="dummy-secret-admin value"\n'
    b"OPENCG__SMOKE__CLIENT_SECRET = 'dummy-secret-smoke'\r\n"
    b"  OPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret-db-1\n"
    b"OPENCG__DEMO__PASSWORD=\n"
    b"OPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret-db-2 # second wins\n"
)
KEPT = (
    b"OPENCG__ENVIRONMENT=dev\n"
    b"# OPENCG__IDP__CAROL_PASSWORD=dummy-secret-commented\n"
    b"OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET=dummy-secret-ui\n"
    b"OPENCG__PIPELINE__HOST_PORT=8000\n"
)

# Stubs put ahead of the real tools on PATH; each runs the real tool otherwise.
SLOW_CMP = """#!/bin/bash
# Call 1 checks the backup, call 2 .env.keycloak, call 3 the new .env. At call
# $STUB_PAUSE_AT it tells the test, then waits to be interrupted.
n=$(( $(cat "$STUB_COUNT" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$STUB_COUNT"
if [ "$n" = "${STUB_PAUSE_AT:-1}" ]; then : > "$STUB_MARK"; sleep "${STUB_SLEEP:-30}"; fi
exec /usr/bin/cmp "$@"
"""
FAILING_MV = """#!/bin/bash
# Refuses to replace .env, like an immutable file or a read-only mount would.
case "${@: -1}" in */.env) echo "mv: rename refused" >&2; exit 1 ;; esac
exec /bin/mv "$@"
"""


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


def environment(root: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    e = {k: v for k, v in os.environ.items() if not k.startswith(("OPENCG__", "OPENCG_", "STUB_"))}
    e.update(
        OPENCG_ROOT=str(root),
        KEYCLOAK_ENV_DOCKER=str(root.parent / "docker-stub"),
        STUB_LOG=str(root.parent / "docker.log"),
    )
    e.update(extra or {})
    return e


def no_leftovers(root: Path, stderr: str, docker: bool = False) -> None:
    assert MARK not in stderr, "no value in any message"
    if not docker:
        assert not (root.parent / "docker.log").exists(), "--move never calls docker"
    assert not list(root.glob(".env.bak-keycloak-split.tmp-*")), "no temporary file left"


def move(root: Path, *args: str, env: dict[str, str] | None = None, umask: int | None = None):
    argv = list(args) if args else ["--move"]
    p = subprocess.run(
        ["bash", str(SCRIPT), *argv],
        env=environment(root, env),
        capture_output=True,
        text=True,
        check=False,
        preexec_fn=(lambda: os.umask(umask)) if umask is not None else None,
    )
    assert p.stdout == "", "everything goes to stderr"
    no_leftovers(root, p.stderr, docker=argv[:1] != ["--move"])
    return p


def mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


def snapshot(root: Path) -> dict[str, tuple]:
    """Every entry's kind, mode and bytes or link target (lstat: symlinks not followed)."""
    out: dict[str, tuple] = {}
    for p in sorted(root.iterdir()):
        st = p.lstat()
        if stat.S_ISLNK(st.st_mode):
            out[p.name] = ("link", os.readlink(p))
        elif stat.S_ISREG(st.st_mode):
            out[p.name] = ("file", stat.S_IMODE(st.st_mode), st.st_gid, p.read_bytes())
        else:
            out[p.name] = ("other", stat.S_IFMT(st.st_mode), stat.S_IMODE(st.st_mode))
    return out


def refused(root: Path, *args: str, needle: str, extra: Path | None = None) -> None:
    before = snapshot(root)
    other = snapshot(extra) if extra else None
    p = move(root, *args)
    assert p.returncode == 1, p.stderr
    assert needle in p.stderr, p.stderr
    assert snapshot(root) == before
    if extra:
        assert snapshot(extra) == other


# --- success ---------------------------------------------------------------------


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
        "moved to .env.keycloak (mode 600): OPENCG__DEMO__PASSWORD OPENCG__KEYCLOAK__ADMIN_PASSWORD "
        "OPENCG__KEYCLOAK__DB_PASSWORD OPENCG__SMOKE__CLIENT_SECRET\n" in p.stderr
    )
    assert f"The previous .env is {bak}, with the same permissions" in p.stderr
    assert "not in .env, so not moved: OPENCG__IDP__ALICE_PASSWORD" in p.stderr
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


@pytest.mark.parametrize(
    ("original", "moved", "kept"),
    [
        (
            b"OPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret-1\nOPENCG__A=1",
            b"OPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret-1\n",
            b"OPENCG__A=1",
        ),
        (
            b"OPENCG__A=1\nOPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret-1",
            b"OPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret-1",
            b"OPENCG__A=1\n",
        ),
    ],
    ids=["kept-last-line", "moved-last-line"],
)
def test_keeps_a_missing_final_newline_missing(
    root: Path, original: bytes, moved: bytes, kept: bytes
) -> None:
    (root / ".env").write_bytes(original)
    assert move(root).returncode == 0
    assert (root / ".env.keycloak").read_bytes() == moved
    assert (root / ".env").read_bytes() == kept
    assert (root / ".env.bak-keycloak-split").read_bytes() == original


def test_a_read_only_env_is_rewritten_with_its_mode(root: Path) -> None:
    (root / ".env").chmod(0o400)
    p = move(root)
    assert p.returncode == 0, p.stderr
    assert (root / ".env").read_bytes() == KEPT
    assert mode(root / ".env") == 0o400
    assert mode(root / ".env.bak-keycloak-split") == 0o400
    assert mode(root / ".env.keycloak") == 0o600


def test_permissive_umask_still_gives_mode_600(root: Path) -> None:
    assert move(root, umask=0).returncode == 0
    assert mode(root / ".env.keycloak") == 0o600
    assert mode(root / ".env") == 0o640


def test_keeps_the_group_of_env(root: Path) -> None:
    current = (root / ".env").stat().st_gid
    others = [g for g in os.getgroups() if g != current]
    if not others:
        pytest.skip("the user belongs to no second group")
    os.chown(root / ".env", -1, others[0])
    assert move(root).returncode == 0
    assert (root / ".env").stat().st_gid == others[0]
    assert (root / ".env.bak-keycloak-split").stat().st_gid == others[0]
    assert grp.getgrgid(others[0])  # a real group


def test_a_worktree_symlink_follows_the_rewritten_file(root: Path, tmp_path: Path) -> None:
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (worktree / ".env").symlink_to(Path("..") / "checkout" / ".env")
    assert move(root).returncode == 0
    assert (worktree / ".env").read_bytes() == KEPT


def test_finishes_a_run_killed_after_writing_the_keycloak_file(root: Path) -> None:
    # The state SIGKILL between creating .env.keycloak and replacing .env leaves.
    shutil.copy2(root / ".env", root / ".env.bak-keycloak-split")
    (root / ".env.keycloak").write_bytes(MOVED)
    p = move(root)
    assert p.returncode == 0, p.stderr
    assert (root / ".env").read_bytes() == KEPT
    assert (root / ".env.keycloak").read_bytes() == MOVED
    assert mode(root / ".env.keycloak") == 0o600


def test_reuses_a_backup_identical_to_env(root: Path) -> None:
    shutil.copy2(root / ".env", root / ".env.bak-keycloak-split")
    assert move(root).returncode == 0
    assert (root / ".env.bak-keycloak-split").read_bytes() == ORIGINAL


def test_a_checkout_without_the_example_uses_the_scripts_own(root: Path) -> None:
    # The owner's main checkout predates this change: no .env.keycloak.example.
    (root / ".env.keycloak.example").unlink()
    p = move(root)
    assert p.returncode == 0, p.stderr
    assert (root / ".env.keycloak").read_bytes() == MOVED


def test_nothing_to_move_creates_nothing(root: Path) -> None:
    (root / ".env").write_bytes(KEPT)
    before = snapshot(root)
    p = move(root)
    assert p.returncode == 0, p.stderr
    assert "nothing to move: .env assigns none of the Keycloak secrets." in p.stderr
    assert snapshot(root) == before


# --- refusals: every file unchanged ------------------------------------------------


def test_refuses_a_missing_env(root: Path) -> None:
    (root / ".env").unlink()
    refused(root, needle=".env not found. Run `cp .env.example .env` first.")


def test_refuses_extra_arguments(root: Path) -> None:
    refused(
        root, "--move", "--dry-run", needle="usage: scripts/keycloak-env.sh [--keycloak | --move]"
    )
    refused(root, "--bogus", needle="usage: scripts/keycloak-env.sh [--keycloak | --move]")


def test_refuses_an_existing_different_keycloak_file(root: Path) -> None:
    (root / ".env.keycloak").write_text("OPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret-other\n")
    refused(
        root,
        needle=".env.keycloak already exists, and .env still assigns OPENCG__DEMO__PASSWORD "
        "OPENCG__KEYCLOAK__ADMIN_PASSWORD OPENCG__KEYCLOAK__DB_PASSWORD OPENCG__SMOKE__CLIENT_SECRET. Merge them by hand",
    )


def test_refuses_an_existing_different_backup(root: Path) -> None:
    (root / ".env.bak-keycloak-split").write_text("OPENCG__ENVIRONMENT=dev\n")
    refused(root, needle="already exists and differs from .env")


@pytest.mark.parametrize("name", [".env.bak-keycloak-split", ".env.keycloak"])
def test_refuses_a_symlink_at_the_backup_or_keycloak_path(
    root: Path, tmp_path: Path, name: str
) -> None:
    # A symlink to .env (or to a copy of the moved lines) would compare equal and
    # then follow the rewritten file, or have its target chmod-ed.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "target").write_bytes(MOVED if name == ".env.keycloak" else ORIGINAL)
    (elsewhere / "target").chmod(0o644)
    (root / name).symlink_to(".env" if name == ".env.bak-keycloak-split" else elsewhere / "target")
    refused(root, needle=f"{root / name} is a symlink or not a regular file", extra=elsewhere)


def test_refuses_a_fifo_or_directory_at_the_backup_path_without_hanging(root: Path) -> None:
    os.mkfifo(root / ".env.bak-keycloak-split")
    refused(root, needle="is a symlink or not a regular file")
    (root / ".env.bak-keycloak-split").unlink()
    (root / ".env.keycloak").mkdir()
    refused(root, needle="is a symlink or not a regular file")


@pytest.mark.parametrize(
    "value",
    [b'"dummy-secret-line-1\ndummy-secret-line-2"', b"'dummy-secret-line-1\ndummy-secret-line-2'"],
    ids=["double-quoted", "single-quoted"],
)
def test_refuses_a_multi_line_quoted_value(root: Path, value: bytes) -> None:
    (root / ".env").write_bytes(ORIGINAL + b"OPENCG__CERT=" + value + b"\n")
    refused(
        root,
        needle="line 10 of .env (OPENCG__CERT) starts a quoted value that continues on the next line",
    )


def test_escaped_quotes_are_not_multi_line(root: Path) -> None:
    # A backslash-escaped quote doesn't close a double-quoted value.
    extra = b'OPENCG__X="a\\"b" # c\n'
    (root / ".env").write_bytes(ORIGINAL + extra)
    p = move(root)
    assert p.returncode == 0, p.stderr
    assert (root / ".env").read_bytes() == KEPT + extra


@pytest.mark.parametrize(
    ("extra", "needle"),
    [
        (b'not a dummy-secret-name="unclosed\n', "line 10 of .env has a name with a space"),
        (
            b"OPENCG__KEYCLOAK__DB_PASSWORD='dummy-secret\n",
            "line 10 of .env (OPENCG__KEYCLOAK__DB_PASSWORD) has a quoted value that is never closed",
        ),
        (b"dummy/secret=x\n", "line 10 of .env has an invalid name"),
    ],
    ids=["name-with-space", "unterminated-quote", "punctuation-in-name"],
)
def test_refuses_an_env_compose_cannot_read(root: Path, extra: bytes, needle: str) -> None:
    # Compose would refuse the file too; the line is named, never echoed.
    (root / ".env").write_bytes(ORIGINAL + extra)
    refused(root, needle=needle)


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
    spaced = tmp_path / "main checkout"
    root.rename(spaced)
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (worktree / "link2").symlink_to(Path("..") / "main checkout" / ".env")
    (worktree / ".env").symlink_to("link2")
    refused(
        worktree, needle=f"is a symlink to {spaced.resolve() / '.env'}. Run --move", extra=spaced
    )
    p = move(worktree)
    quoted = str(spaced.resolve()).replace(" ", "\\ ")
    assert f"OPENCG_ROOT={quoted} scripts/keycloak-env.sh --move" in p.stderr


def test_refuses_a_hard_linked_env(root: Path, tmp_path: Path) -> None:
    # The other link would keep the moved lines after .env is replaced.
    other = tmp_path / "other"
    other.mkdir()
    os.link(root / ".env", other / ".env")
    refused(root, needle=".env has 2 hard links", extra=other)


def test_refuses_a_dangling_env_symlink(root: Path) -> None:
    (root / ".env").unlink()
    (root / ".env").symlink_to("nowhere")
    refused(root, needle="is a symlink that doesn't lead to a regular file")


# --- interruption and failure: this run's writes are undone ---------------------


def stubbed(tmp_path: Path, name: str, body: str) -> dict[str, str]:
    bindir = tmp_path / "stubs"
    bindir.mkdir(exist_ok=True)
    stub = bindir / name
    stub.write_text(body)
    stub.chmod(0o755)
    return {"PATH": f"{bindir}:{os.environ['PATH']}", "STUB_MARK": str(tmp_path / "stub-mark")}


def start_paused(root: Path, tmp_path: Path, pause_at: int, sleep: int) -> subprocess.Popen:
    """Start --move in its own process group; return once it pauses at cmp call PAUSE_AT."""
    extra = stubbed(tmp_path, "cmp", SLOW_CMP)
    extra.update(
        STUB_PAUSE_AT=str(pause_at), STUB_SLEEP=str(sleep), STUB_COUNT=str(tmp_path / "cmp-count")
    )
    p = subprocess.Popen(
        ["bash", str(SCRIPT), "--move"],
        env=environment(root, extra),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    deadline = time.monotonic() + 20
    while not Path(extra["STUB_MARK"]).exists():
        if p.poll() is not None or time.monotonic() > deadline:
            p.kill()
            pytest.fail(f"the move never paused: {p.communicate()}")
        time.sleep(0.05)
    return p


@pytest.mark.parametrize(
    ("sig", "group", "pause_at"),
    [
        (signal.SIGINT, True, 1),
        (signal.SIGINT, True, 2),
        (signal.SIGTERM, False, 2),
        (signal.SIGHUP, False, 2),
    ],
    ids=["ctrl-c-after-backup", "ctrl-c-after-keycloak-file", "term", "hup"],
)
def test_a_signal_mid_move_leaves_env_intact_and_no_temp_file(
    root: Path, tmp_path: Path, sig: signal.Signals, group: bool, pause_at: int
) -> None:
    before = snapshot(root)
    p = start_paused(root, tmp_path, pause_at, 30 if group else 2)
    try:
        # The backup and the temporary files (one holding the moved lines) exist
        # now; after the second check, .env.keycloak too.
        assert (root / ".env.bak-keycloak-split").exists()
        assert (root / ".env.keycloak").exists() is (pause_at == 2)
        assert list(root.glob(".env.bak-keycloak-split.tmp-*"))
        assert (root / ".env.bak-keycloak-split.lock").is_symlink()
        if group:
            os.killpg(p.pid, sig)  # what Ctrl-C in a terminal does
        else:
            os.kill(p.pid, sig)
        out, err = p.communicate(timeout=20)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
    assert p.returncode == -sig, err
    assert out == ""
    no_leftovers(root, err)
    assert snapshot(root) == before


def test_a_run_after_sigkill_removes_the_leftovers_and_finishes(root: Path, tmp_path: Path) -> None:
    p = start_paused(root, tmp_path, 2, 30)
    os.killpg(p.pid, signal.SIGKILL)  # no trap runs
    p.communicate(timeout=20)
    leftovers = list(root.glob(".env.bak-keycloak-split.tmp-*"))
    assert leftovers, "SIGKILL leaves the temporary files (copies of .env)"
    assert (root / ".env.bak-keycloak-split.lock").is_symlink(), "and a stale lock"
    p2 = move(root)
    assert p2.returncode == 0, p2.stderr
    assert f"removed {len(leftovers)} temporary file(s) left by an interrupted --move." in p2.stderr
    assert (root / ".env").read_bytes() == KEPT
    assert (root / ".env.keycloak").read_bytes() == MOVED
    assert not (root / ".env.bak-keycloak-split.lock").exists()


def test_a_refusal_leaves_an_older_runs_leftovers_alone(root: Path) -> None:
    (root / ".env.bak-keycloak-split.tmp-OLD123").write_bytes(ORIGINAL)
    (root / ".env.bak-keycloak-split").write_text("OPENCG__ENVIRONMENT=dev\n")
    before = snapshot(root)
    p = subprocess.run(
        ["bash", str(SCRIPT), "--move"],
        env=environment(root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.returncode == 1 and "differs from .env" in p.stderr
    assert MARK not in p.stderr
    assert snapshot(root) == before


def test_refuses_while_another_move_holds_the_lock(root: Path) -> None:
    (root / ".env.bak-keycloak-split.lock").symlink_to(str(os.getpid()))
    refused(root, needle=f"another --move (process {os.getpid()}) is running")


def test_takes_over_a_stale_lock(root: Path) -> None:
    dead = subprocess.Popen(["true"])
    dead.wait()
    (root / ".env.bak-keycloak-split.lock").symlink_to(str(dead.pid))
    p = move(root)
    assert p.returncode == 0, p.stderr
    assert not (root / ".env.bak-keycloak-split.lock").exists()
    assert not (root / ".env.bak-keycloak-split.lock.takeover").exists()


def test_a_lock_of_another_users_live_process_is_not_stale(root: Path) -> None:
    # kill -0 on process 1 fails with EPERM (or succeeds as root): alive either way.
    (root / ".env.bak-keycloak-split.lock").symlink_to("1")
    refused(root, needle="another --move (process 1) is running")


def test_refuses_a_directory_at_the_lock_path(root: Path) -> None:
    # `ln -s` would create the lock inside it and succeed.
    (root / ".env.bak-keycloak-split.lock").mkdir()
    refused(root, needle="is not a lock that --move made (it isn't a symlink)")
    assert list((root / ".env.bak-keycloak-split.lock").iterdir()) == []


def test_refuses_a_lock_that_names_no_process(root: Path) -> None:
    (root / ".env.bak-keycloak-split.lock").symlink_to("not-a-pid")
    refused(root, needle="its target isn't a process ID")


def test_a_stale_lock_being_taken_over_is_left_alone(root: Path) -> None:
    # Only the run that creates the takeover directory may replace a stale lock.
    dead = subprocess.Popen(["true"])
    dead.wait()
    (root / ".env.bak-keycloak-split.lock").symlink_to(str(dead.pid))
    (root / ".env.bak-keycloak-split.lock.takeover").mkdir()
    refused(root, needle="another --move is taking over the stale lock")
    assert os.readlink(root / ".env.bak-keycloak-split.lock") == str(dead.pid)


def test_a_rerun_after_sigkill_past_the_rename_removes_the_leftovers(root: Path) -> None:
    # What SIGKILL right after replacing .env leaves: the move is done, but its
    # temporary copies of .env and its lock are still there.
    dead = subprocess.Popen(["true"])
    dead.wait()
    (root / ".env").write_bytes(KEPT)
    (root / ".env.keycloak").write_bytes(MOVED)
    (root / ".env.keycloak").chmod(0o600)
    (root / ".env.bak-keycloak-split").write_bytes(ORIGINAL)
    for suffix in ("AAAAAA", "BBBBBB"):
        (root / f".env.bak-keycloak-split.tmp-{suffix}").write_bytes(ORIGINAL)
    (root / ".env.bak-keycloak-split.lock").symlink_to(str(dead.pid))
    p = move(root)
    assert p.returncode == 0, p.stderr
    assert "removed 2 temporary file(s) left by an interrupted --move." in p.stderr
    assert "nothing to move" in p.stderr
    assert not (root / ".env.bak-keycloak-split.lock").exists()
    assert (root / ".env").read_bytes() == KEPT


def test_moves_colon_and_bare_name_lines(root: Path) -> None:
    # Compose reads `NAME: value` as an assignment, and a bare `NAME` passes the
    # shell's value through, so both leak from .env the same way.
    original = (
        b"OPENCG__ENVIRONMENT=dev\n"
        b"OPENCG__KEYCLOAK__DB_PASSWORD: dummy-secret-colon\n"
        b"export OPENCG__SMOKE__CLIENT_SECRET\n"
        b"OPENCG__A=1\n"
    )
    (root / ".env").write_bytes(original)
    p = move(root)
    assert p.returncode == 0, p.stderr
    assert (root / ".env.keycloak").read_bytes() == (
        b"OPENCG__KEYCLOAK__DB_PASSWORD: dummy-secret-colon\nexport OPENCG__SMOKE__CLIENT_SECRET\n"
    )
    assert (root / ".env").read_bytes() == b"OPENCG__ENVIRONMENT=dev\nOPENCG__A=1\n"
    assert "OPENCG__KEYCLOAK__DB_PASSWORD OPENCG__SMOKE__CLIENT_SECRET" in p.stderr


def test_moves_a_line_after_a_byte_order_mark(root: Path) -> None:
    (root / ".env").write_bytes(
        b"\xef\xbb\xbfOPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret\nOPENCG__A=1\n"
    )
    p = move(root)
    assert p.returncode == 0, p.stderr
    assert (
        root / ".env.keycloak"
    ).read_bytes() == b"\xef\xbb\xbfOPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret\n"
    assert (root / ".env").read_bytes() == b"OPENCG__A=1\n"


def test_refuses_a_multi_line_single_quoted_value_with_an_escaped_quote(root: Path) -> None:
    # `\'` doesn't close the value, so the next line belongs to it.
    (root / ".env").write_bytes(
        b"OPENCG__KEYCLOAK__DB_PASSWORD='dummy-secret it\\'s\nOPENCG__A=dummy-secret-tail'\n"
    )
    refused(
        root,
        needle="line 1 of .env (OPENCG__KEYCLOAK__DB_PASSWORD) starts a quoted value that continues on the next line",
    )


@pytest.mark.parametrize(
    ("original", "changed"),
    [
        (
            b"OPENCG__KEYCLOAK__DB_PASSWORD=${LATER:-dummy-secret-original}\nLATER=dummy-secret-new\n",
            "OPENCG__KEYCLOAK__DB_PASSWORD",
        ),
        (
            b"OPENCG__KEYCLOAK__DB_PASSWORD=dummy-secret\nOPENCG__URL=x${OPENCG__KEYCLOAK__DB_PASSWORD}\n",
            "OPENCG__URL",
        ),
    ],
    ids=["moved-line-sees-a-later-line", "kept-line-refers-to-a-moved-one"],
)
def test_refuses_a_move_that_changes_a_value(root: Path, original: bytes, changed: str) -> None:
    (root / ".env").write_bytes(original)
    refused(root, needle=f"would change the value Compose gives {changed}:")


def test_a_shell_copy_does_not_hide_a_changed_value(root: Path) -> None:
    (root / ".env").write_bytes(
        b"OPENCG__KEYCLOAK__DB_PASSWORD=${LATER:-dummy-secret-original}\nLATER=dummy-secret-new\n"
    )
    before = snapshot(root)
    p = move(root, env={"LATER": "dummy-secret-shell"})
    assert p.returncode == 1 and "would change the value" in p.stderr
    assert snapshot(root) == before


def test_a_moved_line_may_refer_to_an_earlier_line(root: Path) -> None:
    original = b"DB_BASE=dummy-secret\nOPENCG__KEYCLOAK__DB_PASSWORD=${DB_BASE}-kc\n"
    (root / ".env").write_bytes(original)
    p = move(root)
    assert p.returncode == 0, p.stderr
    assert (root / ".env").read_bytes() == b"DB_BASE=dummy-secret\n"


def test_an_edit_saved_during_the_move_is_kept(root: Path, tmp_path: Path) -> None:
    # Paused at the check of the new .env; an editor saves .env meanwhile.
    p = start_paused(root, tmp_path, 3, 2)
    edited = ORIGINAL + b"OPENCG__NEW=1\n"
    (root / ".env").write_bytes(edited)
    _, err = p.communicate(timeout=20)
    assert p.returncode == 1, err
    assert ".env changed while --move ran" in err
    no_leftovers(root, err)
    assert (root / ".env").read_bytes() == edited
    # .env still holds the moved lines, so this run's files are gone again.
    assert not (root / ".env.keycloak").exists()
    assert not (root / ".env.bak-keycloak-split").exists()


def test_an_edit_that_drops_the_secrets_keeps_this_runs_copies(root: Path, tmp_path: Path) -> None:
    p = start_paused(root, tmp_path, 3, 2)
    (root / ".env").write_bytes(KEPT)
    _, err = p.communicate(timeout=20)
    assert p.returncode == 1, err
    assert ".env changed while --move ran" in err and "may be their only copy" in err
    no_leftovers(root, err)
    assert (root / ".env.keycloak").read_bytes() == MOVED
    assert (root / ".env.bak-keycloak-split").read_bytes() == ORIGINAL


LOGGING = """#!/bin/bash
printf '%s %s\\n' "$(basename "$0")" "$*" >> "$STUB_ORDER"
exec REAL "$@"
"""


def test_flushes_to_disk_before_replacing_env(root: Path, tmp_path: Path) -> None:
    extra = stubbed(tmp_path, "sync", LOGGING.replace("REAL", "/bin/sync"))
    stubbed(tmp_path, "mv", LOGGING.replace("REAL", "/bin/mv"))
    extra["STUB_ORDER"] = str(tmp_path / "order")
    assert move(root, env=extra).returncode == 0
    order = (tmp_path / "order").read_text().splitlines()
    replace = next(i for i, x in enumerate(order) if x.startswith("mv -f") and x.endswith("/.env"))
    assert any(x.startswith("sync") for x in order[:replace]), order
    assert any(x.startswith("mv -n") and x.endswith("/.env.keycloak") for x in order[:replace])


def test_a_failed_rename_of_env_undoes_the_run(root: Path, tmp_path: Path) -> None:
    before = snapshot(root)
    p = move(root, env=stubbed(tmp_path, "mv", FAILING_MV))
    assert p.returncode == 1
    assert "could not replace" in p.stderr and "Nothing was changed." in p.stderr
    assert snapshot(root) == before


@pytest.mark.skipif(shutil.which("chflags") is None, reason="needs BSD chflags")
def test_an_immutable_env_undoes_the_run(root: Path) -> None:
    before = snapshot(root)
    subprocess.run(["chflags", "uchg", str(root / ".env")], check=True)
    try:
        p = move(root)
    finally:
        subprocess.run(["chflags", "nouchg", str(root / ".env")], check=True)
    assert p.returncode == 1
    assert "could not replace" in p.stderr and "uchg" in p.stderr
    assert snapshot(root) == before


def test_a_failed_rename_after_a_killed_run_keeps_the_keycloak_file(
    root: Path, tmp_path: Path
) -> None:
    shutil.copy2(root / ".env", root / ".env.bak-keycloak-split")
    (root / ".env.keycloak").write_bytes(MOVED)
    (root / ".env.keycloak").chmod(0o600)
    before = snapshot(root)
    p = move(root, env=stubbed(tmp_path, "mv", FAILING_MV))
    assert p.returncode == 1
    assert (
        ".env.keycloak still holds the moved lines; fix the cause and run --move again" in p.stderr
    )
    assert snapshot(root) == before


# --- Git --------------------------------------------------------------------------


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


@pytest.mark.parametrize(
    ("gitignore", "unignored"),
    [
        (".env\n.env.bak*\n", ".env.keycloak"),
        (".env\n.env.keycloak\n.env.bak-keycloak-split\n", ".env.bak-keycloak-split.tmp-check"),
    ],
    ids=["older-checkout", "exact-backup-name-only"],
)
def test_refuses_when_git_would_not_ignore_a_secret_file(
    root: Path, gitignore: str, unignored: str
) -> None:
    git(root, "init", "-q")
    (root / ".gitignore").write_text(gitignore)
    refused(root, needle=f"does not ignore {unignored} (or tracks it), so it could be committed")
    p = move(root)
    assert "Add `.env.keycloak` and `.env.bak*` lines" in p.stderr
    assert f"{(root / '.git').resolve()}/info/exclude" in p.stderr


def test_refuses_a_tracked_keycloak_file(root: Path) -> None:
    git(root, "init", "-q")
    (root / ".gitignore").write_text(".env\n.env.keycloak\n.env.bak*\n")
    (root / ".env.keycloak").write_bytes(MOVED)
    git(root, "add", "-f", ".env.keycloak")
    refused(root, needle="does not ignore .env.keycloak (or tracks it)")


def test_refuses_when_git_cannot_answer(root: Path) -> None:
    git(root, "init", "-q")
    (root / ".gitignore").write_text(".env\n.env.keycloak\n.env.bak*\n")
    (root / ".git" / "HEAD").write_text("garbage\n")  # git no longer recognises the repository
    refused(root, needle="git can't confirm that")


def test_info_exclude_in_a_real_worktree_is_enough(tmp_path: Path) -> None:
    main = tmp_path / "main"
    main.mkdir()
    git(main, "init", "-q")
    (main / ".gitignore").write_text(".env\n.env.bak*\n")
    git(main, "add", ".gitignore")
    git(main, "commit", "-q", "-m", "init")
    wt = tmp_path / "wt"
    git(main, "worktree", "add", "-q", str(wt))
    shutil.copy(EXAMPLE, wt / ".env.keycloak.example")
    (wt / ".env").write_bytes(ORIGINAL)
    (tmp_path / "docker-stub").write_text("#!/bin/sh\n")
    (tmp_path / "docker-stub").chmod(0o755)
    p = move(wt)
    assert p.returncode == 1
    assert f"{(main / '.git').resolve()}/info/exclude (it applies to every worktree)" in p.stderr
    with (main / ".git" / "info" / "exclude").open("a") as f:
        f.write(".env.keycloak\n")
    p = move(wt)
    assert p.returncode == 0, p.stderr
    assert (wt / ".env.keycloak").read_bytes() == MOVED
    status = git(wt, "status", "--porcelain", "--untracked-files=all").splitlines()
    assert "?? .env.keycloak" not in status
    assert not [x for x in status if x.startswith("?? .env.bak")]


def test_git_dir_in_the_environment_does_not_fool_the_check(root: Path, tmp_path: Path) -> None:
    # Another repository whose exclude file ignores everything --move writes.
    git(root, "init", "-q")
    (root / ".gitignore").write_text(".env\n")
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q")
    with (other / ".git" / "info" / "exclude").open("a") as f:
        f.write(".env.keycloak\n.env.bak*\n")
    before = snapshot(root)
    p = move(root, env={"GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(root)})
    assert p.returncode == 1
    assert "does not ignore .env.keycloak (or tracks it)" in p.stderr
    assert snapshot(root) == before


def test_a_relative_root_with_an_equals_sign(tmp_path: Path) -> None:
    # awk would read an operand like `a=b/.env` as a variable assignment.
    r = tmp_path / "a=b"
    r.mkdir()
    shutil.copy(EXAMPLE, r / ".env.keycloak.example")
    (r / ".env").write_bytes(ORIGINAL)
    (tmp_path / "docker-stub").write_text("#!/bin/sh\necho 5.7.0\n")
    (tmp_path / "docker-stub").chmod(0o755)
    e = environment(r, {"OPENCG_ROOT": "a=b"})
    for args in (["--move"], []):
        p = subprocess.run(
            ["bash", str(SCRIPT), *args],
            cwd=tmp_path,
            env=e,
            capture_output=True,
            text=True,
            check=False,
        )
        assert p.returncode == 0, p.stderr
    assert (r / ".env.keycloak").read_bytes() == MOVED
    assert (r / ".env").read_bytes() == KEPT


def test_a_failed_preparation_on_resume_leaves_the_keycloak_mode(
    root: Path, tmp_path: Path
) -> None:
    shutil.copy2(root / ".env", root / ".env.bak-keycloak-split")
    (root / ".env.keycloak").write_bytes(MOVED)
    (root / ".env.keycloak").chmod(0o644)
    before = snapshot(root)
    p = move(root, env=stubbed(tmp_path, "chgrp", "#!/bin/bash\nexit 1\n"))
    assert p.returncode == 1
    assert "could not prepare the new .env. Nothing was changed." in p.stderr
    assert snapshot(root) == before
