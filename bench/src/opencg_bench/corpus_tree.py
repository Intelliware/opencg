"""An unpacked pinned corpus checked file by file (design D11).

The definition lives in demo/scripts/corpus_tree.py, which `make demo-seed` uses to
record `.tree-sha256` after it verifies and unpacks a release; it is imported by path
from this checkout, as leakterms.py is.
"""

from __future__ import annotations

import importlib.util
import sys
from functools import cache
from pathlib import Path

from opencg_bench.settings import DEMO


@cache
def _module():
    spec = importlib.util.spec_from_file_location(
        "bench_corpus_tree", DEMO / "scripts" / "corpus_tree.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def tree_sha256(root: Path) -> str:
    return _module().tree_sha256(root)


def tree_problem(root: Path, recorded: str | None = None) -> str | None:
    """Why the unpacked corpus at `root` can't be trusted, or None: its files must hash to
    the `.tree-sha256` written when it was verified, and to `recorded` (a run's manifest)
    when given."""
    marker = root / _module().TREE
    if not marker.is_file():
        return "it has no record of its unpacked files (.tree-sha256)"
    actual = tree_sha256(root)
    if marker.read_text().strip() != actual:
        return "its files have changed since it was verified"
    if recorded is not None and recorded != actual:
        return "its files differ from the ones the run used"
    return None
