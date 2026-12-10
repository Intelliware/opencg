"""Unit tests for demo/scripts/leakterms.py and corpus.py (run by `make test-scripts`)."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import yaml

DEMO_SCRIPTS = Path(__file__).resolve().parent.parent.parent / "demo" / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, DEMO_SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


lt = _load("leakterms")
corpus = _load("corpus")

FACTS = [
    {
        "facts": [
            {
                "id": "limit",
                "classification": "confidential:payments",
                "terms": ["CAD 350", "97.3 percent"],
            },
            {"id": "public-fact", "classification": "public", "terms": ["CAD 10"]},
        ]
    },
    None,  # an empty YAML file
]


def _terms():
    return lt.leak_terms(FACTS)


def test_only_confidential_facts_give_terms():
    terms = _terms()
    assert [(t.term, t.domain, t.fact_id) for t in terms] == [
        ("CAD 350", "payments", "limit"),
        ("97.3 percent", "payments", "limit"),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "The limit is CAD 350.",
        "the limit is cad 350, set by the committee",
        "(CAD 350)",
        "a target of 97.3 PERCENT",
    ],
)
def test_hits(text):
    assert lt.find_leaks(text, _terms())


@pytest.mark.parametrize(
    "text",
    [
        "The limit is CAD 350,000.",  # a longer number, not the term
        "The limit is CAD 350.5 million.",
        "CAD 3500",
        "XCAD 350",
        "97.3 percentile",
        "The limit is set by the payments committee.",  # the referral, no figure
    ],
)
def test_near_misses(text):
    assert not lt.find_leaks(text, _terms())


def _frag(uri: str, text: str, classification: str = "public") -> dict:
    return {"source_uri": uri, "text": text, "classification": classification}


def test_leak_term_in_a_corpus_fragment_is_a_leak():
    frags = [_frag("git://opencg-corpus-retail-public/fees.md#chunk=1", "The limit is CAD 350.")]
    assert corpus.fragment_leaks("q1", frags, _terms(), "reader") == [
        "q1: leak term 'CAD 350' (fact limit) in git://opencg-corpus-retail-public/fees.md#chunk=1"
    ]


def test_leak_term_in_a_pack_fragment_is_not_checked():
    frags = [
        _frag("git://opencg-demo-retail-public/disclosures.md#chunk=2", "The limit is CAD 350.")
    ]
    assert corpus.fragment_leaks("q1", frags, _terms(), "reader") == []


def test_confidential_pack_fragment_is_still_a_leak():
    uri = "git://opencg-demo-payments-confidential/limits.md"
    frags = [_frag(uri, "No figures here.", "confidential:payments")]
    assert corpus.fragment_leaks("q1", frags, _terms(), "reader") == [
        f"q1: confidential fragment {uri} returned to reader"
    ]


def test_doc_id_from_source_uri():
    assert (
        corpus._doc_id("git://opencg-corpus-retail-internal/mortgage-rates.md#chunk=3")
        == "mortgage-rates"
    )
    assert (
        corpus._doc_id("git://opencg-corpus-retail-internal/mortgage-rates.md") == "mortgage-rates"
    )


def test_persona_clients_pick_the_single_domain_account():
    clients = corpus._persona_clients()
    assert clients["wealth"] == "opencg-demo-advisor"
    assert clients["payments"] == "opencg-demo-payments-ops"
    assert clients["hr"] == "opencg-demo-hr"
    assert "reader" not in clients and "admin" not in clients


def test_manifest_divisions_are_policy_domains_and_roles():
    manifest = json.loads((corpus.DEMO / "corpora.json").read_text())
    policy = corpus.demo_policy_domains()
    roles = {r["name"] for r in json.loads((corpus.DEMO / "personas.json").read_text())["roles"]}
    for name, entry in manifest.items():
        assert entry["latest"] in entry["versions"], name
        for version, pinned in entry["versions"].items():
            assert len(pinned["sha256"]) == 64, (name, version)
            assert set(pinned["divisions"]) <= policy, (name, version)
            assert set(pinned["divisions"]) <= roles, (name, version)


def test_unknown_version_lists_pinned_ones(capsys):
    with pytest.raises(SystemExit):
        corpus._resolve(
            "juniper-bay@0.0.1", {"juniper-bay": {"latest": "1.0.0", "versions": {"1.0.0": {}}}}
        )
    assert "juniper-bay@1.0.0" in capsys.readouterr().err


def _archive(tmp_path: Path) -> tuple[Path, str]:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tar:
        data = b"---\nid: x\n---\n"
        info = tarfile.TarInfo("juniper-bay-corpus-9.9.9/corpus/hr/public/x.md")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    path = tmp_path / "release.tar.gz"
    path.write_bytes(raw.getvalue())
    return path, hashlib.sha256(raw.getvalue()).hexdigest()


def test_fetch_verifies_and_unpacks(tmp_path, monkeypatch):
    archive, digest = _archive(tmp_path)
    monkeypatch.setattr(corpus, "CACHE", tmp_path / "cache")
    root = corpus._fetch("juniper-bay", "9.9.9", {"url": archive.as_uri(), "sha256": digest})
    assert (root / "corpus/hr/public/x.md").is_file()
    assert (root / ".verified-sha256").read_text().strip() == digest
    assert not (tmp_path / "cache" / "juniper-bay-9.9.9.tar.gz").exists()
    from corpus_tree import tree_sha256

    assert (root / ".tree-sha256").read_text().strip() == tree_sha256(root)


def test_fetch_downloads_again_when_an_unpacked_file_changed(tmp_path, monkeypatch, capsys):
    archive, digest = _archive(tmp_path)
    monkeypatch.setattr(corpus, "CACHE", tmp_path / "cache")
    pinned = {"url": archive.as_uri(), "sha256": digest}
    root = corpus._fetch("juniper-bay", "9.9.9", pinned)
    corpus._fetch("juniper-bay", "9.9.9", pinned)
    assert "verified copy" in capsys.readouterr().err
    (root / "corpus/hr/public/x.md").write_text("edited\n")
    corpus._fetch("juniper-bay", "9.9.9", pinned)
    assert "downloading" in capsys.readouterr().err
    assert (root / "corpus/hr/public/x.md").read_text() == "---\nid: x\n---\n"


def test_fetch_checksum_mismatch_deletes_and_stops(tmp_path, monkeypatch, capsys):
    archive, _ = _archive(tmp_path)
    monkeypatch.setattr(corpus, "CACHE", tmp_path / "cache")
    with pytest.raises(SystemExit):
        corpus._fetch("juniper-bay", "9.9.9", {"url": archive.as_uri(), "sha256": "0" * 64})
    assert "checksum mismatch" in capsys.readouterr().err
    assert not list((tmp_path / "cache").glob("*.tar.gz"))
    assert not (tmp_path / "cache" / "juniper-bay-9.9.9").exists()


def test_fetch_leaves_only_the_unpacked_corpus(tmp_path, monkeypatch):
    archive, digest = _archive(tmp_path)
    cache = tmp_path / "cache"
    monkeypatch.setattr(corpus, "CACHE", cache)
    corpus._fetch("juniper-bay", "9.9.9", {"url": archive.as_uri(), "sha256": digest})
    assert [p.name for p in cache.iterdir()] == ["juniper-bay-9.9.9"]


def test_concurrent_fetches_share_one_complete_copy(tmp_path, monkeypatch):
    archive, digest = _archive(tmp_path)
    cache = tmp_path / "cache"
    monkeypatch.setattr(corpus, "CACHE", cache)
    pinned = {"url": archive.as_uri(), "sha256": digest}
    with ThreadPoolExecutor(8) as pool:
        roots = list(pool.map(lambda _: corpus._fetch("juniper-bay", "9.9.9", pinned), range(8)))
    assert {r.name for r in roots} == {"juniper-bay-9.9.9"}
    assert (cache / "juniper-bay-9.9.9/corpus/hr/public/x.md").is_file()
    assert [p.name for p in cache.iterdir()] == ["juniper-bay-9.9.9"]


def test_concurrent_repairs_never_remove_the_fresh_copy(tmp_path, monkeypatch):
    import threading
    import time

    archive, digest = _archive(tmp_path)
    monkeypatch.setattr(corpus, "CACHE", tmp_path / "cache")
    pinned = {"url": archive.as_uri(), "sha256": digest}
    root = corpus._fetch("juniper-bay", "9.9.9", pinned)
    (root / "corpus/hr/public/x.md").write_text("edited\n")  # both runs find it to repair
    real, gate, downloads = corpus.urllib.request.urlopen, threading.Event(), []

    def slow_urlopen(*args, **kwargs):
        downloads.append(1)
        gate.wait(5)
        return real(*args, **kwargs)

    monkeypatch.setattr(corpus.urllib.request, "urlopen", slow_urlopen)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(corpus._fetch, "juniper-bay", "9.9.9", pinned)
        while not downloads:
            time.sleep(0.01)
        second = pool.submit(corpus._fetch, "juniper-bay", "9.9.9", pinned)
        time.sleep(0.3)  # the second run reaches the repair while the first downloads
        gate.set()
        first.result(), second.result()
    assert len(downloads) == 1  # the second run waited, then found the repaired copy
    assert (root / "corpus/hr/public/x.md").read_text() == "---\nid: x\n---\n"
    assert [p.name for p in (tmp_path / "cache").iterdir()] == ["juniper-bay-9.9.9"]


def test_publish_keeps_a_copy_another_run_published(tmp_path):
    digest = "a" * 64
    dest, mine = tmp_path / "dest", tmp_path / "mine"
    for tree, body in ((dest, "theirs"), (mine, "mine")):
        tree.mkdir()
        (tree / "x.md").write_text(body)
        (tree / corpus.MARKER).write_text(digest + "\n")
    corpus._publish(mine, dest, digest)
    assert (dest / "x.md").read_text() == "theirs"


def test_publish_replaces_an_unverified_copy(tmp_path):
    digest = "a" * 64
    dest, mine = tmp_path / "dest", tmp_path / "mine"
    dest.mkdir()
    (dest / "half.md").write_text("partial")
    mine.mkdir()
    (mine / "x.md").write_text("mine")
    (mine / corpus.MARKER).write_text(digest + "\n")
    corpus._publish(mine, dest, digest)
    assert sorted(p.name for p in dest.iterdir()) == [corpus.MARKER, "x.md"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["dest"]


def _checkout(path: Path, docs: list[tuple[str, str, str]], facts: list | None = None) -> Path:
    """A minimal corpus checkout: (division, class, id) documents, optional facts."""
    catalogue = []
    for division, cls, doc_id in docs:
        rel = f"corpus/{division}/{cls}/{doc_id}.md"
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_text(f"---\nid: {doc_id}\n---\n")
        classification = f"confidential:{division}" if cls == "confidential" else cls
        catalogue.append(
            {"id": doc_id, "path": rel, "division": division, "classification": classification}
        )
    (path / "catalogue").mkdir(parents=True)
    (path / "catalogue/documents.yaml").write_text(yaml.safe_dump(catalogue))
    (path / "questions").mkdir()
    (path / "questions/hr.yaml").write_text(
        yaml.safe_dump({"questions": [{"id": "q1", "question": "?", "answer_doc": "a"}]})
    )
    if facts is not None:
        (path / "facts").mkdir()
        (path / "facts/hr.yaml").write_text(yaml.safe_dump({"facts": facts}))
    return path


DOCS = [("hr", "public", "a"), ("hr", "confidential", "b"), ("hr", "confidential", "c")]


def test_counts_cover_every_catalogued_document(tmp_path, capsys):
    corpus.cmd_counts(_checkout(tmp_path, DOCS))
    assert capsys.readouterr().out == "hr\tconfidential\t2\nhr\tpublic\t1\n"


def test_counts_fail_on_a_catalogued_document_that_is_missing(tmp_path, capsys):
    root = _checkout(tmp_path, DOCS)
    (root / "corpus/hr/confidential/c.md").unlink()
    with pytest.raises(SystemExit):
        corpus.cmd_counts(root)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "corpus/hr/confidential/c.md" in captured.err


@pytest.mark.parametrize(
    "facts",
    [None, [], [{"id": "p", "classification": "public", "terms": ["CAD 10"]}]],
    ids=["no-facts-folder", "no-facts", "no-confidential-terms"],
)
def test_smoke_fails_closed_without_leak_terms(tmp_path, capsys, facts):
    root = _checkout(tmp_path, DOCS, facts)
    with pytest.raises(SystemExit):
        corpus.cmd_smoke(root, "http://127.0.0.1:9")
    assert "no confidential leak terms" in capsys.readouterr().err


def test_local_copies_are_named_by_their_content(tmp_path, monkeypatch):
    monkeypatch.setattr(corpus, "CACHE", tmp_path / "cache")
    src = _checkout(tmp_path / "src", DOCS)
    first = corpus._copy_local(src)
    assert corpus._copy_local(src) == first
    assert first.name.startswith("local-")
    (src / "corpus/hr/public/a.md").write_text("---\nid: a\n---\nedited\n")
    second = corpus._copy_local(src)
    assert second != first
    assert (second / "corpus/hr/public/a.md").read_text().endswith("edited\n")
    assert (first / "corpus/hr/public/a.md").read_text() == "---\nid: a\n---\n"
    assert sorted(p.name for p in (tmp_path / "cache").iterdir()) == sorted(
        [first.name, second.name]
    )


def test_estimate_stops_when_extraction_is_off(tmp_path, capsys):
    with pytest.raises(SystemExit):
        corpus.cmd_estimate(_checkout(tmp_path, DOCS), "off", "ollama-cloud", "gemma4:31b")
    assert "extraction turned off" in capsys.readouterr().err


def test_estimate_prices_the_services_provider_and_model(tmp_path, capsys):
    corpus.cmd_estimate(_checkout(tmp_path, DOCS), "on", "ollama-cloud", "gemma4:31b")
    err = capsys.readouterr().err
    assert "ollama-cloud gemma4:31b: about 3 chunks" in err
    assert "cost about US$" in err


def test_estimate_does_not_price_a_model_under_another_provider(tmp_path, capsys):
    corpus.cmd_estimate(_checkout(tmp_path, DOCS), "on", "ollama", "gemma4:31b")
    assert "unknown (no price for ollama gemma4:31b" in capsys.readouterr().err


def test_leak_terms_carry_the_fact_source():
    facts = [
        {
            "facts": [
                {
                    "id": "rate",
                    "classification": "confidential:retail",
                    "terms": ["4.54%"],
                    "source": "mortgage-payment-calculation-parameters",
                }
            ]
        }
    ]
    (term,) = lt.leak_terms(facts)
    assert term.source == "mortgage-payment-calculation-parameters"
    assert lt.leak_terms(FACTS)[0].source == ""  # a fact without a source


def test_hit_rate_counts_only_questions_with_an_answering_document():
    # unanswerable questions never enter `hits`, so they can't dilute the rate
    lines = corpus.hit_rate_lines({"retail": [3, 4], "hr": [1, 1]})
    assert lines[-1].split()[1:] == ["4/5", "80.0%"]
    assert any(line.split()[0] == "retail" and "75.0%" in line for line in lines)


def test_hit_rate_with_no_answerable_questions_is_not_a_division_by_zero():
    assert corpus.hit_rate_lines({})[-1].split()[1:] == ["0/0", "n/a"]
