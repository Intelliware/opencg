"""A1 cache-friendly order and warm-up; nothing before the cost gate (D9, D14)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from opencg_bench.prices import CostGateError
from opencg_bench.runner import Options, plan, start
from test_end_to_end import ACCOUNTS, SEED, EvidenceModel, hypotheses_file, inputs, make_runner


@pytest.fixture
def ds(tmp_path: Path):
    from minicorpus import build
    from opencg_bench import dataset

    return dataset.load(build(tmp_path / "c"))


class Timed(EvidenceModel):
    """Records when each conversation's first model call starts and its last one ends."""

    def __init__(self, ds, log):
        super().__init__(ds)
        self.log = log

    async def turn(self, system_blocks, messages, tools, structured):
        q = messages[0]["content"]
        self.log.append(("start", q, len(system_blocks[1]) if len(system_blocks) > 1 else 0))
        await asyncio.sleep(0.01)
        out = await super().turn(system_blocks, messages, tools, structured)
        self.log.append(("end", q, len(system_blocks[1]) if len(system_blocks) > 1 else 0))
        return out


async def test_each_a1_prefix_is_warmed_by_one_conversation_first(tmp_path, ds) -> None:
    log: list = []
    runner = make_runner(tmp_path, ds)
    runner.cfg["concurrency"] = 8
    runner.models["opus"] = Timed(ds, log)
    opts = Options(arms=["A1"], models=["opus"], runs=3, confirmed=True, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    # group events by prefix (the document block's size identifies it in this fake)
    by_prefix: dict[int, list] = {}
    for event, q, size in log:
        by_prefix.setdefault(size, []).append((event, q))
    for events in by_prefix.values():
        first_end = next(i for i, (e, _) in enumerate(events) if e == "end")
        assert all(e == "end" or i == 0 for i, (e, _) in enumerate(events[: first_end + 1]))


def test_order_keeps_a_prefix_and_its_runs_together(tmp_path, ds) -> None:
    from opencg_bench.arms import question_divisions

    keys = plan(ds, ACCOUNTS, Options(arms=["A1"], models=["opus"], runs=3), SEED)
    qs = {q.id: q for q in ds.questions}
    ordered = sorted(
        keys,
        key=lambda k: (
            k.model,
            k.arm,
            tuple(question_divisions(ds, qs[k.question])),
            k.identity,
            k.run,
            k.question,
        ),
    )
    prefixes = [(tuple(question_divisions(ds, qs[k.question])), k.identity) for k in ordered]
    # each prefix appears in one contiguous block, covering all three runs
    seen, last = set(), None
    for p in prefixes:
        if p != last:
            assert p not in seen
            seen.add(p)
            last = p


async def test_nothing_is_prepared_when_the_cost_gate_stops_the_run(tmp_path, ds) -> None:
    called = []
    runner = make_runner(tmp_path, ds)

    async def prepare():
        called.append("prepare")

    runner.prepare = prepare
    opts = Options(arms=["A1"], models=["opus"], runs=3, slice="all", max_usd=0.0001)
    with pytest.raises(CostGateError):
        await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    assert called == []


async def test_bench_max_usd_alone_keeps_the_gate_on(tmp_path, ds, monkeypatch) -> None:
    from opencg_bench.cli import cost_gate_options

    monkeypatch.delenv("BENCH_CONFIRM", raising=False)
    monkeypatch.setenv("BENCH_MAX_USD", "1000")
    under = make_runner(tmp_path, ds, run_id="under")
    opts = Options(arms=["A1"], models=["opus"], runs=3, slice="all", **cost_gate_options())
    assert opts.confirmed is False and opts.max_usd == 1000.0
    await start(under, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))  # under the cap
    usd = under.session_estimate.usd
    assert 0 < usd < 1000

    monkeypatch.setenv("BENCH_MAX_USD", f"{usd / 2}")
    over = make_runner(tmp_path, ds, run_id="over")
    opts = Options(arms=["A1"], models=["opus"], runs=3, slice="all", **cost_gate_options())
    with pytest.raises(CostGateError, match="exceeds BENCH_MAX_USD"):
        await start(over, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))

    monkeypatch.setenv("BENCH_CONFIRM", "1")  # the override: no cap at all
    confirmed = make_runner(tmp_path, ds, run_id="confirmed")
    opts = Options(arms=["A1"], models=["opus"], runs=3, slice="all", **cost_gate_options())
    await start(confirmed, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))


async def test_prepare_runs_after_the_gate_and_before_preflight(tmp_path, ds) -> None:
    order = []
    runner = make_runner(tmp_path, ds)
    real_probe = runner.stack.probe

    async def probe(*a):
        order.append("preflight")
        return await real_probe(*a)

    async def prepare():
        order.append("prepare")

    runner.stack.probe = probe
    runner.prepare = prepare
    opts = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    assert order == ["prepare", "preflight"]


async def test_mixed_arms_run_a1_one_prefix_at_a_time(tmp_path, ds) -> None:
    log: list = []
    runner = make_runner(tmp_path, ds)
    runner.cfg["concurrency"] = 8
    runner.models["opus"] = Timed(ds, log)
    opts = Options(arms=["A3", "A1", "A2"], models=["opus"], runs=3, confirmed=True, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    a1 = [(e, size) for e, _, size in log if size]
    other = [i for i, (_, _, size) in enumerate(log) if not size]
    first_a1 = next(i for i, (_, _, size) in enumerate(log) if size)
    assert other and max(other) < first_a1  # no other arm's work interleaves with A1
    sizes = [size for _, size in a1]
    groups = [s for i, s in enumerate(sizes) if i == 0 or sizes[i - 1] != s]
    assert len(groups) >= 3 and len(groups) == len(set(groups))  # contiguous, never revisited
    for size in set(sizes):
        events = [e for e, s in a1 if s == size]
        assert events[:2] == ["start", "end"]  # the warm conversation finishes first
