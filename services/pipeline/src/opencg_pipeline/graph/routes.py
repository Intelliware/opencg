"""Knowledge graph read and administration HTTP routes.

Every route that returns a concept or an edge filters and projects it for the
caller through `graph/entitlement.py` (add-graph-entitlement): a hidden item
gets exactly the response a missing one gets, reads and writes alike, and a
write refused because of a hidden item records an `access_audit_log` deny row
per hidden id.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterable
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from opencg_shared import (
    Concept,
    ConceptDetail,
    ConceptListItem,
    RelationshipEdge,
    TraverseResponse,
    extract_context,
    stage_span,
)
from opencg_shared.authz import AdminDecision, access_audit_row
from opencg_shared.metrics import observe_stage
from pydantic import BaseModel, Field

from opencg_pipeline import security
from opencg_pipeline.graph import communities
from opencg_pipeline.graph.entitlement import GraphView, entitle_graph
from opencg_pipeline.storage.graph import reachable_ids

router = APIRouter(prefix="/graph", tags=["graph"])

_VALID_STATES = {"candidate", "confirmed", "tombstoned"}


class ReasonBody(BaseModel):
    reason: str | None = None


class ConceptPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    description: str | None = None
    aliases: list[str] | None = None
    # An explicit null clears the concept's kind (add-domain-ontology).
    kind_id: str | None = None
    reason: str | None = None


class EdgePatch(BaseModel):
    type: str | None = None
    from_concept_id: str | None = None
    to_concept_id: str | None = None
    reason: str | None = None


class VocabCreate(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""
    inverse: str | None = None
    directed: bool = True


class VocabPatch(BaseModel):
    description: str | None = None
    inverse: str | None = None
    directed: bool | None = None


class ConceptMerge(BaseModel):
    into_id: str
    from_ids: list[str] = Field(min_length=1)
    reason: str | None = None


def _csv(value: str | None) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


@router.get("/vocab")
async def list_vocabulary(request: Request) -> dict:
    return {"items": await request.app.state.graph.list_vocabulary()}


def _text_ids(row: dict[str, Any]) -> dict[str, Any]:
    return {k: str(v) if isinstance(v, uuid.UUID) else v for k, v in row.items()}


def _matches(search: str | None, row: dict[str, Any]) -> bool:
    if not search:
        return True
    needle = search.lower()
    return needle in row["name"].lower() or any(needle in a.lower() for a in row["aliases"])


def _scan_limit(request: Request) -> int:
    return request.app.state.cfg.graph.list_scan_limit


def _page(visible: list, limit: int, offset: int) -> dict:
    return {
        "items": visible[offset : offset + limit],
        "total": len(visible),
        "has_more": len(visible) > offset + limit,
        "limit": limit,
        "offset": offset,
    }


@router.get("/concepts")
async def list_concepts(
    request: Request,
    state: str = "confirmed,candidate",
    search: str | None = None,
    include_tombstoned: bool = False,
    kind_id: str | None = None,
    unkinded: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    states = _csv(state)
    if any(item not in _VALID_STATES for item in states):
        raise HTTPException(status_code=400, detail="invalid concept state")
    rows = await request.app.state.graph.list_concepts(
        tenant=security.tenant_of(request),
        states=states,
        search=search,
        include_tombstoned=include_tombstoned,
        scan_limit=_scan_limit(request),
    )
    view = await entitle_graph(
        request, tool="graph.concepts", concept_ids=[r["concept_id"] for r in rows]
    )
    visible = []
    for row in rows:
        projected = view.project_concept(row)
        if projected is None or not _matches(search, projected):
            continue
        # Filtered on the kind this caller sees, so a hidden assignment is unkinded.
        if kind_id is not None and projected.get("kind_id") != kind_id:
            continue
        if unkinded and projected.get("kind_id") is not None:
            continue
        visible.append(ConceptListItem.model_validate(projected))
    return _page(visible, limit, offset)


@router.get("/concepts/{concept_id}", response_model=ConceptDetail)
async def get_concept(request: Request, concept_id: str) -> ConceptDetail:
    row = await request.app.state.graph.get_concept(
        tenant=security.tenant_of(request),
        concept_id=concept_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="concept not found")
    neighbours = [*row["neighbours_confirmed"], *row["neighbours_candidate"]]
    # The concept's one stored community joins this decision (add-graph-communities
    # D5): only the requested concept chooses it, from stored rows.
    run = await communities.current_run(request)
    stored_id = (await communities.communities_of(request, run, [concept_id])).get(concept_id)
    stored = await communities.load(request, run, [stored_id] if stored_id else [], summaries=False)
    extra = communities.decision_inputs(stored)
    view = await entitle_graph(
        request,
        tool="graph.concept",
        concept_ids=[concept_id, *extra["concept_ids"]],
        edges=[*(n["edge"] for n in neighbours), *extra["edges"]],
        entity_ids=extra["entity_ids"],
    )
    projected = view.project_concept(row)
    if projected is None:
        raise HTTPException(status_code=404, detail="concept not found")
    projected["sources"] = view.concept_sources(concept_id)
    found = communities.by_concept(communities.build_views(view, stored)).get(concept_id)
    projected["community_id"] = found.id if found else None
    projected["community"] = found.ref() if found else None
    for key in ("neighbours_confirmed", "neighbours_candidate"):
        kept = []
        for neighbour in row[key]:
            edge = view.project_edge(neighbour["edge"])
            peer = view.project_concept(neighbour["peer"])
            if edge is None or peer is None:
                continue
            kept.append(
                {
                    "edge": edge,
                    "peer": peer,
                    "evidence_entity_ids": edge.pop("evidence_entity_ids"),
                    "evidence": view.edge_evidence(neighbour["edge"]),
                }
            )
        projected[key] = kept
    return ConceptDetail.model_validate(projected)


_EDGE_SORTS = {"document", "confidence", "newest", "type"}
_EDGE_INCLUDES = {"facets"}


def _document_key(position: dict[str, Any]) -> tuple:
    """A document's place in the list: by title (untitled last), then id."""
    title = position.get("document_title")
    return (title is None, (title or "").casefold(), str(position["document_id"]))


def _position_key(position: dict[str, Any]) -> tuple:
    chunk = position.get("chunk_index")
    return (*_document_key(position), chunk is None, chunk or 0)


def _first_document(positions: list[dict[str, Any]]) -> dict[str, Any]:
    """The evidence an edge is grouped under: first document by title, then chunk position.

    A visible edge always has entitled evidence, so `positions` is never empty.
    """
    return min(positions, key=_position_key)


def _list_item(view: GraphView, row: dict[str, Any]) -> dict[str, Any] | None:
    """An edge as the caller sees it, named and described, with its evidence."""
    edge = view.project_edge(row)
    if edge is None:
        return None
    ends = {
        side: view.project_concept({"concept_id": row[f"{side}_concept_id"]})
        for side in ("from", "to")
    }
    for side, concept in ends.items():
        # An edge is visible only when both ends are, so both project.
        assert concept is not None
        edge[f"{side}_concept_name"] = concept["name"]
        edge[f"{side}_concept_description"] = concept.get("description")
    edge["evidence"] = view.edge_evidence(row)
    return edge


def _edge_facets(
    items: list[tuple[dict[str, Any], list[dict[str, Any]]]],
    *,
    relationship_type: str | None,
    document_id: str | None,
    extractor_version: str | None,
) -> dict[str, Any]:
    """Counts over the visible window. Each facet applies the other filters, not its own,
    so a filter's list keeps its other values; `grouped` and the confidence range apply all."""

    def keep(item, positions, *, skip: str) -> bool:
        return (
            (skip == "type" or relationship_type is None or item["type"] == relationship_type)
            and (
                skip == "extractor"
                or extractor_version is None
                or item.get("extractor_version") == extractor_version
            )
            and (
                skip == "document"
                or document_id is None
                or any(p["document_id"] == document_id for p in positions)
            )
        )

    types: dict[str, int] = {}
    extractors: dict[str, int] = {}
    documents: dict[str, dict[str, Any]] = {}
    keys: dict[str, tuple] = {}
    confidences: list[float] = []

    def document(position: dict[str, Any]) -> dict[str, Any]:
        doc_id = position["document_id"]
        keys.setdefault(doc_id, _document_key(position))
        return documents.setdefault(
            doc_id,
            {"value": doc_id, "title": position.get("document_title"), "count": 0, "grouped": 0},
        )

    for item, positions in items:
        if keep(item, positions, skip="type"):
            types[item["type"]] = types.get(item["type"], 0) + 1
        if keep(item, positions, skip="extractor") and item.get("extractor_version"):
            version = item["extractor_version"]
            extractors[version] = extractors.get(version, 0) + 1
        if keep(item, positions, skip="document"):
            for position in {p["document_id"]: p for p in positions}.values():
                document(position)["count"] += 1
        if keep(item, positions, skip=""):
            document(_first_document(positions))["grouped"] += 1
            confidences.append(float(item["confidence"]))
    return {
        "types": [{"value": k, "count": v} for k, v in sorted(types.items())],
        "documents": sorted(documents.values(), key=lambda d: keys[d["value"]]),
        "extractors": [{"value": k, "count": v} for k, v in sorted(extractors.items())],
        "confidence_min": min(confidences) if confidences else None,
        "confidence_max": max(confidences) if confidences else None,
    }


@router.get("/edges")
async def list_edges(
    request: Request,
    state: str | None = None,
    type: str | None = None,
    document_id: str | None = None,
    extractor_version: str | None = None,
    sort: str | None = None,
    include: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    if state is not None and state not in _VALID_STATES:
        raise HTTPException(status_code=400, detail="invalid edge state")
    if sort is not None and sort not in _EDGE_SORTS:
        raise HTTPException(status_code=400, detail="invalid edge sort")
    includes = set(_csv(include))
    if not includes <= _EDGE_INCLUDES:
        raise HTTPException(status_code=400, detail="invalid include")
    with_facets = "facets" in includes
    # Facets count the other values of each filter, so the window isn't narrowed by them.
    rows = await request.app.state.graph.list_edges(
        tenant=security.tenant_of(request),
        state=state,
        relationship_type=None if with_facets else type,
        document_id=None if with_facets else document_id,
        newest_first=sort == "newest",
        scan_limit=_scan_limit(request),
    )
    view = await entitle_graph(request, tool="graph.edges", edges=rows)
    window: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for row in rows:
        item = _list_item(view, row)
        if item is not None:
            window.append((item, view.evidence_positions(row)))
    matching = [
        (item, positions)
        for item, positions in window
        if (type is None or item["type"] == type)
        and (extractor_version is None or item.get("extractor_version") == extractor_version)
        and (document_id is None or any(p["document_id"] == document_id for p in positions))
    ]
    # Order by what the caller sees, not by confidence from withheld evidence.
    if sort == "document":
        matching.sort(
            key=lambda pair: (
                *_position_key(_first_document(pair[1])),
                -pair[0]["confidence"],
            )
        )
    elif sort == "type":
        matching.sort(key=lambda pair: (pair[0]["type"], -pair[0]["confidence"]))
    elif sort != "newest":
        matching.sort(key=lambda pair: pair[0]["confidence"], reverse=True)
    body = _page([item for item, _ in matching], limit, offset)
    if with_facets:
        body["facets"] = _edge_facets(
            window,
            relationship_type=type,
            document_id=document_id,
            extractor_version=extractor_version,
        )
    return body


@router.get("/traverse", response_model=TraverseResponse)
async def traverse(
    request: Request,
    concept_id: str,
    types: str | None = None,
    depth: int = Query(default=2, ge=1, le=4),
    limit: int = Query(default=50, ge=1, le=200),
    include_candidates: bool = False,
) -> TraverseResponse:
    # The MCP server sends W3C traceparent plus x-correlation-id (no body here).
    tracer = getattr(request.app.state, "tracer", None)
    t0 = time.perf_counter()
    try:
        if tracer is None:
            result = await _run_traverse(
                request, concept_id, types, depth, limit, include_candidates
            )
        else:
            with stage_span(
                tracer,
                "pipeline.graph_traverse",
                request.headers.get("x-correlation-id"),
                context=extract_context(request.headers),
                concept_id=concept_id,
                depth=depth,
            ):
                result = await _run_traverse(
                    request, concept_id, types, depth, limit, include_candidates
                )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "concept_not_found", "concept_id": concept_id},
        )
    observe_stage("graph_traverse", time.perf_counter() - t0)
    return TraverseResponse.model_validate(result)


async def _run_traverse(request, concept_id, types, depth, limit, include_candidates):
    candidates = await request.app.state.graph.traverse(
        tenant=security.tenant_of(request),
        concept_id=concept_id,
        types=_csv(types) or None,
        depth=depth,
        limit=limit,
        include_candidates=include_candidates,
    )
    if candidates is None:
        return None
    view = await entitle_graph(
        request,
        tool="graph.traverse",
        concept_ids=[n["concept_id"] for n in candidates["nodes"]],
        edges=candidates["edges"],
    )
    if not view.concept_visible(concept_id):
        return None
    nodes = {
        str(n["concept_id"]): projected
        for n in candidates["nodes"]
        if (projected := view.project_concept(n)) is not None
    }
    edges = [e for e in (view.project_edge(row) for row in candidates["edges"]) if e is not None]
    # Reachability over visible concepts and edges only: a hidden concept never
    # joins two visible ones.
    reachable = reachable_ids(concept_id=concept_id, edges=edges, depth=depth, limit=limit)
    reachable_set = set(reachable)
    returned = [nodes[node_id] for node_id in reachable]
    refs = await _traverse_communities(request, returned)
    return {
        "nodes": returned,
        "edges": [
            edge
            for edge in edges
            if edge["from_concept_id"] in reachable_set and edge["to_concept_id"] in reachable_set
        ],
        "communities": refs,
    }


async def _traverse_communities(request: Request, returned: list[dict[str, Any]]) -> list[dict]:
    """Traversal's second, bounded `graph.communities` decision (add-graph-communities D5, D11).

    Runs only after #25's decision and `reachable_ids`, so only returned
    (visible) nodes choose which stored communities load: at most
    `traverse_community_cap`, by how many returned nodes each holds, ties by
    stored ID. Sets each node's `community_id` and returns the referenced
    view communities.
    """
    for node in returned:
        node["community_id"] = None
    run = await communities.current_run(request)
    if run is None or not returned:
        return []
    ids = [str(n["concept_id"]) for n in returned]
    of = await communities.communities_of(request, run, ids)
    counts: dict[str, int] = {}
    for node_id in ids:
        if node_id in of:
            counts[of[node_id]] = counts.get(of[node_id], 0) + 1
    if not counts:
        return []
    cap = request.app.state.cfg.graph.communities.traverse_community_cap
    picked = sorted(counts, key=lambda c: (-counts[c], c))[:cap]
    stored = await communities.load(request, run, picked, summaries=False)
    view = await entitle_graph(
        request, tool="graph.communities", **communities.decision_inputs(stored)
    )
    index = communities.by_concept(communities.build_views(view, stored))
    refs: dict[str, dict] = {}
    for node in returned:
        found = index.get(str(node["concept_id"]))
        if found is not None:
            node["community_id"] = found.id
            refs.setdefault(found.id, found.ref())
    return list(refs.values())


# --- Writes ------------------------------------------------------------------


async def _deny_hidden(request: Request, view: GraphView, hidden: Iterable[str]) -> None:
    """One `access_audit_log` deny row per hidden id, before the missing-item response."""
    auth = security.auth_of(request)
    decision = AdminDecision(
        allow=False,
        reason="item_not_entitled",
        package=view.package,
        revision=view.revision,
    )
    for item_id in dict.fromkeys(hidden):
        await security.write_access_row(
            request.app.state.audit_pool,
            access_audit_row(
                correlation_id=request.headers.get("x-correlation-id") or f"req-{uuid.uuid4()}",
                service=security.SERVICE,
                identity=auth.identity,
                auth_method=auth.auth_method,
                action="graph.write",
                resource=item_id,
                decision=decision,
            ),
        )


def _concept_response(view: GraphView, row: dict[str, Any], **kwargs: Any) -> dict:
    projected = view.project_concept(_text_ids(row), **kwargs)
    if projected is None:
        # The write itself can't hide a concept the caller could see.
        raise HTTPException(status_code=404, detail="concept not found")
    return Concept.model_validate(projected).model_dump(mode="json")


def _edge_response(view: GraphView, row: dict[str, Any]) -> dict:
    projected = view.project_edge(_text_ids(row))
    if projected is None:
        raise HTTPException(status_code=404, detail="edge not found")
    evidence = projected.pop("evidence_entity_ids")
    return {
        **RelationshipEdge.model_validate(projected).model_dump(mode="json"),
        "evidence_entity_ids": evidence,
    }


async def _visible_concept(
    request: Request, concept_id: str, *, missing: HTTPException
) -> GraphView:
    """The write view for one concept; the missing-item response when hidden or absent."""
    view = await entitle_graph(request, tool="graph.write", concept_ids=[concept_id])
    if not view.concept_visible(concept_id):
        if view.concept_exists(concept_id):
            await _deny_hidden(request, view, [concept_id])
        raise missing
    return view


async def _visible_edge(
    request: Request, edge_id: str, *, new_endpoints: Iterable[str] = ()
) -> tuple[GraphView, dict[str, Any]]:
    edge = await request.app.state.graph.get_edge_row(
        tenant=security.tenant_of(request), edge_id=edge_id
    )
    if edge is None:
        raise HTTPException(status_code=404, detail="edge not found")
    endpoints = list(new_endpoints)
    view = await entitle_graph(request, tool="graph.write", concept_ids=endpoints, edges=[edge])
    if not view.edge_visible(edge):
        await _deny_hidden(request, view, [edge_id])
        raise HTTPException(status_code=404, detail="edge not found")
    return view, edge


async def _transition_concept(
    request: Request, concept_id: str, state: str, body: ReasonBody | None
) -> dict:
    missing = HTTPException(status_code=404, detail="concept not found")
    view = await _visible_concept(request, concept_id, missing=missing)
    row = await request.app.state.graph.transition_concept(
        tenant=security.tenant_of(request),
        concept_id=concept_id,
        state=state,
        actor=security.principal_of(request),
        reason=body.reason if body else None,
    )
    if row is None:
        raise missing
    return _concept_response(view, row)


@router.post("/concepts/{concept_id}/promote")
async def promote_concept(
    request: Request, concept_id: str, body: ReasonBody | None = None
) -> dict:
    return await _transition_concept(request, concept_id, "confirmed", body)


@router.post("/concepts/{concept_id}/demote")
async def demote_concept(request: Request, concept_id: str, body: ReasonBody | None = None) -> dict:
    return await _transition_concept(request, concept_id, "candidate", body)


@router.delete("/concepts/{concept_id}")
async def tombstone_concept(
    request: Request, concept_id: str, body: ReasonBody | None = None
) -> dict:
    return await _transition_concept(request, concept_id, "tombstoned", body)


@router.patch("/concepts/{concept_id}")
async def patch_concept(request: Request, concept_id: str, body: ConceptPatch) -> dict:
    changes = body.model_dump(exclude_none=True, exclude={"reason", "kind_id"})
    if "kind_id" in body.model_fields_set:
        changes["kind_id"] = body.kind_id
    if not changes:
        raise HTTPException(status_code=400, detail="no editable concept fields supplied")
    missing = HTTPException(status_code=404, detail="concept not found")
    view = await _visible_concept(request, concept_id, missing=missing)
    if changes.get("kind_id"):
        kind_view = await entitle_graph(request, tool="graph.write", kind_ids=[changes["kind_id"]])
        if not kind_view.kind_visible(changes["kind_id"]):
            if kind_view.kind_exists(changes["kind_id"]):
                await _deny_hidden(request, kind_view, [changes["kind_id"]])
            raise HTTPException(status_code=400, detail="kind not found")
    try:
        row = await request.app.state.graph.patch_concept(
            tenant=security.tenant_of(request),
            concept_id=concept_id,
            actor=security.principal_of(request),
            reason=body.reason,
            changes=changes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if row is None:
        raise missing
    if "kind_id" in changes:
        view = await entitle_graph(request, tool="graph.write", concept_ids=[concept_id])
    return _concept_response(view, row)


@router.post("/concepts/merge")
async def merge_concepts(request: Request, body: ConceptMerge) -> dict:
    from_ids = list(dict.fromkeys(item for item in body.from_ids if item != body.into_id))
    if not from_ids:
        raise HTTPException(
            status_code=400, detail="from_ids must contain a concept other than into_id"
        )
    view = await entitle_graph(request, tool="graph.write", concept_ids=[body.into_id, *from_ids])
    members = [body.into_id, *from_ids]
    hidden = [c for c in members if view.concept_exists(c) and not view.concept_visible(c)]
    if hidden:
        await _deny_hidden(request, view, hidden)
    if not view.concept_visible(body.into_id):
        raise HTTPException(status_code=404, detail="merge target not found")
    if not all(view.concept_visible(c) for c in from_ids):
        raise HTTPException(
            status_code=400, detail="one or more merge source concepts were not found"
        )
    try:
        row = await request.app.state.graph.merge_concepts(
            tenant=security.tenant_of(request),
            into_id=body.into_id,
            from_ids=from_ids,
            actor=security.principal_of(request),
            reason=body.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="merge target not found")
    return _concept_response(view, row, source_concepts=from_ids)


async def _transition_edge(
    request: Request, edge_id: str, state: str, body: ReasonBody | None
) -> dict:
    view, _ = await _visible_edge(request, edge_id)
    row = await request.app.state.graph.transition_edge(
        tenant=security.tenant_of(request),
        edge_id=edge_id,
        state=state,
        actor=security.principal_of(request),
        reason=body.reason if body else None,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="edge not found")
    return _edge_response(view, row)


@router.post("/edges/{edge_id}/promote")
async def promote_edge(request: Request, edge_id: str, body: ReasonBody | None = None) -> dict:
    return await _transition_edge(request, edge_id, "confirmed", body)


@router.post("/edges/{edge_id}/demote")
async def demote_edge(request: Request, edge_id: str, body: ReasonBody | None = None) -> dict:
    return await _transition_edge(request, edge_id, "candidate", body)


@router.delete("/edges/{edge_id}")
async def tombstone_edge(request: Request, edge_id: str, body: ReasonBody | None = None) -> dict:
    return await _transition_edge(request, edge_id, "tombstoned", body)


@router.patch("/edges/{edge_id}")
async def patch_edge(request: Request, edge_id: str, body: EdgePatch) -> dict:
    graph = request.app.state.graph
    changes = body.model_dump(exclude_none=True, exclude={"reason"})
    if not changes:
        raise HTTPException(status_code=400, detail="no editable edge fields supplied")
    if "type" in changes and not await graph.is_active_vocab(changes["type"]):
        raise HTTPException(status_code=400, detail="vocab_deprecated_or_unknown")
    endpoints = {k: changes[k] for k in ("from_concept_id", "to_concept_id") if k in changes}
    view, _ = await _visible_edge(request, edge_id, new_endpoints=endpoints.values())
    hidden = [
        c for c in endpoints.values() if view.concept_exists(c) and not view.concept_visible(c)
    ]
    if hidden:
        await _deny_hidden(request, view, hidden)
    for key, concept_id in endpoints.items():
        if not view.concept_visible(concept_id):
            raise HTTPException(status_code=400, detail=f"{key} not found")
    try:
        row = await graph.patch_edge(
            tenant=security.tenant_of(request),
            edge_id=edge_id,
            actor=security.principal_of(request),
            reason=body.reason,
            changes=changes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="edge not found")
    return _edge_response(view, row)


@router.post("/vocab", status_code=201)
async def create_vocabulary(request: Request, body: VocabCreate) -> dict:
    try:
        return await request.app.state.graph.create_vocabulary(
            tenant=security.tenant_of(request),
            actor=security.principal_of(request),
            data=body.model_dump(),
        )
    except ValueError as exc:
        status = 409 if str(exc) == "vocab_name_in_use" else 400
        raise HTTPException(
            status_code=status,
            detail={"code": str(exc)},
        ) from exc


@router.patch("/vocab/{name}")
async def patch_vocabulary(request: Request, name: str, body: VocabPatch) -> dict:
    row = await request.app.state.graph.patch_vocabulary(
        tenant=security.tenant_of(request),
        name=name,
        actor=security.principal_of(request),
        changes=body.model_dump(exclude_none=True),
    )
    if row is None:
        raise HTTPException(status_code=404, detail="vocabulary entry not found")
    return row


@router.post("/vocab/{name}/deprecate")
async def deprecate_vocabulary(request: Request, name: str, body: ReasonBody | None = None) -> dict:
    row = await request.app.state.graph.deprecate_vocabulary(
        tenant=security.tenant_of(request),
        name=name,
        actor=security.principal_of(request),
        reason=body.reason if body else None,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="vocabulary entry not found")
    return row
