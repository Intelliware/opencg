"""The pre-registered plan runs gemma4:31b only; Opus stays available outside it."""

from __future__ import annotations

from pathlib import Path

import pytest
from opencg_bench import cli, report
from opencg_bench.models import ModelSetupError, check_keys
from opencg_bench.runner import Options, RunError, plan, start
from opencg_bench.settings import load_config, plan_models
from test_end_to_end import ACCOUNTS, OPTS, SEED, hypotheses_file, inputs, make_runner

OLLAMA_ONLY = {"OPENCG__PROVIDERS__CHAT__API_KEY": "<OLLAMA_KEY>"}


@pytest.fixture
def ds(tmp_path: Path):
    from minicorpus import build
    from opencg_bench import dataset

    return dataset.load(build(tmp_path / "c"))


def test_the_plan_and_the_default_model_set_are_gemma_only() -> None:
    cfg = load_config()
    assert plan_models(cfg) == ["gemma"]
    assert cfg["models"]["opus"]["provider"] == "anthropic"  # kept, outside the plan
    # a configuration from before the setting plans every model it lists
    assert plan_models({"models": {"a": {}, "b": {}}}) == ["a", "b"]
    with pytest.raises(ValueError, match="plan_models"):
        plan_models({"models": {"a": {}}, "plan_models": ["opus"]})


def test_no_anthropic_key_unless_an_anthropic_model_is_selected() -> None:
    cfg = load_config()
    check_keys(cfg, plan_models(cfg), OLLAMA_ONLY)  # the plan needs only the Ollama key
    with pytest.raises(ModelSetupError, match="ANTHROPIC_API_KEY"):
        check_keys(cfg, ["gemma", "opus"], OLLAMA_ONLY)


def test_the_cli_runs_the_plan_by_default_without_an_anthropic_key(monkeypatch, capsys) -> None:
    from types import SimpleNamespace

    seen = {}

    async def stop(runner, opts, seed, hypotheses_path=None, input_files=None):
        seen["models"] = opts.models
        raise RunError("stopped before the stack")

    def env(names):
        seen["env"] = names
        return dict(OLLAMA_ONLY)  # no ANTHROPIC_API_KEY, and .env is never read

    monkeypatch.setattr(cli, "read_env", env)
    monkeypatch.setattr(cli, "start", stop)
    monkeypatch.setattr(cli, "resolve_corpus", lambda spec, d: SimpleNamespace(root=Path(".")))
    monkeypatch.setattr(cli.dataset, "load", lambda root: SimpleNamespace())
    monkeypatch.setattr(cli, "division_accounts", lambda: {})
    monkeypatch.setattr(cli, "head_sha", lambda: "0" * 40)
    monkeypatch.setattr(
        cli,
        "endpoints",
        lambda: cli.Endpoints(
            "http://m", "http://q", "http://o", "http://localhost:8380", "postgresql://x"
        ),
    )
    assert cli.main(["run"]) == 1
    assert seen["models"] == ["gemma"]
    assert "stopped before the stack" in capsys.readouterr().err
    # selecting Opus asks for its key, and stops cleanly without one
    assert cli.main(["run", "--models", "gemma,opus"]) == 2
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err


async def test_a_run_with_opus_never_confirms_or_becomes_the_reference(tmp_path, ds) -> None:
    runner = make_runner(tmp_path, ds)
    opts = Options(**{**OPTS, "models": ["gemma", "opus"]}, slice="all")
    man = await start(runner, opts, SEED, hypotheses_file(tmp_path, delta_r=0), inputs(tmp_path))
    assert man["publishable"] is False  # the plan is gemma only
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    ledger = tmp_path / "LEDGER.md"
    card = report.build(runner.store, corpus_dir=ds.root, ledger=ledger, resamples=50)
    assert any("opus outside the plan" in g for g in card["plan_gaps"])
    tests = card["hypotheses"]["confirmatory"]
    assert {t["model"] for t in tests} == {"gemma"}  # the family is the plan's model only
    assert len(tests) == 3 and not any(t["confirmed"] for t in tests)
    assert "opus" in card["arms"]  # Opus's results are still reported, as exploratory
    assert report.current_reference(ledger) is None
    assert report.ledger_rows(ledger)[-1]["decision"] == "partial plan: no decision"


async def test_the_same_run_on_the_plan_alone_can_confirm_and_set_the_reference(
    tmp_path, ds
) -> None:
    runner = make_runner(tmp_path, ds)
    opts = Options(**OPTS, slice="all")
    man = await start(runner, opts, SEED, hypotheses_file(tmp_path, delta_r=0), inputs(tmp_path))
    assert man["publishable"] is True and man["models"] == ["gemma"]
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    ledger = tmp_path / "LEDGER.md"
    card = report.build(runner.store, corpus_dir=ds.root, ledger=ledger, resamples=50)
    assert card["plan_gaps"] == []
    assert report.current_reference(ledger) == "r1:A3"


async def test_a_keep_with_opus_in_the_run_is_refused(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = make_runner(tmp_path, ds, run_id="base")
    opts = Options(**OPTS, slice="all")
    await start(base, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await base.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    new = make_runner(tmp_path, ds, run_id="new")
    both = Options(arms=["A4-x"], models=["gemma", "opus"], runs=3, confirmed=True, slice="eval")
    await start(new, both, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await new.execute(plan(ds, ACCOUNTS, both, SEED), False)
    # its model set differs from the gemma-only baseline's, so it isn't even comparable
    with pytest.raises(report.ReportError, match="isn't comparable: model_settings differs"):
        report.build(
            new.store,
            [base.store],
            ledger=ledger,
            resamples=50,
            corpus_dir=ds.root,
            keep_arm="A4-x",
        )


async def test_an_opus_only_run_is_exploratory(tmp_path, ds) -> None:
    runner = make_runner(tmp_path, ds)
    opts = Options(**{**OPTS, "models": ["opus"]}, slice="all")
    man = await start(runner, opts, SEED, hypotheses_file(tmp_path, delta_r=0), inputs(tmp_path))
    assert man["publishable"] is False and set(man["model_settings"]) == {"opus"}
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    ledger = tmp_path / "LEDGER.md"
    card = report.build(runner.store, corpus_dir=ds.root, ledger=ledger, resamples=50)
    assert any("opus outside the plan" in g for g in card["plan_gaps"])
    tests = card["hypotheses"]["confirmatory"]
    # the family is the plan's model, which didn't run: every test withheld, none confirmed
    assert {t["model"] for t in tests} == {"gemma"}
    assert all(t["withheld"] and not t["confirmed"] for t in tests)
    assert set(card["arms"]) == {"opus"}
    assert report.current_reference(ledger) is None
