"""Concept kinds, typed links and lineage routes (add-domain-ontology, D12).

Like `graph/routes.py`, every response goes through `graph/entitlement.py`: a
hidden kind, link or lineage target gets the missing-item response, and a write
refused because of one records an `access_audit_log` deny row.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from opencg_shared import ConceptKind, ConceptLink, LineageResponse, LinkType
from opencg_shared.authz import PolicyUnavailable
from pydantic import BaseModel, Field, model_validator

from opencg_pipeline import security
from opencg_pipeline.graph.entitlement import GraphView, entitle_graph
from opencg_pipeline.graph.routes import ReasonBody, _deny_hidden

log = logging.getLogger(__name__)

router = APIRouter(prefix="/graph", tags=["graph"])

_STATES = {"candidate", "confirmed", "tombstoned"}
LineageTarget = Literal["concept", "kind", "kind_label", "edge", "link"]
# Detail keys that hold internal ids rather than references (never returned).
_INTERNAL_DETAIL = ("moved_label_ids",)


class KindCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    definition: str | None = Field(default=None, max_length=2000)
    parent_kind_id: str | None = None
    iri: str | None = None
    state: Literal["candidate", "confirmed"] = "confirmed"


class KindPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    definition: str | None = Field(default=None, max_length=2000)
    parent_kind_id: str | None = None
    iri: str | None = None
    reason: str | None = None


class KindMerge(BaseModel):
    into_id: str
    from_ids: list[str] = Field(min_length=1)
    reason: str | None = None


class KindInduce(BaseModel):
    source: str = Field(min_length=1)


def _one_target(entity_id: str | None, target_iri: str | None) -> None:
    if (entity_id is None) == (target_iri is None):
        raise ValueError("exactly one of entity_id and target_iri is required")


class LinkCreate(BaseModel):
    link_type: str = Field(min_length=1)
    entity_id: str | None = None
    target_iri: str | None = Field(default=None, min_length=1)
    label: str | None = None
    state: Literal["candidate", "confirmed"] = "confirmed"

    @model_validator(mode="after")
    def _target(self) -> LinkCreate:
        _one_target(self.entity_id, self.target_iri)
        return self


class LinkPatch(BaseModel):
    link_type: str | None = None
    entity_id: str | None = None
    target_iri: str | None = Field(default=None, min_length=1)
    label: str | None = None
    reason: str | None = None

    @model_validator(mode="after")
    def _target(self) -> LinkPatch:
        if {"entity_id", "target_iri"} & self.model_fields_set:
            _one_target(self.entity_id, self.target_iri)
        return self


class LinkVocabCreate(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""


def _missing_kind() -> HTTPException:
    return HTTPException(status_code=404, detail="kind not found")


def _missing_link() -> HTTPException:
    return HTTPException(status_code=404, detail="link not found")


def _store(request: Request) -> Any:
    return request.app.state.graph


def _tenant(request: Request) -> str:
    return request.app.state.cfg.tenant


async def _is_writer(request: Request) -> bool:
    """Whether the caller holds `graph.write` (candidate aliases are for reviewers)."""
    auth = security.auth_of(request)
    try:
        decision = await request.app.state.opa.decide(
            identity=auth.identity,
            auth_method=auth.auth_method,
            action="graph.write",
            resource=None,
        )
    except PolicyUnavailable:
        return False
    return bool(decision.allow)


def _kind_response(view: GraphView, kind_id: str, *, writer: bool = False) -> dict:
    projected = view.project_kind(kind_id, writer=writer)
    if projected is None:
        raise _missing_kind()
    return ConceptKind.model_validate(projected).model_dump(mode="json", exclude_none=False)


def _link_response(view: GraphView, row: dict[str, Any]) -> dict:
    projected = view.project_link(row)
    if projected is None:
        raise _missing_link()
    return ConceptLink.model_validate(projected).model_dump(mode="json")


async def _visible_kind(
    request: Request, kind_id: str, *, tool: str = "graph.write", live: bool = True
) -> GraphView:
    """The view for one kind; the missing-kind response when hidden, absent or tombstoned."""
    row = await _store(request).get_kind_row(tenant=_tenant(request), kind_id=kind_id)
    if row is None or (live and row["state"] == "tombstoned"):
        raise _missing_kind()
    view = await entitle_graph(request, tool=tool, kind_ids=[kind_id])
    if not view.kind_visible(kind_id):
        if tool == "graph.write":
            await _deny_hidden(request, view, [kind_id])
        raise _missing_kind()
    return view


# --- Kinds ---------------------------------------------------------------------


@router.get("/kinds")
async def list_kinds(
    request: Request,
    state: str = "confirmed,candidate",
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    states = [s.strip() for s in state.split(",") if s.strip()]
    if not states or any(s not in _STATES for s in states):
        raise HTTPException(status_code=400, detail="invalid kind state")
    rows = await _store(request).list_kinds(
        tenant=_tenant(request),
        states=states,
        scan_limit=request.app.state.cfg.graph.list_scan_limit,
    )
    view = await entitle_graph(request, tool="graph.kinds", kind_ids=[r["kind_id"] for r in rows])
    visible = [
        ConceptKind.model_validate(projected).model_dump(mode="json")
        for row in rows
        if (projected := view.project_kind(row["kind_id"])) is not None
    ]
    return {
        "items": visible[offset : offset + limit],
        "total": len(visible),
        "has_more": len(visible) > offset + limit,
        "limit": limit,
        "offset": offset,
    }


@router.get("/kinds/{kind_id}")
async def get_kind(request: Request, kind_id: str) -> dict:
    view = await _visible_kind(request, kind_id, tool="graph.kinds", live=False)
    return _kind_response(view, kind_id, writer=await _is_writer(request))


@router.post("/kinds", status_code=201)
async def create_kind(request: Request, body: KindCreate) -> dict:
    if body.parent_kind_id is not None:
        await _visible_parent(request, body.parent_kind_id)
    try:
        row = await _store(request).create_kind(
            tenant=_tenant(request),
            actor=security.principal_of(request),
            name=body.name.strip(),
            definition=(body.definition or "").strip() or None,
            parent_kind_id=body.parent_kind_id,
            iri=body.iri,
            state=body.state,
        )
    except ValueError as exc:
        status = 409 if str(exc) == "kind_name_in_use" else 400
        raise HTTPException(status_code=status, detail={"code": str(exc)}) from exc
    view = await entitle_graph(request, tool="graph.write", kind_ids=[row["kind_id"]])
    return _kind_response(view, row["kind_id"], writer=True)


async def _visible_parent(request: Request, parent_id: str) -> None:
    row = await _store(request).get_kind_row(tenant=_tenant(request), kind_id=parent_id)
    if row is None or row["state"] == "tombstoned":
        raise HTTPException(status_code=400, detail="parent kind not found")
    view = await entitle_graph(request, tool="graph.write", kind_ids=[parent_id])
    if not view.kind_visible(parent_id):
        await _deny_hidden(request, view, [parent_id])
        raise HTTPException(status_code=400, detail="parent kind not found")


@router.patch("/kinds/{kind_id}")
async def patch_kind(request: Request, kind_id: str, body: KindPatch) -> dict:
    changes = {
        k: getattr(body, k)
        for k in ("name", "definition", "parent_kind_id", "iri")
        if k in body.model_fields_set
    }
    if "name" in changes and not changes["name"]:
        raise HTTPException(status_code=400, detail="name can't be empty")
    if not changes:
        raise HTTPException(status_code=400, detail="no editable kind fields supplied")
    await _visible_kind(request, kind_id)
    if changes.get("parent_kind_id"):
        await _visible_parent(request, changes["parent_kind_id"])
    try:
        row = await _store(request).patch_kind(
            tenant=_tenant(request),
            kind_id=kind_id,
            actor=security.principal_of(request),
            reason=body.reason,
            changes=changes,
        )
    except ValueError as exc:
        status = 409 if str(exc) == "kind_name_in_use" else 400
        raise HTTPException(status_code=status, detail={"code": str(exc)}) from exc
    if row is None:
        raise _missing_kind()
    view = await entitle_graph(request, tool="graph.write", kind_ids=[kind_id])
    return _kind_response(view, kind_id, writer=True)


async def _transition_kind(
    request: Request, kind_id: str, state: str, body: ReasonBody | None
) -> dict:
    await _visible_kind(request, kind_id, live=False)
    try:
        row = await _store(request).transition_kind(
            tenant=_tenant(request),
            kind_id=kind_id,
            state=state,
            actor=security.principal_of(request),
            reason=body.reason if body else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail={"code": str(exc)}) from exc
    if row is None:
        raise _missing_kind()
    view = await entitle_graph(request, tool="graph.write", kind_ids=[kind_id])
    return _kind_response(view, kind_id, writer=True)


@router.post("/kinds/{kind_id}/promote")
async def promote_kind(request: Request, kind_id: str, body: ReasonBody | None = None) -> dict:
    return await _transition_kind(request, kind_id, "confirmed", body)


@router.post("/kinds/{kind_id}/demote")
async def demote_kind(request: Request, kind_id: str, body: ReasonBody | None = None) -> dict:
    return await _transition_kind(request, kind_id, "candidate", body)


@router.delete("/kinds/{kind_id}")
async def tombstone_kind(request: Request, kind_id: str, body: ReasonBody | None = None) -> dict:
    return await _transition_kind(request, kind_id, "tombstoned", body)


@router.post("/kinds/merge")
async def merge_kinds(request: Request, body: KindMerge) -> dict:
    from_ids = list(dict.fromkeys(k for k in body.from_ids if k != body.into_id))
    if not from_ids:
        raise HTTPException(
            status_code=400, detail="from_ids must contain a kind other than into_id"
        )
    store, tenant = _store(request), _tenant(request)
    rows = {
        k: await store.get_kind_row(tenant=tenant, kind_id=k) for k in [body.into_id, *from_ids]
    }
    view = await entitle_graph(
        request, tool="graph.write", kind_ids=[k for k, r in rows.items() if r]
    )
    hidden = [k for k, r in rows.items() if r is not None and not view.kind_visible(k)]
    if hidden:
        await _deny_hidden(request, view, hidden)

    def live(k: str) -> bool:
        row = rows[k]
        return row is not None and row["state"] != "tombstoned" and view.kind_visible(k)

    if not live(body.into_id):
        raise HTTPException(status_code=404, detail="merge target not found")
    if not all(live(k) for k in from_ids):
        raise HTTPException(status_code=400, detail="one or more merge source kinds were not found")
    try:
        row = await store.merge_kinds(
            tenant=tenant,
            into_id=body.into_id,
            from_ids=from_ids,
            actor=security.principal_of(request),
            reason=body.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="merge target not found")
    after = await entitle_graph(request, tool="graph.write", kind_ids=[body.into_id])
    return _kind_response(after, body.into_id, writer=True)


async def _review_alias(
    request: Request, kind_id: str, label_id: str, state: str, body: ReasonBody | None
) -> dict:
    view = await _visible_kind(request, kind_id)
    projected = view.project_kind(kind_id, writer=True) or {}
    visible_labels = {a["label_id"] for a in projected.get("candidate_aliases") or []}
    if label_id not in visible_labels:
        if view.element_visible("kind_label", label_id) is False:
            await _deny_hidden(request, view, [label_id])
        raise HTTPException(status_code=404, detail="alias not found")
    row = await _store(request).review_alias(
        tenant=_tenant(request),
        kind_id=kind_id,
        label_id=label_id,
        state=state,
        actor=security.principal_of(request),
        reason=body.reason if body else None,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="alias not found")
    after = await entitle_graph(request, tool="graph.write", kind_ids=[kind_id])
    return _kind_response(after, kind_id, writer=True)


@router.post("/kinds/{kind_id}/aliases/{label_id}/promote")
async def promote_alias(
    request: Request, kind_id: str, label_id: str, body: ReasonBody | None = None
) -> dict:
    return await _review_alias(request, kind_id, label_id, "confirmed", body)


@router.delete("/kinds/{kind_id}/aliases/{label_id}")
async def reject_alias(
    request: Request, kind_id: str, label_id: str, body: ReasonBody | None = None
) -> dict:
    return await _review_alias(request, kind_id, label_id, "rejected", body)


@router.post("/kinds/induce", status_code=202)
async def induce_kinds(request: Request, body: KindInduce, background: BackgroundTasks) -> dict:
    cfg = request.app.state.cfg
    chat_cfg = cfg.providers.chat
    if chat_cfg is None or not cfg.providers.extraction.enabled:
        raise HTTPException(
            status_code=409,
            detail={"code": "extraction_disabled", "message": "kind induction needs a chat model"},
        )
    source = body.source if "://" in body.source else f"git://{body.source.strip('/')}/"
    if not source.endswith("/"):
        source += "/"
    background.add_task(_run_induction, request.app, source)
    return {"status": "accepted", "source": source}


async def _run_induction(app: Any, source: str) -> None:
    from opencg_pipeline.graph.kinds import KindStore, OntologyRunner
    from opencg_pipeline.providers import OllamaChat

    cfg = app.state.cfg
    chat_cfg = cfg.providers.chat
    chat = OllamaChat(
        base_url=chat_cfg.base_url,
        model=chat_cfg.model,
        api_key=chat_cfg.api_key,
        provider=chat_cfg.provider,
    )
    try:
        runner = OntologyRunner(
            store=KindStore(app.state.graph._require_pool(), cfg.tenant),
            cfg=cfg,
            chat=chat,
            embedder=getattr(app.state, "embeddings", None),
        )
        summary = await runner.induce(source_prefix=source)
        log.info("kind induction for %s: %s", source, summary)
    except Exception:
        log.exception("kind induction failed for %s", source)
    finally:
        await chat.close()


# --- Links ---------------------------------------------------------------------


@router.get("/concepts/{concept_id}/links")
async def list_links(request: Request, concept_id: str) -> dict:
    rows = await _store(request).list_concept_links(tenant=_tenant(request), concept_id=concept_id)
    view = await entitle_graph(request, tool="graph.links", concept_ids=[concept_id], links=rows)
    if not view.concept_visible(concept_id):
        raise HTTPException(status_code=404, detail="concept not found")
    items = [
        ConceptLink.model_validate(projected).model_dump(mode="json")
        for row in rows
        if (projected := view.project_link(row)) is not None
    ]
    return {"items": items, "total": len(items)}


async def _target_entity_ok(request: Request, view: GraphView, entity_id: str) -> None:
    if not view.entity_entitled(entity_id):
        if entity_id in view._entities:
            await _deny_hidden(request, view, [entity_id])
        raise HTTPException(status_code=400, detail="target entity not found")


@router.post("/concepts/{concept_id}/links", status_code=201)
async def create_link(request: Request, concept_id: str, body: LinkCreate) -> dict:
    view = await entitle_graph(
        request,
        tool="graph.write",
        concept_ids=[concept_id],
        entity_ids=[body.entity_id] if body.entity_id else [],
    )
    if not view.concept_visible(concept_id):
        if view.concept_exists(concept_id):
            await _deny_hidden(request, view, [concept_id])
        raise HTTPException(status_code=404, detail="concept not found")
    if body.entity_id:
        await _target_entity_ok(request, view, body.entity_id)
    try:
        row = await _store(request).create_link(
            tenant=_tenant(request),
            concept_id=concept_id,
            actor=security.principal_of(request),
            link_type=body.link_type,
            entity_id=body.entity_id,
            target_iri=body.target_iri,
            label=body.label,
            state=body.state,
        )
    except ValueError as exc:
        status = 409 if str(exc) == "link_exists" else 400
        raise HTTPException(status_code=status, detail={"code": str(exc)}) from exc
    after = await entitle_graph(
        request,
        tool="graph.write",
        links=[row],
        entity_ids=[body.entity_id] if body.entity_id else [],
    )
    return _link_response(after, row)


async def _visible_link(
    request: Request, link_id: str, *, new_entity: str | None = None
) -> tuple[GraphView, dict[str, Any]]:
    row = await _store(request).get_link_row(tenant=_tenant(request), link_id=link_id)
    if row is None:
        raise _missing_link()
    view = await entitle_graph(
        request, tool="graph.write", links=[row], entity_ids=[new_entity] if new_entity else []
    )
    if not view.link_visible(row):
        await _deny_hidden(request, view, [link_id])
        raise _missing_link()
    return view, row


@router.patch("/links/{link_id}")
async def patch_link(request: Request, link_id: str, body: LinkPatch) -> dict:
    changes = {
        k: getattr(body, k)
        for k in ("link_type", "entity_id", "target_iri", "label")
        if k in body.model_fields_set
    }
    if not changes:
        raise HTTPException(status_code=400, detail="no editable link fields supplied")
    view, _ = await _visible_link(request, link_id, new_entity=changes.get("entity_id"))
    if changes.get("entity_id"):
        await _target_entity_ok(request, view, changes["entity_id"])
    if "entity_id" in changes or "target_iri" in changes:
        changes.setdefault("entity_id", None)
        changes.setdefault("target_iri", None)
    try:
        row = await _store(request).patch_link(
            tenant=_tenant(request),
            link_id=link_id,
            actor=security.principal_of(request),
            reason=body.reason,
            changes=changes,
        )
    except ValueError as exc:
        status = 409 if str(exc) == "link_exists" else 400
        raise HTTPException(status_code=status, detail={"code": str(exc)}) from exc
    if row is None:
        raise _missing_link()
    after = await entitle_graph(
        request,
        tool="graph.write",
        links=[row],
        entity_ids=[row["entity_id"]] if row.get("entity_id") else [],
    )
    return _link_response(after, row)


async def _transition_link(
    request: Request, link_id: str, state: str, body: ReasonBody | None
) -> dict:
    await _visible_link(request, link_id)
    row = await _store(request).transition_link(
        tenant=_tenant(request),
        link_id=link_id,
        state=state,
        actor=security.principal_of(request),
        reason=body.reason if body else None,
    )
    if row is None:
        raise _missing_link()
    after = await entitle_graph(
        request,
        tool="graph.write",
        links=[row],
        entity_ids=[row["entity_id"]] if row.get("entity_id") else [],
    )
    return _link_response(after, row)


@router.post("/links/{link_id}/promote")
async def promote_link(request: Request, link_id: str, body: ReasonBody | None = None) -> dict:
    return await _transition_link(request, link_id, "confirmed", body)


@router.post("/links/{link_id}/demote")
async def demote_link(request: Request, link_id: str, body: ReasonBody | None = None) -> dict:
    return await _transition_link(request, link_id, "candidate", body)


@router.delete("/links/{link_id}")
async def tombstone_link(request: Request, link_id: str, body: ReasonBody | None = None) -> dict:
    return await _transition_link(request, link_id, "tombstoned", body)


@router.get("/link-vocab")
async def list_link_vocab(request: Request) -> dict:
    rows = await _store(request).list_link_vocab()
    return {"items": [LinkType.model_validate(r).model_dump(mode="json") for r in rows]}


@router.post("/link-vocab", status_code=201)
async def create_link_vocab(request: Request, body: LinkVocabCreate) -> dict:
    try:
        row = await _store(request).create_link_vocab(
            tenant=_tenant(request),
            actor=security.principal_of(request),
            name=body.name,
            description=body.description,
        )
    except ValueError as exc:
        status = 409 if str(exc) == "link_type_in_use" else 400
        raise HTTPException(status_code=status, detail={"code": str(exc)}) from exc
    return LinkType.model_validate(row).model_dump(mode="json")


# --- Lineage -------------------------------------------------------------------


@router.get("/lineage/{target_kind}/{target_id}", response_model=LineageResponse)
async def get_lineage(
    request: Request,
    target_kind: LineageTarget,
    target_id: str,
    limit: int = Query(default=100, ge=1, le=500),
) -> LineageResponse:
    store, tenant = _store(request), _tenant(request)
    missing = HTTPException(status_code=404, detail=f"{target_kind} not found")
    rows = await store.lineage_rows(
        tenant=tenant, target_kind=target_kind, target_id=target_id, limit=limit
    )
    refs: dict[str, set[str]] = {"concept": set(), "kind": set(), "edge": set(), "link": set()}
    label_kinds: set[str] = set()
    refs.setdefault(target_kind, set()).add(target_id)
    for row in rows:
        for item in row["detail"].get("refs") or []:
            kind, element_id = item.get("element_kind"), item.get("element_id")
            if kind in refs and element_id:
                refs[kind].add(str(element_id))
        if row.get("via"):
            refs[row["via"]["element_kind"]].add(row["via"]["element_id"])
    if target_kind == "kind_label":
        kind_of = await store.get_label_kind(tenant=tenant, label_id=target_id)
        if kind_of is None:
            raise missing
        label_kinds.add(kind_of)
    edge_rows = [
        e for e in [await store.get_edge_row(tenant=tenant, edge_id=e) for e in refs["edge"]] if e
    ]
    link_rows = [
        r for r in [await store.get_link_row(tenant=tenant, link_id=i) for i in refs["link"]] if r
    ]
    view = await entitle_graph(
        request,
        tool="graph.lineage",
        concept_ids=sorted(refs["concept"]),
        edges=edge_rows,
        kind_ids=sorted(refs["kind"] | label_kinds),
        links=link_rows,
        provenance_ids=[r["provenance_id"] for r in rows],
        merged_concept_ids=sorted(refs["concept"]),
    )
    if not view.element_visible(target_kind, target_id):
        raise missing
    items = []
    for row in rows:
        if not view.provenance_entitled(row["provenance_id"]):
            continue
        cited = row["detail"].get("refs") or []
        if not all(
            view.element_visible(str(c.get("element_kind")), str(c.get("element_id")))
            for c in cited
        ):
            continue
        if row.get("via") and not view.element_visible(
            row["via"]["element_kind"], row["via"]["element_id"]
        ):
            continue
        detail = {k: v for k, v in row["detail"].items() if k not in _INTERNAL_DETAIL}
        items.append(
            {
                **{k: row[k] for k in ("provenance_id", "target_kind", "target_id", "activity")},
                "activity_id": row["activity_id"],
                "agent": row["agent"],
                "detail": detail,
                "at": row["at"],
                "backfilled": row["activity"] == "backfill",
                "via": row.get("via"),
                "inputs": [
                    {
                        k: v
                        for k, v in i.items()
                        if not k.startswith("current_") and k != "entity_exists"
                    }
                    for i in view.provenance_inputs(row["provenance_id"])
                ],
            }
        )
    return LineageResponse.model_validate(
        {"target_kind": target_kind, "target_id": target_id, "items": items, "total": len(items)}
    )
