"""Unit tests for demo/scripts/leakterms.py and corpus.py (run by `make test-scripts`)."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import sys
import tarfile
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
    root = corpus.ROOT
    policy = set(
        json.loads((root / "infra/opa/data/opencg.json").read_text())["confidential_domains"]
    )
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


def test_fetch_checksum_mismatch_deletes_and_stops(tmp_path, monkeypatch, capsys):
    archive, _ = _archive(tmp_path)
    monkeypatch.setattr(corpus, "CACHE", tmp_path / "cache")
    with pytest.raises(SystemExit):
        corpus._fetch("juniper-bay", "9.9.9", {"url": archive.as_uri(), "sha256": "0" * 64})
    assert "checksum mismatch" in capsys.readouterr().err
    assert not list((tmp_path / "cache").glob("*.tar.gz"))
    assert not (tmp_path / "cache" / "juniper-bay-9.9.9").exists()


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
