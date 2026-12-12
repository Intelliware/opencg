"""Shared fixtures. Every test runs offline: no stack, no keys, no model calls."""

from __future__ import annotations

import socket

import pytest
from publicfixtures import prepared  # noqa: F401  (the prepared public sets, add-public-benchmarks)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail loudly if any test opens a real network connection."""

    def guard(*_a, **_k):
        raise RuntimeError("tests must not open network connections")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket, "create_connection", guard)
