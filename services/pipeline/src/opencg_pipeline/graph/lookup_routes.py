"""`GET /graph/lookup`: names and document references to graph IDs (add-document-links D7).

Resolves `q` to the caller-visible concepts whose projected name or aliases
contain it, and to the caller-visible live documents it names (entity or chunk
ID, `source_uri`, front-matter `id`), each with the concepts it contributes to
and its declared links in both directions.

Every read runs in one read-only `REPEATABLE READ` snapshot, and the request
makes ONE entitlement decision over the concepts' sources and every document,
chunk and link endpoint it read, on the very rows whose fields it returns. A
hidden item is absent; nothing says that anything was withheld.
"""

from __future__ import annotations

import re
import time
import unicodedata
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from opencg_shared import (
    ConceptListItem,
    LookupConceptRef,
    LookupDocument,
    LookupDocumentRef,
    LookupLink,
    LookupResponse,
    extract_context,
    stage_span,
)
from opencg_shared.metrics import observe_stage

from opencg_pipeline import security
from opencg_pipeline.graph.document_links import visible_links
from opencg_pipeline.graph.entitlement import GraphView, entitle_graph, normalise_name
from opencg_pipeline.storage import document_links as store

router = APIRouter(prefix="/graph", tags=["graph"])

MAX_QUERY = 500
MAX_LIMIT = 50
DEFAULT_LIMIT = 10
CONCEPTS_PER_DOCUMENT = 25
LINKS_PER_DIRECTION = 50
# Pre-entitlement windows per document (design D7).
CONTRIBUTION_WINDOW = 100
LINK_WINDOW = 100


def _bad_request(message: str) -> HTTPException:
    return HTTPException(status_code=400, detail=message)


def _validate(q: str | None, limit: str | None) -> tuple[str, int]:
    """`q`: 1 to 500 characters after stripping, no control character; `limit`: 1 to 50.

    Checked here rather than with `Query` bounds, which would answer `422`.
    """
    query = (q or "").strip()
    if not query or len(query) > MAX_QUERY:
        raise _bad_request(f"q must be 1 to {MAX_QUERY} characters")
    if any(unicodedata.category(ch) == "Cc" for ch in query):
        raise _bad_request("q must not contain control characters")
    if limit is None:
        return query, DEFAULT_LIMIT
    try:
        value = int(limit)
    except ValueError:
        raise _bad_request(f"limit must be an integer from 1 to {MAX_LIMIT}") from None
    if not 1 <= value <= MAX_LIMIT:
        raise _bad_request(f"limit must be an integer from 1 to {MAX_LIMIT}")
    return query, value


def _squeeze(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip()).lower()


def _concepts(view: GraphView, rows: list[dict[str, Any]], q: str, limit: int) -> list:
    """Projected concepts whose name or aliases contain `q`, exact matches first."""
    needle, exact = _squeeze(q), normalise_name(q)
    hits: list[tuple[bool, int, dict[str, Any]]] = []
    for index, row in enumerate(rows):
        projected = view.project_concept(row)
        if projected is None:
            continue
        names = [projected["name"], *projected.get("aliases", [])]
        if not any(needle in _squeeze(n) for n in names):
            continue
        is_exact = any(normalise_name(n) == exact for n in names)
        hits.append((not is_exact, index, projected))
    hits.sort(key=lambda h: (h[0], h[1]))
    return [ConceptListItem.model_validate(p) for _, _, p in hits[:limit]]


def _ref(row: dict[str, Any], side: str | None = None) -> LookupDocumentRef:
    fields = store.endpoint(row, side) if side else row
    return LookupDocumentRef(
        entity_id=str(fields["entity_id"]),
        source_uri=fields["source_uri"],
        title=fields.get("title"),
        doc_id=fields.get("doc_id"),
    )


def _entity(row: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    return {
        "entity_id": str(row[f"{prefix}entity_id"]),
        "classification": row[f"{prefix}classification"],
        "source": row[f"{prefix}source"],
        "source_uri": row[f"{prefix}source_uri"],
        "tenant": row.get(f"{prefix}tenant"),
    }


@router.get("/lookup", response_model=LookupResponse)
async def lookup(request: Request, q: str | None = None, limit: str | None = None):
    query, limit_value = _validate(q, limit)
    tracer = getattr(request.app.state, "tracer", None)
    t0 = time.perf_counter()
    if tracer is None:
        result = await _run_lookup(request, query, limit_value, span=None)
    else:
        with stage_span(
            tracer,
            "pipeline.graph_lookup",
            request.headers.get("x-correlation-id"),
            context=extract_context(request.headers),
        ) as span:
            result = await _run_lookup(request, query, limit_value, span=span)
    observe_stage("graph_lookup", time.perf_counter() - t0)
    return result


async def _run_lookup(request: Request, q: str, limit: int, *, span: Any) -> LookupResponse:
    cfg = request.app.state.cfg
    tenant = security.tenant_of(request)
    pool = request.app.state.graph._require_pool()
    async with store.lookup_snapshot(pool) as conn:
        concept_rows = await store.concept_candidates(
            conn, tenant=tenant, q=q, scan_limit=cfg.graph.list_scan_limit
        )
        documents = await store.find_documents(conn, tenant=tenant, q=q, limit=limit)
        doc_ids = [d["entity_id"] for d in documents]
        contributions = await store.document_contributions(
            conn, tenant=tenant, document_ids=doc_ids, per_document=CONTRIBUTION_WINDOW
        )
        outgoing = await store.load_document_links(
            conn,
            tenant=tenant,
            document_ids=doc_ids,
            direction="outgoing",
            per_document=LINK_WINDOW,
        )
        incoming = await store.load_document_links(
            conn,
            tenant=tenant,
            document_ids=doc_ids,
            direction="incoming",
            per_document=LINK_WINDOW,
        )
        entity_rows = [_entity(d) for d in documents]
        entity_rows += [
            {
                "entity_id": d["via_chunk_id"],
                "classification": d["chunk_classification"],
                "source": d["chunk_source"],
                "source_uri": d["chunk_source_uri"],
                "tenant": d.get("chunk_tenant"),
            }
            for d in documents
            if d.get("via_chunk_id")
        ]
        entity_rows += [_entity(c) for c in contributions]
        for link in [*outgoing, *incoming]:
            entity_rows += [_entity(link, "from_"), _entity(link, "to_")]
        view = await entitle_graph(
            request,
            tool="graph.lookup",
            concept_ids=[
                *(r["concept_id"] for r in concept_rows),
                *(c["concept_id"] for c in contributions),
            ],
            entity_rows=entity_rows,
            conn=conn,
        )

    out_docs: list[LookupDocument] = []
    for doc in documents:
        if not view.entity_entitled(doc["entity_id"]):
            continue
        if doc.get("via_chunk_id") and not view.entity_entitled(doc["via_chunk_id"]):
            continue
        concepts: dict[str, LookupConceptRef] = {}
        for c in contributions:
            if c["document_id"] != doc["entity_id"] or c["concept_id"] in concepts:
                continue
            if not view.entity_entitled(c["entity_id"]):
                continue
            projected = view.project_concept({"concept_id": c["concept_id"]})
            if projected is None:
                continue
            concepts[c["concept_id"]] = LookupConceptRef(
                concept_id=c["concept_id"], name=projected["name"]
            )
            if len(concepts) >= CONCEPTS_PER_DOCUMENT:
                break
        links: list[LookupLink] = []
        for direction, rows, other in (
            ("outgoing", outgoing, "to"),
            ("incoming", incoming, "from"),
        ):
            mine = [r for r in rows if r["document_id"] == doc["entity_id"]]
            for link in visible_links(mine, view.entity_entitled)[:LINKS_PER_DIRECTION]:
                links.append(
                    LookupLink(
                        direction=direction,
                        type=link["link_type"],
                        declared_in=link["declared_in"],
                        document=_ref(link, other),
                    )
                )
        out_docs.append(
            LookupDocument(
                **_ref(doc).model_dump(),
                concepts=list(concepts.values()),
                links=links,
            )
        )

    concepts_out = _concepts(view, concept_rows, q, limit)
    if span is not None:
        span.set_attribute("concepts", len(concepts_out))
        span.set_attribute("documents", len(out_docs))
    return LookupResponse(concepts=concepts_out, documents=out_docs)
