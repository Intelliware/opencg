"""Community summaries (add-graph-communities phase 4): prompts, sources, reuse, budget."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
from opencg_ingestion.communities import summaries
from opencg_ingestion.communities.job import run_job
from opencg_shared.config import CommunitiesCfg
from opencg_shared.metrics import REGISTRY

T = datetime(2026, 1, 1, tzinfo=UTC)
A, B, C = "a", "b", "c"  # members; "z" is a member left out of the prompt by the cap


def _cfg(**kw) -> CommunitiesCfg:
    return CommunitiesCfg.model_validate({"summaries": {"enabled": True, **kw}})


@dataclass
class _Result:
    content: str = "Three related things."
    tokens_in: int = 100
    tokens_out: int = 20
    model: str = "m"
    provider: str = "p"


class _Chat:
    model, provider = "m", "p"

    def __init__(self, content="Three related things.", fail=False):
        self.calls: list[str] = []
        self.content, self.fail = content, fail

    async def chat(self, *, system, user, response_schema=None):
        self.calls.append(user)
        if self.fail:
            raise RuntimeError("model down")
        return _Result(content=self.content)


class _Conn:
    def __init__(self, *, previous=None, sources=None, edges=None, concepts=None):
        self.calls: list[tuple[str, str, Any]] = []
        self.previous = previous or []
        self.concepts = concepts or {
            m: {
                "concept_id": m,
                "name": m.upper(),
                "description": f"about {m}",
                "owner_name": None,
                "owner_description": None,
            }
            for m in (A, B, C)
        }
        self.sources = (
            sources
            if sources is not None
            else [
                {
                    "concept_id": m,
                    "entity_id": f"e-{m}",
                    "name": f"src {m}",
                    "description": None,
                    "last_seen_at": T,
                    "content_hash": f"h-{m}",
                    "classification": "internal",
                }
                for m in (A, B, C)
            ]
        )
        self.edges = (
            edges
            if edges is not None
            else [
                {
                    "edge_id": "x1",
                    "type": "depends_on",
                    "a": A,
                    "b": B,
                    "entity_id": "e-ev",
                    "content_hash": "h-ev",
                    "classification": "confidential",
                },
            ]
        )

    async def fetch(self, sql, *args):
        self.calls.append(("fetch", sql, args))
        if "FROM opencg.community_summary s" in sql:
            return self.previous
        if "FROM opencg.concept\n" in sql:
            return [self.concepts[m] for m in args[1] if m in self.concepts]
        if "concept_source" in sql:
            return [r for r in self.sources if r["concept_id"] in args[1]]
        if "relationship_edge" in sql:
            return [r for r in self.edges if r["a"] in args[1] and r["b"] in args[1]]
        return []

    async def execute(self, sql, *args):
        self.calls.append(("execute", sql, args))

    async def executemany(self, sql, rows):
        self.calls.append(("executemany", sql, tuple(rows)))

    @contextlib.asynccontextmanager
    async def transaction(self):
        yield

    def sqls(self, needle):
        return [c for c in self.calls if needle in c[1]]


def _count(name, **labels):
    return REGISTRY.get_sample_value(name, labels) or 0.0


async def _run(conn, chat, cfg=None, communities=None):
    await summaries.write_summaries(
        conn,
        cfg or _cfg(),
        chat,
        tenant="t1",
        run_id="r2",
        communities=communities or {"c1": frozenset({A, B, C})},
    )


@pytest.mark.asyncio
async def test_every_source_and_edge_evidence_entity_is_recorded():
    conn, chat = _Conn(), _Chat()
    await _run(conn, chat)
    rows = conn.sqls("INSERT INTO opencg.community_summary_source")[0][2]
    assert {r[2] for r in rows} == {"e-a", "e-b", "e-c", "e-ev"}
    assert ("r2", "c1", "e-ev", "h-ev", "confidential") in rows
    summary = conn.sqls("INSERT INTO opencg.community_summary\n")[0][2]
    assert summary[5] == 4  # source_count: distinct entities
    assert "src a depends_on src b" in chat.calls[0]


@pytest.mark.asyncio
async def test_owner_set_member_still_records_its_sources():
    conn = _Conn()
    conn.concepts[A] = {**conn.concepts[A], "owner_name": "Owner A", "owner_description": "set"}
    chat = _Chat()
    await _run(conn, chat)
    rows = conn.sqls("INSERT INTO opencg.community_summary_source")[0][2]
    assert "e-a" in {r[2] for r in rows}
    assert "Owner A: set" in chat.calls[0] and "src a" not in chat.calls[0]


@pytest.mark.asyncio
async def test_an_entity_that_is_both_contribution_and_evidence_counts_once():
    conn = _Conn()
    conn.edges[0] = {
        **conn.edges[0],
        "entity_id": "e-a",
        "content_hash": "h-a",
        "classification": "internal",
    }
    await _run(conn, _Chat())
    assert conn.sqls("INSERT INTO opencg.community_summary\n")[0][2][5] == 3


@pytest.mark.asyncio
async def test_no_edge_line_or_evidence_for_a_member_outside_the_prompt():
    conn = _Conn()
    conn.edges.append(
        {
            "edge_id": "x2",
            "type": "calls",
            "a": B,
            "b": C,
            "entity_id": "e-out",
            "content_hash": "h",
            "classification": "confidential",
        }
    )
    chat = _Chat()
    # cap of 2: the prompt keeps the two highest-degree members (B has two edges, then A)
    await _run(conn, chat, _cfg(max_members_in_prompt=2))
    assert "B calls C" not in chat.calls[0] and "C" not in chat.calls[0].replace("Concepts", "")
    rows = conn.sqls("INSERT INTO opencg.community_summary_source")[0][2]
    assert "e-out" not in {r[2] for r in rows} and "e-c" not in {r[2] for r in rows}


@pytest.mark.asyncio
async def test_tokens_are_counted_and_the_summary_is_clipped():
    before = _count(
        "opencg_tokens_total",
        stage=summaries.STAGE,
        model="m",
        provider="p",
        tenant="t1",
        direction="in",
    )
    gen = _count("opencg_community_summaries_total", tenant="t1", outcome="generated")
    conn = _Conn()
    await _run(conn, _Chat(content="word " * 200))
    after = _count(
        "opencg_tokens_total",
        stage=summaries.STAGE,
        model="m",
        provider="p",
        tenant="t1",
        direction="in",
    )
    assert after - before == 100
    out = _count(
        "opencg_tokens_total",
        stage=summaries.STAGE,
        model="m",
        provider="p",
        tenant="t1",
        direction="out",
    )
    assert out >= 20
    assert _count("opencg_community_summaries_total", tenant="t1", outcome="generated") == gen + 1
    stored = conn.sqls("INSERT INTO opencg.community_summary\n")[0][2][3]
    assert len(stored.split()) == summaries.MAX_WORDS


@pytest.mark.asyncio
async def test_unchanged_fingerprint_is_copied_with_no_model_call():
    first, chat = _Conn(), _Chat()
    await _run(first, chat)
    fp = first.sqls("INSERT INTO opencg.community_summary\n")[0][2][4]
    prev = {
        "community_id": "c1",
        "run_id": "r1",
        "summary": "old",
        "input_fingerprint": fp,
        "source_count": 4,
        "model": "m",
        "provider": "p",
        "prompt_version": summaries.PROMPT_VERSION,
    }
    chat2, conn = _Chat(), _Conn(previous=[prev])
    await _run(conn, chat2)
    assert chat2.calls == []
    copy = conn.sqls("SELECT $1, community_id")[0]
    assert copy[2] == ("r2", "r1", "c1")
    assert conn.sqls("INSERT INTO opencg.community_summary\n")[0][2][3] == "old"


@pytest.mark.asyncio
async def test_a_changed_source_hash_regenerates():
    first, chat = _Conn(), _Chat()
    await _run(first, chat)
    fp = first.sqls("INSERT INTO opencg.community_summary\n")[0][2][4]
    prev = {
        "community_id": "c1",
        "run_id": "r1",
        "summary": "old",
        "input_fingerprint": fp,
        "source_count": 4,
        "model": "m",
        "provider": "p",
        "prompt_version": summaries.PROMPT_VERSION,
    }
    conn = _Conn(previous=[prev])
    conn.sources[0] = {**conn.sources[0], "content_hash": "changed"}
    chat2 = _Chat()
    await _run(conn, chat2)
    assert len(chat2.calls) == 1


@pytest.mark.asyncio
async def test_budget_summarises_the_largest_first_and_skips_the_rest():
    comms = {"big": frozenset({A, B, C}), "small": frozenset({A, B})}
    skipped = _count("opencg_community_summaries_total", tenant="t1", outcome="skipped")
    chat, conn = _Chat(), _Conn()
    await _run(conn, chat, _cfg(max_per_run=1), comms)
    assert len(chat.calls) == 1
    assert {c[2][1] for c in conn.sqls("INSERT INTO opencg.community_summary\n")} == {"big"}
    assert _count("opencg_community_summaries_total", tenant="t1", outcome="skipped") == skipped + 1


@pytest.mark.asyncio
@pytest.mark.parametrize("chat", [_Chat(fail=True), _Chat(content="   ")])
async def test_error_or_empty_answer_counts_and_continues(chat):
    errors = _count("opencg_community_summaries_total", tenant="t1", outcome="error")
    conn = _Conn()
    await _run(conn, chat)
    assert not conn.sqls("INSERT INTO opencg.community_summary\n")
    assert _count("opencg_community_summaries_total", tenant="t1", outcome="error") == errors + 1


@pytest.mark.asyncio
async def test_off_by_default_makes_no_call_and_no_queries():
    chat, conn = _Chat(), _Conn()
    hook = summaries.make_after_members(CommunitiesCfg(), chat, "t1")
    await hook(conn, "r2", {"c1": frozenset({A, B, C})})
    assert chat.calls == [] and conn.calls == []


@pytest.mark.asyncio
async def test_job_writes_summaries_before_the_swap_and_a_failure_never_fails_the_run():
    from test_communities_job import EDGES
    from test_communities_job import _Conn as JobConn

    class Conn(JobConn):
        async def fetch(self, sql, *args):
            if "community_summary" in sql:
                self.calls.append(("fetch", sql, args))
                return []
            return await super().fetch(sql, *args)

    conn = Conn(edges=EDGES)
    cfg = _cfg()
    hook = summaries.make_after_members(cfg, _Chat(fail=True), "t1")
    result = await run_job(conn, cfg, tenant="t1", trigger="cli", after_members=hook)
    assert result.outcome == "succeeded"
    sqls = [c[1] for c in conn.calls]
    assert any("community_summary s" in s for s in sqls)
    assert not conn.sqls("INSERT INTO opencg.community_summary\n")


@pytest.mark.asyncio
async def test_a_member_with_no_current_source_gets_no_prompt():
    conn = _Conn(sources=[r for r in _Conn().sources if r["concept_id"] != B])
    assert await summaries.build_prompt(conn, "t1", frozenset({A, B, C}), max_members=10) is None
    chat = _Chat()
    await _run(conn, chat)
    assert chat.calls == []


@pytest.mark.asyncio
async def test_the_summary_span_carries_model_and_token_attributes():
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    original = summaries.tracer
    summaries.tracer = provider.get_tracer("test")
    try:
        await _run(_Conn(), _Chat())
    finally:
        summaries.tracer = original
    spans = [s for s in exporter.get_finished_spans() if s.name == "ingestion.community_summary"]
    assert len(spans) == 1
    attrs = spans[0].attributes
    assert attrs["gen_ai.request.model"] == "m"
    assert attrs["gen_ai.usage.input_tokens"] == 100
    assert attrs["gen_ai.usage.output_tokens"] == 20
