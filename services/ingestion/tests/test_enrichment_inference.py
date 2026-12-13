"""Relationship inference: filtering, writing, idempotency and failure handling (D3, D6, D7)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from enrichment_fakes import FakePool, FakeValkey
from opencg_ingestion import text_graph_writer
from opencg_ingestion.enrichment import inference, state
from opencg_ingestion.enrichment.events import INGEST_STREAM
from opencg_ingestion.enrichment.runtime import Runtime
from opencg_pipeline.graph import infer
from opencg_pipeline.graph.infer import DocConcept
from opencg_pipeline.providers import ChatResult
from opencg_shared import openCGConfig
from opencg_shared.metrics import REGISTRY

DOC = "d0000000-0000-0000-0000-000000000001"
VOCAB = ["depends_on", "relates_to"]


def _rows():
    def row(cid, name, chunk):
        return {
            "concept_id": cid,
            "name": name,
            "description": f"about {name}",
            "chunk_id": chunk,
            "body": f"The {name} is described here.",
            "content_hash": f"h-{chunk}",
            "classification": "internal",
        }

    return [
        row("c1", "Wire Release SOP", "k1"),
        row("c2", "Sanctions Screening Service", "k3"),
    ]


class _Conn:
    def __init__(self, new_edge: bool = True):
        self.new_edge = new_edge
        self.sql: list[str] = []
        self.evidence: list[tuple] = []

    async def fetchval(self, sql, *args):
        self.sql.append(sql)
        if "INSERT INTO opencg.relationship_edge" in sql:
            return "edge-1" if self.new_edge else None
        if "SELECT edge_id::text" in sql:
            return "edge-existing"
        if "INSERT INTO opencg.relationship_evidence" in sql:
            self.evidence.append(args)
            return 1
        raise AssertionError(sql)

    async def execute(self, sql, *args):
        self.sql.append(sql)

    def transaction(self):
        class _Tx:
            async def __aenter__(s):
                return None

            async def __aexit__(s, *a):
                return None

        return _Tx()


class _Pool(FakePool):
    def __init__(self, rows=None, conn=None, doc_hash="doc-hash"):
        super().__init__()
        self.rows, self.conn, self.doc_hash = (
            rows if rows is not None else _rows(),
            conn or _Conn(),
            doc_hash,
        )

    async def fetchrow(self, sql, *args):
        if "FROM opencg.entity" in sql:
            return {
                "entity_id": args[1],
                "title": "Doc",
                "content_hash": self.doc_hash,
                "classification": "internal",
            }
        return await super().fetchrow(sql, *args)

    async def fetch(self, sql, *args):
        return self.rows

    def acquire(self):
        conn = self.conn

        class _Acq:
            async def __aenter__(s):
                return conn

            async def __aexit__(s, *a):
                return None

        return _Acq()


class _Catalog:
    def __init__(self, pool, recent=()):
        self.pool, self.recent = pool, list(recent)

    def _require_pool(self):
        return self.pool

    async def recent_documents_for_job(self, **kwargs):
        return self.recent


class _Chat:
    model, provider = "m1", "ollama"

    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, 0

    async def chat(self, *, system, user, response_schema=None):
        self.calls += 1
        if self.error:
            raise self.error
        return ChatResult(content=self.reply, tokens_in=1200, tokens_out=150, model="m1")


def _relation(frm="Wire Release SOP", to="Sanctions Screening Service", conf=0.8, rel="depends_on"):
    return {
        "from": frm,
        "relation": rel,
        "to": to,
        "evidence_span": "see section 3",
        "confidence": conf,
    }


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    async def vocab(catalog, tenant):
        return VOCAB

    async def reflect(conn, **kwargs):
        conn.sql.append("REFLECT")

    audits: list[dict] = []

    async def audit(conn, **kwargs):
        audits.append(kwargs)

    monkeypatch.setattr(inference, "load_vocabulary", vocab)
    monkeypatch.setattr(text_graph_writer, "reflect_edge", reflect)
    monkeypatch.setattr("opencg_pipeline.storage.graph._insert_graph_audit", audit)
    return SimpleNamespace(audits=audits)


def _chat_with(*relations):
    return _Chat(reply=json.dumps({"relations": list(relations)}))


@pytest.mark.asyncio
async def test_cross_chunk_edge_is_written_with_audit_and_evidence_for_both_chunks(_env):
    pool = _Pool()
    chat = _chat_with(_relation())
    outcome = await inference.run_job(_Catalog(pool), chat, openCGConfig(), entity_id=DOC)
    assert outcome == "ok" and chat.calls == 1
    assert "REFLECT" in pool.conn.sql
    assert [a["actor"] for a in _env.audits] == ["enrichment-worker"]
    assert {e[1] for e in pool.conn.evidence} == {"k1", "k3"}
    assert all(e[3] == "relationship-inference/v1/m1" for e in pool.conn.evidence)
    assert pool.jobs[("default", DOC, "relationship_inference")]["status"] == "ok"
    edge_insert = next(s for s in pool.conn.sql if "INSERT INTO opencg.relationship_edge" in s)
    assert "DO NOTHING" in edge_insert and "'candidate'" in edge_insert


@pytest.mark.asyncio
async def test_existing_edge_gains_evidence_only(_env):
    pool = _Pool(conn=_Conn(new_edge=False))
    await inference.run_job(_Catalog(pool), _chat_with(_relation()), openCGConfig(), entity_id=DOC)
    assert _env.audits == [] and "REFLECT" not in pool.conn.sql
    assert {e[0] for e in pool.conn.evidence} == {"edge-existing"}
    # State, confidence and extractor_version are never updated, and the
    # chunk's graph state (what re-extraction reads) is not touched.
    joined = " ".join(pool.conn.sql)
    assert "UPDATE opencg.relationship_edge" not in joined and "entity_graph_state" not in joined


def test_same_chunk_unknown_and_low_confidence_relations_are_dropped():
    concepts = [
        DocConcept("a", "Alpha", None, ("k1",)),
        DocConcept("b", "Beta", None, ("k1",)),
        DocConcept("c", "Gamma", None, ("k2",)),
    ]
    raw = infer.parse_response(
        json.dumps(
            {
                "relations": [
                    _relation("Alpha", "Beta"),  # same chunk
                    _relation("Alpha", "Nobody"),  # not in the list
                    _relation("Alpha", "Gamma", conf=0.3),  # below min_confidence
                    _relation("Alpha", "Gamma", rel="invented"),  # not in vocabulary
                    _relation("Alpha", "Alpha"),  # self-loop
                    _relation("Alpha", "Gamma"),
                ]
            }
        )
    ).relations
    kept = infer.filter_relations(raw, concepts, vocabulary=VOCAB, min_confidence=0.6)
    assert [(r.from_concept_id, r.to_concept_id) for r in kept] == [("a", "c")]
    assert kept[0].chunk_ids == ("k1", "k2")


@pytest.mark.asyncio
async def test_single_chunk_document_is_skipped_without_a_chat_call():
    rows = [{**r, "chunk_id": "k1"} for r in _rows()]
    pool, chat = _Pool(rows=rows), _chat_with()
    assert await inference.run_job(_Catalog(pool), chat, openCGConfig(), entity_id=DOC) == "skipped"
    assert chat.calls == 0


@pytest.mark.asyncio
async def test_duplicate_event_is_skipped_with_no_model_call():
    pool, chat = _Pool(), _chat_with()
    cfg = openCGConfig()
    await state.upsert_job_state(
        pool,
        tenant="default",
        entity_id=DOC,
        job="relationship_inference",
        content_hash="doc-hash",
        job_version=infer.PROMPT_VERSION,
        status="ok",
    )
    valkey = FakeValkey()
    rt = Runtime(valkey=valkey, pool=pool, cfg=cfg.enrichment, tenant="default", consumer_name="w")
    rt.consume(
        INGEST_STREAM,
        "g",
        inference.make_event_handler(_Catalog(pool), chat, cfg),
        inference.make_dead_letter(_Catalog(pool), cfg),
        job=inference.JOB,
    )
    c = rt._consumers[0]
    await rt._ensure_group(c)
    await valkey.xadd(
        INGEST_STREAM, {"type": "document_created", "entity_id": DOC, "content_hash": "doc-hash"}
    )
    series = {"job": "relationship_inference", "outcome": "skipped"}
    before = REGISTRY.get_sample_value("opencg_enrichment_jobs_total", series) or 0.0
    await rt.poll_once(c, block_ms=0)
    assert REGISTRY.get_sample_value("opencg_enrichment_jobs_total", series) == before + 1
    assert chat.calls == 0


def test_concept_query_is_bound_to_the_chunk_revision_and_its_own_text():
    sql = inference._CONCEPTS_SQL
    assert "cs.entity_content_hash = ch.content_hash" in sql
    assert "cs.entity_classification = ch.classification" in sql
    assert "cs.name, cs.description" in sql
    assert "c.description" not in sql and "c.name" not in sql


def test_only_the_source_row_description_reaches_the_prompt():
    rows = _rows()
    rows[0]["description"] = "this document's own description"
    concepts, _ = inference.collect_concepts(rows, 10)
    assert "this document's own description" in {c.description for c in concepts}
    assert not any("other document" in (c.description or "") for c in concepts)


@pytest.mark.asyncio
async def test_tokens_are_counted_even_when_the_reply_is_rejected():
    key = {
        "stage": "relationship_inference",
        "model": "m1",
        "provider": "ollama",
        "tenant": "default",
        "direction": "in",
    }
    before = REGISTRY.get_sample_value("opencg_tokens_total", key) or 0.0
    chat = _Chat(reply="not json at all")
    with pytest.raises(ValueError, match="invalid JSON"):
        await inference.run_job(_Catalog(_Pool()), chat, openCGConfig(), entity_id=DOC)
    assert REGISTRY.get_sample_value("opencg_tokens_total", key) == before + 1200


@pytest.mark.asyncio
async def test_scheduled_run_records_a_timeout_and_continues():
    pool = _Pool()
    docs = [{"entity_id": f"d{i}", "content_hash": f"h{i}"} for i in range(3)]
    calls = []

    class Chat(_Chat):
        async def chat(self, **kw):
            calls.append(1)
            if len(calls) == 2:
                raise TimeoutError
            return await super().chat(**kw)

    chat = Chat(reply=json.dumps({"relations": []}))
    cfg = openCGConfig()
    await inference.run_recent(_Catalog(pool, recent=docs), chat, cfg)
    statuses = {k[1]: v["status"] for k, v in pool.jobs.items()}
    assert statuses == {"d0": "ok", "d1": "failed", "d2": "ok"}
    assert pool.jobs[("default", "d1", "relationship_inference")]["attempts"] == 1


@pytest.mark.asyncio
async def test_stream_entry_failing_three_times_counts_one_error():
    valkey, pool = FakeValkey(), _Pool()
    cfg = openCGConfig()
    chat = _Chat(error=TimeoutError())
    catalog = _Catalog(pool)
    rt = Runtime(valkey=valkey, pool=pool, cfg=cfg.enrichment, tenant="default", consumer_name="w")
    rt.consume(
        INGEST_STREAM,
        "g",
        inference.make_event_handler(catalog, chat, cfg),
        inference.make_dead_letter(catalog, cfg),
    )
    c = rt._consumers[0]
    await rt._ensure_group(c)
    await valkey.xadd(
        INGEST_STREAM, {"type": "document_updated", "entity_id": DOC, "content_hash": "doc-hash"}
    )
    key = {"job": "relationship_inference", "reason": "timeout"}
    before = REGISTRY.get_sample_value("opencg_enrichment_errors_total", key) or 0.0
    for _ in range(3):
        await rt.poll_once(c, block_ms=0)
        valkey.now_ms += 301_000
    await rt.poll_once(c, block_ms=0)
    assert chat.calls == 3
    assert REGISTRY.get_sample_value("opencg_enrichment_errors_total", key) == before + 1
    row = pool.jobs[("default", DOC, "relationship_inference")]
    assert row["status"] == "failed" and row["attempts"] == 3
