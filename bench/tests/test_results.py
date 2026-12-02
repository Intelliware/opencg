from __future__ import annotations

from pathlib import Path

from opencg_bench.results import Key, RunStore, sha256_file


def rec(q: str, outcome: str = "correct", reason: str | None = None, attempt: int = 1) -> dict:
    return {
        "question": q,
        "identity": "acct",
        "arm": "A3",
        "model": "opus",
        "run": 1,
        "outcome": outcome,
        "missing_reason": reason,
        "attempt": attempt,
    }


def test_resume_runs_only_keys_without_a_result(tmp_path: Path) -> None:
    store = RunStore("r1", tmp_path)
    store.create()
    store.append(rec("q1"))
    store.append(rec("q2", "missing", "rate_limit"))
    planned = [
        Key("q1", "acct", "A3", "opus", 1),
        Key("q2", "acct", "A3", "opus", 1),
        Key("q3", "acct", "A3", "opus", 1),
    ]
    assert [k.question for k in store.todo(planned)] == ["q3"]


def test_retry_missing_reruns_transient_only_and_once(tmp_path: Path) -> None:
    store = RunStore("r1", tmp_path)
    store.create()
    for q, reason in [
        ("q1", "server_error"),
        ("q2", "call_limit"),
        ("q3", "refusal"),
        ("q4", "unparseable"),
        ("q5", "timeout"),
    ]:
        store.append(rec(q, "missing", reason))
    planned = [Key(f"q{i}", "acct", "A3", "opus", 1) for i in range(1, 6)]
    assert [k.question for k in store.todo(planned, retry_missing=True)] == ["q1", "q5"]
    store.append(rec("q1", "missing", "server_error", attempt=2))  # retried, failed again
    assert [k.question for k in store.todo(planned, retry_missing=True)] == ["q5"]
    # both attempts stay in the record
    assert sum(1 for r in store.records() if r["question"] == "q1") == 2


def test_copy_inputs_hashes(tmp_path: Path) -> None:
    src = tmp_path / "a.yaml"
    src.write_text("x: 1\n")
    store = RunStore("r1", tmp_path / "results")
    hashes = store.copy_inputs({"a.yaml": src, "missing.yaml": tmp_path / "nope"})
    assert hashes == {"a.yaml": sha256_file(src)}
    assert (store.inputs / "a.yaml").read_text() == "x: 1\n"
