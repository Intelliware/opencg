"""The sandbox's entitled lookup of concepts linked to the fragments in its context (D15).

One store call per tool call, then the same `entitle_graph` decision the `/graph`
routes make: a concept or edge whose only evidence the caller can't read is dropped
before anything is counted or capped.
"""

from __future__ import annotations

from fastapi import Request

from opencg_pipeline import security
from opencg_pipeline.graph.entitlement import entitle_graph
from opencg_pipeline.sandbox.graph_context import Linked, LinkedConcept, LinkedEdge

# Candidates fetched before entitlement and the event's caps, so hidden ones can't
# crowd out visible ones.
SCAN_CONCEPTS = 200
SCAN_EDGES = 1000


async def linked_graph(
    request: Request, entity_ids: list[str], known_concept_ids: list[str]
) -> Linked:
    concepts, edges = await request.app.state.graph.concepts_by_evidence(
        tenant=security.tenant_of(request),
        entity_ids=entity_ids,
        known_concept_ids=known_concept_ids,
        concept_limit=SCAN_CONCEPTS,
        edge_limit=SCAN_EDGES,
    )
    if not concepts:
        return Linked()
    view = await entitle_graph(
        request,
        tool="graph.concepts",
        concept_ids=[c["concept_id"] for c in concepts],
        edges=edges,
    )
    visible: list[LinkedConcept] = []
    for row in concepts:
        projected = view.project_concept(row)
        if projected is not None:
            visible.append(
                LinkedConcept(
                    concept_id=str(row["concept_id"]),
                    name=projected["name"],
                    kind=projected.get("symbol_kind"),
                    entity_ids=[str(e) for e in row["evidence_entity_ids"]],
                )
            )
    shown = []
    for row in edges:
        projected = view.project_edge(row)
        if projected is not None:
            shown.append(
                LinkedEdge(
                    edge_id=str(projected["edge_id"]),
                    source=str(projected["from_concept_id"]),
                    target=str(projected["to_concept_id"]),
                    type=str(projected["type"]),
                )
            )
    return Linked(concepts=visible, edges=shown)
