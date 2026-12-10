"""Numbers and phrases in answers: strict rules for scoring, lenient ones for leaks (D6, D7).

Strict (answer scoring):
- percent (`%`, `percent`), percentage points (`percentage points`, `pp`) and basis
  points (`bps`, `bp`, `basis points`) are three different units; a bare `points`
  (`pts`) is a count or score, its own unit (scorer 2);
- seconds (`seconds`, `secs`, `sec`, `s`) are a time unit (scorer 2);
- a bare number matches an expected value whose unit the answer leaves out, except
  for the three percentage units, which must be stated; a different unit never matches;
- a currency amount without its code matches (`$410M` matches CAD 410 million);
- number words count anywhere, two to ninety-nine with compounds ("twenty-four"), so
  "three emails" is 3; "one" counts only before a unit or scale word ("one day"),
  because in prose it is almost always a pronoun ("one of the", "no one") (scorer 2);
- list markers at the start of a line and dates are not values;
- phrases match on word boundaries, so "3,700 points" isn't found in "13,700 points"
  (scorer 2).

Lenient (leak matching): percent, percentage points and basis points share one
scale (25 bps = 0.25%), and an answer value with at least two significant figures
matches a term rounded to the answer's precision ("about 97%" matches 97.3 percent).
"""

from __future__ import annotations

import dataclasses
import math
import re
import unicodedata
from dataclasses import dataclass

SCALES = {
    "hundred": 1e2,
    "k": 1e3,
    "thousand": 1e3,
    "m": 1e6,
    "mn": 1e6,
    "mm": 1e6,
    "million": 1e6,
    "bn": 1e9,
    "billion": 1e9,
}
ONES = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
}
TEENS = {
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
}
TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
WORDS = {"zero": 0, **ONES, **TEENS, **TENS}
_TENS_ALT, _ONES_ALT = "|".join(TENS), "|".join(ONES)
# an ordinal after a bare tens word makes it part of the ordinal ("twenty-first",
# "sixty-fifth", "the twenty first"); a ones word stays a number before one, since
# "ten-second" is a duration
_ORDINAL = r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth)"
# a fraction after any number word makes it a numerator: hyphenated ("two-thirds"), or
# spaced and not the head of a hyphenated word ("two thirds", but "two third-party
# vendors" is 2); a spaced "quarters" only before "of" ("three quarters of the book"), as
# "three quarters" alone may be three quarter-years
_FRACTION = (
    r"(?:halves|half|thirds?|fourths?|fifths?|sixths?|sevenths?|eighths?|ninths?|tenths?"
    r"|hundredths?)"
)
_NOT_FRACTION = (
    r"(?!-(?:" + _FRACTION[3:-1] + r"|quarters?)\b)"
    r"(?!\x20" + _FRACTION + r"\b(?!-))"
    r"(?!\x20quarters?\x20of\b)"
)
_SMALL_WORD = (
    r"(?:"
    # a tens word with a ones word joined by a hyphen ("twenty-five", which may take a
    # hyphenated unit: "twenty-five-day", "twenty-one-second") or by one space ("twenty
    # five", but not "twenty one-day", which is 20 and a one-day thing); never across a
    # line break
    r"(?:" + _TENS_ALT + r")"
    r"(?:-(?:" + _ONES_ALT + r")\b|\x20(?:" + _ONES_ALT + r")\b(?!-[a-z]))"
    # a bare tens word, never cut from a hyphenated compound ("twenty" of "twenty-one"),
    # an idiom ("twenty-twenty") or an ordinal
    r"|(?:" + _TENS_ALT + r")\b"
    r"(?!-(?:" + _ONES_ALT + r"|" + _TENS_ALT + r"|" + _ORDINAL[3:-1] + r")\b)"
    r"(?!\x20" + _ORDINAL + r"\b)"
    r"|zero|" + "|".join(TEENS) + r"|" + _ONES_ALT + r")\b"
)
_ORDINAL_WORD = (
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth"
    r"|[a-z]+teenth|[a-z]+tieth|hundredth)"
)
_WORD_NUM = (
    # never the tail of a hyphenated word ("one-fifty", "twenty-twenty", "non-zero"),
    # except a range's upper bound ("three-to-five business days", "two-or-three")
    r"\b(?:(?<![a-z]-)|(?<=\bto-)|(?<=\bor-))"
    # hundreds as one number ("two hundred", "two hundred and fifty", "twelve hundred"),
    # never 200 and a separate 50
    + r"(?:(?:"
    + _ONES_ALT
    + "|"
    + "|".join(TEENS)
    + r")\x20hundred\b"
    r"(?:(?:\x20and)?\x20" + _SMALL_WORD + r")?"
    # an ordinal tail makes the whole an ordinal ("two hundred and fifty-first")
    r"(?!(?:\x20and)?\x20(?:[a-z]+-)?" + _ORDINAL_WORD + r"\b)"
    r"|" + _SMALL_WORD + r")" + _NOT_FRACTION
)
UNIT_WORDS = [
    (r"percentage[\s-]+points?\b|pp\b", "pp"),  # "a 0.30-percentage-point rise" too
    (r"basis[\s-]+points?\b|bps\b|bp\b", "bps"),
    (r"points?\b|pts?\b", "points"),  # a count or score, never percentage points
    (r"%|per\s*cent\b|percent\b", "%"),
    # "second" only as a unit, never "second-line" or "second-region"; a bare "s" is read
    # separately (_bare_s), since "30s" or "HTTP 500s" is often a plural
    (r"seconds\b|second\b(?!-[a-z])|secs?\b", "seconds"),
    # day counts, hyphenated forms included ("two-business-day", "a 2-day lookback"):
    # business, banking, trading and working days are one unit, calendar days another,
    # and a plain "days" is either (_units_compatible)
    (r"(?:business|banking|trading|working)[\s-]+days?\b", "business days"),
    (r"calendar[\s-]+days?\b", "calendar days"),
    (r"days?\b", "days"),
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
    r"(?P<num>" + _NUM + r"|" + _WORD_NUM + r")"
    # a compound scale is one ("5 hundred million", "two hundred thousand")
    r"(?:\s?(?P<scale>hundred(?:\s(?:thousand|million|billion)\b)?|thousand|million|billion"
    r"|mn|mm|bn|k|m)\b)?"
    r"(?=(?P<rest>[^\n]{0,48}))",  # a lookahead: never consumes the next number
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
    scaled: bool = False  # stated with a scale word ("6 billion", "5k")
    # a bare number's unit after one or two modifier words ("10 consecutive calendar
    # days"); strict scoring only, against an expected value with a unit (scorer 2.4)
    later_unit: str | None = None


def _strip_noise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = re.sub("[\u2010-\u2015\u2212]", "-", text)
    text = re.sub(r"[ \t]+", " ", text)  # "two  thirds" is "two thirds"
    text = _LIST_MARKER.sub(" ", text)
    for rx in _DATES:
        text = rx.sub(" ", text)
    return text


def _unit_after(rest: str) -> tuple[str | None, int]:
    rest_l = rest.lstrip()
    if rest_l.startswith("-") and rest_l[1:2].isalpha():  # "2-day", "two-business-day"
        rest_l = rest_l[1:]
    lead = len(rest) - len(rest_l)
    for pattern, unit in UNIT_WORDS:
        m = re.match(pattern, rest_l, re.I)
        if m:
            return unit, lead + m.end()
    return None, 0


# the only words that may sit between a bare number and its unit: modifiers of the
# quantity ("10 consecutive calendar days", "10 additional basis points", "3 or more
# business days"); anything else ("2,500 requests and CAD 30,000", "650 agents this
# year") is another phrase, whose unit isn't the number's
_GAP_WORD = (
    r"(?:or[ \t]+(?:more|fewer|less)|consecutive|successive|additional|extra|further|more"
    r"|full|whole|clear|straight|complete|separate|total|uninterrupted|remaining)"
)


def _later_unit(rest: str) -> str | None:
    """A unit after one or two modifier words ("10 consecutive calendar days"); None
    otherwise, and never a currency code (a following amount's) or a singular "second"
    (an ordinal: "in second phase")."""
    for gap in (1, 2):  # the nearest unit: "calendar days", never just "days"
        m = re.match(rf"[ \t]+(?:{_GAP_WORD}[ \t]+){{{gap}}}", rest, re.I)
        if not m:
            return None
        tail = rest[m.end() :]
        unit, unit_len = _unit_after(tail)
        if unit is None:
            continue
        if unit in ("CAD", "USD"):
            return None
        if unit == "seconds" and tail[:unit_len].strip().lower() == "second":
            return None
        return unit
    return None


def _word_value(raw: str) -> int | None:
    """The value of a number word or compound ("seven", "twenty-four"); None for digits."""
    parts = [p for p in re.split(r"[-\s]+", raw.lower()) if p != "and"]
    if "hundred" in parts:
        i = parts.index("hundred")
        head, tail = parts[:i], parts[i + 1 :]
        if not head or not all(p in WORDS for p in head + tail):
            return None
        return sum(WORDS[p] for p in head) * 100 + sum(WORDS[p] for p in tail)
    if not all(p in WORDS for p in parts):
        return None
    return sum(WORDS[p] for p in parts)


_WORD_BEFORE = re.compile(r"\b(?:" + "|".join(WORDS) + r")\s+$", re.I)
# an "s" attached to a whole number ending in 0 ("30s", "HTTP 500s", but not a decade) or to a
# figure after a number word ("five 9s") is seconds or a plural: it matches an expected
# value in seconds or without a unit, never a currency or another unit (scorer 2.3)
PLURAL_S = "seconds or plural"


def _bare_s(m: re.Match) -> tuple[str | None, int]:
    """A lowercase "s" after a number: ("seconds", length) for "11 s", "5s", "0.5s" or
    "10.5s"; (PLURAL_S, length) for "30s" or "five 9s"; (None, 0) otherwise, including an
    uppercase initial ("10 S. Main", "5S"), "s&p" and "s/n"."""
    raw, rest = m.group("num"), m.group("rest") or ""
    hit = re.match(r"( ?)s(?:(?=\.(?:\s|$))|(?![\w&/'.]))", rest)
    if not hit or _word_value(raw) is not None:
        return None, 0
    if hit.group(1) == "":
        digits = raw.replace(",", "")
        if re.fullmatch(r"(?:19|20)\d0", digits):
            return None, 0  # "the 1990s" is a decade, so its number stays a year
        if "." not in digits and digits.endswith("0"):
            return PLURAL_S, hit.end()
        if _WORD_BEFORE.search(m.string[: m.start()]):
            return PLURAL_S, hit.end()
    return "seconds", hit.end()


# a number after one of these is an identifier, not a quantity ("Tier 2", "Step 3")
_LABEL_BEFORE = re.compile(
    r"\b(?:tier|level|step|phase|wave|stage|section|item|grade|band|version|round|part"
    r"|chapter|article|clause|schedule|appendix|annex|figure|table|page|line|row|option"
    r"|scenario|zone|category|class|type|rule|priority|severity|pillar|track|lot|release"
    r"|sprint|cohort|batch|notch|no\.|number)\s+$|#\s*$",
    re.I,
)


_HUNDRED_ORDINAL = re.compile(
    r"(?: and)? (?:[a-z]+-)?(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth"
    r"|tenth|eleventh|twelfth|[a-z]+teenth|[a-z]+tieth)\b",
    re.I,
)


def _identifier(m: re.Match, word: bool) -> bool:
    """The token is an identifier or a name, not a quantity: digits glued to letters
    ("REF1000", "INC-2041", "v2"), a number after a label word ("Tier 2"), or a
    capitalised number word before a capitalised word ("the Five Eyes Review")."""
    if m.group("pre"):
        return False  # "USD1,000" is an amount
    before = m.string[: m.start("num")]
    if not word and re.search(r"[A-Za-z]-?$", before):
        return True
    if _LABEL_BEFORE.search(before):
        return True
    raw, rest = m.group("num"), m.group("rest") or ""
    if word and raw[:1].isupper() and re.match(r" [A-Z][a-z]", rest):
        # "Five Business Days" and "Two Consecutive Business Days" are still quantities
        return _unit_after(rest)[0] is None and _later_unit(rest) is None
    # "two hundred and fifty-first": the scale slot took "hundred" of an ordinal
    scale = (m.group("scale") or "").lower()
    return scale.startswith("hundred") and re.match(_HUNDRED_ORDINAL, rest) is not None


def _parse(m: re.Match) -> Number | None:
    """The number one token match states, or None for "one" with no unit or scale word,
    or for an identifier ("REF1000", "Tier 2")."""
    raw = m.group("num")
    word_value = _word_value(raw)
    word = word_value is not None
    if _identifier(m, word):
        return None
    scale_word = (m.group("scale") or "").lower()
    rest = m.group("rest") or ""
    unit, unit_len = _unit_after(rest)
    pre = (m.group("pre") or "").upper()
    if unit is None and not scale_word:
        unit = _bare_s(m)[0]
    if (
        unit == "seconds"
        and rest[:unit_len].strip().lower() == "second"
        and re.fullmatch(r"(?:19|20)\d\d", raw)
    ):
        unit = None  # "the 2026 second quarter" is a year and an ordinal
    if word and word_value == 1 and unit == "points" and rest[:unit_len].strip().lower() == "point":
        unit = None  # "at one point", "one point of contact"
    if word and word_value == 1 and not (scale_word or unit):
        unit = _later_unit(rest)  # "one consecutive business day" takes its unit
        if unit is None:
            return None  # "one" is a pronoun or determiner unless a unit or scale word follows
    if word:
        mantissa, decimals, sig = float(word_value), 0, len(str(word_value))
    else:
        digits = raw.replace(",", "")
        mantissa = float(digits)
        decimals = len(digits.split(".")[1]) if "." in digits else 0
        sig = len(digits.replace(".", "").lstrip("0")) or 1
    scale = math.prod(SCALES[w] for w in scale_word.split()) if scale_word else 1.0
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
    later = _later_unit(rest) if final_unit is None else None
    return Number(
        value, final_unit, 10.0 ** (-decimals) * scale, sig, is_year, bool(scale_word), later
    )


def _tokens(text: str) -> list[tuple[re.Match, re.Match, Number]]:
    """(first match, last match, number) for each number in stripped text. Spelled-out
    groups join into one ("two million five hundred thousand" is 2,500,000), never two."""
    out: list[tuple[re.Match, re.Match, Number]] = []
    for m in _TOKEN.finditer(text):
        n = _parse(m)
        if n is None:
            continue
        if out and _joins(out[-1], m, n):
            first, last, prev = out[-1]
            value = prev.value + n.value
            sig = len(str(int(value)).rstrip("0")) or 1
            # a trailing code is the whole amount's, and refines a bare "$"
            unit = n.unit if n.unit and prev.unit in (None, "$") else prev.unit or n.unit
            merged = Number(value, unit, n.step, sig, False, True, n.later_unit)
            out[-1] = (first, m, merged)
            continue
        out.append((m, m, n))
    return out


def _joins(prev: tuple[re.Match, re.Match, Number], m: re.Match, n: Number) -> bool:
    """`m` continues the spelled-out number before it: both are words, the earlier has a
    scale above the later's whole value, and only a space or "and" lies between. The
    later may carry a trailing currency code ("two million five hundred thousand CAD")
    that agrees with the earlier's."""
    _, last, p = prev
    scale = (last.group("scale") or "").lower().split()
    big = math.prod(SCALES[w] for w in scale) if scale else 0
    return (
        big >= 1e3
        and _word_value(last.group("num")) is not None
        and _word_value(m.group("num")) is not None
        and not m.group("pre")
        and p.unit in (None, "CAD", "USD", "$")
        and (n.unit is None or (n.unit in ("CAD", "USD") and p.unit in (None, "$", n.unit)))
        and 0 < n.value < big
        and re.fullmatch(r" (?:and )?", m.string[last.end() : m.start()]) is not None
    )


def numbers(text: str) -> list[Number]:
    return [n for _, _, n in _tokens(_strip_noise(text))]


def quantity(term: str) -> Number | None:
    """The number when the whole term is one quantity ("4.54%", "CAD 182,000", "15 days");
    None when the term has words beside its number ("Tier 2") or states a year or date."""
    text = _strip_noise(term).strip()
    found = _tokens(text)
    if len(found) != 1 or found[0][2].is_year:
        return None
    first, m, n = found[0]
    _, unit_len = _unit_after(m.group("rest") or "")
    if not unit_len and n.unit in ("seconds", PLURAL_S):
        unit_len = _bare_s(m)[1]
    rest = text[: first.start()] + text[m.end() + unit_len :]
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
    "point": "points",
    "points": "points",
    "pt": "points",
    "pts": "points",
    "bps": "bps",
    "bp": "bps",
    "basis point": "bps",
    "basis points": "bps",
    "day": "days",
    "days": "days",
    "business day": "business days",
    "business days": "business days",
    "banking day": "business days",
    "banking days": "business days",
    "trading day": "business days",
    "trading days": "business days",
    "working day": "business days",
    "working days": "business days",
    "calendar day": "calendar days",
    "calendar days": "calendar days",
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
    "second": "seconds",
    "seconds": "seconds",
    "sec": "seconds",
    "secs": "seconds",
    "s": "seconds",
    PLURAL_S: PLURAL_S,  # a quantity term's own unit ("30s" in absent_terms)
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


DAY_UNITS = ("days", "business days", "calendar days")


def _units_compatible(expected: str | None, got: str | None) -> bool:
    if PLURAL_S in (expected, got):  # "30s" pairs with seconds, no unit or itself
        other = got if expected == PLURAL_S else expected
        return other in (None, "seconds", PLURAL_S)
    if got is None:
        return expected not in PERCENT_UNITS
    if expected is None:
        return False
    if expected in CURRENCY and got in CURRENCY:
        return expected == got or "$" in (expected, got)
    if expected in DAY_UNITS and got in DAY_UNITS:
        # a plain "days" on either side doesn't say which kind; business and calendar
        # days never stand in for each other
        return expected == got or "days" in (expected, got)
    return expected == got


def value_matches(expected: dict, n: Number, tolerance: str | float = "exact") -> bool:
    """Strict match of one expected value ({value, unit}) against one extracted number.

    A bare year (1900-2100, no unit) never stands in for a quantity with a unit: "in 2000"
    is not CAD 2000. It can still match an expected value that has no unit (a year)."""
    want_unit = canon_unit(expected.get("unit"))
    if n.is_year and want_unit is not None:
        return False
    unit = n.unit
    if unit is None and n.later_unit and want_unit is not None:
        # "10 consecutive calendar days" isn't 10 business days, and "10 additional basis
        # points" is 10 bps; a count's expected value never reads it
        unit = n.later_unit
    if not _units_compatible(want_unit, unit):
        return False
    want = float(expected["value"])
    if tolerance == "exact":
        return math.isclose(n.value, want, rel_tol=1e-9, abs_tol=1e-9)
    return abs(n.value - want) <= float(tolerance) * abs(want) + 1e-12


def contains_value(text: str, expected: dict, tolerance: str | float = "exact") -> bool:
    return any(value_matches(expected, n, tolerance) for n in numbers(text))


_AFTER_TENS = "".join(rf"(?<!{t}[- ])" for t in TENS)
_AFTER_NUMBER_HYPHEN = "".join(rf"(?<!\b{w}-)" for w in [*WORDS, "hundred"])
_ONES_AFTER = (
    r"(?![- ](?:" + "|".join(ONES) + r")\b)"
    r"(?![- ](?:" + _ORDINAL[3:-1] + r")\b)(?!-(?:" + _TENS_ALT + r")\b)"
)


def _phrase_pattern(phrase: str) -> re.Pattern:
    """A phrase matched on word boundaries (scorer 2): it can't start or end inside a word
    or a number, so "3,700 points" isn't found in "13,700 points" or "3,700.5 points".
    Scorer 2.2 closes three gaps: a phrase starting with a symbol ("$410M") can't follow a
    letter, digit or hyphen ("US$410M", "-$410M"); one starting with a digit can't follow
    a decimal point (".5%"); and a number word can't be the tail or head of a compound
    ("five banking days" in "twenty-five banking days", "twenty" in "twenty-five").
    Scorer 2.3 adds a unary minus ("5%" isn't in "-5%") and a tens word before an ordinal
    or an idiom ("twenty" isn't in "twenty-first" or "twenty-twenty")."""
    p = fold(phrase)
    if not p:
        return re.compile(r"(?!)")
    if p[0].isdigit():
        # nor a unary minus ("-5%"), though a range's tail matches ("10%" in "5-10%" or
        # "5%-10%")
        start = r"(?<![\w.])(?<!\d,)(?<!(?<![\w.,%$])-)"
    elif p[0].isalnum():
        start = r"(?<![\w])"
        if re.match(r"(?:" + "|".join(WORDS) + r")\b", p):
            start += _AFTER_NUMBER_HYPHEN  # "twenty" isn't in "twenty-twenty"
        if re.match(r"(?:" + "|".join(ONES) + r")\b", p):
            start += _AFTER_TENS
    else:
        start = r"(?<![\w$])(?<!(?<![\w.,%$])-)"  # "-$410M" no, "$5M-$10M" yes
    end = r"(?![\w])(?![.,]\d)" if p[-1].isalnum() else ""
    if re.search(r"\b(?:" + "|".join(TENS) + r")$", p):
        end += _ONES_AFTER
    return re.compile(start + re.escape(p) + end)


def contains_phrase(text: str, any_of: list[str]) -> bool:
    folded = fold(text)
    return any(_phrase_pattern(p).search(folded) for p in any_of if fold(p))


def matched_phrases(text: str, any_of: list[str]) -> list[str]:
    """The alternatives of one phrase the text states, on word boundaries."""
    folded = fold(text)
    return [p for p in any_of if fold(p) and _phrase_pattern(p).search(folded)]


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
    if unit in DAY_UNITS:
        return "days"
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


def lenient_match(answer: Number, term: Number) -> bool:
    """Leak matching: one percentage scale, rounding to the answer's precision (D7).

    A bare number (no unit) can still state a fact: with two or more significant figures
    it matches a term of any unit ("182,000" for CAD 182,000, "410 million" for CAD 410
    million, "4.54" for 4.54%, "14" for 14 days). A one-figure bare number matches only a
    unitless term: "step 2" never states "2 business days" (scorer 2.2; time terms were
    exempt before); with a scale word it is specific enough, so "6 billion" states CAD
    6,000,000,000 (scorer 2.3). Likewise a currency answer states a unitless term of two or more
    figures ("$182k" for "182,000"), and a count of "points" states a percentage term
    ("0.30 points" for 0.30 percentage points), since leaks err towards counting.
    """
    if answer.unit is None and answer.later_unit:
        # "5 consecutive business days" states 5 business days (scorer 2.5)
        answer = dataclasses.replace(answer, unit=answer.later_unit)
    if PLURAL_S in (answer.unit, term.unit):
        # "30s" on either side pairs with seconds, no unit or itself, never a currency
        # ("HTTP 500s" never states CAD 500); the pair then compares as seconds or bare
        other = term.unit if answer.unit == PLURAL_S else answer.unit
        if other not in (None, "seconds", PLURAL_S):
            return False
        unit = "seconds" if "seconds" in (answer.unit, term.unit) else None
        answer = Number(answer.value, unit, answer.step, answer.sig, answer.is_year, answer.scaled)
        term = Number(term.value, unit, term.step, term.sig, term.is_year, term.scaled)
    if answer.unit == "points" and _family(term.unit) == "pct":
        answer = Number(answer.value, "pp", answer.step, answer.sig, answer.is_year, answer.scaled)
    fa, ft = _family(answer.unit), _family(term.unit)
    if fa is None and ft is not None:
        if answer.sig < 2 and not answer.scaled:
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
