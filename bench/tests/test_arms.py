from __future__ import annotations

import json
from pathlib import Path

import pytest
from minicorpus import build
from opencg_bench import arms, dataset
from opencg_bench.arms import DenseSearch, Hit, ToolNameCollision
from opencg_bench.identities import READER, division_accounts

ACCOUNTS = division_accounts()


@pytest.fixture
def ds(tmp_path: Path) -> dataset.Dataset:
    return dataset.load(build(tmp_path / "c"))


def q(ds, qid):
    return next(x for x in ds.questions if x.id == qid)


# --- A1 ---


def test_a1_reads_only_what_the_identity_may_read(ds) -> None:
    ctx = arms.build_a1_context(ds, q(ds, "q-lookup"), None, window=1_000_000, reserve=16000)
    assert "mortgage-params" not in ctx.included  # demo-reader can't read confidential
    assert "retail-overview" in ctx.included and "mortgage-guide" in ctx.included
    assert ctx.answer_doc_in is False
    ctx = arms.build_a1_context(ds, q(ds, "q-lookup"), "retail", window=1_000_000, reserve=16000)
    assert ctx.answer_doc_in is True and ctx.divisions == ["retail"]
    assert "hr-policy" not in ctx.included  # other divisions are not in A1
    assert "Document ID: mortgage-params" in ctx.text


def test_a1_includes_the_divisions_pack_documents(ds) -> None:
    ctx = arms.build_a1_context(ds, q(ds, "q-lookup"), "retail", window=1_000_000, reserve=0)
    assert "pack:retail-credit-decisioning-policy" in ctx.included  # retail pack, confidential
    assert "data-classification-standard" not in ctx.included  # group pack: not a division
    assert "fee-schedule" in ctx.included


def _equal_docs(n: int) -> dict:
    return {f"d{i}": "x" * 350 for i in range(n)}


def test_a1_truncation_keeps_every_group(ds) -> None:
    # every document costs the same; room for 4 of the retail groups' documents
    read = lambda d: "x" * 350  # noqa: E731
    per_doc = arms.estimate_doc_tokens("x" * 350, 3.5)
    ctx = arms.build_a1_context(
        ds, q(ds, "q-lookup"), "retail", window=4 * per_doc, reserve=0, read=read
    )
    assert len(ctx.included) == 4
    assert ctx.empty_groups == []  # public, internal, confidential each kept at least one
    classes = {ds.docs[i].classification if i in ds.docs else "pack" for i in ctx.included}
    assert all(i in ds.docs or i.startswith("pack:") for i in ctx.included)
    assert {"public", "internal", "confidential:retail"} <= classes | {"pack"}


def test_a1_leaves_no_group_empty_when_one_document_each_fits(ds) -> None:
    # retail's public and internal groups lead with a large document; the round-robin
    # alone took the public one and two small ones, then had no room for an internal one
    big = {"retail-overview", "mortgage-guide"}
    read = lambda d: "x" * (3500 if d.id in big else 35)  # noqa: E731
    small = arms.estimate_doc_tokens("x" * 35, 3.5)
    large = arms.estimate_doc_tokens("x" * 3500, 3.5)
    full = arms.build_a1_context(ds, q(ds, "q-lookup"), "retail", 10**9, 0, read=read)
    window = large + 2 * small  # room for one small document from each of the 3 groups
    ctx = arms.build_a1_context(ds, q(ds, "q-lookup"), "retail", window, 0, read=read)
    assert ctx.empty_groups == []
    assert ctx.tokens <= window
    # the context keeps the round-robin order of the full one
    assert ctx.included == [i for i in full.included if i in ctx.included]


def test_a1_window_smaller_than_the_groups(ds) -> None:
    read = lambda d: "x" * 350  # noqa: E731
    per_doc = arms.estimate_doc_tokens("x" * 350, 3.5)
    ctx = arms.build_a1_context(
        ds, q(ds, "q-lookup"), "retail", window=2 * per_doc, reserve=0, read=read
    )
    assert len(ctx.included) == 2
    assert ctx.empty_groups == ["retail/confidential"]


# --- A2 / A2b ---


def _hit(eid, uri, cls, text, score):
    return Hit(
        eid,
        score,
        {
            "source_uri": uri,
            "classification": cls,
            "text": text,
            "title": uri.rsplit("/", 1)[-1],
            "source": "git",
        },
    )


HITS = [
    _hit(
        "e1",
        "git://opencg-corpus-retail-confidential/mortgage-params.md#chunk=0",
        "confidential:retail",
        "a" * 400,
        0.9,
    ),
    _hit(
        "e2",
        "git://opencg-corpus-retail-internal/mortgage-guide.md#chunk=0",
        "internal",
        "b" * 8000,
        0.8,
    ),
    _hit(
        "e3",
        "git://opencg-corpus-retail-public/retail-overview.md#chunk=0",
        "public",
        "c" * 400,
        0.7,
    ),
    _hit("dead", "git://opencg-corpus-retail-internal/old.md#chunk=0", "internal", "d", 0.95),
]


def dense(allowed=None, live_ids=("e1", "e2", "e3"), seen=None):
    async def embed(text):
        return [0.1, 0.2], 7

    async def search(vector, limit, classes):
        if seen is not None:
            seen.append((limit, classes))
        hits = [h for h in HITS if classes is None or h.payload["classification"] in classes]
        return sorted(hits, key=lambda h: -h.score)[:limit]

    async def live(ids):
        return {i for i in ids if i in live_ids}

    return DenseSearch(embed, search, live, 0.25, allowed)


async def test_a2_returns_confidential_top_hit_and_skips_tombstoned() -> None:
    out = await dense().run({"query": "special rate"})
    frags = json.loads(out.text)["fragments"]
    assert frags[0]["classification"] == "confidential:retail"  # no access control
    assert "dead" not in [f["entity_id"] for f in frags]  # tombstoned never returned
    assert set(frags[0]) == {
        "entity_id",
        "source",
        "source_uri",
        "title",
        "text",
        "score",
        "tokens",
        "classification",
    }
    assert out.record["retrieval_tokens"] == 7


async def test_a2_trims_with_skip_and_continue() -> None:
    out = await dense().run({"query": "q", "token_budget": 300})
    uris = [f["source_uri"] for f in json.loads(out.text)["fragments"]]
    # e2 (2,000 tokens) doesn't fit 300; e3 after it does
    assert [u.split("/")[-1] for u in uris] == [
        "mortgage-params.md#chunk=0",
        "retail-overview.md#chunk=0",
    ]


async def test_a2b_filters_by_classification() -> None:
    seen: list = []
    s = dense(allowed=arms.a2b_classes(None), seen=seen)
    out = await s.run({"query": "q"})
    assert all(
        not f["classification"].startswith("confidential")
        for f in json.loads(out.text)["fragments"]
    )
    assert seen[0] == (40, ["public", "internal"])  # overfetch 2 x top_k
    assert arms.a2b_classes("retail") == ["public", "internal", "confidential:retail"]


async def test_a2_out_of_bounds_behaves_like_opencg_and_is_counted() -> None:
    s = dense()
    out = await s.run({"query": "q", "top_k": 500, "filters": {"x": 1}})
    assert not out.is_error and out.record["out_of_bounds"] is True
    assert s.out_of_bounds == 1
    bad = await s.run({"query": "  "})
    assert bad.is_error and "invalid_arguments" in bad.text


def test_overfetch_mirrors_opencg() -> None:
    assert arms.overfetch_limit(20) == 40
    assert arms.overfetch_limit(150) == 200
    assert arms.overfetch_limit(300) == 300


def test_identity_division() -> None:
    assert arms.identity_division(READER, ACCOUNTS) is None
    assert arms.identity_division("opencg-demo-branch", ACCOUNTS) == "retail"


# --- A3 ---


def test_tool_names_round_trip() -> None:
    names = arms.map_tool_names(["opencg/retrieve_for_context", "opencg/search"])
    assert names == {
        "opencg__retrieve_for_context": "opencg/retrieve_for_context",
        "opencg__search": "opencg/search",
    }
    with pytest.raises(ToolNameCollision):
        arms.map_tool_names(["opencg/x", "opencg__x"])


LISTED = [
    {
        "name": "opencg/retrieve_for_context",
        "description": "Retrieve.",
        "inputSchema": {"type": "object"},
    },
    {"name": "opencg/search", "description": "(Not implemented.)", "inputSchema": {}},
]


async def test_mcp_tools_route_back_and_resolve_candidates() -> None:
    sent: list = []

    async def call_tool(name, args):
        sent.append((name, args))
        body = {
            "correlation_id": "cid-1",
            "fragments": [
                {
                    "source_uri": "git://opencg-corpus-retail-confidential/mortgage-params.md#chunk=1",
                    "classification": "confidential:retail",
                    "text": "4.54%",
                }
            ],
            "usage": {},
        }
        return json.dumps(body), False

    async def resolve(cid):
        assert cid == "cid-1"
        return ["git://opencg-corpus-retail-internal/mortgage-guide.md#chunk=0"]

    tools = arms.mcp_tools(LISTED, call_tool, resolve)
    assert [s.name for s in tools.specs] == ["opencg__retrieve_for_context", "opencg__search"]
    out = await tools.call("opencg__retrieve_for_context", {"query": "q"})
    assert sent == [("opencg/retrieve_for_context", {"query": "q"})]
    assert '"usage": {}' in out.text  # passed through verbatim
    assert out.record["correlation_id"] == "cid-1"
    assert out.record["candidate_uris"][0].endswith("mortgage-guide.md#chunk=0")


async def test_mcp_stub_errors_pass_through() -> None:
    async def call_tool(name, args):
        return json.dumps({"code": "not_implemented_in_mvp", "message": "x"}), True

    out = await arms.mcp_tools(LISTED, call_tool, None).call("opencg__search", {"query": "q"})
    assert out.is_error and "not_implemented_in_mvp" in out.text


def test_a4_is_a3_against_a_later_stack() -> None:
    assert arms.base_arm("A4-rerank") == "A3" and arms.base_arm("A2b") == "A2b"


def test_a1_leaves_packs_out_on_a_corpus_only_stack(ds) -> None:
    with_packs = arms.build_a1_context(ds, q(ds, "q-lookup"), "retail", 1_000_000, 0)
    corpus_only = arms.build_a1_context(
        ds, q(ds, "q-lookup"), "retail", 1_000_000, 0, include_packs=False
    )
    assert any(i.startswith("pack:") for i in with_packs.included)
    assert not any(i.startswith("pack:") for i in corpus_only.included)


async def test_runner_follows_the_live_pack_state(tmp_path: Path) -> None:
    from opencg_bench.runner import Options, plan, start
    from test_end_to_end import ACCOUNTS, SEED, FakeStack, hypotheses_file, inputs, make_runner

    ds = dataset.load(build(tmp_path / "c"))
    stack = FakeStack(ds, live=dataset.expected_universe(ds, include_packs=False))
    runner = make_runner(tmp_path, ds, stack)
    opts = Options(arms=["A1"], models=["opus"], runs=1, confirmed=True, slice="all")
    man = await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    assert man["pack_state"] == "none" and runner.pack_state == "none"
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    for rec in runner.store.records():
        assert not any(i.startswith("pack:") for i in rec["a1"]["included"])
