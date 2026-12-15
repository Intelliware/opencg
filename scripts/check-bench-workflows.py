#!/usr/bin/env python3
"""Fail if any CI workflow runs the benchmark, the bulk corpus or a public set
(add-benchmark-harness D14, add-public-benchmarks D11).

Pull-request CI must never call an answering model, download the corpus or a public
set, or check them. This flags a workflow that runs `make bench`, `bench-report`,
`bench-public` or `bench-public-report`, `demo-corpus-smoke`, the harness module,
`demo/scripts/public_sets.py`, or `demo-seed` with `CORPUS=`, `CORPUS_DIR=` or
`PUBLIC_SET=`, or that sets one of those for later commands (an `env:` block,
`export`, or `$GITHUB_ENV`). `make demo-smoke` (the pack check) is allowed.

Usage: check-bench-workflows.py [WORKFLOW_DIR]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PATTERNS = [
    (re.compile(r"\bmake\b[^\n]*(?<![\w-])bench(?![\w-])"), "runs `make bench`"),
    (re.compile(r"\bbench-report\b"), "runs `bench-report`"),
    (re.compile(r"\bbench-public\b"), "runs a public benchmark set"),
    (re.compile(r"\bpublic_sets\.py\b"), "prepares a public benchmark set"),
    (re.compile(r"\bdemo-corpus-smoke\b"), "runs `demo-corpus-smoke`"),
    (re.compile(r"\bopencg_bench\b"), "runs the benchmark harness"),
    (
        re.compile(r"\bdemo-seed\b[^\n]*\b(?:CORPUS(?:_DIR)?|PUBLIC_SET)="),
        "seeds the bulk corpus or a public set",
    ),
    (
        re.compile(r"\b(?:CORPUS(?:_DIR)?|PUBLIC_SET)=[^\n]*\bdemo-seed\b"),
        "seeds the bulk corpus or a public set",
    ),
    # set for a whole workflow, job or step, a plain `make demo-seed` seeds the corpus
    (
        re.compile(
            r"""^\s*["']?(?:CORPUS(?:_DIR)?|PUBLIC_SET)["']?[ \t]*:[ \t]*(?![ \t]|$|#|""[ \t]*$|''[ \t]*$)"""
        ),
        "sets CORPUS or PUBLIC_SET in an env block",
    ),
    (re.compile(r"\bexport\s+(?:CORPUS(?:_DIR)?|PUBLIC_SET)="), "exports CORPUS or PUBLIC_SET"),
    (
        re.compile(r"\b(?:CORPUS(?:_DIR)?|PUBLIC_SET)=[^\n]*\bGITHUB_ENV\b"),
        "sets CORPUS or PUBLIC_SET for later steps",
    ),
]


def logical_lines(text: str) -> list[tuple[int, str]]:
    """Lines with shell continuations (`\\` at the end) joined; keeps the first line number."""
    out: list[tuple[int, str]] = []
    buf, start = "", 0
    for n, line in enumerate(text.splitlines(), 1):
        if not buf:
            start = n
        if line.rstrip().endswith("\\"):
            buf += line.rstrip()[:-1] + " "
            continue
        out.append((start, buf + line))
        buf = ""
    if buf:
        out.append((start, buf))
    return out


def problems(path: Path) -> list[str]:
    found = []
    for n, line in logical_lines(path.read_text()):
        if line.lstrip().startswith("#"):
            continue
        for rx, why in PATTERNS:
            if rx.search(line):
                found.append(f"{path.name}:{n}: {why}")
                break
    return found


def main(argv: list[str]) -> int:
    wf_dir = Path(argv[1]) if len(argv) > 1 else ROOT / ".github" / "workflows"
    files = sorted([*wf_dir.glob("*.yml"), *wf_dir.glob("*.yaml")])
    found = [p for f in files for p in problems(f)]
    if found:
        print(
            "✗ CI must never run the benchmark, the bulk corpus or a public set:", file=sys.stderr
        )
        for p in found:
            print(f"  {p}", file=sys.stderr)
        return 1
    print(f"✓ {len(files)} workflow(s) never run the benchmark, the bulk corpus or a public set")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
