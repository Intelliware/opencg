from __future__ import annotations

import pytest
from opencg_bench.prices import (
    CostGateError,
    Estimate,
    Price,
    Usage,
    check_cost_gate,
    estimate,
    load_prices,
)


def test_opus_cost_as_charged_and_list() -> None:
    p = load_prices()["claude-opus-5-5"]
    u = Usage(input=1000, cache_read=150_000, cache_write_1h=0, output=500)
    # 1,000 x $4 + 150,000 x $0.20 + 500 x $20, per million
    assert p.cost(u) == pytest.approx((4000 + 30_000 + 10_000) / 1e6)
    # every input token at the input rate
    assert p.list_cost(u) == pytest.approx((151_000 * 4 + 500 * 20) / 1e6)


def test_cache_write_priced_by_ttl() -> None:
    p = load_prices()["claude-opus-5-5"]
    assert p.cost(Usage(cache_write_1h=1_000_000)) == pytest.approx(8.0)
    assert p.cost(Usage(cache_write_5m=1_000_000)) == pytest.approx(5.0)


def test_input_length_tier_applies_above_threshold() -> None:
    p = Price(
        "x",
        "m",
        1.0,
        2.0,
        0.1,
        {"5m": 1.25, "1h": 2.0},
        tiers=[{"above_input_tokens": 200_000, "input_usd_per_m": 2.0, "output_usd_per_m": 3.0}],
    )
    assert p.cost(Usage(input=100_000, output=1_000_000)) == pytest.approx(0.1 + 2.0)
    assert p.cost(Usage(input=300_000, output=1_000_000)) == pytest.approx(0.6 + 3.0)


def test_usage_total_counts_cached_tokens() -> None:
    assert Usage(input=1, cache_read=150_000, cache_write_5m=2, output=3).total == 150_006


def test_gemma_uses_published_ollama_cloud_rates() -> None:
    p = load_prices()["gemma4:31b"]
    assert p.cost(Usage(input=1_000_000, output=1_000_000)) == pytest.approx(0.14 + 0.40)


def _planning() -> dict:
    return {
        "seconds_per_conversation": {"A0": 10, "A3": 30},
        "tokens_per_conversation": {
            "A0": {"input": 400, "output": 800},
            "A3": {"input": 18000, "output": 1500},
        },
    }


def test_estimate_and_cost_gate() -> None:
    prices = load_prices()
    est = estimate(
        {("opus", "A0"): 100, ("opus", "A3"): 1000},
        _planning(),
        prices,
        {"opus": "claude-opus-5-5"},
        concurrency=8,
    )
    assert est.conversations == 1100
    expected = 100 * (400 * 4 + 800 * 20) / 1e6 + 1000 * (18000 * 4 + 1500 * 20) / 1e6
    assert est.usd == pytest.approx(expected)
    assert est.hours == pytest.approx((100 * 10 + 1000 * 30) / 3600 / 8)
    with pytest.raises(CostGateError, match="BENCH_CONFIRM=1"):
        check_cost_gate(est, max_usd=50, confirmed=False)
    check_cost_gate(est, max_usd=50, confirmed=True)  # confirmed: runs
    check_cost_gate(Estimate(1, 1.0, 0.1, {}), max_usd=50, confirmed=False)  # under: runs


def test_cost_gate_reads_bench_confirm(monkeypatch) -> None:
    est = Estimate(10, 99.0, 1.0, {})
    monkeypatch.delenv("BENCH_CONFIRM", raising=False)
    with pytest.raises(CostGateError):
        check_cost_gate(est, max_usd=50)
    monkeypatch.setenv("BENCH_CONFIRM", "1")
    check_cost_gate(est, max_usd=50)


def test_an_unpriced_model_stops_the_estimate() -> None:
    with pytest.raises(CostGateError, match="no price"):
        estimate({("x", "A0"): 1}, _planning(), load_prices(), {"x": "unknown-model"}, 8)


def test_fallback_cache_writes_are_one_hour_writes() -> None:
    import anthropic.types as at
    from opencg_bench.providers import parse_anthropic_response

    msg = at.Message.model_validate(
        {
            "id": "m",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-5",
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "content": [],
            "usage": {"input_tokens": 10, "output_tokens": 1, "cache_creation_input_tokens": 900},
        }
    )
    usage = parse_anthropic_response(msg).usage
    assert usage.cache_write_1h == 900 and usage.cache_write_5m == 0


def _tiered() -> Price:
    return Price(
        "x",
        "m",
        1.0,
        2.0,
        0.1,
        {"5m": 1.25, "1h": 2.0},
        tiers=[{"above_input_tokens": 200_000, "input_usd_per_m": 2.0, "output_usd_per_m": 3.0}],
    )


def test_a_conversation_is_priced_request_by_request() -> None:
    from opencg_bench.report import conversation_cost

    turns = [Usage(input=150_000), Usage(input=150_000)]  # each under the tier; 300k summed
    total = Usage()
    for u in turns:
        total.add(u)
    rec = {"turn_usage": [u.to_dict() for u in turns]}
    cost, list_cost = conversation_cost(_tiered(), rec, total)
    assert cost == pytest.approx(0.3) and list_cost == pytest.approx(0.3)  # base rate, not 0.6
    # a tiered price with only the total recorded can't be priced
    assert conversation_cost(_tiered(), {}, total) == (None, None)
    flat = load_prices()["gemma4:31b"]
    assert conversation_cost(flat, {}, total)[0] == pytest.approx(flat.cost(total))


def test_an_unpriced_model_has_no_cost_never_zero() -> None:
    from opencg_bench.report import _efficiency, conversation_cost
    from test_hypotheses import row

    assert conversation_cost(None, {}, Usage(input=10)) == (None, None)
    priced, unpriced = row("q1", "A3", "opus", 1), row("q2", "A3", "opus", 1)
    priced.cost, priced.list_cost = 1.0, 2.0
    unpriced.cost = unpriced.list_cost = None
    eff = _efficiency([priced, unpriced])
    assert eff["cost_per_correct"] is None and eff["list_cost_per_correct"] is None
    assert eff["tokens_per_correct"] == 100
