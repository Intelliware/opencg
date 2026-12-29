"""`POST /sandbox/chat` end to end with fakes (add-answer-sandbox tasks 4.4-4.8, 5.2)."""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest
from authfakes import FakeOpa, install
from fastapi.testclient import TestClient
from opencg_pipeline import app as app_module
from opencg_pipeline.providers import EmbeddingResult
from opencg_pipeline.sandbox.limits import MemoryLimitStore, SandboxLimiter
from opencg_pipeline.sandbox.models import Catalogue
from opencg_pipeline.storage.catalog import CatalogHit
from opencg_shared import openCGConfig
from opencg_shared.config import SandboxCfg
from opentelemetry.sdk.trace import TracerProvider
from sandboxfakes import ScriptedChat, call, reply

TRACER = TracerProvider().get_tracer("test")


def _hit(eid: str, classification: str = "internal", score: float = 1.0) -> CatalogHit:
    return CatalogHit(
        entity_id=eid,
        source="git",
        source_uri=f"git://{eid}",
        title=f"Title {eid}",
        text=f"Body of {eid}. " * 10,
        score=score,
        classification=classification,
    )


class _Catalog:
    def __init__(self, hits: list[CatalogHit]) -> None:
        self.hits = hits

    async def lexical_search(self, **_kwargs):
        return self.hits

    async def live_entity_ids(self, *, tenant: str, entity_ids: list[str]) -> set[str]:
        return set(entity_ids)

    async def entity_states(self, *, entity_ids: list[str]):
        from opencg_pipeline.storage.catalog import EntityState

        live = await self.live_entity_ids(tenant="default", entity_ids=entity_ids)
        return {e: EntityState("default", None, "internal") for e in live}

    async def supersession_links(self, *, tenant: str, entity_ids: list[str]):
        return {}, {}


class _Vector:
    async def search(self, **_kwargs):
        return []


class _Embeddings:
    async def embed(self, text: str) -> EmbeddingResult:
        return EmbeddingResult(vector=[0.1], tokens_in=3, model="nomic-embed-text")


class _Audit:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    async def write(self, row: dict[str, Any], *, context_fragments=None) -> int:
        self.rows.append(row)
        return len(self.rows)


class _Graph:
    async def traverse(self, **_kwargs):
        return None

    async def concepts_by_evidence(self, **_kwargs):
        return [], []


class Setup:
    def __init__(
        self,
        *script: Any,
        hits: list[CatalogHit] | None = None,
        opa: FakeOpa | None = None,
        sandbox: SandboxCfg | None = None,
        chat: bool = True,
        graph: Any = None,
    ) -> None:
        app = app_module.app
        cfg = openCGConfig()
        if sandbox is not None:
            cfg.sandbox = sandbox
        self.audit = _Audit()
        self.chat = ScriptedChat(*script) if chat else None
        self.store = MemoryLimitStore()
        app.state.cfg = cfg
        app.state.tracer = TRACER
        app.state.catalog = _Catalog(hits if hits is not None else [_hit("a"), _hit("b")])
        app.state.vector = _Vector()
        app.state.embeddings = _Embeddings()
        app.state.audit = self.audit
        app.state.graph = graph or _Graph()
        app.state.sandbox_models = Catalogue.single(self.chat) if self.chat else Catalogue([])
        app.state.sandbox_limiter = SandboxLimiter(
            self.store, turns_per_hour=cfg.sandbox.turns_per_hour
        )
        install(app, opa=opa)
        self.opa = app.state.opa
        self.client = TestClient(app, raise_server_exceptions=False)

    def ask(self, question: str = "What is Amber?", **body: Any):
        return self.client.post("/sandbox/chat", json={"question": question, **body})


def events(resp) -> list[tuple[str, dict]]:
    out = []
    for chunk in resp.text.split("\n\n"):
        if not chunk.strip():
            continue
        lines = dict(line.split(": ", 1) for line in chunk.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


def _of(evts, name):
    return [p for n, p in evts if n == name]


def _retrieve_then_cite():
    return (
        reply(calls=[call("retrieve_for_context", {"query": "amber"})]),
        reply("Amber is a protocol [F1]."),
    )


def test_a_reader_gets_a_streamed_trace_and_an_audited_retrieval():
    s = Setup(*_retrieve_then_cite())
    resp = s.ask()
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["cache-control"] == "no-store"
    evts = events(resp)
    assert evts[0][0] == "start" and evts[-1][0] == "answer"
    cid = evts[0][1]["correlation_id"]
    (row,) = s.audit.rows
    assert row["tool"] == "sandbox"
    assert row["correlation_id"] == cid
    result = _of(evts, "tool_result")[0]
    assert result["audit_id"] == 1
    assert result["correlation_id"] == cid
    answer = evts[-1][1]
    assert answer["citations"][0]["label"] == "F1"
    assert answer["citations"][0]["entity_id"] == row["final_entity_ids"][0]
    # the lock is released once the stream ends
    assert s.store.locks == {}


def test_same_fragments_as_retrieve_for_the_same_query_and_identity():
    s = Setup(*_retrieve_then_cite())
    sandbox_frags = _of(events(s.ask()), "tool_result")[0]["fragments"]
    direct = s.client.post(
        "/retrieve",
        json={
            "correlation_id": "c-direct",
            "identity": {
                "principal": "local-dev",
                "roles": ["admin", "reader"],
                "tenant": "default",
            },
            "tool": "retrieve_for_context",
            "query": "amber",
        },
    ).json()["fragments"]
    assert [{k: v for k, v in f.items() if k != "label"} for f in sandbox_frags] == direct
    assert s.audit.rows[0]["final_entity_ids"] == s.audit.rows[1]["final_entity_ids"]


def test_confidential_content_never_appears_in_any_event():
    hits = [_hit("secret", "confidential:legal", score=9.0), _hit("a")]
    s = Setup(
        *_retrieve_then_cite(),
        hits=hits,
        opa=FakeOpa(deny_classifications={"confidential:legal"}),
    )
    body = s.ask().text
    assert "secret" not in body
    assert "Body of a" in body


def test_caller_without_the_action_is_refused_before_any_model_call():
    s = Setup(*_retrieve_then_cite(), opa=FakeOpa(deny_actions={"sandbox.chat"}))
    resp = s.ask()
    assert resp.status_code == 403
    assert s.chat.calls == []
    assert s.client.app.state.audit_pool.actions() == [("local-dev", "sandbox.chat", "deny")]


def test_a_denied_tool_action_is_a_tool_error_with_an_access_audit_row():
    s = Setup(
        *_retrieve_then_cite(),
        opa=FakeOpa(deny_actions={"retrieve"}),
    )
    evts = events(s.ask())
    result = _of(evts, "tool_result")[0]
    assert result["outcome"] == "error" and result["error_code"] == "forbidden"
    assert s.audit.rows == []
    assert ("local-dev", "retrieve", "deny") in s.client.app.state.audit_pool.actions()
    assert evts[-1][0] == "answer"


def test_policy_outage_during_retrieval_is_shown_as_the_tools_error():
    s = Setup(*_retrieve_then_cite(), opa=FakeOpa(entitle_unavailable=True))
    evts = events(s.ask())
    result = _of(evts, "tool_result")[0]
    assert result["error_code"] == "policy_unavailable"
    assert s.audit.rows[0]["outcome"] == "error"
    assert s.audit.rows[0]["tool"] == "sandbox"


def test_traverse_unknown_concept_is_a_tool_error_and_the_loop_continues():
    s = Setup(
        reply(calls=[call("traverse_graph", {"concept_id": "nope"})]),
        reply("I can't find that."),
    )
    evts = events(s.ask())
    result = _of(evts, "tool_result")[0]
    assert result["outcome"] == "error" and result["error_code"] == "concept_not_found"
    assert evts[-1][1]["abstained"] is True


def test_invalid_retrieve_arguments_are_a_tool_error():
    s = Setup(
        reply(calls=[call("retrieve_for_context", {"query": "x", "top_k": 999})]),
        reply("I can't find it."),
    )
    result = _of(events(s.ask()), "tool_result")[0]
    assert result["error_code"] == "invalid_arguments"
    assert s.audit.rows == []


def test_no_chat_provider_is_503():
    s = Setup(chat=False)
    resp = s.ask()
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "sandbox_unavailable"


def test_disabled_sandbox_is_503_without_a_model_call():
    s = Setup(*_retrieve_then_cite(), sandbox=SandboxCfg(enabled=False))
    resp = s.ask()
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "sandbox_unavailable"
    assert s.chat.calls == []


def test_size_limits_are_422_before_any_model_call():
    s = Setup(*_retrieve_then_cite(), sandbox=SandboxCfg(max_question_chars=10))
    resp = s.ask("x" * 11)
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "sandbox_question_too_long"
    history = [{"question": "q", "answer": "a"}] * 7
    resp = s.ask("short", history=history)
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "sandbox_history_too_long"
    assert s.chat.calls == []


def test_history_characters_are_bounded_with_422_before_admission_or_model_call():
    s = Setup(*_retrieve_then_cite(), sandbox=SandboxCfg(max_history_chars=10))
    resp = s.ask("short", history=[{"question": "q" * 6, "answer": "a" * 5}])
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "sandbox_history_too_long"
    assert s.chat.calls == []
    ok = s.ask("short", history=[{"question": "q" * 5, "answer": "a" * 5}])
    assert ok.status_code == 200


def test_unavailable_limiter_has_its_own_code():
    from opencg_pipeline.sandbox.limits import LimiterUnavailable

    s = Setup(*_retrieve_then_cite())

    async def down(*_a, **_k):
        raise LimiterUnavailable("valkey down")

    s.client.app.state.sandbox_limiter.admit = down
    resp = s.ask()
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "sandbox_limiter_unavailable"
    assert s.chat.calls == []


def test_hourly_limit_is_429_with_retry_after():
    s = Setup(*_retrieve_then_cite(), sandbox=SandboxCfg(turns_per_hour=1))
    assert s.ask().status_code == 200
    resp = s.ask()
    assert resp.status_code == 429
    assert resp.json()["detail"]["code"] == "sandbox_rate_limited"
    assert int(resp.headers["retry-after"]) > 0


@pytest.mark.asyncio
async def test_a_question_in_flight_makes_the_next_one_409():
    s = Setup(*_retrieve_then_cite())
    await s.store.acquire("opencg:sandbox:default:local-dev:inflight", "other", 120)
    resp = s.ask()
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "sandbox_busy"


def test_no_question_or_answer_text_in_logs(caplog):
    s = Setup(
        reply(calls=[call("retrieve_for_context", {"query": "zebra-quartz"})]),
        reply("The zebra-quartz answer [F1]."),
    )
    with caplog.at_level(logging.DEBUG):
        assert s.ask("Tell me about zebra-quartz").status_code == 200
    assert "zebra-quartz" not in caplog.text
