"""Which declared document links a caller may see (add-document-links, design D6).

A resolved link (`storage.document_links.load_document_links`) is visible only
when the caller is entitled to both documents, in the request's one entitlement
decision. Hidden and unresolved links are simply absent: nothing counts, flags
or stands in for them.

`entitled` is a predicate on entity IDs: `GraphView.entity_entitled` in a graph
route, or `entitlement.allowed.__contains__` for a `policy.Entitlement`, which
is how `add-graph-enriched-retrieval` can filter link endpoints it added to
retrieval's own single decision.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any


def visible_links(
    links: Iterable[Mapping[str, Any]], entitled: Callable[[str], bool]
) -> list[Mapping[str, Any]]:
    """The links whose declaring (`from_entity_id`) and target (`to_entity_id`)
    documents are both entitled, in their given order."""
    return [
        link
        for link in links
        if link.get("from_entity_id")
        and link.get("to_entity_id")
        and entitled(str(link["from_entity_id"]))
        and entitled(str(link["to_entity_id"]))
    ]
