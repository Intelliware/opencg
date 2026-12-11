"""Public datasets: resolving a prepared set, loading it and sampling it
(add-public-benchmarks D2, D4, D6).

`demo/scripts/public_sets.py` downloads, verifies and converts a pinned set into
demo/.corpus/public/<name>-<version>/; it is imported by path from this checkout, as
corpus_tree.py is, so the pins and the tree checks have one definition. Everything here
is file reading: no stack, no network.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from opencg_bench.dataset import Dataset, Doc, Question, sha256_bytes
from opencg_bench.settings import DEMO

PUBLIC_PREFIX = "git://opencg-public-"
MULTIHOP_TYPES = ("inference", "comparison", "temporal", "unanswerable")
DEFAULT_PER_TYPE = 100


@cache
def _module():
    spec = importlib.util.spec_from_file_location(
        "bench_public_sets", DEMO / "scripts" / "public_sets.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class PublicSetError(RuntimeError):
    pass


@dataclass(frozen=True)
class PublicRef:
    name: str
    version: str
    root: Path
    sources_sha256: str
    tree_sha256: str
    entry: dict = field(hash=False, compare=False)

    @property
    def label(self) -> str:
        return f"{self.name}@{self.version}"

    @property
    def prefix(self) -> str:
        """The source URI prefix of every document the seed ingests from this set."""
        return f"{PUBLIC_PREFIX}{self.name}/"

    @property
    def task(self) -> str:
        """'answering' (every arm, with a model) or 'retrieval' (A2 and A3 only)."""
        return str(self.entry["task"])

    def licence(self) -> dict:
        keys = ("title", "source", "licence", "licence_url", "licence_note", "attribution")
        return {k: self.entry.get(k) for k in keys}


def resolve_public(spec: str, pins: dict | None = None) -> PublicRef:
    """A prepared set, verified against its pin and unchanged since conversion."""
    m = _module()
    try:
        name, version, entry, pinned = m.resolve(spec, pins)
    except m.PublicSetError as exc:
        raise PublicSetError(str(exc)) from exc
    root = m.tree_path(name, version)
    digest = m.sources_digest(pinned)
    why = m.problem(root, digest)
    if why:
        raise PublicSetError(
            f"{name}@{version} in demo/.corpus/public can't be used: {why}; run "
            f"`make demo-seed PUBLIC_SET={name}@{version}` first"
        )
    tree = (root / m.TREE).read_text().strip()
    return PublicRef(name, version, root, digest, tree, entry)


def expected_universe(ref: PublicRef) -> set[tuple[str, str, str]]:
    """(source URI, classification, content hash) of every document the seed ingests."""
    docs = ref.root / "docs"
    return {
        (f"{ref.prefix}{p.relative_to(docs).as_posix()}", "public", sha256_bytes(p))
        for p in sorted(docs.rglob("*"))
        if p.is_file()
    }


# --- MultiHop-RAG ----------------------------------------------------------------------

_CATEGORY = re.compile(r"^- Category: (.*)$", re.M)


def _heading(text: str, fallback: str) -> str:
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return m.group(1).strip() if m else fallback


def expect_for(gold: str, kind: str) -> dict:
    """The `expect` block a MultiHop-RAG gold answer gives (D5)."""
    from opencg_bench.public_scoring import polar_of

    if kind == "unanswerable":
        return {"abstain": True}
    polar = polar_of(gold)
    if polar:
        return {"polar": polar}
    return {"phrases": [{"any_of": [gold.strip()]}]}


def load_multihop(ref: PublicRef) -> Dataset:
    """MultiHop-RAG as the harness's Dataset: each article's category is its division,
    every document is public, and a null question draws A1 from every category."""
    docs: dict[str, Doc] = {}
    for path in sorted((ref.root / "docs").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        m = _CATEGORY.search(text)
        docs[path.stem] = Doc(
            id=path.stem,
            title=_heading(text, path.stem),
            division=(m.group(1).strip() if m else "") or "uncategorised",
            classification="public",
            source_uri=f"{ref.prefix}{path.name}",
            path=path,
            origin="corpus",
        )
    categories = tuple(sorted({d.division for d in docs.values()}))
    raw = json.loads((ref.root / "questions.json").read_text(encoding="utf-8"))["questions"]
    questions = []
    for q in raw:
        kind = "unanswerable" if q["type"] == "null" else q["type"]
        evidence = list(q.get("evidence") or [])
        questions.append(
            Question(
                id=q["id"],
                kind=kind,
                question=q["question"],
                expect=expect_for(q["answer"], kind),
                persona_domain="",
                answer=q["answer"],
                answer_doc=evidence[0] if evidence else None,
                support_docs=tuple(evidence[1:]),
                a1_divisions=categories if kind == "unanswerable" else (),
            )
        )
    return Dataset(root=ref.root, docs=docs, pack_docs=[], questions=questions, fact_files=[])


def sample_rank(seed: str, question_id: str) -> str:
    return hashlib.sha256(f"{seed}:{question_id}".encode()).hexdigest()


def sample(questions: list[Question], seed: str, per_type: int | None) -> list[Question]:
    """`per_type` questions of each kind, the lowest SHA-256 of `<seed>:<id>` first;
    None takes every question."""
    if per_type is None:
        return sorted(questions, key=lambda q: q.id)
    if per_type < 1:
        raise PublicSetError(f"a sample needs at least one question per type, not {per_type}")
    by_kind: dict[str, list[Question]] = defaultdict(list)
    for q in questions:
        by_kind[q.kind].append(q)
    chosen = [
        q
        for kind in sorted(by_kind)
        for q in sorted(by_kind[kind], key=lambda q: sample_rank(seed, q.id))[:per_type]
    ]
    return sorted(chosen, key=lambda q: q.id)


def sample_hash(questions: list[Question]) -> str:
    return hashlib.sha256("\n".join(sorted(q.id for q in questions)).encode()).hexdigest()


# --- FiQA ------------------------------------------------------------------------------


@dataclass(frozen=True)
class RetrievalSet:
    queries: list[tuple[str, str]]  # (query ID, text), sorted by ID
    qrels: dict[str, dict[str, int]]  # query ID -> document ID -> relevance

    def question_set_hash(self) -> str:
        payload = {"queries": self.queries, "qrels": self.qrels}
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def load_retrieval(ref: PublicRef) -> RetrievalSet:
    raw = json.loads((ref.root / "questions.json").read_text(encoding="utf-8"))
    queries = sorted((str(q["id"]), str(q["question"])) for q in raw["queries"])
    qrels = {str(k): {str(d): int(r) for d, r in v.items()} for k, v in raw["qrels"].items()}
    return RetrievalSet(queries, qrels)
