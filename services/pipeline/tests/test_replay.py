"""Unit tests for audit replay: reconstruct, rerun, diff, withholding and metering."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from opencg_pipeline import replay
from opencg_pipeline.providers import EmbeddingResult
from opencg_pipeline.storage.catalog import CatalogHit
from opencg_pipeline.storage.vector import VectorHit, VectorSearchHits
from opencg_pipeline.util import hash_context, sha256_text, snapshot_fingerprint
from opencg_shared import IdentityContext, openCGConfig
from opencg_shared.auth import AuthenticatedIdentity
from opencg_shared.metrics import AUDIT_REPLAYS, TOKENS
from opencg_shared.testing import FakeOpa
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter


def _recorded_row(
    *,
    entity_ids: list[str] | None = None,
    texts: dict[str, str] | None = None,
    scores: dict[str, float] | None = None,
    decisions: list[dict[str, Any]] | None = None,
    snapshot_id: str | None = "rs1:abc123",
    intent_plan: dict[str, Any] | None = None,
    retriever_versions: dict[str, Any] | None = None,
    principal: str = "bob",
    roles: list[str] | None = None,
    tenant: str = "default",
    auth_method: str = "oidc",
    context_hash: str | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    eids = ["e1", "e2"] if entity_ids is None else entity_ids
    txt = texts if texts is not None else {"e1": "hello alpha", "e2": "hello beta"}
    sc = scores if scores is not None else {eid: 1.0 / (61 + i) for i, eid in enumerate(eids)}
    if decisions is None:
        decisions = [
            {
                "entity_id": eid,
                "decision": "include",
                "tokens": 3,
                "score": sc[eid],
                "text_sha256": sha256_text(txt[eid]),
            }
            for eid in eids
        ]
    included = [
        {"entity_id": eid, "score": sc[eid], "text": txt[eid]}
        for eid in eids
        if any(d.get("entity_id") == eid and d.get("decision") == "include" for d in decisions)
    ]
    final_ids = [f["entity_id"] for f in included]
    final_hash = context_hash if context_hash is not None else hash_context(included)
    texts_by_sha = {sha256_text(txt[eid]): txt[eid] for eid in final_ids if eid in txt}
    row = {
        "id": 42,
        "created_at": datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        "correlation_id": "c-42",
        "tenant": tenant,
        "principal": principal,
        "roles": ["reader"] if roles is None else roles,
        "tool": "retrieve_for_context",
        "query": "what is alpha",
        "intent_plan": (
            {"mvp": "hybrid_only", "request": {"top_k": 5, "token_budget": 1000, "filters": {}}}
            if intent_plan is None
            else intent_plan
        ),
        "retriever_versions": (
            {"pipeline": "0.1.0", "policy_revision": "rev-test"}
            if retriever_versions is None
            else retriever_versions
        ),
        "vector_collection": "opencg_git",
        "vector_snapshot_id": snapshot_id,
        "candidate_ids": eids,
        "candidate_decisions": decisions,
        "final_entity_ids": final_ids,
        "fragment_provenance": {
            eid: {
                "title": f"Title {eid}",
                "source": "git",
                "source_uri": f"git://repo/{eid}.md",
                "classification": "public",
            }
            for eid in final_ids
        },
        "final_context_hash": final_hash,
        "outcome": "ok",
        "auth_method": auth_method,
    }
    return row, texts_by_sha


# --- reconstruct ------------------------------------------------------------------------


def test_reconstruct_verified_with_stored_text():
    row, texts = _recorded_row()
    res = replay.reconstruct(row, texts)
    assert res.outcome == "verified"
    assert res.recomputed_context_hash == row["final_context_hash"]
    assert [f["entity_id"] for f in res.fragments] == ["e1", "e2"]
    assert res.fragments[0]["text"] == "hello alpha"


def test_reconstruct_verified_empty_window():
    row, texts = _recorded_row(
        entity_ids=["e1"],
        decisions=[{"entity_id": "e1", "decision": "deny", "reason": "denied", "score": 0.5}],
        context_hash=hash_context([]),
    )
    res = replay.reconstruct(row, texts)
    assert res.outcome == "verified"
    assert res.recomputed_context_hash == hash_context([])
    assert res.fragments == []


def test_reconstruct_diverged_on_hash_mismatch():
    row, texts = _recorded_row(context_hash="0" * 64)
    res = replay.reconstruct(row, texts)
    assert res.outcome == "diverged"
    assert res.recomputed_context_hash != row["final_context_hash"]


def test_reconstruct_diverged_when_context_text_missing():
    row, texts = _recorded_row()
    # Drop one stored text row.
    texts.pop(sha256_text("hello beta"))
    res = replay.reconstruct(row, texts)
    assert res.outcome == "diverged"
    assert res.recomputed_context_hash is None
    assert res.summary["missing_entity_ids"] == ["e2"]


def test_reconstruct_unverifiable_without_rs1_snapshot_id():
    row, texts = _recorded_row(snapshot_id=None)
    res = replay.reconstruct(row, texts)
    assert res.outcome == "unverifiable"
    assert res.recomputed_context_hash is None
    assert res.fragments == []


def test_reconstruct_unverifiable_without_decision_scores():
    row, texts = _recorded_row(
        decisions=[
            {
                "entity_id": "e1",
                "decision": "include",
                "tokens": 3,
                "text_sha256": sha256_text("hello alpha"),
            }
        ],
        entity_ids=["e1"],
    )
    res = replay.reconstruct(row, texts)
    assert res.outcome == "unverifiable"
    assert res.fragments == []


# --- withholding ------------------------------------------------------------------------


class _LiveCatalog:
    def __init__(self, entities: dict[str, dict[str, Any]]) -> None:
        self._entities = entities
        self.calls: list[tuple[str, list[str]]] = []

    async def live_entities_for_entitlement(
        self, *, tenant: str, entity_ids: list[str]
    ) -> dict[str, dict[str, Any]]:
        self.calls.append((tenant, list(entity_ids)))
        return {eid: self._entities[eid] for eid in entity_ids if eid in self._entities}


@pytest.mark.asyncio
async def test_shared_text_uses_each_fragments_own_entitled_provenance():
    row, texts = _recorded_row(
        entity_ids=["pub", "sec", "dead"],
        texts={"pub": "shared text", "sec": "shared text", "dead": "deleted doc"},
    )
    row["fragment_provenance"]["sec"]["classification"] = "confidential:legal"
    assert len(texts) == 2
    rec = replay.reconstruct(row, texts)
    assert rec.outcome == "verified"

    catalog = _LiveCatalog(
        {
            "pub": {
                "entity_id": "pub",
                "classification": "public",
                "source": "git",
                "source_uri": "u/pub",
            },
            "sec": {
                "entity_id": "sec",
                "classification": "confidential:legal",
                "source": "git",
                "source_uri": "u/sec",
            },
            # "dead" omitted -> tombstoned or deleted
        }
    )
    opa = FakeOpa(deny_classifications={"confidential:legal"})
    replayer = AuthenticatedIdentity(
        identity=IdentityContext(principal="alice", roles=("admin",), tenant="default"),
        auth_method="oidc",
    )

    visible = await replay.withhold_fragments(
        rec.fragments,
        catalog=catalog,
        opa=opa,
        replayer=replayer,
        correlation_id="c-w",
        recorded_provenance=row["fragment_provenance"],
    )
    assert len(opa.entitle_calls) == 2
    assert {c["entity_id"] for c in opa.entitle_calls[0]["candidates"]} == {"pub", "sec"}
    assert [c["entity_id"] for c in opa.entitle_calls[1]["candidates"]] == ["pub"]

    by_id = {f["entity_id"]: f for f in visible}
    assert by_id["pub"]["text_withheld"] is False
    assert by_id["pub"]["text"] == "shared text"
    assert by_id["pub"]["title"] == "Title pub"
    assert by_id["pub"]["source_uri"] == "git://repo/pub.md"

    for hidden_id in ("sec", "dead"):
        item = by_id[hidden_id]
        assert item["text_withheld"] is True
        assert set(item.keys()) == {"entity_id", "text_sha256", "decision", "text_withheld"}

    # An entitled replayer gets the exact same outcome ("verified").
    opa_full = FakeOpa()
    visible_full = await replay.withhold_fragments(
        rec.fragments,
        catalog=catalog,
        opa=opa_full,
        replayer=replayer,
        correlation_id="c-w2",
        recorded_provenance=row["fragment_provenance"],
    )
    assert rec.outcome == "verified"
    assert visible_full[0]["text"] == visible_full[1]["text"] == "shared text"
    assert visible_full[0]["title"] == "Title pub"
    assert visible_full[1]["title"] == "Title sec"
    assert visible_full[0]["source_uri"] == "git://repo/pub.md"
    assert visible_full[1]["source_uri"] == "git://repo/sec.md"


class _TenantConn:
    """Fake asyncpg connection: `audit_log` and `context_text` rows filtered by tenant."""

    def __init__(self, row: dict[str, Any], texts: dict[str, str], tenant: str) -> None:
        self._row, self._texts, self._tenant = row, texts, tenant

    async def fetchrow(self, sql: str, audit_id: int, tenant: str) -> dict[str, Any] | None:
        return dict(self._row) if tenant == self._tenant and audit_id == self._row["id"] else None

    async def fetch(self, sql: str, tenant: str, shas: list[str]) -> list[dict[str, Any]]:
        if tenant != self._tenant:
            return []
        return [{"text_sha256": k, "text": v} for k, v in self._texts.items() if k in shas]


class _TenantPool:
    def __init__(self, conn: _TenantConn) -> None:
        self._conn = conn

    def acquire(self) -> Any:
        conn = self._conn

        class _Ctx:
            async def __aenter__(self) -> _TenantConn:
                return conn

            async def __aexit__(self, *exc: object) -> None:
                return None

        return _Ctx()


class _TenantCatalog:
    """Like the real lookup: scoped to the caller's tenant, returns each row's tenant."""

    def __init__(self, tenant: str, entities: dict[str, dict[str, Any]]) -> None:
        self._tenant, self._entities = tenant, entities

    async def live_entities_for_entitlement(
        self, *, tenant: str, entity_ids: list[str]
    ) -> dict[str, dict[str, Any]]:
        if tenant != self._tenant:
            return {}
        return {
            e: {**self._entities[e], "tenant": tenant} for e in entity_ids if e in self._entities
        }


class _TenantOpa(FakeOpa):
    """Denies any candidate whose tenant is missing or not the principal's, like the policy."""

    async def entitle(self, *, identity, auth_method, request, candidates):
        cands = list(candidates)
        result = await super().entitle(
            identity=identity, auth_method=auth_method, request=request, candidates=cands
        )
        for c in cands:
            if not c.get("tenant") or c["tenant"] != identity.tenant:
                result.decisions[c["entity_id"]] = replace(
                    result.decisions[c["entity_id"]], allow=False, reason="tenant_mismatch"
                )
        return result


@pytest.mark.asyncio
async def test_replay_reads_text_and_source_in_the_rows_tenant_only():
    from opencg_pipeline.storage.audit import AuditStore

    row, texts = _recorded_row(entity_ids=["e1"], texts={"e1": "alpha body"}, tenant="tenant-a")
    store = AuditStore("postgresql://unused")
    store._pool = _TenantPool(_TenantConn(row, texts, "tenant-a"))  # type: ignore[assignment]
    catalog = _TenantCatalog(
        "tenant-a",
        {"e1": {"classification": "internal", "source": "git", "source_uri": "git://repo/e1.md"}},
    )
    row["fragment_provenance"]["e1"].update(
        classification="internal", source="git", source_uri="git://repo/e1.md"
    )

    async def replay_as(tenant: str) -> list[dict[str, Any]] | None:
        loaded = await store.replay_inputs(42, tenant=tenant)
        if loaded is None:
            return None
        loaded_row, loaded_texts = loaded
        rec = replay.reconstruct(loaded_row, loaded_texts)
        assert rec.outcome == "verified"
        return await replay.withhold_fragments(
            rec.fragments,
            catalog=catalog,
            opa=_TenantOpa(),
            replayer=AuthenticatedIdentity(
                identity=IdentityContext(principal="alice", roles=("admin",), tenant=tenant),
                auth_method="oidc",
            ),
            correlation_id="c-t",
            recorded_provenance=loaded_row["fragment_provenance"],
        )

    (own,) = await replay_as("tenant-a")  # type: ignore[misc]
    assert own["text"] == "alpha body"
    assert own["source_uri"] == "git://repo/e1.md"
    assert own["text_withheld"] is False

    # A tenant-B caller cannot even load tenant A's row (the route answers 404).
    assert await replay_as("tenant-b") is None
    # And a tenant-B caller handed tenant A's texts still gets nothing from the catalogue.
    visible = await replay.withhold_fragments(
        replay.reconstruct(row, texts).fragments,
        catalog=catalog,
        opa=_TenantOpa(),
        replayer=AuthenticatedIdentity(
            identity=IdentityContext(principal="mallory", roles=("admin",), tenant="tenant-b"),
            auth_method="oidc",
        ),
        correlation_id="c-b",
        recorded_provenance=row["fragment_provenance"],
    )
    assert visible[0]["text_withheld"] is True
    assert "text" not in visible[0] and "source_uri" not in visible[0]


# --- rerun & diff -----------------------------------------------------------------------


class _FakeEmbeddings:
    def __init__(self, tokens_in: int = 13) -> None:
        self.tokens_in = tokens_in
        self.calls: list[str] = []

    async def embed(self, text: str) -> EmbeddingResult:
        self.calls.append(text)
        return EmbeddingResult(
            vector=[0.1, 0.2],
            model="nomic-embed-text",
            provider="ollama",
            tokens_in=self.tokens_in,
            cost_usd=0.0,
        )


class _FakeVector:
    def __init__(self, hits: list[VectorHit], collections: list[str] | None = None) -> None:
        self._hits = hits
        self._collections = ["opencg_git"] if collections is None else collections

    async def search(self, *, sources, vector, limit, filters=None, tenant=None):
        return VectorSearchHits(self._hits[:limit], collections=self._collections)


class _FakeCatalog:
    def __init__(self, lexical: list[CatalogHit], live: set[str] | None = None) -> None:
        self._lexical = lexical
        self._live = live if live is not None else {h.entity_id for h in lexical}

    async def entity_states(self, *, entity_ids: list[str]):
        from opencg_pipeline.storage.catalog import EntityState

        live = await self.live_entity_ids(tenant="default", entity_ids=entity_ids)
        return {e: EntityState("default", None, "internal") for e in live}

    async def live_entity_ids(self, *, tenant: str, entity_ids: list[str]) -> set[str]:
        return {eid for eid in entity_ids if eid in self._live}

    async def live_entity_classifications(
        self, *, tenant: str, entity_ids: list[str]
    ) -> dict[str, str]:
        return {eid: "public" for eid in entity_ids if eid in self._live}

    async def supersession_links(self, *, tenant: str, entity_ids: list[str]):
        return {}, {}

    async def lexical_search(self, **_kwargs) -> list[CatalogHit]:
        return list(self._lexical)


def _state(
    *,
    vector_hits: list[VectorHit],
    lexical_hits: list[CatalogHit],
    opa: FakeOpa,
    exporter: InMemorySpanExporter | None = None,
    tokens_in: int = 13,
):
    provider = TracerProvider()
    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    live = {h.entity_id for h in vector_hits} | {h.entity_id for h in lexical_hits}
    return SimpleNamespace(
        cfg=openCGConfig(),
        tracer=provider.get_tracer("opencg-pipeline-test"),
        catalog=_FakeCatalog(lexical_hits, live=live),
        vector=_FakeVector(vector_hits),
        embeddings=_FakeEmbeddings(tokens_in=tokens_in),
        opa=opa,
    )


def _vhit(eid: str, score: float, text: str, classification: str = "internal") -> VectorHit:
    return VectorHit(
        entity_id=eid,
        score=score,
        payload={
            "source": "git",
            "source_uri": f"git://repo/{eid}.md",
            "title": f"Title {eid}",
            "text": text,
            "classification": classification,
        },
        collection="opencg_git",
    )


def _lhit(eid: str, score: float, text: str, classification: str = "internal") -> CatalogHit:
    return CatalogHit(
        entity_id=eid,
        score=score,
        source="git",
        source_uri=f"git://repo/{eid}.md",
        title=f"Title {eid}",
        text=text,
        classification=classification,
    )


@pytest.mark.asyncio
async def test_rerun_same_uses_recorded_identity_and_meters_under_audit_replay():
    exporter = InMemorySpanExporter()
    opa = FakeOpa()
    st = _state(
        vector_hits=[_vhit("e1", 0.9, "hello alpha"), _vhit("e2", 0.8, "hello beta")],
        lexical_hits=[_lhit("e1", 0.9, "hello alpha"), _lhit("e2", 0.8, "hello beta")],
        opa=opa,
        exporter=exporter,
        tokens_in=17,
    )
    # RRF score when rank 0 in both legs is 2/61; rank 1 in both is 2/62.
    scores = {"e1": 2.0 / 61, "e2": 2.0 / 62}
    fp = snapshot_fingerprint(
        st.cfg.embeddings.profile.document_fingerprint,
        ["opencg_git"],
        [("e1", scores["e1"]), ("e2", scores["e2"])],
    )
    row, _ = _recorded_row(
        entity_ids=["e1", "e2"],
        scores=scores,
        snapshot_id=fp,
        principal="bob",
        roles=["reader"],
    )

    replay_before = TOKENS.labels(
        stage="audit_replay",
        model="nomic-embed-text",
        provider="ollama",
        tenant="default",
        direction="in",
    )._value.get()
    retr_before = TOKENS.labels(
        stage="hybrid_retrieval",
        model="nomic-embed-text",
        provider="ollama",
        tenant="default",
        direction="in",
    )._value.get()

    res = await replay.rerun(st, row, correlation_id="c-rerun-1")
    assert res.outcome == "same"
    assert res.diff is not None
    assert res.diff["added"] == []
    assert res.diff["removed"] == []
    assert res.diff["moved"] == []
    assert res.diff["decision_changes"] == []
    assert res.diff["text_changes"] == []
    assert res.diff["fingerprint"] == {"recorded": fp, "current": fp}

    # Entitlement ran as recorded principal "bob", not an admin.
    assert opa.entitle_calls[0]["principal"] == "bob"

    # Tokens counted under audit_replay, NOT hybrid_retrieval.
    replay_after = TOKENS.labels(
        stage="audit_replay",
        model="nomic-embed-text",
        provider="ollama",
        tenant="default",
        direction="in",
    )._value.get()
    retr_after = TOKENS.labels(
        stage="hybrid_retrieval",
        model="nomic-embed-text",
        provider="ollama",
        tenant="default",
        direction="in",
    )._value.get()
    assert replay_after - replay_before == 17
    assert retr_after == retr_before

    # Span `pipeline.audit_replay` was emitted.
    span_names = [s.name for s in exporter.get_finished_spans()]
    assert "pipeline.audit_replay" in span_names
    assert "pipeline.hybrid_retrieval" not in span_names


@pytest.mark.asyncio
async def test_rerun_score_only_change_is_same_with_different_fingerprint():
    opa = FakeOpa()
    st = _state(
        vector_hits=[_vhit("e1", 0.9, "hello alpha"), _vhit("e2", 0.8, "hello beta")],
        lexical_hits=[_lhit("e1", 0.9, "hello alpha"), _lhit("e2", 0.8, "hello beta")],
        opa=opa,
    )
    # Recorded row had slightly different scores, same order and texts.
    old_scores = {"e1": 0.99, "e2": 0.50}
    old_fp = snapshot_fingerprint(
        st.cfg.embeddings.profile.document_fingerprint,
        ["opencg_git"],
        [("e1", 0.99), ("e2", 0.50)],
    )
    row, _ = _recorded_row(entity_ids=["e1", "e2"], scores=old_scores, snapshot_id=old_fp)
    res = await replay.rerun(st, row, correlation_id="c-score")
    assert res.outcome == "same"
    assert res.diff is not None
    assert res.diff["fingerprint"]["recorded"] != res.diff["fingerprint"]["current"]


@pytest.mark.asyncio
async def test_rerun_reports_decision_change_text_change_and_rank_move():
    opa = FakeOpa(deny_classifications={"confidential:legal"})
    # Swap rank order (e2 before e1), reclassify e1 to confidential:legal, edit e2 text, add e3.
    st = _state(
        vector_hits=[
            _vhit("e2", 0.95, "hello beta v2"),
            _vhit("e1", 0.85, "hello alpha", classification="confidential:legal"),
            _vhit("e3", 0.70, "new doc"),
        ],
        lexical_hits=[
            _lhit("e2", 0.95, "hello beta v2"),
            _lhit("e1", 0.85, "hello alpha", classification="confidential:legal"),
            _lhit("e3", 0.70, "new doc"),
        ],
        opa=opa,
    )
    row, _ = _recorded_row(
        entity_ids=["e1", "e2", "gone"],
        texts={"e1": "hello alpha", "e2": "hello beta", "gone": "gone text"},
    )
    res = await replay.rerun(st, row, correlation_id="c-diff")
    assert res.outcome == "diverged"
    assert res.diff is not None
    assert res.diff["added"] == ["e3"]
    assert res.diff["removed"] == ["gone"]
    assert res.diff["moved"] == [
        {"entity_id": "e2", "before": 1, "after": 0},
        {"entity_id": "e1", "before": 0, "after": 1},
    ]
    assert res.diff["decision_changes"] == [
        {
            "entity_id": "e1",
            "before_decision": "include",
            "before_reason": None,
            "after_decision": "deny",
            "after_reason": "classification_restricted",
        }
    ]
    assert res.diff["text_changes"] == [
        {
            "entity_id": "e2",
            "before_sha256": sha256_text("hello beta"),
            "after_sha256": sha256_text("hello beta v2"),
        }
    ]


@pytest.mark.asyncio
async def test_rerun_pre_change_row_uses_defaults_and_reports_unknown_settings():
    opa = FakeOpa()
    st = _state(
        vector_hits=[_vhit("e1", 0.9, "hello alpha")],
        lexical_hits=[_lhit("e1", 0.9, "hello alpha")],
        opa=opa,
    )
    row, _ = _recorded_row(
        entity_ids=["e1"],
        snapshot_id=None,
        intent_plan={"mvp": "hybrid_only"},  # pre-change: no `request`
        retriever_versions={"pipeline": "0.1.0"},
    )
    res = await replay.rerun(st, row, correlation_id="c-legacy")
    assert res.diff is not None
    for key in ("top_k", "token_budget", "filters"):
        assert res.diff["settings"][key]["recorded"] == "unknown"
    assert res.diff["settings"]["top_k"]["current"] == st.cfg.retrieval.default_top_k
    assert res.diff["settings"]["token_budget"]["current"] == st.cfg.retrieval.default_token_budget
    assert res.diff["settings"]["filters"]["current"] == {}


def test_audit_replays_metric_registered():
    before = AUDIT_REPLAYS.labels(mode="reconstruct", outcome="verified")._value.get()
    from opencg_shared.metrics import record_audit_replay

    record_audit_replay("reconstruct", "verified")
    assert AUDIT_REPLAYS.labels(mode="reconstruct", outcome="verified")._value.get() == before + 1


def test_retrieval_audit_row_replays_as_verified_when_stages_drop_without_scores():
    """Rerank, supersession and compress drops record no score; the audit row must still verify."""
    from opencg_pipeline.app import _ordered_decisions
    from opencg_pipeline.stages.hybrid_retrieval import Candidate

    def cand(eid: str, score: float, text: str) -> Candidate:
        return Candidate(
            entity_id=eid,
            score=score,
            source="s",
            source_uri="u",
            title=None,
            text=text,
            classification="internal",
            via=["dense"],
        )

    kept = [cand("e1", 0.9, "alpha"), cand("e2", 0.8, "beta")]
    candidates = [*kept, cand("e3", 0.7, "gamma"), cand("e4", 0.6, "delta")]
    by_id = {
        "e1": {
            "entity_id": "e1",
            "decision": "include",
            "score": 0.9,
            "text_sha256": sha256_text("alpha"),
        },
        "e2": {
            "entity_id": "e2",
            "decision": "include",
            "score": 0.8,
            "text_sha256": sha256_text("beta"),
        },
        "e3": {"entity_id": "e3", "decision": "drop", "reason": "rerank_cut", "rerank_score": 0.1},
        "e4": {"entity_id": "e4", "decision": "drop", "reason": "superseded"},
    }
    decisions = _ordered_decisions(by_id, candidates)
    row = {
        "vector_snapshot_id": snapshot_fingerprint(
            "fp", ["c"], [(c.entity_id, c.score) for c in candidates]
        ),
        "candidate_decisions": decisions,
        "final_entity_ids": ["e1", "e2"],
        "final_context_hash": hash_context(
            [{"entity_id": c.entity_id, "score": c.score, "text": c.text} for c in kept]
        ),
    }
    result = replay.reconstruct(row, {sha256_text("alpha"): "alpha", sha256_text("beta"): "beta"})
    assert result.outcome == "verified", result.summary
