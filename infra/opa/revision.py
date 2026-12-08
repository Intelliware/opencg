#!/usr/bin/env python3
"""Compute, check or write the OPA policy revisions (design D7).

The revision is the SHA-256 of everything that decides an outcome:

* every ``policies/*.rego`` file except ``*_test.rego`` (tests don't change a
  decision), byte for byte;
* every ``data/*.json`` file, parsed and re-serialised canonically (sorted
  keys, compact separators), with ``meta.revision`` removed from
  ``data/opencg.json`` so the file can carry its own revision.

Each file contributes ``<relative path> NUL <content> NUL`` in path order.

The demo overlay (``demo/*.json``, loaded only by the demo stack) has its own
revision, ``demo.meta.revision`` in ``demo/opencg-demo.json``: the same hash
over the policies, ``data/`` and ``demo/``. A demo stack's decisions echo it.

    revision.py            print the computed revisions
    revision.py --check    exit 1 if either recorded revision is stale
    revision.py --write    store the computed revisions
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_FILE = ROOT / "data" / "opencg.json"
DEMO_FILE = ROOT / "demo" / "opencg-demo.json"


def _without_revision(doc: dict, *path: str) -> dict:
    """A copy of ``doc`` with the ``revision`` under ``path`` removed."""
    if not path:
        return {k: v for k, v in doc.items() if k != "revision"}
    head, *rest = path
    return {**doc, head: _without_revision(dict(doc.get(head, {})), *rest)}


def _canonical_json(path: Path) -> bytes:
    doc = json.loads(path.read_text(encoding="utf-8"))
    if path == DATA_FILE:
        doc = _without_revision(doc, "meta")
    elif path == DEMO_FILE:
        doc = _without_revision(doc, "demo", "meta")
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()


def _digest(files: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda p: p.relative_to(ROOT).as_posix()):
        content = _canonical_json(path) if path.suffix == ".json" else path.read_bytes()
        digest.update(path.relative_to(ROOT).as_posix().encode() + b"\0" + content + b"\0")
    return digest.hexdigest()


def _base_files() -> list[Path]:
    files = [p for p in (ROOT / "policies").glob("*.rego") if not p.name.endswith("_test.rego")]
    return files + list((ROOT / "data").glob("*.json"))


def compute() -> str:
    return _digest(_base_files())


def compute_demo() -> str:
    return _digest(_base_files() + list((ROOT / "demo").glob("*.json")))


def recorded() -> str | None:
    return json.loads(DATA_FILE.read_text(encoding="utf-8")).get("meta", {}).get("revision")


def recorded_demo() -> str | None:
    doc = json.loads(DEMO_FILE.read_text(encoding="utf-8"))
    return doc.get("demo", {}).get("meta", {}).get("revision")


def write(revision: str, path: Path = DATA_FILE) -> None:
    text = path.read_text(encoding="utf-8")
    new, n = re.subn(r'("revision"\s*:\s*)"[^"]*"', rf'\g<1>"{revision}"', text, count=1)
    if n != 1:
        sys.exit(f"{path}: no revision field to update")
    path.write_text(new, encoding="utf-8")


def main(argv: list[str]) -> int:
    expected, expected_demo = compute(), compute_demo()
    if argv == ["--check"]:
        stale = [
            f"{path.relative_to(ROOT.parent.parent)} revision is stale: recorded {actual!r}, "
            f"expected {want!r}."
            for path, actual, want in (
                (DATA_FILE, recorded(), expected),
                (DEMO_FILE, recorded_demo(), expected_demo),
            )
            if actual != want
        ]
        if stale:
            print("\n".join(stale) + " Run `make opa-revision`.", file=sys.stderr)
            return 1
        print(f"OPA policy revision {expected} (demo overlay {expected_demo}) is current")
        return 0
    if argv == ["--write"]:
        write(expected)
        write(expected_demo, DEMO_FILE)
        print(f"OPA policy revision set to {expected} (demo overlay {expected_demo})")
        return 0
    if not argv:
        print(expected)
        print(expected_demo)
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
