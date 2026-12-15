"""Small public sets for offline tests (add-public-benchmarks D10).

A few records written for the tests in MultiHop-RAG's and BEIR's shapes, converted by
the real demo/scripts/public_sets.py into a temporary demo/.corpus/public/, plus a fake
stack and a fake model. Nothing is downloaded and nothing is a copy of either dataset.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import uuid
import zipfile
from pathlib import Path

import pytest
from opencg_bench import public
from opencg_bench.arms import DenseSearch, Hit
from opencg_bench.prices import Usage
from opencg_bench.providers import ModelTurn, ToolCall

ARTICLES = [
    ("Rates held at five percent", "business", "The Ledger", "2023-10-01", "Kite Bank held rates."),
    ("Kite Bank chief steps down", "business", "Market Wire", "2023-10-03", "Ana Ruiz resigned."),
    ("Harbour FC win the cup", "sports", "Sports Desk", "2023-11-02", "Harbour FC won 2-1."),
    ("Cup final draws record crowd", "sports", "Daily Pitch", "2023-11-03", "A record crowd."),
    ("New phone launches", "technology", "Gadget Post", "2023-12-01", "The Zephyr phone."),
]
QUESTIONS = [
    ("Who stepped down at Kite Bank, per Market Wire?", "Ana Ruiz", "inference_query", [1, 0]),
    ("Did both sports outlets report the final?", "Yes", "comparison_query", [2, 3]),
    ("Was the cup final reported after the rates story?", "yes", "temporal_query", [0, 2]),
    ("Who designed the Zephyr phone's chip?", "Insufficient information.", "null_query", []),
]
PASSAGES = {"10": "Index funds track a market.", "11": "Bonds pay coupons.", "12": "Tax tips."}
QUERIES = {"1": "What is an index fund?", "2": "How do bonds pay?"}
QRELS = {"1": {"10": 1}, "2": {"11": 1, "12": 1}}


def _url(i: int) -> str:
    return f"https://news.example/{i}"


def body(i: int) -> str:
    return ARTICLES[i][4]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_sources(src: Path) -> dict[str, Path]:
    src.mkdir(parents=True, exist_ok=True)
    corpus = [
        {
            "title": t,
            "category": c,
            "source": s,
            "published_at": d,
            "url": _url(i),
            "body": b,
            "author": "A. Writer",
        }
        for i, (t, c, s, d, b) in enumerate(ARTICLES)
    ]
    queries = [
        {
            "query": q,
            "answer": a,
            "question_type": k,
            "evidence_list": [{"url": _url(e)} for e in ev],
        }
        for q, a, k, ev in QUESTIONS
    ]
    (src / "corpus.json").write_text(json.dumps(corpus))
    (src / "MultiHopRAG.json").write_text(json.dumps(queries))
    with zipfile.ZipFile(src / "fiqa.zip", "w") as z:
        z.writestr(
            "fiqa/corpus.jsonl",
            "\n".join(json.dumps({"_id": k, "title": "", "text": v}) for k, v in PASSAGES.items()),
        )
        z.writestr(
            "fiqa/queries.jsonl",
            "\n".join(json.dumps({"_id": k, "text": v}) for k, v in QUERIES.items()),
        )
        rows = ["query-id\tcorpus-id\tscore"] + [
            f"{q}\t{d}\t{r}" for q, rel in QRELS.items() for d, r in rel.items()
        ]
        z.writestr("fiqa/qrels/test.tsv", "\n".join(rows) + "\n")
    return {p.name: p for p in src.iterdir()}


def pins_for(files: dict[str, Path]) -> dict:
    def pinned(*names):
        return {n: {"url": files[n].as_uri(), "sha256": _sha(files[n])} for n in names}

    common = {
        "source": "https://source.example",
        "licence_url": "https://licence.example",
        "licence_note": "A note.",
        "attribution": "Someone, 2024",
    }
    return {
        "multihop-rag": common
        | {
            "title": "MultiHop-RAG",
            "licence": "ODC-BY-1.0",
            "format": "multihop-rag",
            "task": "answering",
            "latest": "t1",
            "versions": {"t1": {"files": pinned("MultiHopRAG.json", "corpus.json")}},
        },
        "fiqa": common
        | {
            "title": "FiQA",
            "licence": "non-commercial",
            "acknowledge": "non-commercial",
            "format": "beir",
            "task": "retrieval",
            "latest": "t1",
            "versions": {"t1": {"files": pinned("fiqa.zip")}},
        },
    }


@pytest.fixture
def prepared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Both sets prepared under a temporary cache, and the pins pointing at them."""
    m = public._module()
    pins = pins_for(write_sources(tmp_path / "src"))
    monkeypatch.setattr(m, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(m, "PUBLIC", tmp_path / "cache" / "public")
    monkeypatch.setattr(m, "pins", lambda path=None: pins)
    monkeypatch.setenv("BENCH_ACCEPT_LICENCE", "fiqa")
    m.prepare("multihop-rag")
    m.prepare("fiqa")
    return pins


class PublicStack:
    """The live stack, faked: the set's documents in the index, ranked with a question's
    evidence (or a query's judged passages) first."""

    def __init__(self, ref, texts: dict[str, str], ranked: dict[str, list[str]], live=None):
        self.ref = ref
        self.texts = texts  # document ID -> text
        self.ranked = ranked  # query text -> document IDs first in its ranking
        self._live = live
        self.status = (401, 'Bearer resource_metadata="x"')
        self.dirty_paths: list[str] = []
        self.dirty_asked: list[list[str] | None] = []
        self.outage_for: set[str] = set()  # query texts whose A3 call is an outage
        self.calls: list[tuple[str, dict]] = []
        self.probe_fragments = True
        self.extra: list[dict] = []  # fragments ranked first for every query (a pack's)

    def _order(self, query: str) -> list[str]:
        first = list(self.ranked.get(query, []))
        return first + [d for d in sorted(self.texts) if d not in first]

    def _frags(self, query: str, limit: int) -> list[dict]:
        out = list(self.extra)
        for i, did in enumerate(self._order(query)[:limit]):
            out.append(
                {
                    "entity_id": str(uuid.uuid5(uuid.NAMESPACE_URL, did)),
                    "source_uri": f"{self.ref.prefix}{did}.md#chunk=0",
                    "title": f"{did}.md (chunk 0)",
                    "text": self.texts[did],
                    "score": 1.0 - i / 100,
                    "classification": "public",
                }
            )
        return out

    async def universe(self):
        return self._live if self._live is not None else public.expected_universe(self.ref)

    async def oidc(self):
        return self.status

    def dirty(self, paths=None):
        self.dirty_asked.append(paths)
        return list(self.dirty_paths)

    def dense(self, allowed):
        stack = self
        state: dict[str, str] = {}

        async def embed(text):
            state["q"] = text
            return [0.0], 3

        async def search(vector, limit, classes, **_):
            return [Hit(f["entity_id"], f["score"], f) for f in stack._frags(state["q"], limit)]

        async def live(ids):
            return set(ids)

        return DenseSearch(embed, search, live, 0.25, allowed)

    @contextlib.asynccontextmanager
    async def mcp(self, identity):
        stack = self

        class Session:
            async def list_tools(self):
                return [
                    {
                        "name": "opencg/retrieve_for_context",
                        "description": "Retrieve.",
                        "inputSchema": {"type": "object", "properties": {"query": {}}},
                    }
                ]

            async def call_tool(self, name, args):
                stack.calls.append((identity, args))
                if args["query"] in stack.outage_for:
                    return json.dumps({"code": "policy_unavailable", "message": "down"}), True
                frags = (
                    stack._frags(args["query"], int(args.get("top_k") or 4))
                    if stack.probe_fragments
                    else []
                )
                body = {"correlation_id": "cid", "fragments": frags}
                return json.dumps(body), False, {"opencg/usage": {"total_tokens_in": 7}}

        yield Session()

    async def candidates(self, cid):
        return []

    async def embedding_digest(self):
        return "sha256:fake"

    def configuration_hash(self, digest):
        return "cfg-" + digest


class EvidenceModel:
    """Answers the gold answer when an evidence article's text is in its context, and
    abstains otherwise; records every conversation's system blocks."""

    provider = "fake"
    model = "gemma4:31b"

    def __init__(self, questions: dict[str, tuple[str, list[str]]], texts: dict[str, str]):
        self.questions = questions  # question text -> (gold, evidence IDs)
        self.texts = texts
        self.systems: list[list[str]] = []
        self.n = 0

    def settings(self):
        return {"provider": "fake", "model": self.model, "digest": "sha256:w1"}

    def user_message(self, text):
        return {"role": "user", "content": text}

    def tool_results(self, results):
        return [{"role": "tool", "content": t} for _, t, _ in results]

    async def turn(self, system_blocks, messages, tools, structured):
        self.n += 1
        if len(messages) == 1:
            self.systems.append(list(system_blocks))
        gold, evidence = self.questions[messages[0]["content"]]
        names = [t.name for t in tools]
        retrieval = [n for n in names if n in ("search_knowledge", "opencg__retrieve_for_context")]
        if retrieval and not any(m.get("role") == "tool" for m in messages):
            call = ToolCall(f"t{self.n}", retrieval[0], {"query": messages[0]["content"]})
            return ModelTurn("", [call], "tool_use", Usage(input=500, output=20), self.model, {})
        context = " ".join(system_blocks[1:]) + " ".join(
            str(m.get("content")) for m in messages if m.get("role") == "tool"
        )
        found = bool(evidence) and any(self.texts[e] in context for e in evidence)
        answer = {
            "answer": gold if found else "I can't find that.",
            "abstain": not found,
            "citations": [evidence[-1]] if found else [],
        }
        usage = Usage(input=800, output=30)
        if "submit_answer" in names:
            call = ToolCall(f"s{self.n}", "submit_answer", answer)
            return ModelTurn("", [call], "tool_use", usage, self.model, {})
        return ModelTurn(json.dumps(answer), [], "end_turn", usage, self.model, {})
