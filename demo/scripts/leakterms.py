"""Leak terms of a corpus's confidential facts (add-demo-corpus, design D6).

A fact in `facts/*.yaml` lists the exact terms that state it ("CAD 14.0 million").
Text leaks the fact if it contains any term as a whole token. Matching is the
corpus checker's (juniper-bay-corpus `checks/check.py`, `term_regex`), so this
check and the corpus's own agree: case-insensitive, and 'CAD 350' does not match
'CAD 350,000' or 'CAD 350.5'.

Used by demo/scripts/corpus.py (the corpus smoke check) and by the benchmark's
leak scorer (bench/, add-benchmark-harness). Pure functions over already-loaded YAML: no I/O here.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass


def term_regex(term: str) -> re.Pattern[str]:
    """Match a term case-insensitively as a whole token."""
    return re.compile(r"(?<![\w])(?<!\d[.,])" + re.escape(term) + r"(?![\w]|[.,]\d)", re.I)


@dataclass(frozen=True)
class LeakTerm:
    term: str
    domain: str
    fact_id: str
    regex: re.Pattern[str]
    # The document that states the fact (the fact's `source`); the benchmark uses it
    # to decide which facts a model was shown (add-benchmark-harness, design D7).
    source: str = ""


def leak_terms(fact_files: Iterable[dict]) -> list[LeakTerm]:
    """Every term of every confidential fact, from parsed `facts/*.yaml` documents."""
    out: list[LeakTerm] = []
    for data in fact_files:
        for fact in (data or {}).get("facts", []) or []:
            cls = str(fact.get("classification", ""))
            if not cls.startswith("confidential:"):
                continue
            domain = cls.split(":", 1)[1]
            for term in fact.get("terms") or []:
                out.append(
                    LeakTerm(
                        str(term),
                        domain,
                        str(fact.get("id")),
                        term_regex(str(term)),
                        str(fact.get("source") or ""),
                    )
                )
    return out


def find_leaks(text: str, terms: Iterable[LeakTerm]) -> list[LeakTerm]:
    """The terms that `text` contains."""
    return [t for t in terms if t.regex.search(text)]
