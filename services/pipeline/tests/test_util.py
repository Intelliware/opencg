from __future__ import annotations

from opencg_pipeline.util import estimate_tokens, hash_context


def test_estimate_tokens_zero_on_empty():
    assert estimate_tokens("") == 0


def test_estimate_tokens_monotonic():
    assert estimate_tokens("a" * 100) < estimate_tokens("a" * 200)


def test_hash_context_deterministic():
    a = [{"entity_id": "e1", "score": 0.5, "text": "hello"}]
    b = [{"entity_id": "e1", "score": 0.5, "text": "hello"}]
    assert hash_context(a) == hash_context(b)


def test_hash_context_order_sensitive():
    a = [
        {"entity_id": "e1", "score": 0.5, "text": "hello"},
        {"entity_id": "e2", "score": 0.4, "text": "world"},
    ]
    b = [
        {"entity_id": "e2", "score": 0.4, "text": "world"},
        {"entity_id": "e1", "score": 0.5, "text": "hello"},
    ]
    assert hash_context(a) != hash_context(b)


def test_snapshot_fingerprint_format_and_determinism():
    import json

    from opencg_pipeline.util import snapshot_fingerprint

    score = 1.0 / 61 + 1.0 / 62
    fp1 = snapshot_fingerprint("prof-1", ["opencg_web", "opencg_git"], [("e1", score), ("e2", 0.5)])
    fp2 = snapshot_fingerprint("prof-1", ["opencg_git", "opencg_web"], [("e1", score), ("e2", 0.5)])
    assert fp1.startswith("rs1:")
    assert len(fp1) == 4 + 64
    assert fp1 == fp2

    # Scores round-tripped through JSONB must yield the exact same fingerprint.
    rt_score = json.loads(json.dumps({"score": score}))["score"]
    fp3 = snapshot_fingerprint(
        "prof-1", ["opencg_git", "opencg_web"], [("e1", rt_score), ("e2", 0.5)]
    )
    assert fp3 == fp1

    # Order, score, collection, or profile changes alter the fingerprint.
    assert (
        snapshot_fingerprint("prof-2", ["opencg_git", "opencg_web"], [("e1", score), ("e2", 0.5)])
        != fp1
    )
    assert snapshot_fingerprint("prof-1", ["opencg_git"], [("e1", score), ("e2", 0.5)]) != fp1
    assert (
        snapshot_fingerprint("prof-1", ["opencg_git", "opencg_web"], [("e2", 0.5), ("e1", score)])
        != fp1
    )
