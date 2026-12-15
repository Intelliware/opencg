"""Community read routes (add-graph-communities, design D5 and D6).

Both routes make exactly one `graph.communities` entitlement decision, even
when communities are disabled or no run exists, so a hidden or missing concept
gives the same `404` and an OPA failure the generic `503` in every case.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from opencg_shared import CommunityListResponse, ConceptCommunityResponse

from opencg_pipeline import security
from opencg_pipeline.graph import communities
from opencg_pipeline.graph.entitlement import entitle_graph

router = APIRouter(prefix="/graph", tags=["graph"])


@router.get("/communities", response_model=CommunityListResponse)
async def list_communities(
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> CommunityListResponse:
    run = await communities.current_run(request)
    window: list[str] = []
    if run is not None:
        window = await request.app.state.graph.community_window(
            tenant=security.tenant_of(request),
            run_id=str(run["run_id"]),
            limit=request.app.state.cfg.graph.communities.list_scan_communities,
        )
    stored = await communities.load(request, run, window)
    view = await entitle_graph(
        request, tool="graph.communities", **communities.decision_inputs(stored)
    )
    if run is None:
        return CommunityListResponse(items=[], has_more=False, run=None)
    views = [vc for vcs in communities.build_views(view, stored).values() for vc in vcs]
    # Visible size only, ties by view ID: stored size never orders the list.
    views.sort(key=lambda vc: (-vc.size, vc.id))
    return CommunityListResponse.model_validate(
        {
            "items": [vc.item() for vc in views[offset : offset + limit]],
            "has_more": len(views) > offset + limit,
            "run": {"finished_at": run["finished_at"]},
        }
    )


@router.get("/concepts/{concept_id}/community", response_model=ConceptCommunityResponse)
async def concept_community(request: Request, concept_id: str) -> ConceptCommunityResponse:
    run = await communities.current_run(request)
    stored_id = (await communities.communities_of(request, run, [concept_id])).get(concept_id)
    stored = await communities.load(request, run, [stored_id] if stored_id else [])
    inputs = communities.decision_inputs(stored)
    inputs["concept_ids"] = [concept_id, *inputs["concept_ids"]]
    view = await entitle_graph(request, tool="graph.communities", **inputs)
    if not view.concept_visible(concept_id):
        # Byte for byte what GET /graph/concepts/{id} gives for a missing concept.
        raise HTTPException(status_code=404, detail="concept not found")
    found = communities.by_concept(communities.build_views(view, stored)).get(concept_id)
    if found is None:
        return ConceptCommunityResponse(community=None)
    nodes = [{**node, "community_id": found.id} for node in found.nodes]
    return ConceptCommunityResponse.model_validate(
        {"community": {**found.item(), "nodes": nodes, "edges": found.edges}}
    )
