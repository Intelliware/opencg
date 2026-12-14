"""Stage 2, intent classification: outcomes, prompt contents and accounting."""

from __future__ import annotations

import asyncio
import json
import logging

import pytest
from opencg_pipeline.providers import ChatResult
from opencg_pipeline.stages import intent
from opencg_shared import metrics
from opencg_shared.config import RetrievalIntentCfg
from opentelemetry import trace


class _Chat:
    model = "gemma3:4b"
    provider = "ollama"

    def __init__(self, content: str = "", *, error: Exception | None = None, delay: float = 0.0):
        self.content, self.error, self.delay = content, error, delay
        self.calls: list[dict] = []

    async def chat(self, *, system, user, response_schema=None) -> ChatResult:
        self.calls.append({"system": system, "user": user, "schema": response_schema})
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return ChatResult(
            content=self.content, tokens_in=180, tokens_out=6, model=self.model, provider="ollama"
        )

    async def close(self) -> None:  # pragma: no cover
        pass


def _settings(**kw) -> RetrievalIntentCfg:
    return RetrievalIntentCfg(enabled=True, **kw)


async def _classify(chat, query="what is the EFT cut-off time", **kw):
    return await intent.classify(client=chat, settings=_settings(**kw), query=query)


@pytest.mark.asyncio
async def test_a_label_maps_to_its_configured_plan():
    chat = _Chat(json.dumps({"intent": "lookup"}))
    out = await _classify(chat)
    assert out.outcome == "classified" and out.intent == "lookup" and out.used_model
    assert (out.plan.dense, out.plan.keyword, out.plan.graph_depth) == (0.7, 1.3, 0)
    assert out.audit()["weights"] == {"dense": 0.7, "keyword": 1.3}
    assert (out.tokens_in, out.tokens_out, out.model) == (180, 6, "gemma3:4b")


@pytest.mark.asyncio
async def test_relational_records_its_graph_depth_only():
    out = await _classify(_Chat('{"intent": "relational"}'))
    assert out.plan.graph_depth == 1 and out.audit()["graph_depth"] == 1


@pytest.mark.asyncio
async def test_a_fenced_reply_still_parses():
    out = await _classify(_Chat('```json\n{"intent": "code"}\n```'))
    assert out.outcome == "classified" and out.intent == "code"


@pytest.mark.asyncio
async def test_unknown_source_is_dropped_and_known_one_kept():
    chat = _Chat(json.dumps({"intent": "general", "sources": ["hr-drive", "wiki", "wiki"]}))
    out = await _classify(chat, sources={"wiki": "the engineering wiki"})
    assert out.plan.sources == ["wiki"]
    only_unknown = _Chat(json.dumps({"intent": "general", "sources": ["hr-drive"]}))
    assert (await _classify(only_unknown, sources={"wiki": "w"})).plan.sources == []


@pytest.mark.asyncio
async def test_rule_chooses_the_intent_without_a_model_call():
    chat = _Chat("should not be asked")
    out = await _classify(
        chat,
        query="where is Ledger::post defined",
        rules=[{"pattern": "::", "intent": "code"}, {"pattern": "where", "intent": "lookup"}],
    )
    assert out.outcome == "rule" and out.intent == "code" and out.rule == "::"
    assert (out.plan.dense, out.plan.keyword) == (0.8, 1.2)
    assert chat.calls == [] and not out.called and out.tokens_in == 0


@pytest.mark.asyncio
async def test_long_query_skips_the_model_and_uses_the_default_plan():
    chat = _Chat("unused")
    out = await _classify(chat, query="x" * 2500)
    assert out.outcome == "skipped_long" and out.plan == intent.DEFAULT_PLAN and chat.calls == []
    assert out.intent is None


@pytest.mark.asyncio
async def test_provider_error_falls_back(caplog):
    chat = _Chat(error=RuntimeError("HTTP 500 for salary bands for analysts"))
    with caplog.at_level(logging.WARNING, logger="opencg_pipeline.stages.intent"):
        out = await _classify(chat, query="salary bands for analysts")
    assert out.outcome == "fallback_error" and out.plan == intent.DEFAULT_PLAN
    assert out.called and not out.used_model and out.tokens_in == 0
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "fallback_error" in text and "ollama:gemma3:4b" in text
    assert "salary bands" not in text


@pytest.mark.asyncio
async def test_timeout_falls_back():
    out = await _classify(_Chat('{"intent": "lookup"}', delay=0.5), timeout_seconds=0.05)
    assert out.outcome == "fallback_timeout" and out.plan == intent.DEFAULT_PLAN


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reply",
    ["not json", '{"intent": "transfer_funds"}', '{"sources": []}', "[1]", '{"intent": 3}'],
)
async def test_invalid_reply_falls_back_but_keeps_its_tokens(reply):
    out = await _classify(_Chat(reply))
    assert out.outcome == "fallback_invalid" and out.plan == intent.DEFAULT_PLAN
    assert out.intent is None and not out.used_model
    assert (out.tokens_in, out.tokens_out) == (180, 6)


@pytest.mark.asyncio
async def test_an_edited_general_plan_is_not_the_fallback():
    plans = RetrievalIntentCfg().plans
    plans["general"] = plans["general"].model_copy(update={"dense": 2.0})
    out = await intent.classify(
        client=_Chat(error=RuntimeError("x")),
        settings=_settings(plans=plans),
        query="q",
    )
    assert out.plan.dense == 1.0


@pytest.mark.asyncio
async def test_no_client_is_a_fallback_not_a_crash():
    out = await intent.classify(client=None, settings=_settings(), query="q")
    assert out.outcome == "fallback_error"


@pytest.mark.asyncio
async def test_prompt_holds_the_query_labels_and_source_descriptions_only():
    chat = _Chat('{"intent": "general"}')
    await _classify(chat, query="quarterly churn", sources={"wiki": "the engineering wiki"})
    call = chat.calls[0]
    assert call["user"] == "quarterly churn"
    for label in ("lookup", "conceptual", "code", "relational", "general"):
        assert label in call["system"]
    assert "wiki: the engineering wiki" in call["system"]
    blob = json.dumps(call).lower()
    for word in ("principal", "tenant", "role", "fragment", "bearer"):
        assert word not in blob.replace("relational", "")


def _count(tenant: str, label: str, outcome: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "opencg_intent_classifications_total",
            {"tenant": tenant, "intent": label, "outcome": outcome},
        )
        or 0.0
    )


def _tokens(tenant: str, direction: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "opencg_tokens_total",
            {
                "stage": "intent",
                "model": "gemma3:4b",
                "provider": "ollama",
                "tenant": tenant,
                "direction": direction,
            },
        )
        or 0.0
    )


async def _stage(chat, tenant, **kw):
    return await intent.stage(
        tracer=trace.get_tracer("t"),
        correlation_id="c",
        tenant=tenant,
        client=chat,
        settings=_settings(**kw),
        query=kw.pop("query", "what is the EFT cut-off time"),
    )


@pytest.mark.asyncio
async def test_stage_counts_tokens_and_the_classification():
    t = "intent-t1"
    out, usage = await _stage(_Chat('{"intent": "lookup"}'), t)
    assert out.outcome == "classified"
    assert (usage.stage, usage.tokens_in, usage.tokens_out) == ("intent", 180, 6)
    assert (usage.model, usage.provider) == ("gemma3:4b", "ollama")
    assert _tokens(t, "in") == 180 and _tokens(t, "out") == 6
    assert _count(t, "lookup", "classified") == 1


@pytest.mark.asyncio
async def test_stage_counts_an_invalid_reply_as_none_with_its_tokens():
    t = "intent-t2"
    _, usage = await _stage(_Chat('{"intent": "billing"}'), t)
    assert _count(t, "none", "fallback_invalid") == 1
    assert _count(t, "billing", "fallback_invalid") == 0
    assert _tokens(t, "in") == 180 and usage.tokens_in == 180


@pytest.mark.asyncio
async def test_stage_with_a_rule_has_zero_tokens_and_no_model():
    t = "intent-t3"
    chat = _Chat("unused")
    out, usage = await intent.stage(
        tracer=trace.get_tracer("t"),
        correlation_id="c",
        tenant=t,
        client=chat,
        settings=_settings(rules=[{"pattern": "::", "intent": "code"}]),
        query="Ledger::post",
    )
    assert out.outcome == "rule"
    assert usage.model is None and usage.tokens_in == 0 and usage.tokens_out == 0
    assert _tokens(t, "in") == 0
    assert _count(t, "code", "rule") == 1


@pytest.mark.asyncio
async def test_stage_fallback_error_is_counted_without_tokens():
    t = "intent-t4"
    out, usage = await _stage(_Chat(error=RuntimeError("boom")), t)
    assert out.outcome == "fallback_error" and usage.tokens_in == 0
    assert (usage.model, usage.provider) == ("gemma3:4b", "ollama")
    assert _count(t, "none", "fallback_error") == 1


@pytest.mark.asyncio
async def test_httpx_timeout_is_a_timeout_not_an_error():
    import httpx

    out = await _classify(_Chat(error=httpx.ReadTimeout("slow")))
    assert out.outcome == "fallback_timeout" and out.called


@pytest.mark.asyncio
async def test_stage_sets_cost_usd_to_minus_one_for_an_unpriced_model():
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    await intent.stage(
        tracer=provider.get_tracer("t"),
        correlation_id="c",
        tenant="intent-cost",
        client=_Chat('{"intent": "lookup"}'),
        settings=_settings(),
        query="what is the EFT cut-off time",
    )
    span = next(s for s in exporter.get_finished_spans() if s.name == "pipeline.intent")
    assert span.attributes["cost_usd"] == -1.0
