"""Connector names to classes. `GET /connectors` and source resolution read this."""

from __future__ import annotations

from opencg_ingestion.connectors.base import Connector
from opencg_ingestion.connectors.custom_api import CustomApiConnector
from opencg_ingestion.connectors.git import GitConnector
from opencg_ingestion.connectors.web import WebConnector

# git first: GET /connectors lists connectors in this order.
CONNECTORS: dict[str, type[Connector]] = {
    GitConnector.name: GitConnector,
    CustomApiConnector.name: CustomApiConnector,
    WebConnector.name: WebConnector,
}

DEFERRED: dict[str, str] = {
    "confluence": "deferred: ships with add-confluence-connector",
}


def connector_class(name: str) -> type[Connector]:
    try:
        return CONNECTORS[name]
    except KeyError:
        raise KeyError(
            f"unknown connector {name!r} (known: {', '.join(sorted(CONNECTORS))})"
        ) from None
