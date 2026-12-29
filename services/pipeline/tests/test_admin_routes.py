"""Endpoint tests for admin_routes.

We mount the router on a fresh FastAPI app and stub `request.app.state` so the
endpoints don't need real Postgres/Qdrant/Ollama. This isolates routing,
parameter binding, error handling, and response shape.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from authfakes import FakeOpa, guarded_app
from fastapi.testclient import TestClient
from opencg_pipeline import admin_routes
from opencg_pipeline.providers import EmbeddingResult
from opencg_pipeline.storage.catalog import EntityState
from opencg_pipeline.storage.vector import VectorHit
from opencg_shared import openCGConfig
from opencg_shared.authz import PolicyUnavailable

# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


_LIST_KEYS = (
    "entity_id",
    "tenant",
    "source",
    "source_uri",
    "title",
    "classification",
    "freshness_state",
    "updated_at",
    "tombstoned_at",
    "owner",
    "doc_type",
)


def _row(
    entity_id: str = "e1",
    classification: str = "internal",
    *,
    updated_at: datetime = datetime(2026, 6, 11),
    source: str = "git",
) -> dict[str, Any]:
    return {
        "entity_id": entity_id,
        "tenant": "default",
        "source": source,
        "source_uri": f"git://x/{entity_id}",
        "title": entity_id,
        "classification": classification,
        "freshness_state": "fresh",
        "updated_at": updated_at,
        "tombstoned_at": None,
    }


@dataclass
class FakeCatalog:
    """Simulates the catalogue queries over an in-memory table, as Postgres would."""

    rows: list[dict[str, Any]] = field(default_factory=lambda: [_row()])
    get_result: dict[str, Any] | None = None
    access_fields: dict[str, Any] | None = None
    tombstone_result: dict[str, Any] | None = None
    tombstone_calls: list[dict[str, Any]] = field(default_factory=list)
    last_list_kwargs: dict[str, Any] | None = None
    tombstoned: frozenset[str] = frozenset()
    # Catalogue classification per entity id for vector hits (default internal).
    classification_of: dict[str, str] = field(default_factory=dict)
    list_calls: int = 0
    source_calls: int = 0

    def _eligible(self, classifications) -> list[dict[str, Any]]:
        return [r for r in self.rows if r["classification"] in set(classifications)]

    async def list_entities(self, **kwargs):
        self.last_list_kwargs = kwargs
        self.list_calls += 1
        rows = self._eligible(kwargs["classifications"])
        for key in ("source", "classification", "freshness_state"):
            if kwargs.get(key) is not None:
                rows = [r for r in rows if r[key] == kwargs[key]]
        # ORDER BY updated_at DESC, entity_id
        rows = sorted(rows, key=lambda r: r["entity_id"])
        rows = sorted(rows, key=lambda r: r["updated_at"], reverse=True)
        offset, limit = kwargs.get("offset", 0), kwargs.get("limit", 50)
        return rows[offset : offset + limit], len(rows)

    async def count_entities_by_source(self, *, tenant: str, classifications):
        self.source_calls += 1
        counts: dict[str, int] = {}
        for r in self._eligible(classifications):
            counts[r["source"]] = counts.get(r["source"], 0) + 1
        return [{"source": s, "count": c} for s, c in counts.items()]

    async def get_entity_with_lineage(self, *, tenant: str, entity_id: str):
        return self.get_result

    async def get_entity_access_fields(self, *, tenant: str, entity_id: str):
        return self.access_fields

    async def tombstone(
        self,
        *,
        tenant: str,
        entity_id: str,
        expected_classification: str | None = None,
        on_conn=None,
    ):
        self.tombstone_calls.append(
            {
                "tenant": tenant,
                "entity_id": entity_id,
                "expected_classification": expected_classification,
            }
        )
        return self.tombstone_result

    edits: list[dict[str, Any]] | None = None

    async def edit_description(self, **kwargs):
        if self.edits is None:
            self.edits = []
        self.edits.append(kwargs)
        if self.get_result is None:
            return None
        text = kwargs["text"]
        return {
            **{k: self.get_result[k] for k in _LIST_KEYS if k in self.get_result},
            "description": text if text is not None else "derived text",
        }

    tenant_of: dict[str, str] = field(default_factory=dict)  # entity id -> its row's tenant

    async def entity_states(self, *, entity_ids: list[str]) -> dict[str, EntityState]:
        return {
            eid: EntityState(
                self.tenant_of.get(eid, "default"),
                datetime.now(UTC) if eid in self.tombstoned else None,
                self.classification_of.get(eid, "internal"),
            )
            for eid in entity_ids
        }

    # add-document-understanding
    my_rating_result: dict[str, Any] | None = None
    my_rating_kwargs: dict[str, Any] | None = None
    ratings: list[dict[str, Any]] | None = None
    rate_result: Any = None  # a dict, or an exception to raise

    async def my_rating(self, **kwargs):
        self.my_rating_kwargs = kwargs
        return self.my_rating_result

    async def rate_understanding(self, **kwargs):
        if self.ratings is None:
            self.ratings = []
        self.ratings.append(kwargs)
        if isinstance(self.rate_result, Exception):
            raise self.rate_result
        return self.rate_result


@dataclass
class FakeEmbeddings:
    calls: int = 0
    model: str = "m"
    provider: str = "ollama"

    async def embed(self, text: str) -> EmbeddingResult:
        self.calls += 1
        return EmbeddingResult(vector=[0.1, 0.2], tokens_in=7, model="m", provider="ollama")


@dataclass
class FakeVector:
    """Applies the entitled-classification payload filter before the limit, like Qdrant."""

    hits: list[VectorHit]
    limits: list[int] = field(default_factory=list)
    tenants: list[str] = field(default_factory=list)
    last_classifications: frozenset[str] | None = None

    @property
    def last_limit(self) -> int | None:
        return self.limits[-1] if self.limits else None

    async def search_all(self, *, vector, limit, tenant, filters=None, classifications=None):
        self.tenants.append(tenant)
        self.limits.append(limit)
        self.last_classifications = None if classifications is None else frozenset(classifications)
        hits = [
            h
            for h in self.hits
            if classifications is None
            or h.payload.get("classification", "internal") in classifications
        ]
        return hits[:limit]


@dataclass
class FakeAudit:
    appearances: list[dict[str, Any]]

    async def list_for_entity(self, *, tenant: str, entity_id: str, limit: int):
        return self.appearances[:limit]


class FakeTracer:
    def __init__(self) -> None:
        self.attributes: dict[str, Any] = {}

    class _Span:
        def __init__(self, attributes: dict[str, Any]) -> None:
            self._attributes = attributes

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def set_attribute(self, key, value):
            self._attributes[key] = value

    def start_as_current_span(self, name: str, **_kwargs):
        return self._Span(self.attributes)


def _mount(
    *,
    catalog: FakeCatalog | None = None,
    vector: FakeVector | None = None,
    embeddings: FakeEmbeddings | None = None,
    ingestion_client: httpx.AsyncClient | None = None,
    audit: FakeAudit | None = None,
    opa: FakeOpa | None = None,
    audit_pool: Any | None = None,
    raise_server_exceptions: bool = True,
) -> TestClient:
    app = guarded_app(opa=opa)
    app.include_router(admin_routes.router)
    app.state.cfg = openCGConfig()
    app.state.tracer = FakeTracer()
    app.state.catalog = catalog or FakeCatalog()
    app.state.vector = vector or FakeVector(hits=[])
    app.state.embeddings = embeddings or FakeEmbeddings()
    app.state.audit = audit or FakeAudit(appearances=[])
    if audit_pool is not None:
        app.state.audit_pool = audit_pool
    if ingestion_client is not None:
        app.state.ingestion_client = ingestion_client
    return TestClient(app, raise_server_exceptions=raise_server_exceptions)


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------


def test_list_entities_default_pagination():
    catalog = FakeCatalog()
    client = _mount(catalog=catalog)

    resp = client.get("/entities")

    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["limit"] == 50
    assert body["offset"] == 0
    assert body["items"][0]["entity_id"] == "e1"
    assert catalog.last_list_kwargs["limit"] == 50
    assert catalog.last_list_kwargs["offset"] == 0
    assert catalog.last_list_kwargs["source"] is None


def test_list_entities_passes_filters_and_caps_limit():
    catalog = FakeCatalog(rows=[])
    client = _mount(catalog=catalog)

    resp = client.get(
        "/entities",
        params={
            "source": "git",
            "classification": "internal",
            "freshness_state": "fresh",
            "limit": 200,
            "offset": 10,
        },
    )

    assert resp.status_code == 200
    assert catalog.last_list_kwargs == {
        "tenant": "default",
        "source": "git",
        "classification": "internal",
        "freshness_state": "fresh",
        "quality_max": None,
        "sort": "updated",
        "classifications": frozenset({"public", "internal", "confidential:legal"}),
        "limit": 200,
        "offset": 10,
    }


def test_list_entities_rejects_oversized_limit():
    client = _mount()
    resp = client.get("/entities", params={"limit": 999})
    assert resp.status_code == 422  # FastAPI validation


def test_get_entity_returns_lineage_and_audit_appearances():
    catalog = FakeCatalog(
        get_result={
            "entity_id": "p1",
            "tenant": "default",
            "source": "git",
            "source_uri": "git://x/file",
            "source_revision": "abc",
            "parent_entity_id": None,
            "title": "file",
            "body": "full body",
            "content_hash": "h",
            "classification": "internal",
            "freshness_state": "fresh",
            "metadata": {"path": "file"},
            "created_at": datetime(2026, 6, 11),
            "updated_at": datetime(2026, 6, 11),
            "ingested_at": datetime(2026, 6, 11),
            "last_verified_at": datetime(2026, 6, 11),
            "tombstoned_at": None,
            "lineage": {
                "parent": None,
                "children": [
                    {
                        "entity_id": "c1",
                        "title": "file (chunk 0)",
                        "source_uri": "git://x/file#chunk=0",
                    }
                ],
            },
        }
    )
    client = _mount(
        catalog=catalog,
        audit=FakeAudit(
            appearances=[
                {
                    "id": 12,
                    "created_at": datetime(2026, 6, 11),
                    "correlation_id": "corr-12",
                    "tool": "retrieve_for_context",
                    "query": "prompt caching",
                    "outcome": "ok",
                }
            ]
        ),
    )

    resp = client.get("/entities/p1")

    assert resp.status_code == 200
    body = resp.json()
    assert body["entity_id"] == "p1"
    assert body["lineage"]["children"][0]["entity_id"] == "c1"
    assert body["lineage"]["parent"] is None
    assert body["audit_appearances"][0]["id"] == 12


def _legal_row(entity_id: str = "secret") -> dict[str, Any]:
    return {
        "entity_id": entity_id,
        "tenant": "default",
        "source": "git",
        "source_uri": "git://x/contract.md",
        "title": "Contract",
        "body": "privileged text",
        "content_hash": "h",
        "classification": "confidential:legal",
        "freshness_state": "fresh",
        "updated_at": datetime(2026, 6, 11),
        "tombstoned_at": None,
        "lineage": {},
    }


def test_get_entity_hides_content_the_caller_may_not_retrieve():
    # Review fix: /entities/{id} used to return a confidential body to any reader.
    opa = FakeOpa(deny_classifications={"confidential:legal"})
    client = _mount(catalog=FakeCatalog(get_result=_legal_row()), opa=opa)
    resp = client.get("/entities/secret")
    assert resp.status_code == 404
    assert "privileged" not in resp.text
    assert opa.entitle_calls, "the entity must be checked with OPA"


def test_entity_candidate_carries_the_database_rows_tenant_to_opa():
    # add-multi-tenancy-foundations D7: the candidate's tenant is the catalogue row's.
    row = {**_legal_row(), "tenant": "from-the-row"}
    opa = FakeOpa(deny_classifications={"confidential:legal"})
    client = _mount(catalog=FakeCatalog(get_result=row), opa=opa)
    client.get("/entities/secret")
    assert [c["tenant"] for c in opa.entitle_calls[0]["candidates"]] == ["from-the-row"]


# --- entitled paging (fix-entitled-list-paging, design D3, D5) ---------------

_READER = {"confidential:legal", "confidential:compliance"}  # hidden from a reader


def _catalogue(visible: int, hidden_newest: int) -> FakeCatalog:
    """`hidden_newest` confidential rows newer than `visible` internal ones."""
    rows = [
        _row(f"h{i:04d}", "confidential:compliance", updated_at=datetime(2026, 12, 1))
        for i in range(hidden_newest)
    ]
    rows += [
        _row(f"v{i:04d}", "internal", updated_at=datetime(2026, 6, 1 + i % 28))
        for i in range(visible)
    ]
    return FakeCatalog(rows=rows)


def _reader_opa() -> FakeOpa:
    return FakeOpa(
        deny_classifications=_READER,
        known_classifications={"public", "internal", *_READER},
    )


def test_list_entities_all_hidden_first_page_is_full():
    opa = _reader_opa()
    client = _mount(catalog=_catalogue(visible=80, hidden_newest=60), opa=opa)

    body = client.get("/entities", params={"limit": 50}).json()

    assert len(body["items"]) == 50
    assert {i["classification"] for i in body["items"]} == {"internal"}
    assert body["total"] == 80


def test_list_entities_total_ignores_hidden_rows_on_other_pages():
    client = _mount(catalog=_catalogue(visible=120, hidden_newest=40), opa=_reader_opa())

    body = client.get("/entities", params={"limit": 50, "offset": 100}).json()

    assert body["total"] == 120
    assert len(body["items"]) == 20


def test_list_entities_paging_returns_each_visible_row_once():
    catalog = _catalogue(visible=0, hidden_newest=10)
    # 120 visible rows sharing one timestamp: the entity_id tie-breaker keeps pages apart.
    catalog.rows += [
        _row(f"s{i:03d}", "public", updated_at=datetime(2026, 7, 1)) for i in range(120)
    ]
    client = _mount(catalog=catalog, opa=_reader_opa())

    seen: list[str] = []
    for offset in (0, 50, 100):
        page = client.get("/entities", params={"limit": 50, "offset": offset}).json()
        seen += [i["entity_id"] for i in page["items"]]
    assert len(seen) == 120 and len(set(seen)) == 120


def test_list_entities_hidden_classification_filter_looks_like_no_match():
    client = _mount(catalog=_catalogue(visible=5, hidden_newest=5), opa=_reader_opa())

    hidden = client.get("/entities", params={"classification": "confidential:compliance"})
    absent = client.get("/entities", params={"classification": "confidential:none"})

    assert hidden.status_code == absent.status_code == 200
    assert hidden.json() == absent.json()
    assert hidden.json()["items"] == [] and hidden.json()["total"] == 0


def test_list_entities_makes_exactly_one_policy_call():
    opa = _reader_opa()
    client = _mount(catalog=_catalogue(visible=300, hidden_newest=300), opa=opa)

    client.get("/entities", params={"limit": 200})

    assert opa.entitlement_calls == 1
    assert opa.entitle_calls == []  # no per-row decision
    assert opa.classification_calls[0]["request"]["tool"] == "entity.list"


def test_list_entities_empty_set_skips_the_query():
    catalog = _catalogue(visible=5, hidden_newest=0)
    client = _mount(catalog=catalog, opa=FakeOpa(known_classifications=set()))

    body = client.get("/entities").json()

    assert body == {"items": [], "total": 0, "limit": 50, "offset": 0}
    assert catalog.list_calls == 0


class _MalformedOpa(FakeOpa):
    async def entitled_classifications(self, *, identity, auth_method, request):
        self.classification_calls.append({"request": dict(request)})
        # What the real client raises on `{"classifications": ["public", 3]}`.
        raise PolicyUnavailable("OPA classification filter holds a non-string entry e-secret")


_GENERIC_503 = {"code": "policy_unavailable", "message": "access policy unavailable"}


def test_entity_reads_fail_closed_with_the_generic_body():
    outage = _mount(
        catalog=FakeCatalog(get_result=_legal_row()), opa=FakeOpa(entitle_unavailable=True)
    )
    assert outage.get("/entities/secret").status_code == 503
    for opa in (FakeOpa(entitle_unavailable=True), _MalformedOpa()):
        client = _mount(catalog=FakeCatalog(get_result=_legal_row()), opa=opa)
        for resp in (
            client.get("/entities"),
            client.get("/entities/sources"),
            client.post("/search/vector", json={"query": "q", "top_k": 5}),
        ):
            assert resp.status_code == 503
            assert resp.json()["detail"] == _GENERIC_503
            assert "secret" not in resp.text


class _UndecidedOpa(FakeOpa):
    """The real client's failure when OPA leaves a candidate without a decision."""

    async def entitle(self, *, identity, auth_method, request, candidates):
        cands = list(candidates)
        self.entitle_calls.append({"candidates": cands})
        raise PolicyUnavailable(f"OPA gave no decision for candidate {cands[0]['entity_id']}")


def test_undecided_candidate_id_is_not_in_the_503_body():
    client = _mount(
        catalog=FakeCatalog(get_result=_legal_row("5f0c2c1e-undecided")), opa=_UndecidedOpa()
    )
    resp = client.get("/entities/5f0c2c1e-undecided")
    assert resp.status_code == 503
    assert "5f0c2c1e-undecided" not in resp.text
    assert resp.json()["detail"]["message"] == "access policy unavailable"


def test_entity_sources_counts_and_sort_order():
    catalog = _catalogue(visible=0, hidden_newest=50)
    catalog.rows += [_row(f"w{i}", "internal", source="wiki") for i in range(3)]
    catalog.rows += [_row(f"g{i}", "public", source="git") for i in range(7)]
    catalog.rows += [_row(f"a{i}", "internal", source="adr") for i in range(3)]
    opa = _reader_opa()
    client = _mount(catalog=catalog, opa=opa)

    body = client.get("/entities/sources").json()

    assert body["items"] == [
        {"source": "git", "count": 7},
        {"source": "adr", "count": 3},
        {"source": "wiki", "count": 3},
    ]
    assert body["total"] == 13
    assert opa.entitlement_calls == 1
    assert client.get("/entities").json()["total"] == body["total"]


def test_entity_sources_is_not_read_as_an_entity_id():
    catalog = FakeCatalog()
    client = _mount(catalog=catalog)
    assert client.get("/entities/sources").json() == {
        "items": [{"source": "git", "count": 1}],
        "total": 1,
    }
    assert catalog.source_calls == 1


def test_entity_sources_empty_set_skips_the_query():
    catalog = FakeCatalog()
    client = _mount(catalog=catalog, opa=FakeOpa(known_classifications=set()))
    assert client.get("/entities/sources").json() == {"items": [], "total": 0}
    assert catalog.source_calls == 0


def test_get_entity_404():
    client = _mount()
    resp = client.get("/entities/missing")
    assert resp.status_code == 404


def _access_fields(entity_id: str = "e1", classification: str = "internal") -> dict[str, Any]:
    return {
        "entity_id": entity_id,
        "tenant": "default",
        "classification": classification,
        "source": "git",
        "source_uri": f"git://x/{entity_id}",
    }


def test_tombstone_returns_updated_row():
    catalog = FakeCatalog(
        access_fields=_access_fields("e1", "internal"),
        tombstone_result={
            "entity_id": "e1",
            "tenant": "default",
            "source": "git",
            "source_uri": "git://x/y",
            "title": "y",
            "classification": "internal",
            "freshness_state": "fresh",
            "updated_at": datetime(2026, 6, 11),
            "tombstoned_at": datetime(2026, 6, 11),
        },
    )
    opa = FakeOpa()
    client = _mount(catalog=catalog, opa=opa)

    resp = client.delete("/entities/e1")

    assert resp.status_code == 200
    assert resp.json()["tombstoned_at"] is not None
    assert catalog.tombstone_calls == [
        {"tenant": "default", "entity_id": "e1", "expected_classification": "internal"}
    ]
    assert len(opa.entitle_calls) == 1
    assert opa.entitle_calls[0]["request"]["tool"] == "entity.tombstone"
    assert opa.entitle_calls[0]["candidates"] == [_access_fields("e1", "internal")]
    assert client.app.state.audit_pool.actions() == [("local-dev", "entity.tombstone", "allow")]


def test_tombstone_denied_answers_like_missing_and_audits_entitlement_deny():
    catalog = FakeCatalog(access_fields=_access_fields("secret", "confidential:legal"))
    opa = FakeOpa(deny_classifications={"confidential:legal"})
    client = _mount(catalog=catalog, opa=opa)

    denied = client.delete("/entities/secret", headers={"x-correlation-id": "corr-deny-1"})
    missing = _mount().delete("/entities/missing")

    assert denied.status_code == 404
    assert denied.json() == missing.json() == {"detail": "entity not found"}
    assert "confidential" not in denied.text
    assert catalog.tombstone_calls == []
    rows = client.app.state.audit_pool.rows
    assert len(rows) == 1
    row = rows[0]
    assert row[0] == "corr-deny-1"
    assert row[6] == "entity.tombstone"
    assert row[7] == "secret"
    assert row[8] == "deny"
    assert row[9] == "classification_restricted"
    assert row[10] == "opencg.entitlement"
    assert row[11] == "rev-test"


def test_tombstone_404():
    opa = FakeOpa()
    catalog = FakeCatalog()  # access_fields is None by default
    client = _mount(catalog=catalog, opa=opa)

    resp = client.delete("/entities/missing")

    assert resp.status_code == 404
    assert resp.json() == {"detail": "entity not found"}
    assert opa.entitle_calls == []
    assert catalog.tombstone_calls == []
    assert client.app.state.audit_pool.rows == []


def test_tombstone_fails_closed_when_policy_unavailable():
    catalog = FakeCatalog(access_fields=_access_fields("secret", "confidential:legal"))
    opa = FakeOpa(entitle_unavailable=True)
    client = _mount(catalog=catalog, opa=opa)

    resp = client.delete("/entities/secret")

    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "policy_unavailable"
    assert catalog.tombstone_calls == []
    assert client.app.state.audit_pool.rows == []


def test_tombstone_reclassification_race_answers_404_without_allow_row():
    catalog = FakeCatalog(
        access_fields=_access_fields("e1", "internal"),
        tombstone_result=None,  # simulated reclassification between lookup and UPDATE
    )
    client = _mount(catalog=catalog)

    resp = client.delete("/entities/e1")

    assert resp.status_code == 404
    assert resp.json() == {"detail": "entity not found"}
    assert catalog.tombstone_calls == [
        {"tenant": "default", "entity_id": "e1", "expected_classification": "internal"}
    ]
    assert client.app.state.audit_pool.rows == []


def test_tombstone_deny_audit_write_failure_answers_500():
    class _BrokenAuditPool:
        def acquire(self):
            raise RuntimeError("audit db down")

    catalog = FakeCatalog(access_fields=_access_fields("secret", "confidential:legal"))
    opa = FakeOpa(deny_classifications={"confidential:legal"})
    client = _mount(
        catalog=catalog,
        opa=opa,
        audit_pool=_BrokenAuditPool(),
        raise_server_exceptions=False,
    )

    resp = client.delete("/entities/secret")

    assert resp.status_code == 500
    assert catalog.tombstone_calls == []


# ---------------------------------------------------------------------------
# Descriptions (add-entity-descriptions)
# ---------------------------------------------------------------------------


def _described_row(**overrides: Any) -> dict[str, Any]:
    row = {
        "entity_id": "p1",
        "tenant": "default",
        "source": "git",
        "source_uri": "git://x/policy.md",
        "source_revision": "abc",
        "parent_entity_id": None,
        "title": "Policy",
        "body": "full body",
        "content_hash": "h",
        "classification": "internal",
        "freshness_state": "fresh",
        "metadata": {"description_source": "front_matter", "front_matter": {"doc_type": "policy"}},
        "description": "How employees report suspected wrongdoing.",
        "owner": "Chief Human Resources Officer",
        "doc_type": "policy",
        "created_at": datetime(2026, 6, 11),
        "updated_at": datetime(2026, 6, 11),
        "ingested_at": datetime(2026, 6, 11),
        "last_verified_at": datetime(2026, 6, 11),
        "tombstoned_at": None,
        "lineage": {
            "parent": None,
            "children": [
                {
                    "entity_id": "c1",
                    "title": "Policy (chunk 0)",
                    "source_uri": "git://x/policy.md#chunk=0",
                    "description": "The chunk's own lead.",
                },
                {"entity_id": "c2", "title": "Policy (chunk 1)", "source_uri": "u#chunk=1"},
            ],
        },
    }
    row.update(overrides)
    return row


def test_entity_reads_return_description_owner_and_doc_type():
    catalog = FakeCatalog(get_result=_described_row())
    catalog.rows = [_described_row()]
    client = _mount(catalog=catalog)

    detail = client.get("/entities/p1").json()
    assert detail["description"] == "How employees report suspected wrongdoing."
    assert detail["owner"] == "Chief Human Resources Officer"
    assert detail["doc_type"] == "policy"
    assert detail["lineage"]["children"][0]["description"] == "The chunk's own lead."
    assert detail["lineage"]["children"][1]["description"] is None

    item = client.get("/entities").json()["items"][0]
    assert (item["description"], item["owner"], item["doc_type"]) == (
        "How employees report suspected wrongdoing.",
        "Chief Human Resources Officer",
        "policy",
    )


def test_older_rows_return_null_descriptions():
    # The default list row predates the change: no description, owner or doc_type keys.
    item = _mount().get("/entities").json()["items"][0]
    assert item["description"] is None and item["owner"] is None and item["doc_type"] is None


def test_hidden_entity_hides_its_description():
    secret = _described_row(
        entity_id="secret",
        classification="confidential:legal",
        description="Settlement terms for the privileged matter.",
    )
    catalog = FakeCatalog(get_result=secret)
    catalog.rows.append(secret)
    client = _mount(catalog=catalog, opa=FakeOpa(deny_classifications={"confidential:legal"}))
    detail = client.get("/entities/secret")
    assert detail.status_code == 404
    assert "Settlement" not in detail.text
    listed = client.get("/entities")
    assert [i["entity_id"] for i in listed.json()["items"]] == ["e1"]
    assert "Settlement" not in listed.text


def test_admin_edits_a_description():
    catalog = FakeCatalog(get_result=_described_row())
    opa = FakeOpa()
    client = _mount(catalog=catalog, opa=opa)
    resp = client.patch(
        "/entities/p1",
        json={"description": "  Steps for reversing an NSF fee.  "},
        headers={"x-correlation-id": "corr-9"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["description"] == "Steps for reversing an NSF fee."
    [edit] = catalog.edits
    assert edit["text"] == "Steps for reversing an NSF fee."  # trimmed
    assert edit["entity_id"] == "p1"
    assert edit["correlation_id"] == "corr-9"
    assert edit["principal"]
    assert edit["on_conn"] is not None  # the access audit row joins the transaction
    assert {
        "principal": edit["principal"],
        "action": "entity.edit",
        "resource": "p1",
    } in opa.decide_calls
    assert opa.entitle_calls, "the entity's entitlement must be checked"


def test_admin_resets_a_description():
    catalog = FakeCatalog(get_result=_described_row())
    resp = _mount(catalog=catalog).patch("/entities/p1", json={"description": None})
    assert resp.status_code == 200
    assert catalog.edits[0]["text"] is None
    assert resp.json()["description"] == "derived text"


def test_reader_cannot_edit():
    catalog = FakeCatalog(get_result=_described_row())
    client = _mount(catalog=catalog, opa=FakeOpa(deny_actions={"entity.edit"}))
    resp = client.patch("/entities/p1", json={"description": "New text for it."})
    assert resp.status_code == 403
    assert catalog.edits is None


def test_hidden_entity_cannot_be_edited():
    catalog = FakeCatalog(get_result=_described_row(classification="confidential:legal"))
    client = _mount(catalog=catalog, opa=FakeOpa(deny_classifications={"confidential:legal"}))
    resp = client.patch("/entities/p1", json={"description": "New text for it."})
    assert resp.status_code == 404
    assert catalog.edits is None


def test_missing_entity_edit_is_404():
    resp = _mount().patch("/entities/missing", json={"description": "New text."})
    assert resp.status_code == 404


def test_tombstoned_entity_edit_is_409():
    catalog = FakeCatalog(get_result=_described_row(tombstoned_at=datetime(2026, 6, 12)))
    resp = _mount(catalog=catalog).patch("/entities/p1", json={"description": "New text."})
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "tombstoned"
    assert catalog.edits is None


@pytest.mark.parametrize(
    "body",
    [
        {"description": "   "},
        {"description": "x" * 301},
        {"description": "two\nlines"},
        {"description": 42},
        {"description": "ok", "owner": "me"},
        {},
        ["description"],
        None,
    ],
)
def test_invalid_description_is_422(body):
    catalog = FakeCatalog(get_result=_described_row())
    resp = _mount(catalog=catalog).patch("/entities/p1", json=body)
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "invalid_arguments"
    assert catalog.edits is None


def test_300_characters_is_accepted():
    catalog = FakeCatalog(get_result=_described_row())
    resp = _mount(catalog=catalog).patch("/entities/p1", json={"description": "x" * 300})
    assert resp.status_code == 200


# ---------------------------------------------------------------------------
# Understandings and ratings (add-document-understanding)
# ---------------------------------------------------------------------------

_UNDERSTANDING = (
    "A whistleblowing policy that tells staff how to report suspected wrongdoing "
    "in confidence and who handles reports."
)


def _understood_row(**overrides: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {"quality_score": 4.2, "quality_rating_count": 5, **overrides}
    return _described_row(
        understanding=_UNDERSTANDING,
        understanding_meta={
            "model": "gemma4:31b",
            "provider": "ollama-cloud",
            "prompt_version": "understanding-v1",
            "generated_at": "2026-12-11T09:00:00+00:00",
            "content_hash": "h",
            "understanding_hash": "abc",
            "tokens_in": 1800,
            "tokens_out": 140,
            "input_truncated": True,
            "clipped": False,
        },
        **fields,
    )


def _rated(score: int = 4) -> dict[str, Any]:
    return {
        "quality_score": 4.33,
        "quality_rating_count": 3,
        "my_rating": {"score": score, "comment": None, "created_at": datetime(2026, 12, 11)},
    }


def test_reader_rates_an_understanding():
    from opencg_shared import metrics

    labels = {"tenant": "default", "score": "4"}
    before = metrics.REGISTRY.get_sample_value("opencg_understanding_ratings_total", labels) or 0
    catalog = FakeCatalog(get_result=_understood_row(), rate_result=_rated(4))
    opa = FakeOpa()
    client = _mount(catalog=catalog, opa=opa)
    resp = client.post(
        "/entities/p1/understanding/rating",
        json={"score": 4, "comment": "  Misses the escalation step.  "},
        headers={"x-correlation-id": "corr-7"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["my_rating"]["score"] == 4
    assert body["quality_score"] == 4.33
    assert body["quality_rating_count"] == 3
    [rating] = catalog.ratings
    assert rating["score"] == 4
    assert rating["comment"] == "Misses the escalation step."
    assert rating["correlation_id"] == "corr-7"
    assert rating["on_conn"] is not None  # the access audit row joins the transaction
    assert {
        "principal": rating["principal"],
        "action": "entity.rate",
        "resource": "p1",
    } in opa.decide_calls
    assert opa.entitle_calls, "the entity's entitlement must be checked"
    after = metrics.REGISTRY.get_sample_value("opencg_understanding_ratings_total", labels)
    assert after == before + 1


def test_hidden_document_cannot_be_rated():
    catalog = FakeCatalog(
        get_result=_understood_row(classification="confidential:legal"), rate_result=_rated()
    )
    client = _mount(catalog=catalog, opa=FakeOpa(deny_classifications={"confidential:legal"}))
    resp = client.post("/entities/p1/understanding/rating", json={"score": 4})
    assert resp.status_code == 404
    assert catalog.ratings is None


def test_a_role_without_entity_rate_is_403():
    catalog = FakeCatalog(get_result=_understood_row(), rate_result=_rated())
    client = _mount(catalog=catalog, opa=FakeOpa(deny_actions={"entity.rate"}))
    resp = client.post("/entities/p1/understanding/rating", json={"score": 4})
    assert resp.status_code == 403
    assert catalog.ratings is None


def test_missing_document_rating_is_404():
    resp = _mount().post("/entities/missing/understanding/rating", json={"score": 3})
    assert resp.status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"score": 0},
        {"score": 6},
        {"score": 3, "stars": 3},
        {"score": "3"},
        {"score": 3.5},
        {"score": True},
        {"score": 3, "comment": "x" * 501},
        {"score": 3, "comment": 7},
        {"comment": "no score"},
        {},
        [3],
        None,
    ],
)
def test_invalid_rating_is_422(body):
    catalog = FakeCatalog(get_result=_understood_row(), rate_result=_rated())
    resp = _mount(catalog=catalog).post("/entities/p1/understanding/rating", json=body)
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "invalid_arguments"
    assert catalog.ratings is None


def test_500_character_comment_is_accepted():
    catalog = FakeCatalog(get_result=_understood_row(), rate_result=_rated())
    resp = _mount(catalog=catalog).post(
        "/entities/p1/understanding/rating", json={"score": 2, "comment": "x" * 500}
    )
    assert resp.status_code == 200


@pytest.mark.parametrize("code", ["no_understanding", "not_a_document", "tombstoned"])
def test_rating_conflicts_are_409(code):
    from opencg_pipeline.storage.catalog import RatingConflict

    catalog = FakeCatalog(
        get_result=_understood_row(), rate_result=RatingConflict(code, "can't rate")
    )
    resp = _mount(catalog=catalog).post("/entities/p1/understanding/rating", json={"score": 3})
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == code


def test_detail_has_understanding_quality_and_my_rating():
    catalog = FakeCatalog(
        get_result=_understood_row(),
        my_rating_result={"score": 3, "comment": "ok", "created_at": datetime(2026, 12, 11)},
    )
    body = _mount(catalog=catalog).get("/entities/p1").json()
    assert body["understanding"] == _UNDERSTANDING
    assert body["my_rating"]["score"] == 3
    assert (body["quality_score"], body["quality_rating_count"]) == (4.2, 5)
    meta = body["understanding_meta"]
    assert meta["model"] == "gemma4:31b"
    assert meta["prompt_version"] == "understanding-v1"
    assert meta["input_truncated"] is True and meta["clipped"] is False
    for hidden in ("tokens_in", "tokens_out", "content_hash", "understanding_hash"):
        assert hidden not in meta
    assert catalog.my_rating_kwargs["understanding"] == _UNDERSTANDING
    assert catalog.my_rating_kwargs["principal"]


def test_older_rows_have_no_understanding_or_score():
    body = _mount(catalog=FakeCatalog(get_result=_described_row())).get("/entities/p1").json()
    assert body["understanding"] is None and body["understanding_meta"] is None
    assert body["my_rating"] is None
    assert (body["quality_score"], body["quality_rating_count"]) == (None, 0)


def test_hidden_document_hides_its_understanding():
    secret = _understood_row(
        entity_id="secret", classification="confidential:legal", quality_score=1.5
    )
    catalog = FakeCatalog(get_result=secret)
    client = _mount(catalog=catalog, opa=FakeOpa(deny_classifications={"confidential:legal"}))
    resp = client.get("/entities/secret")
    assert resp.status_code == 404
    assert "whistleblowing" not in resp.text


def test_list_items_carry_quality_and_accept_sort_and_quality_max():
    catalog = FakeCatalog()
    catalog.rows = [_understood_row()]
    client = _mount(catalog=catalog)
    resp = client.get("/entities", params={"sort": "quality", "quality_max": 2.5})
    assert resp.status_code == 200
    item = resp.json()["items"][0]
    assert (item["quality_score"], item["quality_rating_count"]) == (4.2, 5)
    assert catalog.last_list_kwargs["sort"] == "quality"
    assert catalog.last_list_kwargs["quality_max"] == 2.5


@pytest.mark.parametrize("params", [{"sort": "stars"}, {"quality_max": 6}, {"quality_max": 0}])
def test_list_rejects_unknown_sort_and_out_of_range_quality(params):
    assert _mount().get("/entities", params=params).status_code == 422


# ---------------------------------------------------------------------------
# Vector search
# ---------------------------------------------------------------------------


def test_vector_search_happy_path():
    vector = FakeVector(
        hits=[
            VectorHit(
                entity_id="g1",
                score=0.99,
                payload={
                    "source": "git",
                    "source_uri": "git://x/y",
                    "title": "y",
                    "text": "this is a snippet" * 5,
                    "classification": "internal",
                },
                collection="default__git",
            )
        ]
    )
    client = _mount(vector=vector)

    resp = client.post("/search/vector", json={"query": "hello", "top_k": 10})

    assert resp.status_code == 200
    body = resp.json()
    assert body["model"] == "m"
    assert body["provider"] == "ollama"
    assert body["tokens_in"] == 7
    assert body["hits"][0]["entity_id"] == "g1"
    assert body["hits"][0]["collection"] == "default__git"
    # Snippet is normalised and length-capped.
    assert "snippet" in body["hits"][0]


def _vhit(eid: str, score: float) -> VectorHit:
    return VectorHit(
        entity_id=eid,
        score=score,
        payload={"source": "git", "source_uri": f"git://x/{eid}", "text": eid},
        collection="default__git",
    )


def test_vector_search_hits_name_their_document():
    passage = _vhit("chunk-3", 0.9)
    passage.payload |= {"parent_entity_id": "doc-d", "chunk_index": 3}
    stray = _vhit("odd", 0.7)
    stray.payload |= {"parent_entity_id": "", "chunk_index": True}
    hits = [passage, _vhit("whole", 0.8), stray]
    client = _mount(vector=FakeVector(hits=hits))

    resp = client.post("/search/vector", json={"query": "hello", "top_k": 10})

    assert resp.status_code == 200
    body = resp.json()["hits"]
    assert [h["entity_id"] for h in body] == ["chunk-3", "whole", "odd"]
    assert [h["score"] for h in body] == [0.9, 0.8, 0.7]
    assert [(h["parent_entity_id"], h["chunk_index"]) for h in body] == [
        ("doc-d", 3),
        (None, None),
        (None, None),
    ]


def test_vector_search_drops_tombstoned_entities():
    vector = FakeVector(hits=[_vhit("live", 0.9), _vhit("dead", 0.8)])
    client = _mount(vector=vector, catalog=FakeCatalog(tombstoned=frozenset({"dead"})))

    resp = client.post("/search/vector", json={"query": "hello", "top_k": 10})

    assert resp.status_code == 200
    assert [h["entity_id"] for h in resp.json()["hits"]] == ["live"]
    assert client.app.state.tracer.attributes["tombstoned_filtered"] == 1


def test_vector_search_refills_top_k_from_the_overfetch():
    hits = [_vhit(f"e{i:02d}", 1 - i / 100) for i in range(20)]
    tombstoned = frozenset({"e01", "e04", "e07"})
    vector = FakeVector(hits=hits)
    client = _mount(vector=vector, catalog=FakeCatalog(tombstoned=tombstoned))

    resp = client.post("/search/vector", json={"query": "hello", "top_k": 10})

    ids = [h["entity_id"] for h in resp.json()["hits"]]
    assert vector.limits == [20]  # one round is enough
    assert len(ids) == 10
    assert not tombstoned & set(ids)
    assert ids == sorted(ids)  # score order preserved
    assert client.app.state.tracer.attributes["scan_rounds"] == 1


# --- entitled vector search (fix-entitled-list-paging, design D4) ------------


def _chit(eid: str, score: float, classification: str) -> VectorHit:
    h = _vhit(eid, score)
    h.payload["classification"] = classification
    return h


def test_vector_search_reader_gets_a_full_result():
    # 13 of the 20 nearest points are confidential; a reader still gets 20.
    hits = [_chit(f"c{i:02d}", 1 - i / 100, "confidential:compliance") for i in range(13)]
    hits += [_chit(f"v{i:02d}", 0.8 - i / 100, "internal") for i in range(30)]
    vector = FakeVector(hits=hits)
    opa = _reader_opa()
    client = _mount(vector=vector, opa=opa)

    resp = client.post("/search/vector", json={"query": "wire transfer limits", "top_k": 20})

    body = resp.json()
    assert len(body["hits"]) == 20
    assert {h["classification"] for h in body["hits"]} == {"internal"}
    assert [h["score"] for h in body["hits"]] == sorted(
        (h["score"] for h in body["hits"]), reverse=True
    )
    assert vector.last_classifications == frozenset({"public", "internal"})
    assert opa.entitlement_calls == 1
    attrs = client.app.state.tracer.attributes
    assert attrs["entitled_classifications"] == 2
    assert attrs["policy_revision"] == "rev-test"


def test_vector_search_tombstones_trigger_a_refill():
    hits = [_vhit(f"e{i:02d}", 1 - i / 100) for i in range(60)]
    tombstoned = frozenset(f"e{i:02d}" for i in range(25))  # 25 of the first 40
    vector = FakeVector(hits=hits)
    client = _mount(vector=vector, catalog=FakeCatalog(tombstoned=tombstoned))

    resp = client.post("/search/vector", json={"query": "q", "top_k": 10})

    ids = [h["entity_id"] for h in resp.json()["hits"]]
    assert ids == [f"e{i:02d}" for i in range(25, 35)]
    assert vector.limits == [20, 40]
    attrs = client.app.state.tracer.attributes
    assert attrs["scan_rounds"] == 2
    assert attrs["tombstoned_filtered"] == 25


def test_vector_search_refill_stops_at_the_scan_limit():
    hits = [_vhit(f"e{i:04d}", 1 - i / 10000) for i in range(1500)]
    vector = FakeVector(hits=hits)
    # Everything is tombstoned: the route gives up after scanning 1,000 points.
    client = _mount(
        vector=vector, catalog=FakeCatalog(tombstoned=frozenset(h.entity_id for h in hits))
    )

    resp = client.post("/search/vector", json={"query": "q", "top_k": 100})

    assert resp.json()["hits"] == []
    assert vector.limits == [200, 400, 800, 1000]


def test_vector_search_refill_stops_when_the_index_is_exhausted():
    hits = [_vhit(f"e{i:02d}", 1 - i / 100) for i in range(15)]
    vector = FakeVector(hits=hits)
    client = _mount(vector=vector, catalog=FakeCatalog(tombstoned=frozenset({"e00", "e01"})))

    resp = client.post("/search/vector", json={"query": "q", "top_k": 10})

    assert len(resp.json()["hits"]) == 10
    assert vector.limits == [20]


def test_vector_search_drops_a_stale_payload():
    # Qdrant says internal; the catalogue (source of truth) says confidential:legal.
    hits = [_chit("stale", 0.9, "internal"), _chit("ok", 0.8, "internal")]
    catalog = FakeCatalog(classification_of={"stale": "confidential:legal"})
    client = _mount(vector=FakeVector(hits=hits), catalog=catalog, opa=_reader_opa())

    resp = client.post("/search/vector", json={"query": "q", "top_k": 5})

    assert [h["entity_id"] for h in resp.json()["hits"]] == ["ok"]
    assert client.app.state.tracer.attributes["entitlement_filtered"] == 1


def test_vector_search_reports_the_catalogue_classification():
    hits = [_chit("g1", 0.9, "public")]
    catalog = FakeCatalog(classification_of={"g1": "internal"})
    resp = _mount(vector=FakeVector(hits=hits), catalog=catalog).post(
        "/search/vector", json={"query": "q", "top_k": 5}
    )
    assert resp.json()["hits"][0]["classification"] == "internal"


def test_vector_search_with_no_entitled_classification_embeds_nothing():
    embeddings = FakeEmbeddings()
    vector = FakeVector(hits=[_vhit("g1", 0.9)])
    client = _mount(vector=vector, embeddings=embeddings, opa=FakeOpa(known_classifications=set()))

    resp = client.post("/search/vector", json={"query": "q", "top_k": 5})

    assert resp.status_code == 200
    assert resp.json()["hits"] == []
    assert resp.json()["tokens_in"] == 0
    assert embeddings.calls == 0
    assert vector.limits == []


def test_vector_search_policy_outage_embeds_nothing():
    embeddings = FakeEmbeddings()
    client = _mount(embeddings=embeddings, opa=FakeOpa(entitle_unavailable=True))

    resp = client.post("/search/vector", json={"query": "q", "top_k": 5})

    assert resp.status_code == 503
    assert resp.json()["detail"] == _GENERIC_503
    assert embeddings.calls == 0


def test_vector_search_rejects_top_k_cap_violation():
    client = _mount()
    resp = client.post("/search/vector", json={"query": "x", "top_k": 500})
    assert resp.status_code == 422


def test_vector_search_rejects_empty_query():
    client = _mount()
    resp = client.post("/search/vector", json={"query": "", "top_k": 5})
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Ingestion proxies
# ---------------------------------------------------------------------------


def _ingestion_client_with(handler):
    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(base_url="http://upstream", transport=transport, timeout=5.0)


def test_proxy_connectors_pass_through():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/connectors"
        return httpx.Response(200, json=[{"name": "git", "supported": True}])

    client = _mount(ingestion_client=_ingestion_client_with(handler))
    resp = client.get("/ingestion/connectors")
    assert resp.status_code == 200
    assert resp.json() == [{"name": "git", "supported": True}]


def test_proxy_run_git_forwards_body():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["body"] = request.content
        return httpx.Response(200, json={"run_id": "r1", "status": "queued"})

    client = _mount(ingestion_client=_ingestion_client_with(handler))
    resp = client.post("/ingestion/git/run", json={"repo_url": "https://github.com/a/b"})
    assert resp.status_code == 200
    assert resp.json() == {"run_id": "r1", "status": "queued"}
    assert captured["path"] == "/run/git"
    assert b"repo_url" in captured["body"]


def test_proxy_runs_recent():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[{"run_id": "r1", "status": "succeeded"}])

    client = _mount(ingestion_client=_ingestion_client_with(handler))
    resp = client.get("/ingestion/runs/recent")
    assert resp.status_code == 200
    assert resp.json() == [{"run_id": "r1", "status": "succeeded"}]


def test_proxy_translates_upstream_500_to_502():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    client = _mount(ingestion_client=_ingestion_client_with(handler))
    resp = client.get("/ingestion/connectors")
    assert resp.status_code == 502
    assert resp.json()["detail"]["upstream_status"] == 500


def test_proxy_translates_unreachable_to_502():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    client = _mount(ingestion_client=_ingestion_client_with(handler))
    resp = client.post("/ingestion/git/run", json={"repo_url": "https://x"})
    assert resp.status_code == 502
    assert resp.json()["detail"]["upstream"] == "unreachable"


def test_proxy_forwards_4xx_as_is():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "bad repo url"})

    client = _mount(ingestion_client=_ingestion_client_with(handler))
    resp = client.post("/ingestion/git/run", json={"repo_url": "not-a-url"})
    assert resp.status_code == 400
    assert resp.json()["detail"] == {"error": "bad repo url"}


def test_proxy_runs_passes_paging_and_filters_through():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["query"] = dict(request.url.params)
        return httpx.Response(200, json={"runs": [], "next_before": None})

    client = _mount(ingestion_client=_ingestion_client_with(handler))
    resp = client.get(
        "/ingestion/runs",
        params={"limit": "20", "before": "abc", "source": "handbook", "status": "failed", "x": "1"},
    )
    assert resp.status_code == 200
    assert resp.json() == {"runs": [], "next_before": None}
    assert captured["path"] == "/runs"
    assert captured["query"] == {
        "limit": "20",
        "before": "abc",
        "source": "handbook",
        "status": "failed",
    }


def test_proxy_runs_forwards_a_bad_query_as_400():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"code": "invalid_cursor"})

    client = _mount(ingestion_client=_ingestion_client_with(handler))
    assert client.get("/ingestion/runs", params={"before": "x"}).status_code == 400


def test_run_history_unavailable_503_reaches_the_client_as_503():
    body = {"detail": {"code": "run_history_unavailable", "message": "run history is unavailable"}}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json=body)

    client = _mount(ingestion_client=_ingestion_client_with(handler))
    resp = client.post("/ingestion/git/run", json={"repo_url": "https://github.com/a/b"})
    assert resp.status_code == 503
    assert resp.json()["detail"] == body


def test_other_upstream_5xx_still_become_502_on_run_start():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    client = _mount(ingestion_client=_ingestion_client_with(handler))
    assert client.post("/ingestion/git/run", json={"repo_url": "https://x"}).status_code == 502


def test_run_history_needs_ingestion_read():
    called = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(request)
        return httpx.Response(200, json={"runs": [], "next_before": None})

    client = _mount(
        ingestion_client=_ingestion_client_with(handler),
        opa=FakeOpa(deny_actions={"ingestion.read"}),
    )
    assert client.get("/ingestion/runs").status_code == 403
    assert called == []


def _mount_ontology(ingestion_client: httpx.AsyncClient) -> TestClient:
    from opencg_pipeline.graph import ontology_routes

    app = guarded_app()
    app.include_router(ontology_routes.router)
    app.state.cfg = openCGConfig()
    app.state.ingestion_client = ingestion_client
    return TestClient(app)


def test_kind_induction_is_forwarded_to_ingestion():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["body"] = request.content
        return httpx.Response(202, json={"status": "accepted", "source": "git://handbook/"})

    client = _mount_ontology(_ingestion_client_with(handler))
    resp = client.post("/graph/kinds/induce", json={"source": "handbook"})
    assert resp.status_code == 202
    assert resp.json() == {"status": "accepted", "source": "git://handbook/"}
    assert captured["path"] == "/ontology/induce"
    assert captured["body"] == b'{"source":"handbook"}'


def test_kind_induction_relays_ingestions_409():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"detail": {"code": "extraction_disabled"}})

    client = _mount_ontology(_ingestion_client_with(handler))
    resp = client.post("/graph/kinds/induce", json={"source": "handbook"})
    assert resp.status_code == 409
    assert resp.json()["detail"]["detail"]["code"] == "extraction_disabled"
