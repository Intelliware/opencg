"""docs/CONNECTORS.md names every public part of the connector interface."""

from __future__ import annotations

import inspect
import re
from pathlib import Path

from opencg_ingestion.connectors.base import Connector
from opencg_ingestion.connectors.registry import CONNECTORS
from opencg_ingestion.connectors.testing import check_connector_contract

GUIDE = Path(__file__).resolve().parents[3] / "docs" / "CONNECTORS.md"
# The lifecycle helper is the framework's, not something a connector's author designs.
SKIPPED = {"close"}


def _public_methods() -> set[str]:
    names = set()
    for name, member in vars(Connector).items():
        if name.startswith("_") or name in SKIPPED:
            continue
        func = member.__func__ if isinstance(member, classmethod | staticmethod) else member
        if inspect.isfunction(func):
            names.add(name)
    return names


def test_guide_names_every_connector_method_and_entry_point():
    text = GUIDE.read_text()
    required = _public_methods() | {"CONNECTORS", "check_connector_contract"}
    missing = sorted(name for name in required if not re.search(rf"`{name}[`(]", text))
    assert not missing, f"docs/CONNECTORS.md does not name, in backticks: {missing}"


def test_the_method_list_is_read_from_the_class():
    # Guards the guard: the interface's known methods are all in the list.
    assert {"discover", "fetch", "chunk", "metadata", "uri_prefix_for"} <= _public_methods()
    assert CONNECTORS and callable(check_connector_contract)
    assert "close" not in _public_methods()
