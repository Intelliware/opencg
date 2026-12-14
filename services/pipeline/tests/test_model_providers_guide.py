"""docs/MODEL_PROVIDERS.md names every public part of the provider interface."""

from __future__ import annotations

import inspect
import re
from pathlib import Path

from opencg_pipeline.providers import ChatProvider, EmbeddingProvider, Reranker
from opencg_pipeline.registry import CLIENTS
from opencg_shared.config import ADAPTER_CAPABILITIES

GUIDE = Path(__file__).resolve().parents[3] / "docs" / "MODEL_PROVIDERS.md"
PROTOCOLS = (EmbeddingProvider, ChatProvider, Reranker)


def _members(protocol: type) -> set[str]:
    """Public methods and properties the protocol declares itself."""
    return {
        name
        for name, member in vars(protocol).items()
        if not name.startswith("_") and (inspect.isfunction(member) or isinstance(member, property))
    }


def test_guide_names_every_protocol_member_registry_and_adapter():
    text = GUIDE.read_text()
    required = {"CLIENTS", "ADAPTER_CAPABILITIES", *ADAPTER_CAPABILITIES}
    for protocol in PROTOCOLS:
        required |= _members(protocol) | {protocol.__name__}
    missing = sorted(name for name in required if not re.search(rf"`{re.escape(name)}[`(]", text))
    assert not missing, f"docs/MODEL_PROVIDERS.md does not name, in backticks: {missing}"


def test_the_member_list_is_read_from_the_protocols():
    # Guards the guard: the known members are all collected, and the table is non-empty.
    assert {"model", "provider", "embed", "chat", "rerank", "close"} <= set().union(
        *(_members(p) for p in PROTOCOLS)
    )
    assert CLIENTS
