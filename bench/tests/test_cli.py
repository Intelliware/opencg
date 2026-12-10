"""The CLI: report on a run folder, and clear errors (no stack, no keys)."""

from __future__ import annotations

from pathlib import Path

import pytest
from opencg_bench import cli, report
from opencg_bench.results import RunStore
from opencg_bench.runner import Options, plan, start
from test_end_to_end import ACCOUNTS, SEED, hypotheses_file, inputs, make_runner


@pytest.fixture
def ds(tmp_path: Path):
    from minicorpus import build
    from opencg_bench import dataset

    return dataset.load(build(tmp_path / "c"))


async def test_report_command_scores_a_run_folder(tmp_path, ds, monkeypatch, capsys) -> None:
    runner = make_runner(tmp_path, ds)
    opts = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="dev")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    monkeypatch.setattr("opencg_bench.results.RESULTS", tmp_path / "results")
    monkeypatch.setattr(cli, "RunStore", lambda rid: RunStore(rid, tmp_path / "results"))
    monkeypatch.setattr(report, "LEDGER", tmp_path / "LEDGER.md")
    code = cli.main(["report", "--run", "r1", "--corpus-dir", str(ds.root)])
    assert code == 0
    assert "scorecard.md" in capsys.readouterr().out
    assert (tmp_path / "results" / "r1" / "scorecard.json").is_file()


def test_report_errors_are_messages_not_tracebacks(tmp_path, monkeypatch, capsys) -> None:
    store = RunStore("r9", tmp_path / "results")
    store.create()
    store.write_manifest({"corpus": "local", "corpus_sha256": None})
    monkeypatch.setattr(cli, "RunStore", lambda rid: RunStore(rid, tmp_path / "results"))
    monkeypatch.delenv("CORPUS_DIR", raising=False)
    assert cli.main(["report", "--run", "r9"]) == 1
    assert "CORPUS_DIR" in capsys.readouterr().err


def test_keep_target_is_validated_by_the_cli() -> None:
    with pytest.raises(SystemExit):
        cli.main(["report", "--run", "x", "--keep-target", "accuracy"])


async def test_report_command_prints_git_notes(tmp_path, ds, monkeypatch, capsys) -> None:
    runner = make_runner(tmp_path, ds)
    opts = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    monkeypatch.setattr(cli, "RunStore", lambda rid: RunStore(rid, tmp_path / "results"))
    monkeypatch.setattr(report, "LEDGER", tmp_path / "LEDGER.md")
    assert cli.main(["report", "--run", "r1", "--corpus-dir", str(ds.root)]) == 0
    assert "note: the hypotheses commit isn't available" in capsys.readouterr().out


async def test_live_stack_mcp_authenticates_every_request(monkeypatch) -> None:
    import contextlib

    import httpx
    from opencg_bench.settings import Endpoints, load_config
    from opencg_bench.stack import BearerAuth

    seen = {}

    @contextlib.asynccontextmanager
    async def fake_session(url, headers=None, auth=None):
        seen.update(headers=headers, auth=auth)
        yield "session"

    class Tokens:
        async def token(self, identity, min_remaining=30):
            return f"tok-{identity}"

    monkeypatch.setattr(cli, "mcp_session", fake_session)
    ep = Endpoints(
        "http://m/mcp", "http://q", "http://o", "http://localhost:8380", "postgresql://x"
    )
    async with httpx.AsyncClient() as http:
        live = cli.LiveStack(ep, http, Tokens(), load_config())
        async with live.mcp("acct") as s:
            assert s == "session"
    assert seen["headers"] is None and isinstance(seen["auth"], BearerAuth)
    assert await seen["auth"]._token() == "tok-acct"


def test_target_command_registers_a_change_target(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(report, "LEDGER", tmp_path / "LEDGER.md")
    assert cli.main(["target", "--arm", "A4-x", "--target", "reader_withheld"]) == 0
    assert "target reader_withheld registered" in capsys.readouterr().out
    assert report.registered_target(tmp_path / "LEDGER.md", "A4-x")[0] == "reader_withheld"
    assert cli.main(["target", "--arm", "A4-x", "--target", "reader_withheld"]) == 0
    assert "already registered" in capsys.readouterr().out
    assert cli.main(["target", "--arm", "A4-x", "--target", "unanswerable_abstention"]) == 1
    assert "can't change" in capsys.readouterr().err


async def test_the_report_command_writes_only_to_the_patched_ledger(
    tmp_path, ds, monkeypatch
) -> None:
    from opencg_bench.settings import BENCH

    real = BENCH / "scorecards" / "LEDGER.md"
    before = real.read_bytes() if real.is_file() else None
    runner = make_runner(tmp_path, ds)
    opts = Options(arms=["A3"], models=["gemma"], runs=1, confirmed=True, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    monkeypatch.setattr(cli, "RunStore", lambda rid: RunStore(rid, tmp_path / "results"))
    monkeypatch.setattr(report, "LEDGER", tmp_path / "LEDGER.md")
    assert cli.main(["report", "--run", "r1", "--corpus-dir", str(ds.root)]) == 0
    assert report.ledger_rows(tmp_path / "LEDGER.md")  # the look went to the patched ledger
    assert (real.read_bytes() if real.is_file() else None) == before  # the real one untouched
