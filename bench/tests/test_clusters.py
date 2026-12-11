"""Questions sharing an answering document are one cluster (statistical review R3)."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from opencg_bench import report, stats


def test_singleton_clusters_give_the_plain_paired_t_test() -> None:
    d = [0.2, 0.4, -0.1, 0.3, 0.0, 0.5, 0.1]
    plain = stats.paired_t_test(d, 0.0)
    clustered = stats.paired_t_test(d, 0.0, [f"c{i}" for i in range(len(d))])
    assert clustered.p == pytest.approx(plain.p) and clustered.t == pytest.approx(plain.t)
    assert clustered.clusters == len(d) and clustered.df == len(d) - 1


def test_cluster_robust_variance_by_hand() -> None:
    d = [1.0, 1.0, 0.0, 0.0, 0.5]
    labels = ["a", "a", "b", "b", "c"]
    m = sum(d) / 5
    sums = [(1 - m) * 2, (0 - m) * 2, 0.5 - m]
    expected = 3 / 2 * sum(x * x for x in sums) / 25
    assert stats.cluster_variance(d, labels) == pytest.approx(expected)
    t = stats.paired_t_test(d, 0.0, labels)
    assert t.t == pytest.approx(m / math.sqrt(expected)) and t.df == 2
    assert t.p == pytest.approx(stats.t_sf(t.t, 2))


def test_correlated_questions_widen_the_test() -> None:
    # pairs of questions about one document move together: the plain test is too sure
    d = [0.4, 0.4, 0.0, 0.0, 0.3, 0.3, -0.1, -0.1, 0.2, 0.2]
    labels = [f"doc{i // 2}" for i in range(10)]
    plain, clustered = stats.paired_t_test(d, 0.0), stats.paired_t_test(d, 0.0, labels)
    assert clustered.p > plain.p and clustered.df == 4
    assert stats.design_effect(d, labels) > 1.5
    assert stats.design_effect(d, None) == pytest.approx(1.0)


def test_one_cluster_with_varying_differences_has_no_test() -> None:
    assert stats.paired_t_test([0.1, 0.3], 0.0, ["a", "a"]).p == 1.0
    # equal differences still follow the zero-variance rule
    assert stats.paired_t_test([0.2, 0.2], 0.0, ["a", "a"]).p == 0.0


def test_the_bootstrap_resamples_whole_clusters() -> None:
    items = [("a", 1.0)] * 4 + [("b", 0.0)]
    seen = []

    def stat(sample):
        seen.append(sum(1 for c, _ in sample if c == "a"))
        return stats.mean([v for _, v in sample])

    lo, hi = stats.bootstrap(items, stat, 200, clusters=[c for c, _ in items])
    assert all(n % 4 == 0 for n in seen)  # cluster "a" always comes whole
    assert (lo, hi) == stats.bootstrap(items, stat, 200, clusters=[c for c, _ in items])


@pytest.fixture
def ds(tmp_path: Path):
    from minicorpus import build
    from opencg_bench import dataset

    return dataset.load(build(tmp_path / "c"))


def test_the_cluster_key(ds) -> None:
    from opencg_bench.dataset import Question

    q = {x.id: x for x in ds.questions}
    assert ds.cluster_of(q["q-lookup"]) == q["q-lookup"].answer_doc
    unans = next(x for x in ds.questions if x.kind == "unanswerable")
    assert ds.cluster_of(unans) == unans.near_doc
    # a superseded version joins its current successor's cluster
    old = ds.docs["fee-schedule-v1"].path
    text = old.read_text()
    old.write_text(text.replace("---\n", "---\nsuperseded_by: fee-schedule\n", 1))
    stale = Question(
        "q-old", "lookup", "?", {"phrases": []}, "retail", answer_doc="fee-schedule-v1"
    )
    assert ds.cluster_of(stale) == "fee-schedule"
    assert ds.cluster_of(Question("q-none", "lookup", "?", {}, "retail")) == "q-none"


def test_rows_carry_clusters_and_the_scorecard_reports_g_and_the_design_effect() -> None:
    from test_plan_and_missing import _row

    rows = [_row(f"q{i}", run=k) for i in range(6) for k in (1, 2, 3)]
    for r in rows:
        r.cluster = f"doc{int(r.question[1:]) // 2}"  # three documents, two questions each
    agg = report.aggregate(rows, "eval", resamples=50)
    c = agg["opus"]["A3"]["clusters"]["entitled_accuracy"]
    assert c["questions"] == 6 and c["clusters"] == 3
    assert agg["opus"]["A3"]["entitled"]["accuracy"]["clusters"] == 3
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
        "arms": agg,
        "comparisons": [],
        "sanity": [],
    }
    md = report.to_markdown(card)
    assert "### Clusters, per gated subset" in md and "G=3 of n=6" in md


def test_the_margin_check_uses_sigma_d_and_the_design_effect() -> None:
    import yaml
    from opencg_bench.settings import BENCH
    from test_plan_and_missing import _row

    hyp = yaml.safe_load((BENCH / "hypotheses.template.yaml").read_text())
    # 100 questions in pairs about one document: each pair right or wrong together
    rows = []
    for i in range(100):
        for k in (1, 2, 3):
            r = _row(f"q{i:03d}", run=k, model="gemma", right=(i // 2) % 2 == 0)
            r.cluster = f"doc{i // 2}"
            rows.append(r)
    check = report.margin_check(rows, hyp, ["gemma"], 1, "eval")["gemma"]["entitled_accuracy"]
    assert check["questions"] == 100 and check["clusters"] == 50
    assert check["sigma_d"] == 0.0  # the runs agree: the planning value is used
    deff = check["design_effect"]
    assert deff > 1.1
    expected = stats.margin_points(0.30 * math.sqrt(deff), 100, 3, 0.80, 0.05)
    assert check["required_margin_points"] == expected
    assert expected > stats.margin_points(0.30, 100, 3, 0.80, 0.05)  # clusters raise it
    assert check["registered_margin_points"] == 5 and check["raise"] is True
