"""GHSA-pcc4-rvhr-2pr8: ingesting a repository can't read a host file through a
Fortran `#include` (upgrade-graphifyy, design D11, D12).

The fixture repository and the canary it tries to include are both created
under `tmp_path`; see `advisory_fixture.py`. Before the upgrade, graphifyy
0.8.38 stored the canary as a concept label in both tests. Now `cpp` never
runs on repository content, and each test first shows that the same `cpp`,
run directly, would inline the canary.
"""

from __future__ import annotations

import importlib

import pytest
from advisory_fixture import EXPECTED_SUBROUTINES, build, cpp_on_path, gnu_cpp, potent, run


def test_include_is_not_followed_with_a_resolving_cpp(tmp_path):
    fixture = build(tmp_path)
    assert len(potent(fixture)) == len(EXPECTED_SUBROUTINES)
    with cpp_on_path(fixture):
        outcome = run(fixture)
    assert outcome.problems(fixture, stand_in=True) == []


@pytest.mark.skipif(gnu_cpp() is None, reason="needs GNU cpp on PATH")
def test_include_is_not_followed_with_gnu_cpp(tmp_path):
    fixture = build(tmp_path)
    assert len(potent(fixture, real_cpp=gnu_cpp())) == len(EXPECTED_SUBROUTINES)
    with cpp_on_path(fixture, real_cpp=gnu_cpp()):
        outcome = run(fixture)
    assert outcome.problems(fixture, stand_in=False) == []


@pytest.mark.parametrize("hook", ["_cpp_preprocess", "_strip_include_directives"])
def test_adapter_refuses_to_load_without_the_preprocessing_hook(monkeypatch, hook):
    import graphify.extractors.fortran as gfortran
    from opencg_ingestion import graphifyy_adapter

    monkeypatch.delattr(gfortran, hook)
    try:
        with pytest.raises(ImportError, match="preprocessing hook"):
            importlib.reload(graphifyy_adapter)
    finally:
        monkeypatch.undo()
        importlib.reload(graphifyy_adapter)
