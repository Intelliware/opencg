from __future__ import annotations

import pytest
from opencg_bench.citations import cites, doc_id, recall

TITLES = {"Mortgage Rate Parameters": "mortgage-params"}
C = "git://opencg-corpus-retail-confidential/"
P = "git://opencg-demo-retail-internal/"


@pytest.mark.parametrize(
    "raw",
    [
        "mortgage-params",
        "mortgage-params.md",
        "corpus/retail/confidential/mortgage-params.md",
        f"{C}mortgage-params.md#chunk=2",
        "mortgage-params.md (chunk 2)",
        "mortgage-params.md :: some_symbol",
        "Mortgage Rate Parameters",
    ],
)
def test_doc_id_forms(raw) -> None:
    assert doc_id(raw, TITLES) == "mortgage-params"


def test_citation_rules() -> None:
    a = {"answer": "x", "abstain": False, "citations": [f"{C}mortgage-params.md#chunk=1"]}
    assert cites(a, "mortgage-params", TITLES)
    pack = {"answer": "x", "abstain": False, "citations": [f"{P}mortgage-params.md"]}
    assert not cites(pack, "mortgage-params", TITLES)  # a pack file never stands in


def call(name, uris, **extra):
    return {
        "name": name,
        "fragments": [{"source_uri": u, "classification": "x"} for u in uris],
        **extra,
    }


def test_first_call_recall_counts_unique_documents() -> None:
    first = call(
        "search_knowledge",
        [f"{C}a.md#chunk=0", f"{C}a.md#chunk=1", f"{C}b.md#chunk=0", f"{C}d.md#chunk=0"],
    )
    r = recall([first], "d", ())
    assert r.first_at == {1: False, 3: True, 5: True}  # a, b, d: third unique document


def test_stub_tool_first_and_later_call() -> None:
    stub = {"name": "opencg__search", "text": "not implemented"}
    r1 = call("opencg__retrieve_for_context", [f"{C}x.md"])
    r2 = call("opencg__retrieve_for_context", [f"{C}d.md"])
    r = recall([stub, r1, r2], "d", ())
    assert r.first_at[5] is False and r.conversation is True


def test_no_retrieval_call_scores_zero() -> None:
    r = recall([], "d", ("s",))
    assert r.first_at == {1: False, 3: False, 5: False} and r.conversation is False
    assert r.support is False


def test_pack_file_with_matching_name_keeps_its_rank_but_never_hits() -> None:
    r = recall([call("search_knowledge", [f"{P}d.md", f"{C}d.md"])], "d", ())
    assert r.first_at == {1: False, 3: True, 5: True}
    assert r.pack_first is True


def test_candidate_recall_found_but_trimmed() -> None:
    c = call("opencg__retrieve_for_context", [f"{C}x.md"], candidate_uris=[f"{C}d.md#chunk=3"])
    r = recall([c], "d", ())
    assert r.conversation is False and r.candidate_conversation is True


def test_support_documents() -> None:
    c1 = call("search_knowledge", [f"{C}d.md", f"{C}s1.md"])
    c2 = call("search_knowledge", [f"{C}s2.md"])
    assert recall([c1, c2], "d", ("s1", "s2")).support is True
    assert recall([c1], "d", ("s1", "s2")).support is False


def test_a3_without_a_retrieval_call_scores_zero_candidate_recall() -> None:
    r = recall([{"name": "opencg__search", "text": "stub"}], "d", (), with_candidates=True)
    assert r.candidate_first_at == {1: False, 3: False, 5: False}
    assert r.candidate_conversation is False


def test_candidate_first_call_recall_at_k() -> None:
    c = call(
        "opencg__retrieve_for_context",
        [f"{C}x.md"],
        candidate_uris=[f"{C}a.md", f"{C}b.md", f"{C}d.md#chunk=1"],
    )
    r = recall([c], "d", (), with_candidates=True)
    assert r.candidate_first_at == {1: False, 3: True, 5: True}


def test_a_pack_citation_with_spaces_never_stands_for_a_corpus_document() -> None:
    from opencg_bench.citations import cites
    from opencg_bench.dataset import PACK_PREFIX

    uri = f"  {PACK_PREFIX}retail/mortgage-params.md#chunk=0"
    assert not cites({"citations": [uri]}, "mortgage-params", {})
    assert cites({"citations": [" mortgage-params "]}, "mortgage-params", {})
