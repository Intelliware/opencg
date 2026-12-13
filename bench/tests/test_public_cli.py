"""`python -m opencg_bench public-run|public-report` guards (add-public-benchmarks D7, D9)."""

from __future__ import annotations

from pathlib import Path

import pytest
from opencg_bench import cli
from opencg_bench.results import RunStore


@pytest.fixture(autouse=True)
def _results(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr("opencg_bench.results.RESULTS", tmp_path / "results")
    return tmp_path / "results"


def test_a_set_is_needed(capsys) -> None:
    assert cli.main(["public-run"]) == 2
    assert "SET=<name>" in capsys.readouterr().err


def test_resume_refuses_plan_flags(capsys) -> None:
    assert cli.main(["public-run", "--resume", "r1", "--sample", "all"]) == 2
    assert "drop --sample" in capsys.readouterr().err


def test_resume_refuses_another_set(_results: Path, capsys) -> None:
    store = RunStore("r1", _results)
    store.claim()
    store.write_manifest({"run_type": "public", "set": "fiqa@t1"})
    assert cli.main(["public-run", "--resume", "r1", "--set", "multihop-rag"]) == 2
    assert "ran fiqa@t1" in capsys.readouterr().err


def test_resume_refuses_a_juniper_bay_run(_results: Path, capsys) -> None:
    store = RunStore("r2", _results)
    store.claim()
    store.write_manifest({"run_type": "scored"})
    assert cli.main(["public-run", "--resume", "r2"]) == 2
    assert "not a public run" in capsys.readouterr().err


def test_same_set() -> None:
    assert cli._same_set("fiqa", "fiqa@2021-02-11")
    assert cli._same_set("fiqa@2021-02-11", "fiqa@2021-02-11")
    assert not cli._same_set("fiqa@2020", "fiqa@2021-02-11")
    assert not cli._same_set("multihop-rag", "fiqa@2021-02-11")


def test_fiqa_refuses_models_and_sample(prepared, capsys) -> None:
    assert cli.main(["public-run", "--set", "fiqa", "--models", "gemma"]) == 2
    assert "no answering model" in capsys.readouterr().err
    assert cli.main(["public-run", "--set", "fiqa", "--sample", "all"]) == 2


def test_report_refuses_a_juniper_bay_run(_results: Path, capsys) -> None:
    store = RunStore("r3", _results)
    store.claim()
    store.write_manifest({"run_type": "scored"})
    assert cli.main(["public-report", "--run", "r3"]) == 1
    assert "not a public run" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["-1", "0", "abc"])
def test_sample_must_be_all_or_positive(prepared, bad: str, capsys) -> None:
    assert cli.main(["public-run", "--set", "multihop-rag", "--sample", bad]) == 2
    assert "SAMPLE must be all or a positive number" in capsys.readouterr().err


@pytest.mark.parametrize(
    "flags", [["--runs", "0"], ["--runs", "-2"], ["--limit", "0"], ["--limit", "-1"]]
)
def test_runs_and_limit_must_be_positive(prepared, flags: list[str], capsys) -> None:
    assert cli.main(["public-run", "--set", "fiqa", *flags]) == 2
    assert "must be at least 1" in capsys.readouterr().err


def test_fiqa_arms_are_checked_before_any_secret(prepared, monkeypatch, capsys) -> None:
    def no_secrets(_):
        raise AssertionError("no secret may be read for a bad plan")

    monkeypatch.setattr(cli, "load_secrets", no_secrets)
    assert cli.main(["public-run", "--set", "fiqa", "--arms", "A0"]) == 1
    assert "retrieval only" in capsys.readouterr().err
