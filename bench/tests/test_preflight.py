from __future__ import annotations

from pathlib import Path

import pytest
from minicorpus import build
from opencg_bench import dataset, preflight
from opencg_bench.preflight import PreflightError, ProbeResult

GOOD_PROBE = ProbeResult(
    401,
    'Bearer resource_metadata="http://x/.well-known/..."',
    ["internal", "confidential:retail"],
    ["internal", "public"],
)


@pytest.fixture
def ds(tmp_path: Path) -> dataset.Dataset:
    return dataset.load(build(tmp_path / "c"))


def run(ds, live, probe=GOOD_PROBE, dirty=(), unpinned_ok=False, pinned=True):
    return preflight.run_checks(
        ds=ds,
        live=live,
        probe=probe,
        probe_division="retail",
        dirty=list(dirty),
        unpinned_ok=unpinned_ok,
        corpus_pinned=pinned,
        minimums={},
    )


def test_everything_in_order(ds) -> None:
    res = run(ds, dataset.expected_universe(ds))
    assert res.publishable and res.pack_state == "all"


def test_corpus_only_stack_is_recorded(ds) -> None:
    res = run(ds, dataset.expected_universe(ds, include_packs=False))
    assert res.pack_state == "none"


def test_different_version_lists_the_documents(ds) -> None:
    live = set(dataset.expected_universe(ds))
    uri, cls, _ = next(x for x in live if x[0].endswith("mortgage-params.md"))
    live = {x for x in live if x[0] != uri} | {(uri, cls, "edited")}
    with pytest.raises(PreflightError, match="mortgage-params.md"):
        run(ds, live)


def test_stale_document_is_named(ds) -> None:
    live = dataset.expected_universe(ds) | {
        ("git://opencg-corpus-retail-internal/removed-in-v1.1.md", "internal", "h")
    }
    with pytest.raises(PreflightError, match="removed-in-v1.1.md"):
        run(ds, live)


def test_stray_document_is_named(ds) -> None:
    live = dataset.expected_universe(ds) | {("git://anthropic-cookbook/README.md", "internal", "h")}
    with pytest.raises(PreflightError, match="anthropic-cookbook"):
        run(ds, live)


def test_partial_packs_fail(ds) -> None:
    live = {x for x in dataset.expected_universe(ds) if "opencg-demo-wealth" not in x[0]}
    with pytest.raises(PreflightError, match="committed packs"):
        run(ds, live)


def test_unpinned_opt_in_proceeds_unpublishable(ds) -> None:
    live = dataset.expected_universe(ds) | {("git://stray/x.md", "internal", "h")}
    res = run(ds, live, unpinned_ok=True, pinned=False, dirty=["bench/x.py"])
    assert not res.publishable
    assert any("not a pinned release" in w for w in res.waived)


def test_local_checkout_needs_opt_in(ds) -> None:
    with pytest.raises(PreflightError, match="BENCH_UNPINNED=1"):
        run(ds, dataset.expected_universe(ds), pinned=False)


def test_dirty_tree_needs_opt_in(ds) -> None:
    with pytest.raises(PreflightError, match="uncommitted changes"):
        run(ds, dataset.expected_universe(ds), dirty=["demo/scripts/leakterms.py"])


def test_open_mcp_server_fails(ds) -> None:
    probe = ProbeResult(200, "", ["confidential:retail"], [])
    with pytest.raises(PreflightError, match="access control is off"):
        run(ds, dataset.expected_universe(ds), probe=probe)


def test_retrieval_miss_is_not_access_control(ds) -> None:
    probe = ProbeResult(401, "Bearer resource_metadata=x", ["internal"], ["internal"])
    with pytest.raises(PreflightError, match="no confidential:retail fragment"):
        run(ds, dataset.expected_universe(ds), probe=probe)


def test_reader_seeing_confidential_fails(ds) -> None:
    probe = ProbeResult(
        401, "Bearer resource_metadata=x", ["confidential:retail"], ["confidential:retail"]
    )
    with pytest.raises(PreflightError, match="demo-reader received confidential"):
        run(ds, dataset.expected_universe(ds), probe=probe)


def test_a_failed_reader_probe_is_not_filtering(ds) -> None:
    probe = ProbeResult(
        401,
        "Bearer resource_metadata=x",
        ["confidential:retail"],
        [],
        reader_error='the tool returned an error: {"code": "policy_unavailable"}',
    )
    with pytest.raises(PreflightError, match="failed for demo-reader.*policy_unavailable"):
        run(ds, dataset.expected_universe(ds), probe=probe)


def test_bad_question_set_is_not_waivable(tmp_path: Path) -> None:
    ds = dataset.load(
        build(
            tmp_path / "c",
            [
                {
                    "id": "x",
                    "question": "?",
                    "kind": "lookup",
                    "persona_domain": "retail",
                    "answer_doc": "mortgage-params",
                    "expect": {},
                }
            ],
        )
    )
    with pytest.raises(PreflightError, match="no expect block"):
        run(ds, dataset.expected_universe(ds), unpinned_ok=True)


def test_run_types() -> None:
    assert preflight.run_type("dev") == "calibration"
    assert preflight.run_type("eval") == "scored"
    assert preflight.run_type("all") == "scored"
