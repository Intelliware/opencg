"""Connector names to classes. `GET /connectors` and source resolution read this."""

from __future__ import annotations

from opencg_ingestion.connectors.base import Connector
from opencg_ingestion.connectors.git import GitConnector

CONNECTORS: dict[str, type[Connector]] = {GitConnector.name: GitConnector}

DEFERRED: dict[str, str] = {
    "confluence": "deferred: ships with add-confluence-connector",
    "custom-api": "deferred: ships with add-custom-api-connector",
    "web": "deferred: ships with add-web-indexer",
}


def connector_class(name: str) -> type[Connector]:
    try:
        return CONNECTORS[name]
    except KeyError:
        raise KeyError(
            f"unknown connector {name!r} (known: {', '.join(sorted(CONNECTORS))})"
        ) from None
