"""GHSA-pcc4-rvhr-2pr8: ingesting a repository can't read a host file through a
Fortran `#include` (upgrade-graphifyy, design D11).

The fixture repository and the canary it tries to include are both created
under `tmp_path`; see `advisory_fixture.py`. Before the upgrade, graphifyy
0.8.38 stored the canary as a concept label in both tests.
"""

from __future__ import annotations

import pytest
from advisory_fixture import build, cpp_on_path, gnu_cpp, run


def test_include_is_not_followed_with_a_resolving_cpp(tmp_path):
    fixture = build(tmp_path)
    with cpp_on_path(fixture):
        outcome = run(fixture)
    assert outcome.problems(fixture, stand_in=True) == []


@pytest.mark.skipif(gnu_cpp() is None, reason="needs GNU cpp on PATH")
def test_include_is_not_followed_with_gnu_cpp(tmp_path):
    fixture = build(tmp_path)
    with cpp_on_path(fixture, real_cpp=gnu_cpp()):
        outcome = run(fixture)
    assert outcome.problems(fixture, stand_in=False) == []
