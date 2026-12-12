"""The structured-data routing stage (add-structured-data-routing)."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from typing import Any

import httpx
import pytest
from authfakes import FakeAuditPool, FakeOpa
from fake_mcp import FakeMcp
from opencg_pipeline.stages import routing
from opencg_pipeline.stages.routing import check_startup, has_cue, note_for
from opencg_shared import Coverage, IdentityContext, metrics
from opencg_shared.auth import AuthenticatedIdentity, ConfigError, settings_from_env
from opencg_shared.authz import OpaClient
from opencg_shared.config import DEFAULT_ROUTING_CUES, StructuredRoutingCfg
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

CUES = list(DEFAULT_ROUTING_CUES)
QUESTION = "How many accounts were opened in Q3?"
TOKEN = "Bearer caller-token-abc"


# --- cue matching (design D3) ----------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "terms", "expected"),
    [
        ("How many accounts were opened in Q3?", [], True),
        ("HOW MANY accounts?", [], True),
        ("What was year-over-year card spend?", [], True),
        ("Show the top 5 branches", [], True),
        ("Which branches hold the most deposits?", ["deposit"], True),
        ("Which savings accounts grew fastest?", ["savings account"], True),
        ("Which branch has the most boxes?", ["box"], True),
        ("What is the Kestrel fee for returned cheques?", [], False),
        ("Was the result totally wrong?", [], False),
        ("Which topic covers fees?", [], False),
        ("What does NSF mean?", [], False),
        ("Who counts as a customer?", [], True),
        ("Which deposit-taking rules apply?", ["deposit"], True),
        ("deposits", ["deposits"], True),
        ("deposit", ["deposits"], False),
    ],
)
def test_has_cue(question, terms, expected):
    assert has_cue(question, CUES, terms) is expected


@pytest.mark.parametrize("entry", ["", "???", "  -  "])
def test_an_entry_with_no_words_never_matches(entry):
    assert has_cue("What is the Kestrel fee?", [], [entry]) is False
    assert has_cue("What is the Kestrel fee?", [entry], []) is False


# --- notes (design D5) ------------------------------------------------------------------

CFG = StructuredRoutingCfg(
    enabled=True,
    name="auto-ontology",
    tool="ask",
    description="Deposits and lending data, queried with SQL.",
    url="https://warehouse.example/mcp",
    audience="auto-ontology",
)


def test_notes_quote_only_configuration():
    suggested = note_for("suggested", CFG)
    assert '"auto-ontology"' in suggested and '"ask"' in suggested
    assert suggested.endswith(": Deposits and lending data, queried with SQL.")
    forwarded = note_for("forwarded", CFG)
    assert 'Answer from "result"' in forwarded
    assert "coverage note is about the document fragments only" in forwarded
    failed = note_for("failed", CFG)
    assert "could not get an answer" in failed and '"ask"' in failed
    for note in (suggested, forwarded, failed):
        assert "accounts" not in note.lower()


def test_note_without_a_description():
    note = note_for("suggested", replace_cfg(description=""))
    assert note.endswith('its tool "ask".')


def replace_cfg(**changes: Any) -> StructuredRoutingCfg:
    return CFG.model_copy(update=changes)


# --- startup (design D2) ------------------------------------------------------------------


def _auth_settings(**env: str):
    base = {
        "OPENCG__AUTH__MODE": "oidc",
        "OPENCG__ENVIRONMENT": "production",
        "OPENCG__AUTH__OIDC__ISSUER": "https://idp.example/realms/opencg",
    }
    base.update(env)
    return settings_from_env(tenant="default", stub_principal="p", stub_roles=["reader"], env=base)


def test_forward_mode_starts_with_oidc_https_and_its_own_audience():
    check_startup(replace_cfg(mode="forward"), _auth_settings())


@pytest.mark.parametrize(
    ("cfg", "env", "named"),
    [
        (
            {"mode": "forward"},
            {"OPENCG__AUTH__MODE": "none", "OPENCG__ENVIRONMENT": "dev"},
            "OPENCG__AUTH__MODE",
        ),
        ({"mode": "forward", "url": "http://warehouse.internal/mcp"}, {}, "routing.structured.url"),
        ({"mode": "forward", "audience": "opencg"}, {}, "OPENCG__AUTH__OIDC__AUDIENCE"),
    ],
)
def test_unsafe_forward_mode_refused(cfg, env, named):
    with pytest.raises(ConfigError, match=named):
        check_startup(replace_cfg(**cfg), _auth_settings(**env))


def test_plain_http_refused_whatever_its_case():
    with pytest.raises(ConfigError, match="routing.structured.url"):
        check_startup(replace_cfg(mode="forward", url="HTTP://warehouse/mcp"), _auth_settings())


def test_plain_http_allowed_in_dev():
    cfg = replace_cfg(mode="forward", url="http://fake-mcp:9000/mcp")
    check_startup(cfg, _auth_settings(OPENCG__ENVIRONMENT="dev"))


@pytest.mark.parametrize(
    "env",
    [
        {"OPENCG__AUTH__MODE": "none", "OPENCG__ENVIRONMENT": "dev"},
        {"OPENCG__AUTH__OIDC__AUDIENCE": "auto-ontology"},
    ],
)
def test_hint_mode_always_starts(env):
    check_startup(replace_cfg(mode="hint", url="http://x/mcp"), _auth_settings(**env))


# --- the stage ------------------------------------------------------------------------------

_EXPORTER = InMemorySpanExporter()
_PROVIDER = TracerProvider()
_PROVIDER.add_span_processor(SimpleSpanProcessor(_EXPORTER))
_TRACER = _PROVIDER.get_tracer("test-routing")

IDENT = IdentityContext(principal="alice", roles=["admin"], tenant="routing-unit")
OIDC = AuthenticatedIdentity(
    identity=IDENT, auth_method="oidc", bearer=TOKEN, audiences=("opencg", "auto-ontology")
)


@pytest.fixture(autouse=True)
def _clear_spans():
    _EXPORTER.clear()


def _coverage(level: str = "weak") -> Coverage:
    return Coverage(level=level, terms=[], note=None if level == "strong" else "n")


class _FailingPool(FakeAuditPool):
    def acquire(self):
        raise RuntimeError("audit pool closed")


async def _run(
    *,
    cfg: StructuredRoutingCfg = CFG,
    coverage: Coverage | None = None,
    query: str = QUESTION,
    auth: AuthenticatedIdentity = OIDC,
    opa: Any = None,
    pool: Any = None,
    fake: FakeMcp | None = None,
):
    opa = opa or FakeOpa()
    pool = pool if pool is not None else FakeAuditPool()
    fake = fake or FakeMcp()
    out = await routing.stage(
        tracer=_TRACER,
        correlation_id="c-route",
        structured=cfg,
        coverage=_coverage() if coverage is None else coverage,
        query=query,
        identity=auth.identity,
        auth=auth,
        opa=opa,
        audit_pool=pool,
        client_version="0.0.0",
        transport=httpx.ASGITransport(app=fake),
    )
    return out, opa, pool, fake


def _count(outcome: str, tenant: str = "routing-unit") -> float:
    labels = {"tenant": tenant, "outcome": outcome}
    return metrics.REGISTRY.get_sample_value("opencg_structured_routing_total", labels) or 0.0


def _span() -> dict[str, Any]:
    (span,) = [s for s in _EXPORTER.get_finished_spans() if s.name == "pipeline.routing"]
    return dict(span.attributes or {})


@pytest.mark.parametrize(
    ("coverage", "query"),
    [
        (Coverage(level="strong", terms=[]), QUESTION),
        (Coverage(level="partial", terms=[]), QUESTION),
        (Coverage(level="weak", terms=[]), "What is the Kestrel fee?"),
    ],
)
@pytest.mark.asyncio
async def test_not_triggered_does_nothing(coverage, query):
    before = _count("suggested")
    out, opa, pool, fake = await _run(coverage=coverage, query=query)
    assert out == routing.RoutingOutcome()
    assert opa.decide_calls == [] and pool.rows == [] and fake.requests == []
    assert _EXPORTER.get_finished_spans() == ()
    assert _count("suggested") == before


@pytest.mark.asyncio
async def test_coverage_unavailable_does_not_trigger():
    opa = FakeOpa()
    out = await routing.stage(
        tracer=_TRACER,
        correlation_id="c",
        structured=CFG,
        coverage=None,
        query=QUESTION,
        identity=IDENT,
        auth=OIDC,
        opa=opa,
        audit_pool=FakeAuditPool(),
        client_version="0.0.0",
    )
    assert out == routing.RoutingOutcome()
    assert opa.decide_calls == []


@pytest.mark.asyncio
async def test_hint_for_an_allowed_caller():
    before = _count("suggested")
    out, opa, pool, fake = await _run()
    assert out.routing.status == "suggested"
    assert (out.routing.server, out.routing.tool) == ("auto-ontology", "ask")
    assert out.routing.result is None and out.routing.truncated is False
    assert opa.decide_calls == [
        {"principal": "alice", "action": "route.structured", "resource": "auto-ontology"}
    ]
    # A hint sends nothing and writes no allow row.
    assert fake.requests == [] and pool.rows == []
    assert out.audit == {"mode": "hint", "outcome": "suggested", "server": "auto-ontology"}
    assert out.usage.stage == "routing" and out.usage.tokens_in == 0 and out.usage.model is None
    assert _count("suggested") == before + 1
    assert _span()["outcome"] == "suggested"


@pytest.mark.asyncio
async def test_deny_returns_nothing_and_records_the_deny():
    before = _count("denied")
    out, _, pool, fake = await _run(opa=FakeOpa(deny_actions={"route.structured"}))
    assert out.routing is None
    assert fake.requests == []
    assert pool.actions() == [("alice", "route.structured", "deny")]
    assert pool.rows[0][7] == "auto-ontology"  # resource
    assert out.audit == {"mode": "hint", "outcome": "denied"}
    assert out.usage is not None
    assert _count("denied") == before + 1


@pytest.mark.asyncio
async def test_failed_deny_write_is_counted_not_raised():
    labels = {"log": "access", "outcome": "error"}
    before = metrics.REGISTRY.get_sample_value("opencg_audit_writes_total", labels) or 0.0
    out, _, _, _ = await _run(opa=FakeOpa(deny_actions={"route.structured"}), pool=_FailingPool())
    assert out.routing is None and out.audit["outcome"] == "denied"
    assert metrics.REGISTRY.get_sample_value("opencg_audit_writes_total", labels) == before + 1


@pytest.mark.asyncio
async def test_forward_mode_deny_sends_nothing_even_with_a_qualifying_token():
    out, _, pool, fake = await _run(
        cfg=replace_cfg(mode="forward"), opa=FakeOpa(deny_actions={"route.structured"})
    )
    assert out.routing is None
    assert fake.requests == []
    assert pool.actions() == [("alice", "route.structured", "deny")]
    assert out.audit == {"mode": "forward", "outcome": "denied"}


@pytest.mark.parametrize("body", [[], None])
@pytest.mark.asyncio
async def test_a_malformed_policy_answer_fails_closed(body):
    # The real OPA client, answering 200 with a body that is not an object.
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    )
    opa = OpaClient("http://opa.test", client=client)
    try:
        out, _, pool, fake = await _run(cfg=replace_cfg(mode="forward"), opa=opa)
    finally:
        await opa.close()
    assert out.routing is None and out.audit["outcome"] == "policy_unavailable"
    assert fake.requests == [] and pool.rows == []


@pytest.mark.asyncio
async def test_policy_unavailable_fails_closed():
    out, _, pool, fake = await _run(cfg=replace_cfg(mode="forward"), opa=FakeOpa(unavailable=True))
    assert out.routing is None
    assert fake.requests == [] and pool.rows == []
    assert out.audit == {"mode": "forward", "outcome": "policy_unavailable"}
    assert _span()["error.reason"] == "policy_unavailable"


@pytest.mark.asyncio
async def test_forward_as_the_caller_after_the_allow_row(caplog):
    pool = FakeAuditPool()
    fake = FakeMcp(observe=lambda: pool.actions())
    before = _count("forwarded")
    with caplog.at_level("DEBUG"):
        out, _, _, _ = await _run(cfg=replace_cfg(mode="forward"), pool=pool, fake=fake)
    assert out.routing.status == "forwarded"
    assert out.routing.result == fake.answer and out.routing.truncated is False
    assert pool.actions() == [("alice", "route.structured", "allow")]
    # The allow row was already written when the server saw the first request.
    assert fake.observed[0] == [("alice", "route.structured", "allow")]
    call = next(r for r in fake.requests if r.body and r.body.get("method") == "tools/call")
    assert call.body["params"] == {"name": "ask", "arguments": {"question": QUESTION}}
    assert all(r.headers["authorization"] == TOKEN for r in fake.requests)
    assert out.audit == {
        "mode": "forward",
        "outcome": "forwarded",
        "server": "auto-ontology",
        "result_sha256": hashlib.sha256(fake.answer.encode()).hexdigest(),
    }
    assert _count("forwarded") == before + 1
    attrs = _span()
    assert attrs["outcome"] == "forwarded"
    flat = " ".join(str(v) for v in attrs.values()) + caplog.text
    assert "caller-token" not in flat and "accounts" not in flat


@pytest.mark.asyncio
async def test_configured_argument_name():
    fake = FakeMcp()
    await _run(cfg=replace_cfg(mode="forward", argument="nl_query"), fake=fake)
    call = next(r for r in fake.requests if r.body and r.body.get("method") == "tools/call")
    assert call.body["params"]["arguments"] == {"nl_query": QUESTION}


@pytest.mark.parametrize(
    "auth",
    [
        replace(OIDC, audiences=("opencg",)),
        replace(OIDC, audiences=("opencg", "auto-ontology-staging")),
        AuthenticatedIdentity(identity=IDENT, auth_method="api_key", bearer="Bearer ock_x"),
        AuthenticatedIdentity(identity=IDENT, auth_method="none"),
    ],
)
@pytest.mark.asyncio
async def test_no_qualifying_token_falls_back_to_the_hint(auth):
    before = _count("no_credential")
    out, _, pool, fake = await _run(cfg=replace_cfg(mode="forward"), auth=auth)
    assert out.routing.status == "suggested"
    assert fake.requests == [] and pool.rows == []
    assert out.audit["outcome"] == "no_credential"
    assert _count("no_credential") == before + 1


@pytest.mark.asyncio
async def test_failed_allow_write_sends_nothing():
    fake = FakeMcp()
    out, _, _, _ = await _run(cfg=replace_cfg(mode="forward"), pool=_FailingPool(), fake=fake)
    assert out.routing.status == "failed"
    assert fake.requests == []
    assert _span()["error.reason"] == "audit_write_failed"


@pytest.mark.parametrize(
    ("fake", "reason"),
    [
        (FakeMcp(rpc_error=True), "rpc_error"),
        (FakeMcp(status={"initialize": 307}), "http_307"),
        (FakeMcp(tool_error=True), "tool_error"),
    ],
)
@pytest.mark.asyncio
async def test_failed_forward_is_best_effort(fake, reason, caplog):
    with caplog.at_level("WARNING"):
        out, _, pool, _ = await _run(cfg=replace_cfg(mode="forward"), fake=fake)
    assert out.routing.status == "failed" and out.routing.result is None
    assert '"auto-ontology"' in out.routing.note and '"ask"' in out.routing.note
    assert out.audit == {"mode": "forward", "outcome": "failed", "server": "auto-ontology"}
    assert pool.actions() == [("alice", "route.structured", "allow")]
    assert _span()["error.reason"] == reason
    assert reason in caplog.text
    assert "query failed" not in caplog.text and "accounts" not in caplog.text


@pytest.mark.asyncio
async def test_timeout_is_best_effort():
    cfg = replace_cfg(mode="forward", timeout_seconds=0.1)
    out, _, _, _ = await _run(cfg=cfg, fake=FakeMcp(delay_seconds=0.2))
    assert out.routing.status == "failed"
    assert _span()["error.reason"] == "timeout"


@pytest.mark.asyncio
async def test_long_answer_is_cut():
    fake = FakeMcp(answer="0123456789" * 3)
    out, _, _, _ = await _run(cfg=replace_cfg(mode="forward", max_result_chars=12), fake=fake)
    assert out.routing.result == "012345678901"
    assert out.routing.truncated is True
    assert out.audit["result_sha256"] == hashlib.sha256(fake.answer.encode()).hexdigest()


@pytest.mark.asyncio
async def test_configured_levels_and_terms():
    cfg = replace_cfg(levels=["partial"], cues=[], terms=["deposit"])
    out, _, _, _ = await _run(
        cfg=cfg, coverage=_coverage("partial"), query="Which branch holds most deposits?"
    )
    assert out.routing.status == "suggested"
    out, _, _, _ = await _run(cfg=cfg, coverage=_coverage("weak"), query="Which deposits?")
    assert out.routing is None
