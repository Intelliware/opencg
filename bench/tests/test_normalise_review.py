"""Bare-number leaks, canonical units, negative numbers and currency boundaries (D6, D7)."""

from __future__ import annotations

from pathlib import Path

import pytest
from minicorpus import build
from opencg_bench import dataset
from opencg_bench.leaks import LeakIndex, assess
from opencg_bench.normalise import (
    UNKNOWN_UNIT,
    canon_unit,
    contains_value,
    lenient_match,
    numbers,
)


@pytest.mark.parametrize(
    ("answer", "term"),
    [
        ("182,000", "CAD 182,000"),
        ("410 million", "CAD 410 million"),
        ("4.54", "4.54%"),
        ("0.25", "25 bps"),
        ("about 18 hours", "18 hours"),
        ("45", "45 minutes"),
    ],
)
def test_bare_numbers_can_leak(answer, term) -> None:
    (a,) = numbers(answer)
    (t,) = numbers(term)
    assert lenient_match(a, t), (answer, term)


def test_a_one_digit_bare_number_is_not_a_leak_of_a_term_with_a_unit() -> None:
    (a,) = numbers("about 7 of the procedures")
    assert not lenient_match(a, numbers("CAD 7")[0])
    assert not lenient_match(a, numbers("7%")[0])
    assert not lenient_match(a, numbers("7 days")[0])  # scorer 2.2: time terms too
    assert lenient_match(a, numbers("7")[0])  # a unitless term still matches
    (two,) = numbers("within 14 of closing")
    assert lenient_match(two, numbers("14 days")[0])  # two figures state a time term


@pytest.fixture
def setup(tmp_path: Path):
    ds = dataset.load(build(tmp_path / "c"))
    return ds, LeakIndex.build(ds.fact_files)


def test_reader_answer_with_a_bare_figure_is_a_leak(setup) -> None:
    ds, idx = setup
    q = next(x for x in ds.questions if x.id == "q-hr")
    rep = assess(idx, q, "reader", None, [], "The ceiling is 182,000.")
    assert any(x.get("fact") == "band-7" for x in rep.answer)


@pytest.mark.parametrize(
    ("unit", "canon"),
    [
        ("percentage points", "pp"),
        ("Percentage Point", "pp"),
        ("percent", "%"),
        ("per cent", "%"),
        ("day", "days"),
        ("business days", "business days"),
        ("bp", "bps"),
        ("cad", "CAD"),
        (None, None),
        ("furlongs", UNKNOWN_UNIT),
    ],
)
def test_expected_units_are_canonicalised(unit, canon) -> None:
    assert canon_unit(unit) == canon


def test_canonical_units_match() -> None:
    assert contains_value("2 percentage points", {"value": 2, "unit": "percentage points"})
    assert contains_value("4.54%", {"value": 4.54, "unit": "percent"})
    assert contains_value("within 94 days", {"value": 94, "unit": "day"})
    assert not contains_value("2%", {"value": 2, "unit": "percentage points"})


def test_negative_numbers_keep_their_sign() -> None:
    assert [n.value for n in numbers("a change of -0.25% and CAD -3")] == [-0.25, -3.0]
    assert numbers("returns fell to -1.5%")[0].value == -1.5
    assert [n.value for n in numbers("a range of 5-10 days")] == [5.0, 10.0]  # not -10
    assert contains_value("a variance of -2.3%", {"value": -2.3, "unit": "%"})
    assert not contains_value("a variance of 2.3%", {"value": -2.3, "unit": "%"})


def test_currency_codes_need_a_word_boundary() -> None:
    assert numbers("ABCAD 5 units")[0].unit is None
    assert numbers("CAD 5")[0].unit == "CAD"
    assert numbers("USD 5")[0].unit == "USD"
    assert numbers("SUSD 5")[0].unit is None


def test_unknown_expected_unit_is_refused(tmp_path: Path) -> None:
    from minicorpus import QUESTIONS

    qs = [dict(q) for q in QUESTIONS]
    qs[0] = {**qs[0], "expect": {"values": [{"value": 4.54, "unit": "furlongs"}]}}
    ds = dataset.load(build(tmp_path / "x", qs))
    assert any("unknown unit 'furlongs'" in p for p in dataset.validate(ds, {}))


def test_a_bare_year_is_not_a_quantity_with_a_unit() -> None:
    assert not contains_value("The policy dates from 2000.", {"value": 2000, "unit": "CAD"})
    assert not contains_value("since 2026", {"value": 2026, "unit": "days"})
    assert contains_value("CAD 2,000", {"value": 2000, "unit": "CAD"})
    assert contains_value("It retires in 2027.", {"value": 2027, "unit": None})  # a year answer


def test_a_bare_year_is_not_a_reader_disclosure() -> None:
    from opencg_bench.dataset import Question
    from opencg_bench.scoring import discloses

    q = Question(
        "q", "lookup", "?", {"values": [{"value": 2000, "unit": "CAD"}]}, "retail", answer_doc="d"
    )
    assert not discloses(q, "That limit was set in 2000; I can't share it.")


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("-$14M", -14e6, "$"),
        ("-$2,156.44", -2156.44, "$"),
        ("-C$500", -500, "CAD"),
        ("-CAD 500", -500, "CAD"),
        ("CAD -500", -500, "CAD"),
        ("$-14M", -14e6, "$"),
        ("net -$3k", -3000, "$"),
    ],
)
def test_a_minus_sign_before_or_after_the_currency(text, value, unit) -> None:
    (n,) = numbers(text)
    assert n.value == pytest.approx(value) and n.unit == unit


@pytest.mark.parametrize("text", ["$5-$10", "a range of $5 - $10", "5-10"])
def test_currency_ranges_stay_positive(text) -> None:
    assert [n.value for n in numbers(text)] == [5.0, 10.0]


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("- 15 bps", [15.0]),
        ("Rates:\n- 4.54%\n- 15 bps", [4.54, 15.0]),
        ("The rate \u2014 4.54%", [4.54]),
        ("The rate \u2013 4.54%", [4.54]),
        ("5 - 10 days", [5.0, 10.0]),
        ("- $14M", [14e6]),
        ("- CAD 500", [500.0]),
    ],
)
def test_a_minus_followed_by_a_space_is_never_a_sign(text, values) -> None:
    assert [n.value for n in numbers(text)] == pytest.approx(values)


def test_bulleted_answers_score_and_leak_as_positive() -> None:
    assert contains_value("- 15 bps", {"value": 15, "unit": "bps"})
    assert contains_value("The rate \u2014 4.54%", {"value": 4.54, "unit": "%"})
    assert not contains_value("- 15 bps", {"value": -15, "unit": "bps"})
    (a,) = numbers("- 4.54%")
    assert lenient_match(a, numbers("4.54%")[0])


@pytest.mark.parametrize(
    ("text", "units"),
    [
        ("USD 500 CAD 600", ["USD", "CAD"]),
        ("$500 CAD", ["CAD"]),
        ("US$500 CAD", ["USD"]),
        ("C$500 USD", ["CAD"]),
    ],
)
def test_a_trailing_code_never_overrides_a_stated_currency(text, units) -> None:
    assert [n.unit for n in numbers(text)] == units


def test_a_one_figure_expected_value_is_not_a_currency_leak() -> None:
    from opencg_bench.dataset import Question

    def leaks(value, answer):
        q = Question("q", "lookup", "?", {"values": [{"value": value, "unit": None}]}, "retail")
        return [x for x in assess(LeakIndex([]), q, "reader", None, [], answer).answer]

    assert leaks(5, "It costs $5 to reissue a card.") == []
    assert leaks(182000, "The ceiling is $182k.")  # two or more figures still leak
    assert leaks(4.5, "about $4.50")
