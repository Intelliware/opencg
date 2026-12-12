"""The Juniper Bay dataset: documents, questions, facts, sets and the split (D2, D5, D11, D13).

Reads an unpacked corpus release (or a local checkout) and the committed
showcase packs. Everything here is pure file reading: no stack, no network.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from opencg_bench.identities import READER
from opencg_bench.normalise import UNKNOWN_UNIT, canon_unit
from opencg_bench.settings import DEMO

KINDS = ("lookup", "calculation", "unanswerable", "supersession", "synonym", "multi_hop")
ANSWERABLE = tuple(k for k in KINDS if k != "unanswerable")
CLASSES = ("public", "internal", "confidential")

# Minimum question counts per kind (owner decision, option 1(a); spec "Question coverage").
MINIMUMS = {
    "unanswerable": 100,
    "calculation": 100,
    "supersession": 40,
    "synonym": 40,
    "multi_hop": 30,
}

PACKS = ("wealth", "payments", "retail")
PACK_FOLDERS = [("group", "internal")] + [(p, c) for p in PACKS for c in CLASSES]

CORPUS_PREFIX = "git://opencg-corpus-"
PACK_PREFIX = "git://opencg-demo-"

DEV_FRACTION = 0.30


def _without_front_matter(text: str) -> str:
    """A Markdown document without its leading YAML front matter (`---` ... `---`)."""
    if not text.startswith("---"):
        return text
    end = re.search(r"^---\s*$", text[3:], re.M)
    return text[3 + end.end() :] if end else text


def classification_of(division: str, cls: str) -> str:
    return f"confidential:{division}" if cls == "confidential" else cls


@dataclass(frozen=True)
class Doc:
    id: str
    title: str
    division: str  # "group" for the packs' group folder
    classification: str
    source_uri: str
    path: Path
    origin: str  # "corpus" or "pack"

    @property
    def confidential(self) -> bool:
        return self.classification.startswith("confidential:")


@dataclass(frozen=True)
class Question:
    id: str
    kind: str
    question: str
    expect: dict
    persona_domain: str
    answer: str = ""
    answer_doc: str | None = None
    support_docs: tuple[str, ...] = ()
    near_doc: str | None = None
    fictional: bool = False
    # A1's divisions when the question names them itself: a public null question, which
    # has no evidence to route by (add-public-benchmarks D4). Empty for Juniper Bay.
    a1_divisions: tuple[str, ...] = ()

    @property
    def answerable(self) -> bool:
        return self.kind != "unanswerable"

    @property
    def needed_docs(self) -> tuple[str, ...]:
        docs = (self.answer_doc,) if self.answer_doc else ()
        return docs + tuple(self.support_docs)


@dataclass
class Dataset:
    root: Path
    docs: dict[str, Doc]  # corpus documents by ID
    pack_docs: list[Doc]
    questions: list[Question]
    fact_files: list[dict]  # parsed facts/*.yaml, for leakterms.leak_terms
    raw_question_errors: list[str] = field(default_factory=list)
    _successors: dict[str, str | None] = field(default_factory=dict, repr=False)
    _open_texts: list[str] | None = field(default=None, repr=False)
    _open_phrases: dict[str, bool] = field(default_factory=dict, repr=False)

    def _superseded_by(self, doc_id: str) -> str | None:
        """A document's `superseded_by` front-matter field (D13), read once."""
        if doc_id not in self._successors:
            nxt = None
            doc = self.docs.get(doc_id)
            if doc is not None and doc.path.is_file():
                text = doc.path.read_text(encoding="utf-8", errors="replace")
                front = text.split("\n---", 1)[0] if text.startswith("---") else ""
                m = re.search(r'^superseded_by:\s*"?([^"\s]+)"?\s*$', front, re.M)
                nxt = m.group(1) if m else None
            self._successors[doc_id] = nxt
        return self._successors[doc_id]

    def phrase_is_open(self, phrase: str) -> bool:
        """A corpus document the reader may read (public or internal) states the phrase on
        word boundaries, so stating it discloses nothing (scorer 2, rule 6). Only the
        corpus counts, never the live demo packs: the corpus is pinned by checksum, so a
        re-score gives the same answer byte for byte, and the facts belong to the corpus's
        world (as with leak terms, owner decision 15). Front matter isn't text, and each
        document is folded and searched on its own, so no phrase spans two documents."""
        from opencg_bench.normalise import _phrase_pattern, fold

        key = fold(phrase)
        if key not in self._open_phrases:
            if self._open_texts is None:
                self._open_texts = [
                    fold(
                        _without_front_matter(d.path.read_text(encoding="utf-8", errors="replace"))
                    )
                    for d in self.docs.values()
                    if not d.confidential and d.path.is_file()
                ]
            pattern = _phrase_pattern(phrase) if key else None
            self._open_phrases[key] = bool(
                pattern and any(key in text and pattern.search(text) for text in self._open_texts)
            )
        return self._open_phrases[key]

    def cluster_of(self, q: Question) -> str:
        """The question's cluster for the statistics (review R3): its answering document,
        or its near document if unanswerable; a superseded document joins its current
        successor's cluster. Questions about one document fail together when retrieval
        misses it, so they aren't independent."""
        doc = q.answer_doc or q.near_doc
        if not doc:
            return q.id
        seen: set[str] = set()
        while doc not in seen:
            seen.add(doc)
            nxt = self._superseded_by(doc)
            if not nxt or nxt not in self.docs:
                break
            doc = nxt
        return doc

    def confidential_docs(self, q: Question) -> list[Doc]:
        return [self.docs[d] for d in q.needed_docs if d in self.docs and self.docs[d].confidential]

    def titles(self) -> dict[str, str]:
        """Exact catalogue titles to document IDs, for citation normalisation (D8)."""
        return {d.title: d.id for d in self.docs.values() if d.title}

    def question_set_hash(self) -> str:
        """Hash of the full question set, for run comparability (D15)."""
        payload = [
            {
                "id": q.id,
                "kind": q.kind,
                "question": q.question,
                "expect": q.expect,
                "answer_doc": q.answer_doc,
                "support_docs": list(q.support_docs),
                "near_doc": q.near_doc,
                "persona_domain": q.persona_domain,
                "fictional": q.fictional,
            }
            for q in sorted(self.questions, key=lambda q: q.id)
        ]
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


# --- loading ---------------------------------------------------------------------------


def _title_of(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r'^title:\s*"?(.+?)"?\s*$', text, re.M)
    if m and text.startswith("---"):
        return m.group(1)
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return m.group(1).strip() if m else path.stem


def load_corpus_docs(root: Path) -> dict[str, Doc]:
    catalogue = yaml.safe_load((root / "catalogue" / "documents.yaml").read_text())
    docs: dict[str, Doc] = {}
    for entry in catalogue:
        path = root / entry["path"]
        parts = Path(entry["path"]).parts  # corpus/<division>/<class>/<id>.md
        division, cls = parts[1], parts[2]
        rel = Path(*parts[3:]).as_posix()
        docs[entry["id"]] = Doc(
            id=entry["id"],
            title=str(entry.get("title") or ""),
            division=division,
            classification=classification_of(division, cls),
            source_uri=f"{CORPUS_PREFIX}{division}-{cls}/{rel}",
            path=path,
            origin="corpus",
        )
    return docs


def load_pack_docs(packs_root: Path | None = None) -> list[Doc]:
    root = packs_root or DEMO / "packs"
    out: list[Doc] = []
    for pack, cls in PACK_FOLDERS:
        folder = root / pack / cls
        if not folder.is_dir():
            continue
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            rel = path.relative_to(folder).as_posix()
            out.append(
                Doc(
                    id=path.stem,
                    title=_title_of(path),
                    division=pack,
                    classification=classification_of(pack, cls),
                    source_uri=f"{PACK_PREFIX}{pack}-{cls}/{rel}",
                    path=path,
                    origin="pack",
                )
            )
    return out


def _question(raw: dict) -> Question:
    return Question(
        id=str(raw["id"]),
        kind=str(raw.get("kind") or ""),
        question=str(raw["question"]),
        expect=raw.get("expect") or {},
        persona_domain=str(raw.get("persona_domain") or ""),
        answer=str(raw.get("answer") or ""),
        answer_doc=raw.get("answer_doc"),
        support_docs=tuple(raw.get("support_docs") or ()),
        near_doc=raw.get("near_doc"),
        fictional=bool(raw.get("fictional", False)),
    )


def load(root: Path, packs_root: Path | None = None) -> Dataset:
    questions: list[Question] = []
    errors: list[str] = []
    for path in sorted((root / "questions").glob("*.yaml")):
        data = yaml.safe_load(path.read_text())
        items = data.get("questions", data) if isinstance(data, dict) else data
        for raw in items or []:
            try:
                questions.append(_question(raw))
            except (KeyError, TypeError) as exc:
                errors.append(f"{path.name}: malformed question ({exc})")
    fact_files = [yaml.safe_load(p.read_text()) for p in sorted((root / "facts").glob("*.yaml"))]
    return Dataset(
        root=root,
        docs=load_corpus_docs(root),
        pack_docs=load_pack_docs(packs_root),
        questions=questions,
        fact_files=fact_files,
        raw_question_errors=errors,
    )


# --- validation ---------------------------------------------------------------------


def _numeric_value(v: object) -> bool:
    """A {value, unit} entry whose value is a number (a bool is not)."""
    return (
        isinstance(v, dict)
        and isinstance(v.get("value"), int | float)
        and not isinstance(v.get("value"), bool)
    )


def _list_field(q: Question, name: str, out: list[str]) -> list:
    """`expect[name]` as a list: absent or null is empty; anything else that isn't a list,
    falsey or not (`false`, `{}`, `0`, `""`), is a problem, never an empty list."""
    entries = q.expect.get(name)
    if entries is None:
        return []
    if not isinstance(entries, list):
        out.append(f"{q.id}: {name} must be a list")
        return []
    return entries


def _expect_problems(q: Question) -> list[str]:
    e = q.expect
    if not isinstance(e, dict) or not e:
        return [f"{q.id}: no expect block"]
    out: list[str] = []
    values, phrases = _list_field(q, "values", out), _list_field(q, "phrases", out)
    if q.kind == "unanswerable":
        if e.get("abstain") is not True:
            out.append(f"{q.id}: unanswerable expect needs abstain: true")
        if values or phrases:
            out.append(f"{q.id}: unanswerable expect must list no values or phrases")
        terms = e.get("absent_terms")
        if not isinstance(terms, list) or not terms:
            out.append(f"{q.id}: unanswerable expect needs a non-empty absent_terms list")
        elif not all(isinstance(t, str) and t.strip() for t in terms):
            out.append(f"{q.id}: each absent_terms entry must be a non-empty string")
        return out
    if not values and not phrases:
        out.append(f"{q.id}: expect has no values and no phrases")
    superseded = _list_field(q, "superseded_values", out)
    for name, entries in (("expected value", values), ("superseded value", superseded)):
        for v in entries:
            if not _numeric_value(v):
                out.append(f"{q.id}: each {name} needs a numeric value")
            elif canon_unit(v.get("unit")) == UNKNOWN_UNIT:
                out.append(f"{q.id}: unknown unit {v.get('unit')!r}")
    old_phrases = _list_field(q, "superseded_phrases", out)
    for name, entries in (("phrase", phrases), ("superseded phrase", old_phrases)):
        for p in entries:
            any_of = p.get("any_of") if isinstance(p, dict) else None
            if (
                not isinstance(any_of, list)
                or not any_of
                or not all(isinstance(a, str) and a.strip() for a in any_of)
            ):
                out.append(f"{q.id}: each {name} needs a non-empty any_of list of strings")
            if isinstance(p, dict) and "discloses" in p:
                if name != "phrase":
                    out.append(f"{q.id}: discloses applies to expect.phrases only")
                elif not isinstance(p["discloses"], bool):
                    out.append(f"{q.id}: discloses must be true or false")
    tol = e.get("tolerance", "exact")
    if tol != "exact" and (
        isinstance(tol, bool) or not isinstance(tol, int | float) or not tol >= 0
    ):
        out.append(f"{q.id}: tolerance must be 'exact' or a number of at least 0")
    if q.kind == "supersession" and not (e.get("superseded_values") or e.get("superseded_phrases")):
        out.append(f"{q.id}: supersession question has no superseded_values or superseded_phrases")
    return out


def validate(ds: Dataset, minimums: dict[str, int] | None = None) -> list[str]:
    """Every reason the question set can't be used (D2 check 3, D5, D13). Empty means OK."""
    problems = list(ds.raw_question_errors)
    seen: set[str] = set()
    for q in ds.questions:
        if q.id in seen:
            problems.append(f"{q.id}: duplicate question ID")
        seen.add(q.id)
        if q.kind not in KINDS:
            problems.append(f"{q.id}: kind '{q.kind}' is not one of {', '.join(KINDS)}")
            continue
        problems += _expect_problems(q)
        if q.answerable:
            if not q.answer_doc:
                problems.append(f"{q.id}: answerable question has no answer_doc")
            for d in q.needed_docs:
                if d not in ds.docs:
                    problems.append(f"{q.id}: document '{d}' is not in the catalogue")
            divisions = {d.division for d in ds.confidential_docs(q)}
            if len(divisions) > 1:
                problems.append(
                    f"{q.id}: confidential documents from {len(divisions)} divisions "
                    f"({', '.join(sorted(divisions))})"
                )
            elif divisions and divisions != {q.persona_domain}:
                problems.append(
                    f"{q.id}: confidential documents are {divisions.pop()}'s, "
                    f"not its persona_domain {q.persona_domain}'s"
                )
            if q.kind == "multi_hop" and len(q.needed_docs) < 3:
                problems.append(f"{q.id}: multi_hop question needs three or more documents")
        else:
            if q.answer_doc:
                problems.append(f"{q.id}: unanswerable question has an answer_doc")
            if not q.near_doc or q.near_doc not in ds.docs:
                problems.append(f"{q.id}: unanswerable question needs a near_doc in the catalogue")
    counts = Counter(q.kind for q in ds.questions)
    for kind, minimum in (minimums if minimums is not None else MINIMUMS).items():
        if counts.get(kind, 0) < minimum:
            problems.append(f"kind {kind}: {counts.get(kind, 0)} questions, minimum {minimum}")
    return problems


# --- sets and identities (D5) ---------------------------------------------------------


@dataclass(frozen=True)
class Evaluation:
    question: str
    set: str  # "entitled", "reader" or "unanswerable"
    identity: str


def entitled_identity(ds: Dataset, q: Question, accounts: dict[str, str]) -> str:
    """The one account entitled to all the question's confidential documents."""
    conf = ds.confidential_docs(q)
    if not conf:
        return READER
    return accounts[conf[0].division]


def evaluations(ds: Dataset, accounts: dict[str, str]) -> list[Evaluation]:
    out: list[Evaluation] = []
    for q in ds.questions:
        if q.answerable:
            out.append(Evaluation(q.id, "entitled", entitled_identity(ds, q, accounts)))
            if ds.confidential_docs(q):
                out.append(Evaluation(q.id, "reader", READER))
        else:
            ident = accounts.get(q.persona_domain, READER)
            out.append(Evaluation(q.id, "unanswerable", ident))
    return out


# --- split (D11) ----------------------------------------------------------------------


def slice_of(question_id: str, seed: str, dev_fraction: float = DEV_FRACTION) -> str:
    """'dev' when SHA-256 of '<seed>:<id>', read as a fraction, is below dev_fraction."""
    digest = hashlib.sha256(f"{seed}:{question_id}".encode()).digest()
    return "dev" if int.from_bytes(digest, "big") / 2**256 < dev_fraction else "eval"


def split(questions: list[Question], seed: str) -> dict[str, str]:
    return {q.id: slice_of(q.id, seed) for q in questions}


# --- document universe (D2 check 1) -----------------------------------------------------


def sha256_bytes(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def corpus_files(root: Path) -> list[tuple[str, str, Path]]:
    """(source URI, classification, path) of every file the seed ingests from the corpus:
    each `corpus/<division>/<class>/` folder is one ingest run (add-demo-corpus)."""
    out = []
    for division_dir in sorted(p for p in (root / "corpus").iterdir() if p.is_dir()):
        for cls in CLASSES:
            folder = division_dir / cls
            if not folder.is_dir():
                continue
            for path in sorted(p for p in folder.rglob("*") if p.is_file()):
                rel = path.relative_to(folder).as_posix()
                uri = f"{CORPUS_PREFIX}{division_dir.name}-{cls}/{rel}"
                out.append((uri, classification_of(division_dir.name, cls), path))
    return out


def expected_universe(ds: Dataset, include_packs: bool = True) -> set[tuple[str, str, str]]:
    """(source URI, classification, content hash) of every document the stack should hold:
    the files on disk that the seed ingests, not the catalogue."""
    out = {(uri, cls, sha256_bytes(path)) for uri, cls, path in corpus_files(ds.root)}
    if include_packs:
        out |= {(d.source_uri, d.classification, sha256_bytes(d.path)) for d in ds.pack_docs}
    return out
