"""/retrieve with structured-data routing (add-structured-data-routing)."""

from __future__ import annotations

from typing import Any

import httpx
from authfakes import FakeOpa, install
from fake_mcp import FakeMcp
from fastapi.testclient import TestClient
from opencg_pipeline import app as app_module
from opencg_shared import IdentityContext, openCGConfig
from opencg_shared.auth import AuthenticatedIdentity
from opentelemetry import trace
from test_retrieve_coverage import HITS, PUBLIC_FEE, _Audit, _Catalog, _Embeddings, _Vector

QUESTION = "How many accounts were opened last quarter?"
TOKEN = "Bearer alice-token"

ROUTING = {
    "enabled": True,
    "name": "auto-ontology",
    "tool": "ask",
    "description": "Deposits and lending data",
    "url": "https://warehouse.example/mcp",
    "audience": "auto-ontology",
}


class _Authenticator:
    """Every request authenticates as the given caller."""

    def __init__(self, caller: AuthenticatedIdentity) -> None:
        self.caller = caller

    async def authenticate(self, _header: str | None) -> AuthenticatedIdentity:
        return self.caller


def _oidc(audiences: tuple[str, ...] = ("opencg", "auto-ontology")) -> AuthenticatedIdentity:
    return AuthenticatedIdentity(
        identity=IdentityContext(principal="alice", roles=["admin"], tenant="default"),
        auth_method="oidc",
        bearer=TOKEN,
        audiences=audiences,
    )


def _client(
    *,
    routing: dict[str, Any] | None = None,
    hits=None,
    opa: FakeOpa | None = None,
    caller: AuthenticatedIdentity | None = None,
    fake: FakeMcp | None = None,
):
    app = app_module.app
    app.state.cfg = openCGConfig(
        retrieval={"coverage": {"enabled": True}},
        routing={"structured": routing or {"enabled": False}},
    )
    app.state.tracer = trace.get_tracer("test-retrieve-routing")
    app.state.catalog = _Catalog()
    app.state.vector = _Vector(HITS if hits is None else hits)
    app.state.embeddings = embeddings = _Embeddings()
    app.state.audit = audit = _Audit()
    fake = fake or FakeMcp()
    app.state.structured_transport = httpx.ASGITransport(app=fake)
    install(app, opa=opa or FakeOpa(), auth=_Authenticator(caller or _oidc()))  # type: ignore[arg-type]
    return TestClient(app, raise_server_exceptions=False), audit, embeddings, fake


def _post(client: TestClient, query: str = QUESTION) -> dict:
    body = {
        "correlation_id": "c-route",
        "identity": {"principal": "p", "roles": ["reader"], "tenant": "default"},
        "tool": "retrieve_for_context",
        "query": query,
    }
    resp = client.post("/retrieve", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _stages(body: dict) -> list[str]:
    return [s["stage"] for s in body["usage"]["by_stage"]]


def _routing_decisions(opa: FakeOpa) -> list[dict]:
    return [c for c in opa.decide_calls if c["action"] == "route.structured"]


def test_off_by_default():
    opa = FakeOpa()
    client, audit, embeddings, fake = _client(opa=opa)
    body = _post(client)
    assert body["routing"] is None
    assert body["coverage"]["level"] == "weak"
    assert _routing_decisions(opa) == [] and fake.requests == []
    assert "routing" not in _stages(body)
    assert "routing" not in audit.rows[-1]["intent_plan"]
    assert audit.rows[-1]["intent_plan"]["mvp"] == "hybrid_only"
    assert embeddings.calls == 1


def test_not_triggered_leaves_the_response_and_audit_row_alone():
    opa = FakeOpa()
    client, audit, _, _ = _client(routing=ROUTING, opa=opa)
    body = _post(client, "What is the Kestrel fee?")
    assert body["routing"] is None
    assert _routing_decisions(opa) == []
    assert "routing" not in _stages(body)
    assert "routing" not in audit.rows[-1]["intent_plan"]
    assert audit.rows[-1]["intent_plan"]["mvp"] == "hybrid_only"


def test_hint_for_an_entitled_caller():
    client, audit, embeddings, fake = _client(routing=ROUTING)
    body = _post(client)
    routed = body["routing"]
    assert routed["status"] == "suggested"
    assert (routed["server"], routed["tool"]) == ("auto-ontology", "ask")
    assert '"auto-ontology"' in routed["note"]
    assert fake.requests == []
    stage = next(s for s in body["usage"]["by_stage"] if s["stage"] == "routing")
    assert (stage["model"], stage["provider"], stage["tokens_in"]) == (None, None, 0)
    assert audit.rows[-1]["intent_plan"]["routing"] == {
        "mode": "hint",
        "outcome": "suggested",
        "server": "auto-ontology",
    }
    assert embeddings.calls == 1
    # A hint writes no access row.
    assert client.app.state.audit_pool.actions() == []


def test_denied_caller_gets_no_routing_and_a_deny_row():
    opa = FakeOpa(deny_actions={"route.structured"})
    client, audit, _, fake = _client(routing=ROUTING, opa=opa)
    body = _post(client)
    assert body["routing"] is None
    assert fake.requests == []
    assert client.app.state.audit_pool.actions() == [("alice", "route.structured", "deny")]
    assert audit.rows[-1]["intent_plan"]["routing"] == {"mode": "hint", "outcome": "denied"}


def test_same_routing_whether_nothing_matched_or_everything_was_denied():
    empty_client, _, _, _ = _client(routing=ROUTING, hits=[])
    nothing = _post(empty_client)
    deny_all = FakeOpa(deny_classifications={"public", "confidential:payments"})
    denied_client, _, _, _ = _client(routing=ROUTING, opa=deny_all)
    denied = _post(denied_client)
    assert nothing["coverage"]["level"] == denied["coverage"]["level"] == "none"
    assert nothing["routing"] == denied["routing"]
    assert nothing["routing"]["status"] == "suggested"


def test_forward_as_the_caller():
    off_client, _, _, _ = _client()
    off = _post(off_client)
    client, audit, embeddings, fake = _client(routing={**ROUTING, "mode": "forward"})
    body = _post(client)
    routed = body["routing"]
    assert routed["status"] == "forwarded"
    assert routed["result"] == fake.answer
    assert 'Answer from "result"' in routed["note"]
    # The coverage note stays; the routing note says which one applies to what.
    assert body["coverage"]["note"]
    assert all(r.headers["authorization"] == TOKEN for r in fake.requests)
    assert all(r.headers["x-correlation-id"] == "c-route" for r in fake.requests)
    assert client.app.state.audit_pool.actions() == [("alice", "route.structured", "allow")]
    # The result is kept apart from the fragments.
    assert body["fragments"] == off["fragments"]
    assert body["final_context_hash"] == off["final_context_hash"]
    assert audit.rows[-1]["intent_plan"]["routing"]["outcome"] == "forwarded"
    assert embeddings.calls == 1


def test_api_key_caller_gets_the_hint():
    caller = AuthenticatedIdentity(
        identity=IdentityContext(principal="svc", roles=["admin"], tenant="default"),
        auth_method="api_key",
        bearer="Bearer ock_dev",
    )
    client, _, _, fake = _client(routing={**ROUTING, "mode": "forward"}, caller=caller)
    body = _post(client)
    assert body["routing"]["status"] == "suggested"
    assert fake.requests == []


def test_token_without_the_audience_gets_the_hint():
    client, audit, _, fake = _client(
        routing={**ROUTING, "mode": "forward"}, caller=_oidc(audiences=("opencg",))
    )
    body = _post(client)
    assert body["routing"]["status"] == "suggested"
    assert fake.requests == []
    assert audit.rows[-1]["intent_plan"]["routing"]["outcome"] == "no_credential"


def test_failing_forward_still_returns_the_fragments():
    client, audit, _, _ = _client(
        routing={**ROUTING, "mode": "forward"}, fake=FakeMcp(rpc_error=True)
    )
    body = _post(client)
    assert body["routing"]["status"] == "failed"
    assert body["routing"]["result"] is None
    assert body["fragments"][0]["text"] == PUBLIC_FEE
    assert audit.rows[-1]["outcome"] == "ok"


def test_policy_outage_on_routing_keeps_the_retrieval():
    class _RoutingOutage(FakeOpa):
        async def decide(self, *, identity, auth_method, action, resource=None):
            if action == "route.structured":
                from opencg_shared.authz import PolicyUnavailable

                raise PolicyUnavailable("down")
            return await super().decide(
                identity=identity, auth_method=auth_method, action=action, resource=resource
            )

    client, audit, _, fake = _client(routing={**ROUTING, "mode": "forward"}, opa=_RoutingOutage())
    body = _post(client)
    assert body["routing"] is None
    assert body["fragments"]
    assert fake.requests == []
    assert audit.rows[-1]["outcome"] == "ok"


def test_classifier_keys_replace_mvp_and_routing_is_kept():
    from opencg_pipeline.providers import ChatResult

    class _Chat:
        model, provider = "gemma3:4b", "ollama"

        async def chat(self, *, system, user, response_schema=None):
            return ChatResult(
                content='{"intent": "lookup"}',
                tokens_in=10,
                tokens_out=3,
                model=self.model,
                provider=self.provider,
            )

    client, audit, _, _ = _client(routing=ROUTING)
    client.app.state.cfg = openCGConfig(
        retrieval={"coverage": {"enabled": True}, "intent": {"enabled": True}},
        routing={"structured": ROUTING},
    )
    client.app.state.intent = _Chat()
    try:
        _post(client)
    finally:
        client.app.state.intent = None
    plan = audit.rows[-1]["intent_plan"]
    assert plan["intent"] == "lookup" and plan["outcome"] == "classified"
    assert plan["routing"] == {"mode": "hint", "outcome": "suggested", "server": "auto-ontology"}
    assert "mvp" not in plan
