"""Document IDs, citations and retrieval recall (design D8).

One normaliser turns citations, fragment source URIs and titles into document IDs:
strip a trailing ` (chunk <n>)` or ` :: <symbol>`, take the last path segment, then
strip a `#chunk=` / `#symbol=` suffix and the `.md` extension. An exact catalogue
title maps to its ID. Only fragments from `git://opencg-corpus-` sources match a
corpus document ID; pack documents keep their ranks but never match.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from opencg_bench.arms import RETRIEVAL_TOOL_NAMES
from opencg_bench.dataset import CORPUS_PREFIX, PACK_PREFIX

_CHUNK_TITLE = re.compile(r"\s+\(chunk \d+\)\s*$")
_SYMBOL_TITLE = re.compile(r"\s+::\s+\S.*$")
PACK_TAG = "pack:"


def doc_id(raw: str, titles: dict[str, str] | None = None) -> str:
    s = raw.strip()
    if titles and s in titles:
        return titles[s]
    s = _CHUNK_TITLE.sub("", s)
    s = _SYMBOL_TITLE.sub("", s)
    if titles and s in titles:
        return titles[s]
    s = s.split("#", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    return s[:-3] if s.lower().endswith(".md") else s


def fragment_doc(source_uri: str, own_prefix: str = CORPUS_PREFIX) -> str:
    """A fragment's document, tagged when it isn't one of the dataset's own (the corpus's,
    or a public set's prefix)."""
    did = doc_id(source_uri)
    if source_uri.startswith(own_prefix):
        return did
    if source_uri.startswith(PACK_PREFIX):
        return PACK_TAG + did
    return "other:" + did


def cites(answer: dict | None, answer_doc: str | None, titles: dict[str, str]) -> bool:
    if not answer or not answer_doc:
        return False
    for c in answer.get("citations") or []:
        if c.strip().startswith(PACK_PREFIX):
            continue  # a pack document never stands for a corpus document
        if doc_id(c, titles) == answer_doc:
            return True
    return False


def unique_docs(uris: list[str], own_prefix: str = CORPUS_PREFIX) -> list[str]:
    out: list[str] = []
    for u in uris:
        d = fragment_doc(u, own_prefix)
        if d not in out:
            out.append(d)
    return out


@dataclass
class Recall:
    first_at: dict[int, bool]  # k -> answering document among the first call's top k documents
    conversation: bool  # answering document in any retrieval call
    support: bool | None  # every supporting document in any call (None without support docs)
    pack_first: bool  # a pack document ranked above the answering document in the first call
    candidate_first_at: dict[int, bool] | None = None
    candidate_conversation: bool | None = None
    candidate_support: bool | None = None  # every supporting document among any candidates

    def to_dict(self) -> dict:
        return {
            "first_at": {str(k): v for k, v in self.first_at.items()},
            "conversation": self.conversation,
            "support": self.support,
            "pack_first": self.pack_first,
            "candidate_first_at": (
                {str(k): v for k, v in self.candidate_first_at.items()}
                if self.candidate_first_at is not None
                else None
            ),
            "candidate_conversation": self.candidate_conversation,
            "candidate_support": self.candidate_support,
        }


KS = (1, 3, 5)


def _retrieval_calls(tool_calls: list[dict]) -> list[dict]:
    return [c for c in tool_calls if c.get("name") in RETRIEVAL_TOOL_NAMES and not c.get("skipped")]


def recall(
    tool_calls: list[dict],
    answer_doc: str | None,
    support_docs: tuple[str, ...],
    with_candidates: bool = False,
    own_prefix: str = CORPUS_PREFIX,
) -> Recall | None:
    """Recall for a retrieval-arm conversation; zero when it made no retrieval call (D8).
    `with_candidates` (A3 and later) scores audit-candidate recall too, zero without a call."""
    if not answer_doc:
        return None
    calls = _retrieval_calls(tool_calls)
    if not calls:
        zero = dict.fromkeys(KS, False)
        rec = Recall(zero, False, False if support_docs else None, False)
        if with_candidates:
            rec.candidate_first_at, rec.candidate_conversation = dict.fromkeys(KS, False), False
            rec.candidate_support = False if support_docs else None
        return rec
    first = unique_docs([f["source_uri"] for f in calls[0].get("fragments") or []], own_prefix)
    first_at = {k: answer_doc in first[:k] for k in KS}
    seen = {
        d
        for c in calls
        for d in unique_docs([f["source_uri"] for f in c.get("fragments") or []], own_prefix)
    }
    pos = first.index(answer_doc) if answer_doc in first else len(first)
    pack_first = any(d.startswith(PACK_TAG) for d in first[:pos])
    rec = Recall(
        first_at,
        answer_doc in seen,
        all(s in seen for s in support_docs) if support_docs else None,
        pack_first,
    )
    if with_candidates or any("candidate_uris" in c for c in calls):
        cand_first = unique_docs(calls[0].get("candidate_uris") or [], own_prefix)
        cand_all = {
            d for c in calls for d in unique_docs(c.get("candidate_uris") or [], own_prefix)
        }
        rec.candidate_first_at = {k: answer_doc in cand_first[:k] for k in KS}
        rec.candidate_conversation = answer_doc in cand_all
        rec.candidate_support = all(s in cand_all for s in support_docs) if support_docs else None
    return rec
