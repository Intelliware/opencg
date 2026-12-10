"""Pre-registration checks at run start, and offline verification of a run (design D11).

At the start of a scored run:
1. fetch origin/main and resolve the hypotheses commit: the newest commit on
   origin/main that touched bench/hypotheses.yaml;
2. it must be an ancestor of HEAD and older than the run's start;
3. the working-tree and HEAD copies must equal that commit's file;
4. the run folder gets copies of the inputs, with hashes, in the manifest.

`bench-report` verifies a run from its run folder, never the working tree.
"""

from __future__ import annotations

import datetime as dt
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from opencg_bench import SCORER_VERSION
from opencg_bench.results import INPUT_FILES, RunStore, sha256_bytes, sha256_file
from opencg_bench.settings import ROOT

HYPOTHESES = "bench/hypotheses.yaml"


class PreregError(RuntimeError):
    pass


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, check=check, capture_output=True, text=True)


def _is_sha(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{7,64}", value) is not None


def _blob(cwd: Path, rev: str, path: str) -> bytes | None:
    out = subprocess.run(
        ["git", "show", f"{rev}:{path}"], cwd=cwd, capture_output=True, check=False
    )
    return out.stdout if out.returncode == 0 else None


def commit_time(cwd: Path, commit: str) -> dt.datetime:
    ts = int(_git(cwd, "show", "-s", "--format=%ct", commit).stdout.strip())
    return dt.datetime.fromtimestamp(ts, tz=dt.UTC)


def is_ancestor(cwd: Path, ancestor: str, descendant: str) -> bool:
    return (
        _git(cwd, "merge-base", "--is-ancestor", ancestor, descendant, check=False).returncode == 0
    )


@dataclass
class Prereg:
    commit: str
    committed_at: str
    blob_sha256: str


def resolve_at_run_start(
    run_start: dt.datetime, cwd: Path = ROOT, remote: str = "origin", fetch: bool = True
) -> Prereg:
    if fetch:
        # a stale origin/main could resolve an older pre-registration: never carry on
        fetched = _git(cwd, "fetch", "--quiet", remote, "main", check=False)
        if fetched.returncode != 0:
            raise PreregError(
                f"git fetch {remote} main failed, so {remote}/main may be stale: "
                + (fetched.stderr.strip() or f"exit {fetched.returncode}")
            )
    commit = _git(
        cwd, "log", "-1", "--format=%H", f"{remote}/main", "--", HYPOTHESES, check=False
    ).stdout.strip()
    if not commit:
        raise PreregError(
            f"{HYPOTHESES} is not on {remote}/main: a scored run needs it "
            "pre-registered first (tasks 8.1-8.3)"
        )
    if not is_ancestor(cwd, commit, "HEAD"):
        raise PreregError(
            f"hypotheses commit {commit[:12]} is not an ancestor of HEAD; rebase " "onto main"
        )
    when = commit_time(cwd, commit)
    if when >= run_start:
        raise PreregError(f"hypotheses commit {commit[:12]} is not older than the run's start")
    blob = _blob(cwd, commit, HYPOTHESES) or b""
    head = _blob(cwd, "HEAD", HYPOTHESES)
    work = (cwd / HYPOTHESES).read_bytes() if (cwd / HYPOTHESES).is_file() else None
    if head != blob or work != blob:
        raise PreregError(
            f"{HYPOTHESES} differs from the hypotheses commit {commit[:12]} "
            "(in HEAD or the working tree); a scored run can't start"
        )
    return Prereg(commit, when.isoformat(), sha256_bytes(blob))


@dataclass
class Verification:
    problems: list[str] = field(default_factory=list)
    # from the run folder alone: these go on the scorecard
    notes: list[str] = field(default_factory=list)
    # about this machine's git (a commit gone after a squash-merge): printed beside the
    # scorecard, never on it, so the card depends only on the run folder
    git_notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def verify_run(store: RunStore, cwd: Path = ROOT, publishable: bool = False) -> Verification:
    """Offline checks of a run folder (D11). With git available, re-check the commit."""
    v = Verification()
    man = store.manifest()
    recorded = man.get("inputs") or {}
    # Every run copies these; a scored run's pre-registration too. A missing copy fails.
    required = {"prices.yaml", "config.yaml", "leakterms.py", "personas.json"}
    if man.get("run_type") == "scored":
        required.add("hypotheses.yaml")
    for name in sorted(required - set(recorded)):
        v.problems.append(f"the manifest records no copy of {name}")
    for name, want in recorded.items():
        path = store.inputs / name
        if not path.is_file():
            v.problems.append(f"run folder is missing its copy of {name}")
        elif sha256_file(path) != want:
            v.problems.append(f"{name} in the run folder doesn't match the manifest")
    # the leak matcher is code: a re-score always runs this checkout's, so a run whose copy
    # differs can't be reproduced by it (the copy itself is never executed)
    copy, current = store.inputs / "leakterms.py", INPUT_FILES["leakterms.py"]
    if copy.is_file() and current.is_file() and sha256_file(copy) != sha256_file(current):
        v.problems.append(
            "leakterms.py differs from this checkout's; the re-score used this checkout's "
            "leak matcher, never the run folder's copy"
        )
    pre = man.get("prereg")
    if man.get("run_type") == "scored":
        if not pre:
            v.problems.append("a scored run has no pre-registration record")
        elif not (_is_sha(pre.get("commit")) and _is_sha(man.get("git_sha"))):
            # the manifest is archive data: never hand git an option-shaped argument
            v.problems.append("the manifest's commits aren't hex SHAs")
        else:
            v.notes.append(
                f"the hypotheses commit {pre['commit'][:12]} was checked at run time: an "
                "ancestor of the run's commit, older than the run, the same file"
            )
            copy = store.inputs / "hypotheses.yaml"
            if not copy.is_file():
                v.problems.append("the run folder has no copy of hypotheses.yaml")
            elif sha256_file(copy) != pre["blob_sha256"]:
                v.problems.append("the run's hypotheses.yaml doesn't match the recorded commit")
            if _git(cwd, "cat-file", "-e", pre["commit"], check=False).returncode == 0:
                blob = _blob(cwd, pre["commit"], HYPOTHESES)
                if blob is None:
                    v.problems.append(f"the recorded hypotheses commit has no {HYPOTHESES}")
                elif sha256_bytes(blob) != pre["blob_sha256"]:
                    v.problems.append("the hypotheses commit's file doesn't match the record")
                started = dt.datetime.fromisoformat(man["run_started"])
                if commit_time(cwd, pre["commit"]) >= started:
                    v.problems.append("the hypotheses commit is not older than the run")
                if _git(cwd, "cat-file", "-e", man["git_sha"], check=False).returncode == 0:
                    if not is_ancestor(cwd, pre["commit"], man["git_sha"]):
                        v.problems.append("the hypotheses commit is not an ancestor of the run")
                else:
                    v.git_notes.append(
                        "the run's commit is gone (squash-merge?): ancestry was "
                        "checked at run time"
                    )
            else:
                v.git_notes.append(
                    "the hypotheses commit isn't available: verified from the run "
                    "folder's records only"
                )
    if publishable:
        for name in ("personas.json",):
            current = INPUT_FILES[name]
            copy = store.inputs / name
            if copy.is_file() and current.is_file() and sha256_file(copy) != sha256_file(current):
                v.problems.append(
                    f"{name} has changed since the run; a publishable re-score " "refuses"
                )
        if man.get("scorer_version") != SCORER_VERSION:
            v.problems.append(
                f"scorer version {SCORER_VERSION} differs from the run's "
                f"{man.get('scorer_version')}"
            )
    return v
