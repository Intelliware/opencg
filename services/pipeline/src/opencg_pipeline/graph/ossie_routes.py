"""`POST /graph/import/ossie`: import one Apache Ossie semantic model (add-ossie-import, D4, D11).

The guard has already authorised `graph.import`. The route then checks, in one
`opencg.entitlement` call, that the caller may read the model at the requested
classification and, if the model exists, as it is stored now; a refusal writes
an `access_audit_log` deny row and answers the same `403` either way. The
response describes the document, never what the graph already held.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
import uuid
from typing import Any

import asyncpg
from fastapi import APIRouter, HTTPException, Request
from opencg_shared import OssieImportResult
from opencg_shared.authz import AdminDecision, access_audit_row, is_valid_classification
from opencg_shared.metrics import observe_stage, record_ossie_import
from opentelemetry import trace
from pydantic import BaseModel, Field, ValidationError

from opencg_pipeline import security
from opencg_pipeline.graph.ossie import (
    MAX_DOCUMENT_BYTES,
    SOURCE,
    STORABLE_MESSAGE,
    OssieDocumentError,
    plan_import,
    storable,
)
from opencg_pipeline.policy import entitle_entities
from opencg_pipeline.storage.ossie import ImportConflict

log = logging.getLogger(__name__)

router = APIRouter(prefix="/graph", tags=["graph"])

ACTION = "graph.import"
_NOT_ENTITLED = {"code": "forbidden", "reason": "not_entitled"}


class OssieImport(BaseModel):
    document: str = Field(min_length=1)
    classification: str
    source_revision: str | None = Field(default=None, min_length=1, max_length=200)


async def _deny(request: Request, resource: str, package: str, revision: str) -> None:
    auth = security.auth_of(request)
    await security.write_access_row(
        request.app.state.audit_pool,
        access_audit_row(
            correlation_id=request.headers.get("x-correlation-id") or f"req-{uuid.uuid4()}",
            service=security.SERVICE,
            identity=auth.identity,
            auth_method=auth.auth_method,
            action=ACTION,
            resource=resource,
            decision=AdminDecision(
                allow=False,
                reason="classification_not_entitled",
                package=package,
                revision=revision,
            ),
        ),
    )


@router.post("/import/ossie")
async def import_ossie(request: Request) -> dict:
    tracer = getattr(request.app.state, "tracer", None) or trace.get_tracer("opencg.pipeline")
    outcome = "error"
    t0 = time.perf_counter()
    with tracer.start_as_current_span("pipeline.ossie_import") as span:
        try:
            body = await _body(request)
            result = await _import(request, body, span)
            outcome = result["status"]
            return result
        except HTTPException as exc:
            if exc.status_code in (400, 403, 409, 413, 422):
                outcome = "rejected"
            raise
        finally:
            span.set_attribute("outcome", outcome)
            record_ossie_import(outcome)
            observe_stage("ossie_import", time.perf_counter() - t0)


async def _body(request: Request) -> OssieImport:
    """The request body, parsed here rather than by FastAPI so every bad body is counted."""
    try:
        payload: Any = await request.json()
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail=[{"type": "json_invalid", "loc": ["body"], "msg": "body is not valid JSON"}],
        ) from None
    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=422,
            detail=[{"type": "dict_type", "loc": ["body"], "msg": "body must be a JSON object"}],
        )
    try:
        return OssieImport.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=exc.errors(include_url=False, include_context=False, include_input=False),
        ) from None


async def _import(request: Request, body: OssieImport, span: trace.Span) -> dict:
    if body.source_revision is not None and not body.source_revision.strip():
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_ossie_document",
                "message": "source_revision must not be blank",
                "errors": [{"path": "source_revision", "message": "must not be blank"}],
            },
        )
    for name in ("document", "source_revision"):
        value = getattr(body, name)
        if value is not None and not storable(value):
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "invalid_ossie_document",
                    "message": f"{name} {STORABLE_MESSAGE}",
                    "errors": [{"path": name, "message": STORABLE_MESSAGE}],
                },
            )
    raw = body.document.encode()
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "document_too_large",
                "message": f"the document must be at most {MAX_DOCUMENT_BYTES} bytes",
            },
        )
    if not is_valid_classification(body.classification):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_classification",
                "message": "classification must be public, internal or confidential:<domain> "
                "(domain: lowercase letters, digits and hyphens)",
            },
        )
    try:
        # Up to 2 MiB of YAML: parse off the event loop.
        plan = await asyncio.to_thread(plan_import, body.document)
    except OssieDocumentError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": exc.message, "errors": exc.errors},
        ) from None
    span.set_attribute("ossie.version", plan.version)
    for name, count in plan.counts.items():
        span.set_attribute(f"ossie.{name}", count)

    tenant = security.tenant_of(request)
    store = request.app.state.graph
    uri = plan.source_uri
    existing = await store.find_ossie_entity(tenant=tenant, source_uri=uri)
    candidates = [
        {
            "entity_id": "ossie-import:requested",
            "classification": body.classification,
            "source": SOURCE,
            "source_uri": uri,
            # Not stored yet: it will be written under the caller's tenant.
            "tenant": tenant,
        }
    ]
    if existing is not None:
        candidates.append(existing)
    entitlement = await entitle_entities(request, candidates, tool=ACTION)
    if not all(str(c["entity_id"]) in entitlement.allowed for c in candidates):
        await _deny(request, uri, entitlement.package, entitlement.revision)
        raise HTTPException(status_code=403, detail=dict(_NOT_ENTITLED))

    content_hash = hashlib.sha256(raw).hexdigest()
    revision = body.source_revision or f"sha256:{content_hash[:12]}"
    try:
        outcome = await store.import_ossie(
            tenant=tenant,
            actor=security.principal_of(request),
            plan=plan,
            document=body.document,
            content_hash=content_hash,
            classification=body.classification,
            source_revision=revision,
            expected_classification=existing["classification"] if existing else None,
        )
    except asyncpg.exceptions.ProgramLimitExceededError:
        # The catalogue's full-text indexes cover the body; PostgreSQL caps a tsvector.
        raise HTTPException(
            status_code=413,
            detail={
                "code": "document_too_large",
                "message": "the document has too many distinct words to index",
            },
        ) from None
    except ImportConflict:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "import_conflict",
                "message": "the model changed while it was being imported; retry",
            },
        ) from None
    span.set_attribute("ossie.status", outcome.status)
    span.set_attribute("ossie.skipped", outcome.skipped)
    if outcome.skipped:
        log.info("ossie import of %s skipped %d element(s)", uri, outcome.skipped)
    return OssieImportResult(
        status=outcome.status,
        entity_id=outcome.entity_id,
        source_uri=uri,
        source_revision=outcome.source_revision,
        content_hash=content_hash,
        classification=body.classification,
        model=plan.model,
        ossie_version=plan.version,
        datasets=plan.counts["datasets"],
        fields=plan.counts["fields"],
        metrics=plan.counts["metrics"],
        relationships=plan.counts["relationships"],
        removed_concepts=outcome.removed["concepts"],
        removed_edges=outcome.removed["edges"],
        removed_links=outcome.removed["links"],
    ).model_dump(mode="json")
