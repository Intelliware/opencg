"""The hash of an unpacked corpus: every file's path and contents.

`make demo-seed` checks a pinned release's archive against demo/corpora.json, unpacks
it and records this hash in `.tree-sha256`, so a later edit to an extracted file is
caught. The benchmark imports this module by path, so the definition is the same.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

VERIFIED = ".verified-sha256"  # the archive's checksum, as pinned
TREE = ".tree-sha256"  # this module's hash of the unpacked files
MARKERS = {VERIFIED, TREE}


def tree_sha256(root: Path) -> str:
    """SHA-256 over each file's relative path and SHA-256, in path order, markers aside."""
    files = sorted(
        (p.relative_to(root).as_posix(), p)
        for p in root.rglob("*")
        if p.is_file() and p.name not in MARKERS
    )
    h = hashlib.sha256()
    for rel, path in files:
        h.update(rel.encode("utf-8") + b"\0")
        h.update(hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()
