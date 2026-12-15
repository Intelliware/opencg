"""/retrieve with the intent classifier switch (add-intent-classifier)."""

from __future__ import annotations

import json
from typing import Any

from authfakes import FakeOpa, install
from fastapi.testclient import TestClient
from opencg_pipeline import app as app_module
from opencg_pipeline.providers import ChatResult
from opencg_shared import metrics, openCGConfig
from opentelemetry import trace
from test_retrieve_coverage import HITS, _Audit, _Catalog, _Embeddings, _Vector

QUERY = "What is the NSF fee?"
INTENT = {"enabled": True}


class _Chat:
    model = "gemma3:4b"
    provider = "ollama"

    def __init__(self, content: str = '{"intent": "lookup"}', error: Exception | None = None):
        self.content, self.error = content, error
        self.calls: list[dict] = []

    async def chat(self, *, system, user, response_schema=None) -> ChatResult:
        self.calls.append({"system": system, "user": user})
        if self.error:
            raise self.error
        return ChatResult(
            content=self.content, tokens_in=180, tokens_out=6, model=self.model, provider="ollama"
        )


class _Catalog2(_Catalog):
    """Keyword leg returns one fragment from another source."""

    def __init__(self, lexical=None):
        super().__init__()
        self.lexical = lexical or []
        self.lexical_calls = 0

    async def lexical_search(self, **_kwargs):
        self.lexical_calls += 1
        return self.lexical


def _client(
    *,
    intent: dict[str, Any] | None = None,
    chat: _Chat | None = None,
    opa: FakeOpa | None = None,
    catalog: _Catalog | None = None,
):
    app = app_module.app
    app.state.cfg = openCGConfig(retrieval={"intent": intent or {"enabled": False}})
    app.state.tracer = trace.get_tracer("test-retrieve-intent")
    app.state.catalog = catalog or _Catalog2()
    app.state.vector = _Vector(HITS)
    app.state.embeddings = embeddings = _Embeddings()
    embeddings.model, embeddings.provider = "nomic-embed-text", "ollama"  # the real client has both
    app.state.audit = audit = _Audit()
    app.state.intent = chat
    install(app, opa=opa)
    return TestClient(app, raise_server_exceptions=False), audit, embeddings


def _post(client: TestClient, query: str = QUERY, expect: int = 200, **extra: Any):
    body = {
        "correlation_id": "c-int",
        "identity": {"principal": "p", "roles": ["reader"], "tenant": "default"},
        "tool": "retrieve_for_context",
        "query": query,
        **extra,
    }
    resp = client.post("/retrieve", json=body)
    assert resp.status_code == expect, resp.text
    return resp.json()


def _stages(body: dict) -> list[str]:
    return [s["stage"] for s in body["usage"]["by_stage"]]


def _plan_without_request(row: dict) -> dict:
    """The audit row's `intent_plan` minus the replay `request` echo (add-audit-replay)."""
    return {k: v for k, v in row["intent_plan"].items() if k != "request"}


def test_off_leaves_the_response_and_the_audit_row_unchanged():
    chat = _Chat()
    client, audit, embeddings = _client(chat=chat)
    body = _post(client)
    assert chat.calls == [] and "intent" not in _stages(body)
    assert _plan_without_request(audit.rows[-1]) == {"mvp": "hybrid_only"}
    assert "intent" not in audit.rows[-1]["model_versions"]
    assert embeddings.calls == 1
    # Byte-for-byte: the same scores and order as a request that never heard of intent.
    fragments = [(f["entity_id"], f["score"]) for f in body["fragments"]]
    client2, _, _ = _client(chat=None)
    assert [(f["entity_id"], f["score"]) for f in _post(client2)["fragments"]] == fragments


def test_classified_request_is_accounted_and_audited():
    chat = _Chat('{"intent": "lookup"}')
    client, audit, _ = _client(intent=INTENT, chat=chat)
    before = metrics.REGISTRY.get_sample_value(
        "opencg_tokens_total",
        {
            "stage": "intent",
            "model": "gemma3:4b",
            "provider": "ollama",
            "tenant": "default",
            "direction": "in",
        },
    )
    body = _post(client)
    assert _stages(body)[:2] == ["identity", "intent"]
    entry = next(s for s in body["usage"]["by_stage"] if s["stage"] == "intent")
    assert (entry["model"], entry["provider"]) == ("gemma3:4b", "ollama")
    assert (entry["tokens_in"], entry["tokens_out"]) == (180, 6)
    assert body["usage"]["total_tokens_in"] >= 180
    after = metrics.REGISTRY.get_sample_value(
        "opencg_tokens_total",
        {
            "stage": "intent",
            "model": "gemma3:4b",
            "provider": "ollama",
            "tenant": "default",
            "direction": "in",
        },
    )
    assert after - (before or 0) == 180
    row = audit.rows[-1]
    assert _plan_without_request(row) == {
        "classifier": "1",
        "outcome": "classified",
        "intent": "lookup",
        "rule": None,
        "weights": {"dense": 0.7, "keyword": 1.3},
        "sources": [],
        "graph_depth": 0,
    }
    assert "mvp" not in row["intent_plan"]
    assert row["model_versions"]["intent"] == "gemma3:4b"
    assert json.dumps(chat.calls).count(QUERY) == 1
    assert row["usage_by_provider"]  # the classifier's tokens reach the cost roll-up


def test_the_plan_changes_the_fused_scores():
    client, _, _ = _client(intent=INTENT, chat=_Chat('{"intent": "lookup"}'))
    weighted = {f["entity_id"]: f["score"] for f in _post(client)["fragments"]}
    plain_client, _, _ = _client()
    plain = {f["entity_id"]: f["score"] for f in _post(plain_client)["fragments"]}
    assert weighted["pub"] < plain["pub"]  # dense weight 0.7 < 1.0


def test_rule_outcome_has_no_model_and_zero_tokens():
    chat = _Chat()
    client, audit, _ = _client(
        intent={"enabled": True, "rules": [{"pattern": "NSF", "intent": "code"}]}, chat=chat
    )
    body = _post(client)
    entry = next(s for s in body["usage"]["by_stage"] if s["stage"] == "intent")
    assert entry["model"] is None and entry["tokens_in"] == 0
    assert chat.calls == []
    plan = audit.rows[-1]["intent_plan"]
    assert (plan["outcome"], plan["intent"], plan["rule"]) == ("rule", "code", "NSF")
    assert "intent" not in audit.rows[-1]["model_versions"]


def test_provider_error_still_returns_the_same_fragments_as_off():
    client, audit, _ = _client(intent=INTENT, chat=_Chat(error=RuntimeError("HTTP 500")))
    body = _post(client)
    plain_client, _, _ = _client()
    plain = _post(plain_client)
    assert [(f["entity_id"], f["score"]) for f in body["fragments"]] == [
        (f["entity_id"], f["score"]) for f in plain["fragments"]
    ]
    plan = audit.rows[-1]["intent_plan"]
    assert plan["outcome"] == "fallback_error" and plan["weights"] == {"dense": 1.0, "keyword": 1.0}
    assert "intent" not in audit.rows[-1]["model_versions"]


def test_invalid_reply_counts_its_tokens_and_falls_back():
    client, audit, _ = _client(intent=INTENT, chat=_Chat("not json"))
    body = _post(client)
    entry = next(s for s in body["usage"]["by_stage"] if s["stage"] == "intent")
    assert entry["tokens_in"] == 180
    assert audit.rows[-1]["intent_plan"]["outcome"] == "fallback_invalid"
    assert "intent" not in audit.rows[-1]["model_versions"]


def test_zero_dense_weight_plan_skips_the_embedding_call():
    plans = {
        label: {"dense": 1, "keyword": 1}
        for label in ("conceptual", "code", "relational", "general")
    }
    plans["lookup"] = {"dense": 0, "keyword": 1}
    client, _, embeddings = _client(
        intent={"enabled": True, "plans": plans}, chat=_Chat('{"intent": "lookup"}')
    )
    body = _post(client)
    assert embeddings.calls == 0
    retrieval = next(s for s in body["usage"]["by_stage"] if s["stage"] == "hybrid_retrieval")
    assert retrieval["tokens_in"] == 0


def test_a_denied_candidate_stays_denied_under_a_boosting_plan():
    chat = _Chat(json.dumps({"intent": "general", "sources": ["git"]}))
    client, audit, _ = _client(
        intent={"enabled": True, "sources": {"git": "the repository"}, "source_boost": 4.0},
        chat=chat,
        opa=FakeOpa(deny_classifications={"confidential:payments"}),
    )
    body = _post(client)
    assert [f["entity_id"] for f in body["fragments"]] == ["pub"]
    assert audit.rows[-1]["intent_plan"]["sources"] == ["git"]
    denied = [d for d in audit.rows[-1]["candidate_decisions"] if d["entity_id"] == "sec"]
    assert denied and not denied[0].get("allowed", False)


def test_pre_stage_policy_error_row_keeps_the_mvp_marker_and_calls_no_model():
    chat = _Chat()
    client, audit, _ = _client(intent=INTENT, chat=chat, opa=FakeOpa(unavailable=True))
    _post(client, expect=503)
    assert chat.calls == []
    assert _plan_without_request(audit.rows[-1]) == {"mvp": "hybrid_only"}
    assert audit.rows[-1]["error_code"] == "policy_unavailable"


def test_error_row_after_the_stage_carries_the_classifier_keys():
    client, audit, _ = _client(
        intent=INTENT, chat=_Chat('{"intent": "code"}'), opa=FakeOpa(entitle_unavailable=True)
    )
    _post(client, expect=503)
    row = audit.rows[-1]
    assert row["error_code"] == "policy_unavailable"
    assert row["intent_plan"]["intent"] == "code" and "mvp" not in row["intent_plan"]
    assert row["model_versions"] == {"intent": "gemma3:4b"}
