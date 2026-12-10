from __future__ import annotations

import datetime as dt
import json
import subprocess
from pathlib import Path

import pytest
from opencg_bench import SCORER_VERSION
from opencg_bench.prereg import PreregError, resolve_at_run_start, verify_run
from opencg_bench.results import RunStore, sha256_file


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def repo_with_origin(tmp_path: Path, when: str = "2026-12-01T00:00:00+00:00") -> Path:
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", str(origin), str(work))
    git(work, "config", "user.email", "t@example.com")
    git(work, "config", "user.name", "t")
    git(work, "checkout", "-q", "-b", "main")
    (work / "bench").mkdir()
    (work / "bench" / "hypotheses.yaml").write_text("seed: s\n")
    git(work, "add", ".")
    subprocess.run(
        ["git", "commit", "-qm", "pre-register"],
        cwd=work,
        check=True,
        env={
            "GIT_AUTHOR_DATE": when,
            "GIT_COMMITTER_DATE": when,
            "PATH": "/usr/bin:/bin",
            "HOME": str(tmp_path),
        },
    )
    git(work, "push", "-q", "origin", "main")
    git(work, "checkout", "-q", "-b", "harness")
    (work / "code.py").write_text("x = 1\n")
    git(work, "add", ".")
    git(work, "commit", "-qm", "harness")
    return work


RUN = dt.datetime(2026, 12, 3, tzinfo=dt.UTC)


def test_resolves_the_commit_on_origin_main(tmp_path: Path) -> None:
    work = repo_with_origin(tmp_path)
    pre = resolve_at_run_start(RUN, cwd=work)
    assert pre.commit == git(work, "rev-parse", "origin/main")
    assert pre.committed_at.startswith("2026-12-01")


def test_refuses_an_edited_working_tree(tmp_path: Path) -> None:
    work = repo_with_origin(tmp_path)
    (work / "bench" / "hypotheses.yaml").write_text("seed: changed\n")
    with pytest.raises(PreregError, match="differs from the hypotheses commit"):
        resolve_at_run_start(RUN, cwd=work)


def test_refuses_a_commit_newer_than_the_run(tmp_path: Path) -> None:
    work = repo_with_origin(tmp_path)
    with pytest.raises(PreregError, match="not older than the run"):
        resolve_at_run_start(dt.datetime(2026, 11, 30, tzinfo=dt.UTC), cwd=work)


def test_refuses_when_not_on_main(tmp_path: Path) -> None:
    origin = tmp_path / "o.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    work = tmp_path / "w"
    git(tmp_path, "clone", "-q", str(origin), str(work))
    git(work, "config", "user.email", "t@example.com")
    git(work, "config", "user.name", "t")
    git(work, "checkout", "-q", "-b", "main")
    (work / "a").write_text("a\n")
    git(work, "add", ".")
    git(work, "commit", "-qm", "init")
    git(work, "push", "-q", "origin", "main")
    with pytest.raises(PreregError, match="not on origin/main"):
        resolve_at_run_start(RUN, cwd=work)


def test_refuses_when_main_is_not_an_ancestor(tmp_path: Path) -> None:
    work = repo_with_origin(tmp_path)
    git(work, "checkout", "-q", "--orphan", "other")
    git(work, "rm", "-rq", "--cached", ".")
    (work / "z").write_text("z\n")
    git(work, "add", "z")
    git(work, "commit", "-qm", "unrelated")
    with pytest.raises(PreregError, match="not an ancestor"):
        resolve_at_run_start(RUN, cwd=work)


def _store(tmp_path: Path, work: Path, commit: str, run_sha: str) -> RunStore:
    from opencg_bench.results import INPUT_FILES

    store = RunStore("r", tmp_path / "results")
    files = {k: v for k, v in INPUT_FILES.items() if k != "hypotheses.yaml"}
    hashes = store.copy_inputs({**files, "hypotheses.yaml": work / "bench" / "hypotheses.yaml"})
    store.write_manifest(
        {
            "run_type": "scored",
            "run_started": RUN.isoformat(),
            "git_sha": run_sha,
            "inputs": hashes,
            "scorer_version": SCORER_VERSION,
            "prereg": {
                "commit": commit,
                "committed_at": "2026-12-01T00:00:00+00:00",
                "blob_sha256": sha256_file(work / "bench" / "hypotheses.yaml"),
            },
        }
    )
    return store


def test_offline_verification_uses_the_run_folder(tmp_path: Path) -> None:
    work = repo_with_origin(tmp_path)
    commit = git(work, "rev-parse", "origin/main")
    store = _store(tmp_path, work, commit, git(work, "rev-parse", "HEAD"))
    # a later edit on main (or in the working tree) doesn't affect the run's check
    (work / "bench" / "hypotheses.yaml").write_text("seed: revised-after-baseline\n")
    v = verify_run(store, cwd=work)
    assert v.ok, v.problems


def test_offline_verification_after_a_squash_merge(tmp_path: Path) -> None:
    work = repo_with_origin(tmp_path)
    commit = git(work, "rev-parse", "origin/main")
    store = _store(tmp_path, work, commit, "f" * 40)  # the run's commit no longer exists
    v = verify_run(store, cwd=work)
    assert v.ok and any("checked at run time" in n for n in v.notes)
    assert any("commit is gone" in n for n in v.git_notes)


def test_scorecard_notes_never_depend_on_this_machines_git(tmp_path: Path) -> None:
    work = repo_with_origin(tmp_path)
    commit = git(work, "rev-parse", "origin/main")
    present = verify_run(_store(tmp_path / "a", work, commit, git(work, "rev-parse", "HEAD")), work)
    squashed = verify_run(_store(tmp_path / "b", work, commit, "f" * 40), work)
    unknown = verify_run(_store(tmp_path / "c", work, "c0ffee" * 6 + "abcd", "f" * 40), work)
    assert present.notes == squashed.notes  # the card's notes: the same bytes either way
    assert unknown.notes[0].startswith("the hypotheses commit c0ffeec0ffee was checked at run time")
    assert present.git_notes == [] and squashed.git_notes and unknown.git_notes


def test_tampered_copy_is_caught(tmp_path: Path) -> None:
    work = repo_with_origin(tmp_path)
    store = _store(
        tmp_path, work, git(work, "rev-parse", "origin/main"), git(work, "rev-parse", "HEAD")
    )
    (store.inputs / "hypotheses.yaml").write_text("seed: tampered\n")
    v = verify_run(store, cwd=work)
    assert any("doesn't match the manifest" in p for p in v.problems)


def test_publishable_rescore_refuses_a_changed_leak_matcher(tmp_path: Path, monkeypatch) -> None:
    from opencg_bench import prereg, results

    work = repo_with_origin(tmp_path)
    store = _store(
        tmp_path, work, git(work, "rev-parse", "origin/main"), git(work, "rev-parse", "HEAD")
    )
    old = tmp_path / "leakterms_old.py"
    old.write_text("# old matcher\n")
    store.copy_inputs({"leakterms.py": old})
    current = tmp_path / "leakterms_now.py"
    current.write_text("# changed matcher\n")
    monkeypatch.setitem(results.INPUT_FILES, "leakterms.py", current)
    monkeypatch.setattr(prereg, "INPUT_FILES", results.INPUT_FILES)
    man = store.manifest()
    man["inputs"]["leakterms.py"] = sha256_file(store.inputs / "leakterms.py")
    store.manifest_path.write_text(json.dumps(man))
    for publishable in (True, False):  # either way: the re-score can't use the copy
        v = verify_run(store, cwd=work, publishable=publishable)
        assert any("leakterms.py differs from this checkout's" in p for p in v.problems)


def test_a_missing_required_copy_is_a_problem(tmp_path: Path) -> None:
    work = repo_with_origin(tmp_path)
    store = _store(
        tmp_path, work, git(work, "rev-parse", "origin/main"), git(work, "rev-parse", "HEAD")
    )
    (store.inputs / "personas.json").unlink()
    man = store.manifest()
    del man["inputs"]["leakterms.py"]
    store.manifest_path.write_text(json.dumps(man))
    problems = verify_run(store, cwd=work).problems
    assert "run folder is missing its copy of personas.json" in problems
    assert "the manifest records no copy of leakterms.py" in problems


def test_a_scored_run_without_its_hypotheses_copy_fails(tmp_path: Path) -> None:
    work = repo_with_origin(tmp_path)
    store = _store(
        tmp_path, work, git(work, "rev-parse", "origin/main"), git(work, "rev-parse", "HEAD")
    )
    (store.inputs / "hypotheses.yaml").unlink()
    problems = verify_run(store, cwd=work).problems
    assert "the run folder has no copy of hypotheses.yaml" in problems


def test_a_recorded_commit_without_the_hypotheses_file_fails(tmp_path: Path) -> None:
    work = repo_with_origin(tmp_path)
    head = git(work, "rev-parse", "HEAD")
    store = _store(tmp_path, work, git(work, "rev-parse", "origin/main"), head)
    git(work, "rm", "-q", "bench/hypotheses.yaml")
    git(work, "commit", "-qm", "drop hypotheses")
    man = store.manifest()
    man["prereg"]["commit"] = git(work, "rev-parse", "HEAD")  # a commit without the file
    store.manifest_path.write_text(json.dumps(man))
    problems = verify_run(store, cwd=work).problems
    assert any("has no bench/hypotheses.yaml" in p for p in problems)


def test_a_failed_fetch_stops_a_scored_run(tmp_path: Path) -> None:
    work = repo_with_origin(tmp_path)
    git(work, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    with pytest.raises(PreregError, match="git fetch origin main failed"):
        resolve_at_run_start(RUN, cwd=work)
    # the last fetched origin/main is still there, but is only used without fetching
    assert resolve_at_run_start(RUN, cwd=work, fetch=False).commit


@pytest.mark.parametrize("field", ["commit", "git_sha"])
def test_an_option_shaped_commit_never_reaches_git(tmp_path: Path, monkeypatch, field) -> None:
    from opencg_bench import prereg

    work = repo_with_origin(tmp_path)
    store = _store(
        tmp_path, work, git(work, "rev-parse", "origin/main"), git(work, "rev-parse", "HEAD")
    )
    man = store.manifest()
    if field == "commit":
        man["prereg"]["commit"] = "--output=/tmp/x"
    else:
        man["git_sha"] = "--output=/tmp/x"
    store.manifest_path.write_text(json.dumps(man))
    calls = []
    real = prereg._git
    monkeypatch.setattr(prereg, "_git", lambda cwd, *a, **k: calls.append(a) or real(cwd, *a, **k))
    v = verify_run(store, cwd=work)
    assert "the manifest's commits aren't hex SHAs" in v.problems
    assert not any("--output=/tmp/x" in a for args in calls for a in args)
