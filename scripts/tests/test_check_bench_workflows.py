"""Unit tests for scripts/check-bench-workflows.py (run by `make test-scripts`)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location(
        "check_bench_workflows", SCRIPTS / "check-bench-workflows.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cbw = _load()


def run_on(tmp_path: Path, body: str) -> int:
    (tmp_path / "ci.yml").write_text(body)
    return cbw.main(["x", str(tmp_path)])


@pytest.mark.parametrize(
    "line",
    [
        "      - run: make bench ARMS=A3",
        "      - run: make bench-report RUN=x",
        "      - run: make demo-corpus-smoke",
        "      - run: make demo-seed CORPUS=juniper-bay",
        "      - run: CORPUS_DIR=../c make demo-seed",
        "      - run: uv run --project bench python -m opencg_bench run",
        "      - run: |\n          make demo-seed \\\n            CORPUS=juniper-bay@1.1.0",
    ],
)
def test_flags_benchmark_and_corpus(tmp_path: Path, line: str) -> None:
    assert run_on(tmp_path, f"jobs:\n  stack:\n    steps:\n{line}\n") == 1


@pytest.mark.parametrize(
    "line",
    [
        "      - run: make demo-smoke",
        "      - run: make demo-seed PACK=all",
        "      - run: make test-bench",
        "      - run: make check-bench-workflows",
        "      # - run: make bench   (a comment)",
    ],
)
def test_allows_pack_checks_and_offline_tests(tmp_path: Path, line: str) -> None:
    assert run_on(tmp_path, f"jobs:\n  static:\n    steps:\n{line}\n") == 0


def test_repository_workflows_pass() -> None:
    assert cbw.main(["x"]) == 0
