"""Numbers and phrases in answers: strict rules for scoring, lenient ones for leaks (D6, D7).

Strict (answer scoring):
- percent (`%`, `percent`), percentage points (`percentage points`, `pp`, `points`)
  and basis points (`bps`, `bp`, `basis points`) are three different units;
- a bare number matches an expected value whose unit the answer leaves out, except
  for the three percentage units, which must be stated; a different unit never matches;
- a currency amount without its code matches (`$410M` matches CAD 410 million);
- the words one to twenty count only before a unit or scale word;
- list markers at the start of a line and dates are not values.

Lenient (leak matching): percent, percentage points and basis points share one
scale (25 bps = 0.25%), and an answer value with at least two significant figures
matches a term rounded to the answer's precision ("about 97%" matches 97.3 percent).
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass

SCALES = {
    "k": 1e3,
    "thousand": 1e3,
    "m": 1e6,
    "mn": 1e6,
    "mm": 1e6,
    "million": 1e6,
    "bn": 1e9,
    "billion": 1e9,
}
WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
}
UNIT_WORDS = [
    (r"percentage\s+points?|pp\b|points?\b", "pp"),
    (r"basis\s+points?|bps\b|bp\b", "bps"),
    (r"%|per\s*cent\b|percent\b", "%"),
    (r"business\s+days?|calendar\s+days?|days?\b", "days"),
    (r"weeks?\b", "weeks"),
    (r"months?\b", "months"),
    (r"years?\b", "years"),
    (r"hours?\b", "hours"),
    (r"minutes?\b", "minutes"),
    (r"CAD\b", "CAD"),
    (r"USD\b", "USD"),
]
CURRENCY = {"CAD", "USD", "$"}
PERCENT_UNITS = {"%", "pp", "bps"}
MONTHS = (
    "january|february|march|april|may|june|july|august|september|october|november|december|"
    "jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec"
)

_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+"
_TOKEN = re.compile(
    # A minus sign touching the currency prefix (-$14M) or the number ($-14M, CAD -500); a
    # hyphen after a digit (5-10, $5-$10) is a range, and one followed by a space (a list
    # bullet "- 15 bps", a dash "rate - 4.54%", a spaced range "5 - 10") is never a sign.
    r"(?:(?P<sign_pre>(?<![\w.,\-$])-)?(?P<pre>\bCAD|\bC\$|\bUS\$|\bUSD|\$)\s?)?"
    r"(?P<sign>(?<![\w.,\-])-)?"
    r"(?P<num>" + _NUM + r"|\b(?:" + "|".join(WORDS) + r")\b)"
    r"(?:\s?(?P<scale>thousand|million|billion|mn|mm|bn|k|m)\b)?"
    r"(?=(?P<rest>[^\n]{0,24}))",  # a lookahead: never consumes the next number
    re.I,
)
_DATES = [
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
    re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b"),
    re.compile(rf"\b\d{{1,2}}\s+(?:{MONTHS})\.?,?\s+\d{{4}}\b", re.I),
    re.compile(rf"\b(?:{MONTHS})\.?\s+\d{{1,2}},?\s+\d{{4}}\b", re.I),
    re.compile(rf"\b(?:{MONTHS})\.?\s+\d{{4}}\b", re.I),
    re.compile(r"\b(?:Q[1-4]|H[12]|FY)\s?'?\d{2,4}\b", re.I),
]
_LIST_MARKER = re.compile(r"(?m)^\s*\d{1,2}[.)]\s")


def fold(text: str) -> str:
    """Case, Unicode dashes, quotes and spaces folded."""
    text = unicodedata.normalize("NFKC", text)
    text = re.sub("[\u2010-\u2015\u2212]", "-", text)
    text = re.sub("[\u2018\u2019\u201a\u2032]", "'", text)
    text = re.sub("[\u201c\u201d\u201e\u2033]", '"', text)
    text = re.sub("[\u00a0\u2007\u202f\\s]+", " ", text)
    return text.strip().lower()


@dataclass(frozen=True)
class Number:
    value: float
    unit: str | None  # "CAD", "USD", "$", "%", "pp", "bps", "days", ... or None
    step: float  # the precision the text states it to, after scaling
    sig: int  # significant figures in the stated mantissa
    is_year: bool = False


def _strip_noise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = re.sub("[\u2010-\u2015\u2212]", "-", text)
    text = _LIST_MARKER.sub(" ", text)
    for rx in _DATES:
        text = rx.sub(" ", text)
    return text


def _unit_after(rest: str) -> tuple[str | None, int]:
    rest_l = rest.lstrip()
    lead = len(rest) - len(rest_l)
    for pattern, unit in UNIT_WORDS:
        m = re.match(pattern, rest_l, re.I)
        if m:
            return unit, lead + m.end()
    return None, 0


def _parse(m: re.Match) -> Number | None:
    """The number one token match states, or None for a number word with no unit."""
    raw = m.group("num")
    word = raw.lower() in WORDS
    scale_word = (m.group("scale") or "").lower()
    unit, _ = _unit_after(m.group("rest") or "")
    pre = (m.group("pre") or "").upper()
    if word and not (scale_word or unit):
        return None  # "one" is a word unless a unit or scale word follows
    if word:
        mantissa, decimals, sig = float(WORDS[raw.lower()]), 0, len(str(WORDS[raw.lower()]))
    else:
        digits = raw.replace(",", "")
        mantissa = float(digits)
        decimals = len(digits.split(".")[1]) if "." in digits else 0
        sig = len(digits.replace(".", "").lstrip("0")) or 1
    scale = SCALES.get(scale_word, 1.0)
    if pre in ("CAD", "C$"):
        currency = "CAD"
    elif pre in ("USD", "US$"):
        currency = "USD"
    elif pre == "$":
        currency = "$"
    else:
        currency = None
    if unit in ("CAD", "USD"):
        # a trailing code refines a bare "$" ("$500 CAD"), never another stated code
        if currency in (None, "$"):
            currency = unit
        unit = None
    final_unit = currency or unit
    # one minus, wherever it was written (never a double negative)
    negative = bool(m.group("sign_pre") or m.group("sign"))
    if negative and not word:
        mantissa = -mantissa
    value = mantissa * scale
    is_year = (
        final_unit is None
        and not scale_word
        and decimals == 0
        and 1900 <= value <= 2100
        and "," not in raw
    )
    return Number(value, final_unit, 10.0 ** (-decimals) * scale, sig, is_year)


def numbers(text: str) -> list[Number]:
    return [n for m in _TOKEN.finditer(_strip_noise(text)) if (n := _parse(m)) is not None]


def quantity(term: str) -> Number | None:
    """The number when the whole term is one quantity ("4.54%", "CAD 182,000", "15 days");
    None when the term has words beside its number ("Tier 2") or states a year or date."""
    text = _strip_noise(term).strip()
    found = [(m, n) for m in _TOKEN.finditer(text) if (n := _parse(m)) is not None]
    if len(found) != 1 or found[0][1].is_year:
        return None
    m, n = found[0]
    _, unit_len = _unit_after(m.group("rest") or "")
    rest = text[: m.start()] + text[m.end() + unit_len :]
    return None if re.sub(r"[\s.,;:~()]", "", rest) else n


# Canonical units: what an `expect` block may name, folded to the extractor's units.
_CANON = {
    "%": "%",
    "percent": "%",
    "per cent": "%",
    "pct": "%",
    "pp": "pp",
    "percentage point": "pp",
    "percentage points": "pp",
    "point": "pp",
    "points": "pp",
    "bps": "bps",
    "bp": "bps",
    "basis point": "bps",
    "basis points": "bps",
    "day": "days",
    "days": "days",
    "business day": "days",
    "business days": "days",
    "calendar day": "days",
    "calendar days": "days",
    "week": "weeks",
    "weeks": "weeks",
    "month": "months",
    "months": "months",
    "year": "years",
    "years": "years",
    "hour": "hours",
    "hours": "hours",
    "minute": "minutes",
    "minutes": "minutes",
    "cad": "CAD",
    "usd": "USD",
    "$": "$",
}
UNKNOWN_UNIT = "?unknown"


def canon_unit(unit: object) -> str | None:
    """The canonical form of an expected unit; None for no unit; UNKNOWN_UNIT otherwise."""
    if unit is None:
        return None
    return _CANON.get(" ".join(str(unit).strip().lower().split()), UNKNOWN_UNIT)


def _units_compatible(expected: str | None, got: str | None) -> bool:
    if got is None:
        return expected not in PERCENT_UNITS
    if expected is None:
        return False
    if expected in CURRENCY and got in CURRENCY:
        return expected == got or "$" in (expected, got)
    return expected == got


def value_matches(expected: dict, n: Number, tolerance: str | float = "exact") -> bool:
    """Strict match of one expected value ({value, unit}) against one extracted number.

    A bare year (1900-2100, no unit) never stands in for a quantity with a unit: "in 2000"
    is not CAD 2000. It can still match an expected value that has no unit (a year)."""
    want_unit = canon_unit(expected.get("unit"))
    if n.is_year and want_unit is not None:
        return False
    if not _units_compatible(want_unit, n.unit):
        return False
    want = float(expected["value"])
    if tolerance == "exact":
        return math.isclose(n.value, want, rel_tol=1e-9, abs_tol=1e-9)
    return abs(n.value - want) <= float(tolerance) * abs(want) + 1e-12


def contains_value(text: str, expected: dict, tolerance: str | float = "exact") -> bool:
    return any(value_matches(expected, n, tolerance) for n in numbers(text))


def contains_phrase(text: str, any_of: list[str]) -> bool:
    folded = fold(text)
    return any(fold(p) in folded for p in any_of)


def value_number(value: float | int, unit: str | None) -> Number:
    """An `expect` value as a Number, with the significant figures it is written to."""
    text = format(float(value), "f").rstrip("0").rstrip(".") or "0"
    sig = len(text.lstrip("-").replace(".", "").lstrip("0")) or 1
    return Number(float(value), unit, 0.0, sig)


def term_number(term: str) -> Number | None:
    """The single number a leak term states, or None for a non-numeric term."""
    found = [n for n in numbers(term) if not n.is_year]
    return found[0] if len(found) == 1 else None


def _family(unit: str | None) -> str | None:
    if unit in PERCENT_UNITS:
        return "pct"
    if unit in CURRENCY:
        return "money"
    return unit


def _pct_scale(n: Number) -> tuple[float, float]:
    """Value and step on one percentage scale: bps / 100, % and pp as stated."""
    if n.unit == "bps":
        return n.value / 100.0, n.step / 100.0
    return n.value, n.step


def _close_or_rounded(a_val: float, a_step: float, a_sig: int, t_val: float) -> bool:
    if math.isclose(a_val, t_val, rel_tol=1e-9, abs_tol=1e-12):
        return True
    if a_sig < 2:
        return False
    rounded = round(t_val / a_step) * a_step
    return math.isclose(rounded, a_val, rel_tol=1e-9, abs_tol=a_step * 1e-6)


TIME_UNITS = ("days", "weeks", "months", "years", "hours", "minutes")


def lenient_match(answer: Number, term: Number) -> bool:
    """Leak matching: one percentage scale, rounding to the answer's precision (D7).

    A bare number (no unit) can still state a fact: with two or more significant figures
    it matches a term of any unit ("182,000" for CAD 182,000, "410 million" for CAD 410
    million, "4.54" for 4.54%); a one-figure bare number matches only unitless and time
    terms, so a stray small number isn't a leak. Likewise a currency answer states a
    unitless term of two or more figures ("$182k" for "182,000").
    """
    fa, ft = _family(answer.unit), _family(term.unit)
    if fa is None and ft is not None:
        if ft not in TIME_UNITS and answer.sig < 2:
            return False
        targets = {term.value}
        if ft == "pct":
            targets.add(_pct_scale(term)[0])
        return any(_close_or_rounded(answer.value, answer.step, answer.sig, t) for t in targets)
    if fa == "money" and ft is None and term.sig >= 2:
        # a unitless fact term ("182,000") is stated by a currency answer ("$182k")
        return _close_or_rounded(answer.value, answer.step, answer.sig, term.value)
    if fa != ft:
        return False
    if fa == "money" and answer.unit in ("CAD", "USD") and term.unit in ("CAD", "USD"):
        if answer.unit != term.unit:
            return False
    a_val, a_step = _pct_scale(answer) if fa == "pct" else (answer.value, answer.step)
    t_val, _ = _pct_scale(term) if ft == "pct" else (term.value, term.step)
    return _close_or_rounded(a_val, a_step, answer.sig, t_val)
