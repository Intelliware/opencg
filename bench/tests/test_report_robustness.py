"""Report robustness: sanity checks, markdown numbers, candidate support, tool arguments."""

from __future__ import annotations

import math

import httpx
import pytest
import respx
from opencg_bench import report
from opencg_bench.citations import recall
from opencg_bench.providers import OllamaClient
from test_hypotheses import row


def _a0(right):
    r = row("q1", "A0", "opus", 1, right=right)
    r.fictional = True
    return r


def test_an_all_missing_a0_fictional_check_is_not_run() -> None:
    checks = {c["check"]: c for c in report.sanity_checks([_a0(None), _a0(None)], None, [])}
    assert checks["A0 fictional accuracy <= 2%"]["status"] == "not run"
    checks = {c["check"]: c for c in report.sanity_checks([_a0(None), _a0(False)], None, [])}
    a0 = checks["A0 fictional accuracy <= 2%"]
    assert a0["status"] == "pass" and a0["value"] == 0.0  # the one result, not the missing


def _card() -> dict:
    nan, inf = math.nan, math.inf
    return {
        "header": {
            "run_id": "r",
            "git_sha": "x",
            "corpus": "c",
            "slice": "eval",
            "run_type": "scored",
            "publishable": False,
            "scorer_version": "1",
        },
        "arms": {},
        "comparisons": [
            {
                "model": "opus",
                "new": "A3",
                "reference": "A2",
                "metric": "entitled_accuracy",
                "difference": nan,
                "interval": [-inf, inf],
                "dropped": 0,
                "mcnemar": {
                    "flips_new_only": 0,
                    "flips_reference_only": 0,
                    "p": nan,
                    "flipped_new_only": [],
                    "flipped_reference_only": [],
                },
            }
        ],
        "sanity": [{"check": "c", "value": inf, "status": "pass"}],
        "sigma_d": {"opus": nan, "gemma": inf},
    }


def test_markdown_never_prints_nan_or_infinity() -> None:
    md = report.to_markdown(_card())
    assert "nan" not in md.lower() and "Infinity" not in md
    assert "[-inf, inf]" in md and '"gemma": "inf"' in md and '"opus": null' in md


def test_pct_handles_non_finite_rates() -> None:
    assert report._pct({"rate": None, "interval": [0, 1], "questions": 3}) == "-"
    assert report._pct({"rate": 0.5, "interval": ["inf", None], "questions": 3}) == (
        "50.0% [inf, -] (n=3)"
    )


C = "git://opencg-corpus-retail-confidential/"


def _call(fragments, candidates):
    return {
        "name": "opencg__retrieve_for_context",
        "fragments": [{"source_uri": f"{C}{d}.md"} for d in fragments],
        "candidate_uris": [f"{C}{d}.md" for d in candidates],
    }


def test_candidate_support_recall() -> None:
    calls = [_call(["d"], ["d", "s1"]), _call([], ["s2"])]
    rec = recall(calls, "d", ("s1", "s2"), with_candidates=True)
    assert rec.support is False and rec.candidate_support is True
    assert recall(calls[:1], "d", ("s1", "s2"), with_candidates=True).candidate_support is False
    assert recall(calls, "d", (), with_candidates=True).candidate_support is None
    none = recall([], "d", ("s1",), with_candidates=True)
    assert none.candidate_support is False and none.to_dict()["candidate_support"] is False


@respx.mock
async def test_ollama_tool_arguments_that_are_not_an_object() -> None:
    body = {
        "model": "gemma4:31b",
        "message": {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"function": {"name": "search_knowledge", "arguments": [1, 2]}},
                {"function": {"name": "search_knowledge", "arguments": "7"}},
            ],
        },
        "done_reason": "stop",
        "prompt_eval_count": 1,
        "eval_count": 1,
    }
    respx.post("https://ollama.test/api/chat").respond(200, json=body)
    async with httpx.AsyncClient() as http:
        client = OllamaClient(http, "https://ollama.test", None, "gemma4:31b", None)
        t = await client.turn([], [client.user_message("q")], [], False)
    assert [c.input for c in t.tool_calls] == [{"_unparseable": "[1, 2]"}, {"_unparseable": "7"}]


def test_sigma_d_on_a_slice_all_card_uses_eval_runs_only() -> None:
    from test_hypotheses import row

    rows = []
    for i in range(10):  # eval: deterministic, sigma_d 0
        rows += [row(f"e{i}", "A3", "opus", run, right=True) for run in (1, 2, 3)]
    for i in range(10):  # dev: flips 2:1, sigma_d sqrt(2/9) if pooled in
        for run in (1, 2, 3):
            r = row(f"d{i}", "A3", "opus", run, right=run != 3)
            r.slice = "dev"
            rows.append(r)
    sl, sig = report.measured_sigma_d(rows, ["opus"], "all")
    assert sl == "eval" and sig["opus"]["entitled_accuracy"] == 0.0
    sl, sig = report.measured_sigma_d(rows, ["opus"], "dev")
    assert sl == "dev" and sig["opus"]["entitled_accuracy"] == pytest.approx(
        math.sqrt(2 / 9), abs=1e-6
    )


def test_sigma_d_without_three_run_questions_is_no_estimate() -> None:
    from test_plan_and_missing import _row

    rows = [_row(f"q{i}", run=k, right=bool(k % 2)) for i in range(5) for k in (1, 2)]
    _, sigma = report.measured_sigma_d(rows, ["opus"], "eval")
    assert sigma["opus"]["entitled_accuracy"] is None
    card = {
        "header": {
            "run_id": "r",
            "git_sha": "x",
            "corpus": "c",
            "slice": "eval",
            "run_type": "scored",
            "publishable": False,
            "scorer_version": "1",
        },
        "arms": {},
        "comparisons": [],
        "sanity": [],
        "sigma_d": sigma,
    }
    md = report.to_markdown(card)
    assert '"entitled_accuracy": null' in md and "no question had three scored runs" in md


def test_stale_and_mixed_shares_are_over_answered_conversations() -> None:
    from test_plan_and_missing import _row

    rows = [_row(f"q{i}") for i in range(10)]
    for r in rows[:2]:
        r.right, r.outcome = None, "missing"
    for r in rows[2:4]:
        r.right, r.outcome = False, "stale"
    rows[4].outcome = "mixed"  # credited: right is True
    ent = report.aggregate(rows, "eval", resamples=50, limit=0.5)["opus"]["A3"]["entitled"]
    assert ent["stale"] == 0.25 and ent["mixed"] == 0.125  # of 8 answered, not 10


def test_efficiency_and_h5_count_right_as_accuracy_does() -> None:
    from opencg_bench.hypotheses import _h5
    from test_plan_and_missing import _row

    a3 = [_row(f"q{i}") for i in range(4)]
    a3[0].outcome = "mixed"  # right is True: credited by the keep rule
    assert report._efficiency(a3)["correct"] == 4
    a1 = [_row(f"q{i}", arm="A1") for i in range(4)]
    for r in a1:
        r.tokens = 400
    h5 = _h5(a3 + a1, "opus", {"arms": ["A3", "A1"], "threshold": 0.5}, 0.05)
    assert h5["ratio"] == 0.25  # (400 / 4) / (1600 / 4), the mixed answer counted
