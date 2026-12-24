#!/usr/bin/env python3
"""Check that a change to the admin UI also updates the admin UI guide.

Run by `make check-ui-guide BASE=<ref>` and by the CI `static` job on pull requests.
Prints the problem and the fix, and exits 1 on failure.

Rules (openspec/changes/add-admin-ui-guide, design D3):
- UI files are `services/admin-ui/src/app/**` and `services/admin-ui/src/components/**`,
  except `src/app/api/**` route handlers, `*.test.*`, `*.stories.*` and `__tests__/`;
- if the branch changes any, it must also change `docs/ADMIN_UI.md` or a file under
  `docs/images/admin-ui/` (diff against the merge base with BASE);
- a branch commit with the trailer `UI-guide: unchanged (<reason>)` waives the UI files
  changed by the branch's own non-merge commits up to and including the most recent
  such commit; later UI changes need a guide update or a new waiver. The reason is
  required. Commits brought in by merging the base never count.

Usage: python scripts/check-ui-guide.py --base <ref> [--repo DIR]
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

UI_PREFIXES = ("services/admin-ui/src/app/", "services/admin-ui/src/components/")
API_PREFIX = "services/admin-ui/src/app/api/"
GUIDE = "docs/ADMIN_UI.md"
IMAGES = "docs/images/admin-ui/"
WAIVER_RE = re.compile(r"^UI-guide:\s*unchanged\b(.*)$", re.IGNORECASE | re.MULTILINE)
REASON_RE = re.compile(r"^\s*\((.*\S.*)\)\s*$")
MARK = "\x1e"  # record separator between commits in `git log` output


def git(repo: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=False
    )
    if out.returncode != 0:
        sys.exit(f"✗ git {' '.join(args)} failed: {out.stderr.strip()}")
    return out.stdout


def is_ui_file(path: str) -> bool:
    if not path.startswith(UI_PREFIXES) or path.startswith(API_PREFIX):
        return False
    name = path.rsplit("/", 1)[-1]
    if "/__tests__/" in path or re.search(r"\.(test|stories)\.", name):
        return False
    return True


def waiver_reason(message: str) -> str | None:
    """None: no waiver trailer. '': a trailer with no reason. Else the reason."""
    m = WAIVER_RE.search(message)
    if not m:
        return None
    r = REASON_RE.match(m.group(1))
    return r.group(1).strip() if r else ""


def check(repo: Path, base: str) -> tuple[list[str], list[str]]:
    """Return (problems, notes)."""
    merge_base = git(repo, "merge-base", base, "HEAD").strip()
    changed = git(repo, "diff", "--name-only", f"{merge_base}", "HEAD").splitlines()
    ui = [f for f in changed if is_ui_file(f)]
    if not ui:
        return [], []
    if any(f == GUIDE or f.startswith(IMAGES) for f in changed):
        return [], []

    # Branch's own commits, newest first, with the files each changed.
    log = git(
        repo,
        "log",
        "--no-merges",
        f"--format={MARK}%H%n%B%n{MARK}",
        "--name-only",
        "HEAD",
        "--not",
        base,
    )
    commits: list[tuple[str, str, list[str]]] = []  # (sha, message, files)
    # Parse: records are `MARK sha\nbody\nMARK\nfiles...`
    parts = log.split(MARK)
    i = 1
    while i + 1 < len(parts):
        head, files = parts[i], parts[i + 1]
        sha, _, body = head.partition("\n")
        commits.append((sha.strip(), body, [f for f in files.splitlines() if f.strip()]))
        i += 2

    waiver_idx = None
    reason = ""
    empty = False
    for idx, (_, msg, _) in enumerate(commits):  # newest first
        r = waiver_reason(msg)
        if r is None:
            continue
        if r == "":
            empty = True
            continue
        waiver_idx, reason = idx, r
        break

    problems: list[str] = []
    notes: list[str] = []
    if waiver_idx is None:
        uncovered = ui
    else:
        # Commits older than the waiver commit (and itself) are waived; newer ones are not.
        later = {f for _, _, files in commits[:waiver_idx] for f in files if is_ui_file(f)}
        uncovered = sorted(later & set(ui))
        notes.append(f"UI-guide waiver: {reason}")
    if uncovered:
        listing = "\n".join(f"  {f}" for f in uncovered)
        hint = ""
        if empty:
            hint = "\nA `UI-guide: unchanged` trailer needs a reason in brackets: (<reason>)."
        problems.append(
            "admin UI files changed without a guide update:\n"
            f"{listing}\n"
            f"Fix: update {GUIDE} and run `make screenshots`, or add the commit trailer "
            f"`UI-guide: unchanged (<reason>)` for a change with nothing visible.{hint}"
        )
    return problems, notes


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", required=True, help="the pull request's base ref")
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent))
    args = ap.parse_args(argv[1:])
    problems, notes = check(Path(args.repo), args.base)
    for n in notes:
        print(f"• {n}")
    for p in problems:
        print(f"✗ {p}")
    if problems:
        return 1
    print("✓ admin UI guide is in step with the admin UI changes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
