from __future__ import annotations

import copy
from pathlib import Path

import pytest
from minicorpus import QUESTIONS, build
from opencg_bench import dataset
from opencg_bench.dataset import Evaluation
from opencg_bench.identities import READER, division_accounts

ACCOUNTS = division_accounts()
NO_MINIMUMS: dict[str, int] = {}


@pytest.fixture
def ds(tmp_path: Path) -> dataset.Dataset:
    return dataset.load(build(tmp_path / "c"))


def test_loads_docs_questions_facts(ds: dataset.Dataset) -> None:
    assert ds.docs["mortgage-params"].classification == "confidential:retail"
    assert ds.docs["mortgage-params"].source_uri == (
        "git://opencg-corpus-retail-confidential/mortgage-params.md"
    )
    assert len(ds.questions) == len(QUESTIONS)
    assert ds.titles()["Mortgage Rate Parameters"] == "mortgage-params"
    assert {d.division for d in ds.pack_docs} == {"group", "wealth", "payments", "retail"}


def test_valid_set_has_no_problems(ds: dataset.Dataset) -> None:
    assert dataset.validate(ds, NO_MINIMUMS) == []


def _with(tmp_path: Path, **changes) -> dataset.Dataset:
    qs = copy.deepcopy(QUESTIONS)
    for q in qs:
        if q["id"] in changes:
            q.update(changes[q["id"]])
    return dataset.load(build(tmp_path / "c", qs))


def test_empty_expectation_is_refused(tmp_path: Path) -> None:
    ds = _with(tmp_path, **{"q-lookup": {"expect": {"values": [], "phrases": []}}})
    assert any(
        "q-lookup: expect has no values and no phrases" in p
        for p in dataset.validate(ds, NO_MINIMUMS)
    )


def test_unanswerable_with_values_is_refused(tmp_path: Path) -> None:
    ds = _with(
        tmp_path,
        **{"q-unans": {"expect": {"abstain": True, "values": [{"value": 1, "unit": "%"}]}}},
    )
    assert any(
        "q-unans: unanswerable expect must list no values" in p
        for p in dataset.validate(ds, NO_MINIMUMS)
    )


def test_missing_kind_is_refused(tmp_path: Path) -> None:
    ds = _with(tmp_path, **{"q-hr": {"kind": ""}})
    assert any(p.startswith("q-hr: kind ''") for p in dataset.validate(ds, NO_MINIMUMS))


def test_supersession_needs_superseded_values(tmp_path: Path) -> None:
    ds = _with(tmp_path, **{"q-super": {"expect": {"values": [{"value": 15, "unit": "bps"}]}}})
    assert any("no superseded_values" in p for p in dataset.validate(ds, NO_MINIMUMS))


def test_two_confidential_divisions_are_refused(tmp_path: Path) -> None:
    ds = _with(tmp_path, **{"q-calc": {"support_docs": ["mortgage-method", "hr-bands"]}})
    assert any(
        "q-calc: confidential documents from 2 divisions" in p
        for p in dataset.validate(ds, NO_MINIMUMS)
    )


def test_minimums_are_enforced(ds: dataset.Dataset) -> None:
    problems = dataset.validate(ds, {"unanswerable": 2})
    assert "kind unanswerable: 1 questions, minimum 2" in problems
    assert dataset.MINIMUMS == {
        "unanswerable": 100,
        "calculation": 100,
        "supersession": 40,
        "synonym": 40,
        "multi_hop": 30,
    }


def test_three_sets_and_their_identities(ds: dataset.Dataset) -> None:
    evals = set(dataset.evaluations(ds, ACCOUNTS))
    retail = ACCOUNTS["retail"]
    assert Evaluation("q-lookup", "entitled", retail) in evals
    assert Evaluation("q-lookup", "reader", READER) in evals
    # public/internal answer, no confidential document: asked once, as demo-reader
    assert Evaluation("q-internal", "entitled", READER) in evals
    assert not any(e.question == "q-internal" and e.set == "reader" for e in evals)
    assert Evaluation("q-hr", "entitled", ACCOUNTS["hr"]) in evals
    assert Evaluation("q-unans", "unanswerable", retail) in evals


def test_internal_answer_with_confidential_support_uses_the_division_account(
    tmp_path: Path,
) -> None:
    ds = _with(
        tmp_path,
        **{"q-calc": {"answer_doc": "mortgage-method", "support_docs": ["mortgage-params"]}},
    )
    evals = set(dataset.evaluations(ds, ACCOUNTS))
    assert Evaluation("q-calc", "entitled", ACCOUNTS["retail"]) in evals
    assert Evaluation("q-calc", "reader", READER) in evals


def test_split_is_per_question_and_stable() -> None:
    ids = [f"q{i}" for i in range(2000)]
    slices = {i: dataset.slice_of(i, "seed-1") for i in ids}
    dev = sum(1 for s in slices.values() if s == "dev") / len(ids)
    assert 0.27 < dev < 0.33
    # adding questions never moves an existing one
    assert all(dataset.slice_of(i, "seed-1") == slices[i] for i in ids[:50])
    assert any(dataset.slice_of(i, "seed-2") != slices[i] for i in ids[:50])


def test_expected_universe_from_files(ds: dataset.Dataset) -> None:
    uni = dataset.expected_universe(ds)
    uris = {u for u, _, _ in uni}
    assert "git://opencg-corpus-retail-confidential/mortgage-params.md" in uris
    assert "git://opencg-demo-group-internal/data-classification-standard.md" in uris
    assert (
        "git://opencg-demo-wealth-confidential/advisor-compensation-grid.md",
        "confidential:wealth",
    ) in {(u, c) for u, c, _ in uni}
    assert len(dataset.expected_universe(ds, include_packs=False)) == 8


def test_question_set_hash_changes_with_expect(tmp_path: Path) -> None:
    a = dataset.load(build(tmp_path / "a")).question_set_hash()
    b = _with(tmp_path, **{"q-hr": {"expect": {"values": [{"value": 1, "unit": "CAD"}]}}})
    assert a != b.question_set_hash()


@pytest.mark.parametrize(
    ("expect", "message"),
    [
        ({"abstain": True}, "needs a non-empty absent_terms list"),
        ({"abstain": True, "absent_terms": []}, "needs a non-empty absent_terms list"),
        ({"abstain": True, "absent_terms": "4.54%"}, "needs a non-empty absent_terms list"),
        ({"abstain": True, "absent_terms": ["", 4]}, "each absent_terms entry"),
    ],
)
def test_unanswerable_needs_absent_terms(tmp_path: Path, expect, message) -> None:
    ds = _with(tmp_path, **{"q-unans": {"expect": expect}})
    assert any(message in p for p in dataset.validate(ds, NO_MINIMUMS))


@pytest.mark.parametrize(
    ("superseded", "message"),
    [
        ({"value": 15, "unit": "bps"}, "superseded_values must be a list"),
        (["15 bps"], "each superseded value needs a numeric value"),
        ([{"value": "15", "unit": "bps"}], "each superseded value needs a numeric value"),
        ([{"value": True}], "each superseded value needs a numeric value"),
        ([{"value": 15, "unit": "furlongs"}], "unknown unit 'furlongs'"),
    ],
)
def test_invalid_superseded_values_are_refused(tmp_path: Path, superseded, message) -> None:
    ds = _with(
        tmp_path,
        **{
            "q-super": {
                "expect": {
                    "values": [{"value": 15, "unit": "bps"}],
                    "superseded_values": superseded,
                }
            }
        },
    )
    assert any(message in p for p in dataset.validate(ds, NO_MINIMUMS))


@pytest.mark.parametrize("any_of", ["prime", [], [""], [3], None])
def test_phrase_any_of_must_be_a_list_of_strings(tmp_path: Path, any_of) -> None:
    ds = _with(tmp_path, **{"q-lookup": {"expect": {"phrases": [{"any_of": any_of}]}}})
    assert any("any_of list of strings" in p for p in dataset.validate(ds, NO_MINIMUMS))


def test_values_must_be_a_list(tmp_path: Path) -> None:
    ds = _with(tmp_path, **{"q-lookup": {"expect": {"values": {"value": 1}}}})
    assert any("q-lookup: values must be a list" in p for p in dataset.validate(ds, NO_MINIMUMS))


@pytest.mark.parametrize("field", ["superseded_phrases", "superseded_values", "phrases"])
@pytest.mark.parametrize("bad", [False, {}, 0, ""])
def test_a_falsey_non_list_is_refused_not_read_as_empty(tmp_path: Path, field, bad) -> None:
    expect = {"values": [{"value": 15, "unit": "bps"}], field: bad}
    ds = _with(tmp_path, **{"q-super": {"expect": expect}})
    assert any(f"q-super: {field} must be a list" in p for p in dataset.validate(ds, NO_MINIMUMS))


def test_the_mini_corpus_still_validates(tmp_path: Path) -> None:
    assert dataset.validate(_with(tmp_path), NO_MINIMUMS) == []


@pytest.mark.parametrize("tol", [True, False, -0.01, float("nan"), "loose"])
def test_a_tolerance_must_be_a_non_negative_number(tmp_path, tol) -> None:
    qs = [dict(q) for q in QUESTIONS]
    calc = next(i for i, q in enumerate(qs) if q["kind"] == "calculation")
    qs[calc] = {**qs[calc], "expect": {**qs[calc]["expect"], "tolerance": tol}}
    ds = dataset.load(build(tmp_path / "c", qs))
    assert any("tolerance must be" in p for p in dataset.validate(ds, {}))


@pytest.mark.parametrize("tol", [0, 0.001, "exact"])
def test_valid_tolerances(tmp_path, tol) -> None:
    qs = [dict(q) for q in QUESTIONS]
    calc = next(i for i, q in enumerate(qs) if q["kind"] == "calculation")
    qs[calc] = {**qs[calc], "expect": {**qs[calc]["expect"], "tolerance": tol}}
    ds = dataset.load(build(tmp_path / "c", qs))
    assert not any("tolerance" in p for p in dataset.validate(ds, {}))
