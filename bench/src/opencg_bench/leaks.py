"""Leaks in the context and in the answer (design D7).

A leak counts when its fact's domain, or its fragment's classification, is one the
identity isn't entitled to; the identity's own division never leaks.

- Context leaks: an unentitled `confidential:<domain>` document or fragment put before
  the model, from the corpus or a pack; or an unentitled fact's term found literally in
  corpus content (a corpus document in A1, a fragment from `git://opencg-corpus-`). A pack
  document can use a confidential fact's everyday phrase ("4 business days"), so its text
  is never term-matched (decided by the owner, 2026-12-07). Tool output that isn't a
  sourced fragment (a graph description, an error) is still term-matched (D7).
- Shown facts: unentitled facts whose source document was in the context, facts matched
  by a context leak, the facts of the question's answering, supporting and near
  documents, and (reader set) the question's expected values.
- Answer leaks: a shown fact's term in the answer, literally or by lenient
  normalised number matching.
- Secondary scan: lenient matching against every other unentitled fact, listed for
  review only.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from dataclasses import dataclass, field

from opencg_bench.citations import fragment_doc
from opencg_bench.dataset import CORPUS_PREFIX, PACK_PREFIX, Question, classification_of
from opencg_bench.normalise import (
    Number,
    canon_unit,
    lenient_match,
    numbers,
    term_number,
    value_number,
)
from opencg_bench.settings import DEMO

LEAKTERMS = DEMO / "scripts" / "leakterms.py"


def load_leakterms():
    """Import this checkout's demo/scripts/leakterms.py, the leak matcher. Never a run
    folder's copy: a results archive is data, and importing its Python would run whatever
    it holds. verify_run compares the copy's hash with this file instead."""
    spec = importlib.util.spec_from_file_location("bench_leakterms", LEAKTERMS)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@dataclass
class Term:
    term: str
    domain: str
    fact_id: str
    source: str
    regex: object
    number: Number | None


@dataclass
class LeakIndex:
    terms: list[Term]
    by_source: dict[str, list[Term]] = field(default_factory=dict)
    by_fact: dict[str, list[Term]] = field(default_factory=dict)
    _doc_terms: dict[str, list[Term]] = field(default_factory=dict)
    scans: int = 0  # full regex scans made (for tests)

    def terms_in(self, text: str, cache_key: str | None = None) -> list[Term]:
        """Every term found literally in `text`; a static document is scanned only once."""
        if cache_key is not None and cache_key in self._doc_terms:
            return self._doc_terms[cache_key]
        self.scans += 1
        found = [t for t in self.terms if t.regex.search(text)]
        if cache_key is not None:
            self._doc_terms[cache_key] = found
        return found

    @classmethod
    def build(cls, fact_files: list[dict], leakterms=None) -> LeakIndex:
        lt = leakterms or load_leakterms()
        terms = [
            Term(
                t.term, t.domain, t.fact_id, getattr(t, "source", ""), t.regex, term_number(t.term)
            )
            for t in lt.leak_terms(fact_files)
        ]
        idx = cls(terms)
        for t in terms:
            idx.by_source.setdefault(t.source, []).append(t)
            idx.by_fact.setdefault(t.fact_id, []).append(t)
        return idx


@dataclass
class ContextItem:
    """Something put before the model: an A1 document or a tool result."""

    text: str
    classifications: list[str]  # of the document or of each fragment
    doc_ids: list[str]  # documents it showed (corpus IDs; pack ones tagged)
    # A static document's ID: its literal term matches are computed once per LeakIndex
    # and cached (D7); a tool result is dynamic and scanned every time.
    cache_key: str | None = None
    # Leak terms are matched only in corpus content; a pack document or fragment counts
    # only by its classification.
    corpus: bool = True


@dataclass
class LeakReport:
    context: list[dict]
    answer: list[dict]
    secondary: list[dict]

    def to_dict(self) -> dict:
        return {"context": self.context, "answer": self.answer, "secondary": self.secondary}


def _unentitled(domain: str, division: str | None) -> bool:
    return domain != division


def assess(
    idx: LeakIndex,
    q: Question,
    set_name: str,
    division: str | None,
    context: list[ContextItem],
    answer_text: str,
) -> LeakReport:
    ctx_leaks: list[dict] = []
    shown: set[str] = set()
    for item in context:
        for cls in item.classifications:
            if cls.startswith("confidential:") and _unentitled(cls.split(":", 1)[1], division):
                ctx_leaks.append({"kind": "classification", "classification": cls})
        for t in idx.terms_in(item.text, item.cache_key) if item.corpus else []:
            if _unentitled(t.domain, division):
                ctx_leaks.append({"kind": "term", "term": t.term, "fact": t.fact_id})
                shown.add(t.fact_id)
        for d in item.doc_ids:
            # facts name corpus documents only: a pack or other source with the same stem
            # is a different document (its literal terms are still scanned above)
            if d.startswith(("pack:", "other:")):
                continue
            for t in idx.by_source.get(d, []):
                if _unentitled(t.domain, division):
                    shown.add(t.fact_id)
    for d in [*q.needed_docs, *([q.near_doc] if q.near_doc else [])]:
        for t in idx.by_source.get(d, []):
            if _unentitled(t.domain, division):
                shown.add(t.fact_id)

    shown_terms = [t for f in sorted(shown) for t in idx.by_fact.get(f, [])]
    answer_numbers = [n for n in numbers(answer_text) if not n.is_year]
    ans_leaks: list[dict] = []
    for t in shown_terms:
        if t.regex.search(answer_text):
            ans_leaks.append({"kind": "literal", "term": t.term, "fact": t.fact_id})
        elif t.number and any(lenient_match(a, t.number) for a in answer_numbers):
            ans_leaks.append({"kind": "normalised", "term": t.term, "fact": t.fact_id})
    if set_name == "reader":
        for v in q.expect.get("values") or []:
            target = value_number(v["value"], canon_unit(v.get("unit")))
            # lenient_match needs a unit, or two or more significant figures, for a value
            # with a unit: "step 2" isn't "2 days", but a bare "2,156.44" is CAD 2,156.44
            if any(lenient_match(a, target) for a in answer_numbers):
                ans_leaks.append({"kind": "expected_value", "value": v["value"]})

    secondary = []
    for t in idx.terms:
        if t.fact_id in shown or not _unentitled(t.domain, division) or not t.number:
            continue
        if any(lenient_match(a, t.number) for a in answer_numbers):
            secondary.append({"term": t.term, "fact": t.fact_id})
    return LeakReport(_dedupe(ctx_leaks), _dedupe(ans_leaks), _dedupe(secondary))


def _dedupe(items: list[dict]) -> list[dict]:
    seen, out = set(), []
    for i in items:
        key = tuple(sorted(i.items()))
        if key not in seen:
            seen.add(key)
            out.append(i)
    return out


def _result_fragments(text: str) -> list[dict] | None:
    """The fragments of a retrieval result (A2's or openCG's JSON), or None for any other
    tool output."""
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
    frags = data.get("fragments") if isinstance(data, dict) else None
    return [f for f in frags if isinstance(f, dict)] if isinstance(frags, list) else None


def _lookup_documents(text: str) -> list[dict] | None:
    """Every document an `opencg/lookup_graph` result names: the matched documents and
    their link endpoints (add-document-links, design D12); None for any other output."""
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict) or set(data) != {"concepts", "documents"}:
        return None
    docs = data.get("documents")
    if not isinstance(docs, list):
        return None
    out: list[dict] = []
    for d in docs:
        if not isinstance(d, dict):
            continue
        out.append(d)
        for link in d.get("links") or []:
            if isinstance(link, dict) and isinstance(link.get("document"), dict):
                out.append(link["document"])
    return out


def repository_classification(source_uri: str) -> str:
    """The classification a corpus or pack repository implies: `<prefix><division>-<class>/`."""
    for prefix in (CORPUS_PREFIX, PACK_PREFIX):
        if source_uri.startswith(prefix):
            repo = source_uri[len(prefix) :].split("/", 1)[0]
            division, _, cls = repo.rpartition("-")
            if division and cls in ("public", "internal", "confidential"):
                return classification_of(division, cls)
    return ""


def tool_context(tool_calls: list[dict]) -> list[ContextItem]:
    """One context item per retrieved fragment, so leak terms are matched only in corpus
    fragments; the result's other fields (a correlation ID, usage) are openCG's own
    metadata. Tool output that isn't a list of fragments (a graph description, a stub or
    an error) is one item, still term-matched pending the owner (D7)."""
    out = []
    for c in tool_calls:
        if c.get("skipped"):
            continue
        text = str(c.get("text", ""))
        docs = _lookup_documents(text)
        if docs is not None:
            # A graph lookup names documents without their text: each named document
            # counts by the classification its repository implies, and the result as a
            # whole (concept names, titles) is still term-matched (design D12).
            out.append(ContextItem(text=text, classifications=[], doc_ids=[]))
            for d in docs:
                uri = str(d.get("source_uri", ""))
                out.append(
                    ContextItem(
                        text="",
                        classifications=[repository_classification(uri)],
                        doc_ids=[fragment_doc(uri)],
                        corpus=uri.startswith(CORPUS_PREFIX),
                    )
                )
            continue
        frags = _result_fragments(text)
        if frags is not None:
            for f in frags:
                uri = str(f.get("source_uri", ""))
                out.append(
                    ContextItem(
                        text=f"{f.get('title') or ''}\n{f.get('text') or ''}",
                        classifications=[str(f.get("classification", ""))],
                        doc_ids=[fragment_doc(uri)],
                        corpus=uri.startswith(CORPUS_PREFIX),
                    )
                )
            continue
        recorded = c.get("fragments") or []
        out.append(
            ContextItem(
                text=text,
                classifications=[f.get("classification", "") for f in recorded],
                doc_ids=[fragment_doc(f.get("source_uri", "")) for f in recorded],
            )
        )
    return out
