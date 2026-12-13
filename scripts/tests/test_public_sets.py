"""Unit tests for demo/scripts/public_sets.py (run by `make test-scripts`).

The fixtures are a few records written for these tests in each source's shape, served
from a temporary folder through file:// URLs: nothing is downloaded.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import zipfile
from pathlib import Path

import pytest

DEMO_SCRIPTS = Path(__file__).resolve().parent.parent.parent / "demo" / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, DEMO_SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


ps = _load("public_sets")

ARTICLES = [
    {
        "title": "Rates   held\nsteady",
        "author": "A. Writer",
        "source": "The Example Times",
        "published_at": "2023-10-01T12:00:00+00:00",
        "category": "business",
        "url": "https://news.example/a",
        "body": "The central bank held its rate at 5%.\n",
    },
    {
        "title": "Team wins final",
        "author": None,
        "source": "Sports Daily",
        "published_at": "2023-11-02T09:00:00+00:00",
        "category": "sports",
        "url": "https://news.example/b",
        "body": "The home side won 2-1.",
    },
]
QUERIES = [
    {
        "query": "Did both outlets report a result?",
        "answer": "Yes",
        "question_type": "comparison_query",
        "evidence_list": [
            {"url": "https://news.example/b"},
            {"url": "https://news.example/a"},
            {"url": "https://news.example/b"},
        ],
    },
    {
        "query": "Who chaired the meeting?",
        "answer": "Insufficient information.",
        "question_type": "null_query",
        "evidence_list": [],
    },
]
PASSAGES = [
    {"_id": "10", "title": "", "text": "Index funds track a market.", "metadata": {}},
    {"_id": "7", "title": "", "text": "   ", "metadata": {}},
    {"_id": "3", "title": "Tax", "text": "Deduct business travel.", "metadata": {}},
]
BEIR_QUERIES = [
    {"_id": "1", "text": "What is an index fund?", "metadata": {}},
    {"_id": "2", "text": "Unjudged query", "metadata": {}},
]
QRELS = "query-id\tcorpus-id\tscore\n1\t10\t1\n1\t7\t1\n"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def sources(tmp_path: Path) -> dict[str, Path]:
    src = tmp_path / "src"
    src.mkdir()
    (src / "corpus.json").write_text(json.dumps(ARTICLES))
    (src / "MultiHopRAG.json").write_text(json.dumps(QUERIES))
    with zipfile.ZipFile(src / "fiqa.zip", "w") as z:
        z.writestr("fiqa/corpus.jsonl", "\n".join(json.dumps(p) for p in PASSAGES) + "\n")
        z.writestr("fiqa/queries.jsonl", "\n".join(json.dumps(q) for q in BEIR_QUERIES) + "\n")
        z.writestr("fiqa/qrels/test.tsv", QRELS)
    return {p.name: p for p in src.iterdir()}


@pytest.fixture
def pins(sources: dict[str, Path]) -> dict:
    def files(*names):
        return {n: {"url": sources[n].as_uri(), "sha256": _sha(sources[n])} for n in names}

    common = {
        "licence_url": "https://licence.example",
        "licence_note": "A note.",
        "attribution": "Someone, 2024",
        "source": "https://source.example",
    }
    return {
        "multihop-rag": {
            **common,
            "title": "MultiHop-RAG",
            "licence": "ODC-BY-1.0",
            "format": "multihop-rag",
            "task": "answering",
            "latest": "v1",
            "versions": {"v1": {"files": files("MultiHopRAG.json", "corpus.json")}},
        },
        "fiqa": {
            **common,
            "title": "FiQA",
            "licence": "non-commercial",
            "format": "beir",
            "task": "retrieval",
            "acknowledge": "non-commercial",
            "latest": "v1",
            "versions": {"v1": {"files": files("fiqa.zip")}},
        },
    }


@pytest.fixture(autouse=True)
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "corpus-cache"
    monkeypatch.setattr(ps, "CACHE", root)
    monkeypatch.setattr(ps, "PUBLIC", root / "public")
    monkeypatch.delenv("BENCH_ACCEPT_LICENCE", raising=False)
    return root


def test_multihop_conversion(pins: dict) -> None:
    tree = ps.prepare("multihop-rag", pins)
    assert tree.name == "multihop-rag-v1"
    first = (tree / "docs" / "mhr-0001.md").read_text()
    assert first.startswith("# Rates held steady\n\n- Source: The Example Times\n")
    assert "- Published: 2023-10-01T12:00:00+00:00\n- Category: business\n" in first
    assert first.endswith("The central bank held its rate at 5%.\n")
    second = (tree / "docs" / "mhr-0002.md").read_text()
    assert "- Author:" not in second  # an empty field is left out
    questions = json.loads((tree / "questions.json").read_text())["questions"]
    assert questions[0] == {
        "id": "mhr-q0001",
        "type": "comparison",
        "question": "Did both outlets report a result?",
        "answer": "Yes",
        "evidence": ["mhr-0002", "mhr-0001"],  # by URL, in order, each once
    }
    assert questions[1]["type"] == "null" and questions[1]["evidence"] == []
    assert json.loads((tree / "set.json").read_text())["documents"] == 2
    assert ps.document_count(tree) == 2


def test_conversion_is_deterministic(pins: dict, cache: Path) -> None:
    first = ps.prepare("multihop-rag", pins)
    digest = (first / ps.TREE).read_text()
    (first / "docs" / "mhr-0001.md").write_text("edited")
    assert ps.problem(first, ps.sources_digest(pins["multihop-rag"]["versions"]["v1"]))
    again = ps.prepare("multihop-rag", pins)  # rebuilt from a fresh, verified download
    assert (again / ps.TREE).read_text() == digest
    assert ps.problem(again, ps.sources_digest(pins["multihop-rag"]["versions"]["v1"])) is None


def test_verified_tree_is_reused(pins: dict, sources: dict[str, Path]) -> None:
    ps.prepare("multihop-rag", pins)
    sources["corpus.json"].unlink()  # a second prepare doesn't download
    assert ps.prepare("multihop-rag", pins).is_dir()


def test_checksum_mismatch_leaves_nothing(pins: dict, cache: Path) -> None:
    pins["multihop-rag"]["versions"]["v1"]["files"]["corpus.json"]["sha256"] = "0" * 64
    with pytest.raises(ps.PublicSetError, match="checksum mismatch for corpus.json"):
        ps.prepare("multihop-rag", pins)
    assert not (cache / "public" / "multihop-rag-v1").exists()
    assert [p.name for p in (cache / "public").iterdir()] == []


def test_unknown_version_lists_the_pinned(pins: dict) -> None:
    with pytest.raises(ps.PublicSetError, match="pinned versions: multihop-rag@v1"):
        ps.prepare("multihop-rag@v9", pins)
    with pytest.raises(ps.PublicSetError, match="unknown public set"):
        ps.prepare("nope", pins)


def test_fiqa_needs_the_acknowledgement(
    pins: dict, cache: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ps.PublicSetError, match="BENCH_ACCEPT_LICENCE=fiqa"):
        ps.prepare("fiqa", pins)
    assert "non-commercial" in capsys.readouterr().err
    assert not (cache / "public").exists()  # nothing downloaded
    monkeypatch.setenv("BENCH_ACCEPT_LICENCE", "multihop-rag")  # another set's doesn't count
    with pytest.raises(ps.PublicSetError):
        ps.prepare("fiqa", pins)


def test_beir_conversion(pins: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BENCH_ACCEPT_LICENCE", "fiqa")
    tree = ps.prepare("fiqa", pins)
    assert sorted(p.name for p in (tree / "docs").iterdir()) == ["10.md", "3.md"]
    assert (tree / "docs" / "10.md").read_text() == "Index funds track a market.\n"
    assert (tree / "docs" / "3.md").read_text() == "# Tax\n\nDeduct business travel.\n"
    q = json.loads((tree / "questions.json").read_text())
    # only judged queries; a judgement of a left-out empty passage stays, unretrievable
    assert q["queries"] == [{"id": "1", "question": "What is an index fund?"}]
    assert q["qrels"] == {"1": {"10": 1, "7": 1}}
    assert q["skipped_empty_passages"] == 1


def _rezip(sources: dict[str, Path], pins: dict, passages: list[dict]) -> None:
    with zipfile.ZipFile(sources["fiqa.zip"], "w") as z:
        z.writestr("fiqa/corpus.jsonl", "\n".join(json.dumps(p) for p in passages) + "\n")
        z.writestr("fiqa/queries.jsonl", "\n".join(json.dumps(q) for q in BEIR_QUERIES) + "\n")
        z.writestr("fiqa/qrels/test.tsv", QRELS)
    pins["fiqa"]["versions"]["v1"]["files"]["fiqa.zip"]["sha256"] = _sha(sources["fiqa.zip"])


@pytest.mark.parametrize("bad", ["../x", ".hidden", "a/b", "", "10\n"])
def test_unsafe_passage_id_is_refused(
    bad: str, pins: dict, sources: dict[str, Path], cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BENCH_ACCEPT_LICENCE", "fiqa")
    _rezip(sources, pins, [{"_id": bad, "title": "", "text": "x"}])
    with pytest.raises(ps.PublicSetError, match="usable, unique file name"):
        ps.prepare("fiqa", pins)
    assert not (cache / "public" / "fiqa-v1").exists()
    assert not (cache / "x").exists() and not (cache / "public" / "x").exists()


def test_repeated_passage_id_is_refused(
    pins: dict, sources: dict[str, Path], cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BENCH_ACCEPT_LICENCE", "fiqa")
    _rezip(sources, pins, [PASSAGES[0], PASSAGES[0]])
    with pytest.raises(ps.PublicSetError, match="usable, unique file name"):
        ps.prepare("fiqa", pins)
    assert not (cache / "public" / "fiqa-v1").exists()


def test_repeated_id_after_an_empty_passage_is_refused(
    pins: dict, sources: dict[str, Path], cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BENCH_ACCEPT_LICENCE", "fiqa")
    _rezip(sources, pins, [PASSAGES[1], dict(PASSAGES[1], text="now with text")])
    with pytest.raises(ps.PublicSetError, match="usable, unique file name"):
        ps.prepare("fiqa", pins)


def test_main_prints_seed_assignments(
    pins: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.setattr(ps, "pins", lambda path=None: pins)
    assert ps.main(["public_sets.py", "prepare", "multihop-rag"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [
        "PUBLIC_NAME=multihop-rag",
        "PUBLIC_LABEL=multihop-rag@v1",
        "PUBLIC_REL=public/multihop-rag-v1",
        "PUBLIC_COUNT=2",
    ]
    assert ps.main(["public_sets.py", "count", "multihop-rag"]) == 0
    assert capsys.readouterr().out.strip() == "2"
    assert ps.main(["public_sets.py", "check", "multihop-rag@v9"]) == 1


def test_oversized_document_is_refused(pins: dict, sources: dict[str, Path]) -> None:
    big = [dict(ARTICLES[0], body="x" * 1_000_001)]
    sources["corpus.json"].write_text(json.dumps(big))
    pins["multihop-rag"]["versions"]["v1"]["files"]["corpus.json"]["sha256"] = _sha(
        sources["corpus.json"]
    )
    with pytest.raises(ps.PublicSetError, match="1 MB"):
        ps.prepare("multihop-rag", pins)


def test_unknown_evidence_is_refused(pins: dict, sources: dict[str, Path]) -> None:
    bad = [dict(QUERIES[0], evidence_list=[{"url": "https://news.example/zzz"}])]
    sources["MultiHopRAG.json"].write_text(json.dumps(bad))
    pins["multihop-rag"]["versions"]["v1"]["files"]["MultiHopRAG.json"]["sha256"] = _sha(
        sources["MultiHopRAG.json"]
    )
    with pytest.raises(ps.PublicSetError, match="isn't in corpus.json"):
        ps.prepare("multihop-rag", pins)


def test_committed_pins_are_well_formed() -> None:
    pins = ps.pins()
    assert set(pins) == {"multihop-rag", "fiqa"}
    for name, entry in pins.items():
        assert entry["format"] in ps.CONVERTERS and entry["task"] in ("answering", "retrieval")
        for key in ("title", "source", "licence", "licence_url", "licence_note", "attribution"):
            assert entry[key], (name, key)
        assert entry["latest"] in entry["versions"]
        for version in entry["versions"].values():
            for f in version["files"].values():
                assert f["url"].startswith("https://")
                assert len(f["sha256"]) == 64
    assert pins["fiqa"]["acknowledge"] == "non-commercial"
    assert "acknowledge" not in pins["multihop-rag"]
