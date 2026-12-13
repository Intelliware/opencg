"""Tracing, metrics, cost and audit fields on /retrieve, plus model-call spans."""

from __future__ import annotations

from datetime import date
from typing import Any

import httpx
import pytest
import respx
from authfakes import install
from fastapi.testclient import TestClient
from httpx import Response
from opencg_pipeline import app as app_module
from opencg_pipeline.providers import EmbeddingResult, OllamaChat, OllamaEmbeddings
from opencg_pipeline.storage.catalog import EntityState
from opencg_shared import metrics, openCGConfig, pricing
from opencg_shared.config import PriceEntry
from opencg_shared.otel import CorrelationIdSpanProcessor
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
TRACEPARENT = f"00-{TRACE_ID}-00f067aa0ba902b7-01"

# One global SDK provider for the whole module: OTel allows setting it once.
_EXPORTER = InMemorySpanExporter()
_PROVIDER = TracerProvider()
_PROVIDER.add_span_processor(CorrelationIdSpanProcessor())  # as setup_otel does
_PROVIDER.add_span_processor(SimpleSpanProcessor(_EXPORTER))
trace.set_tracer_provider(_PROVIDER)


@pytest.fixture(autouse=True)
def _prices():
    pricing.configure(
        [
            PriceEntry(
                provider="ollama",
                model="nomic-embed-text",
                input_usd_per_1k=0.002,
                output_usd_per_1k=0,
                source="test",
                as_of=date(2026, 11, 12),
            )
        ]
    )
    _EXPORTER.clear()
    yield
    pricing.reset()


class _Embeddings:
    def __init__(self, provider: str = "ollama", model: str = "nomic-embed-text") -> None:
        self.provider = provider
        self.model = model

    async def embed(self, text: str) -> EmbeddingResult:
        cost = pricing.cost_usd(self.provider, self.model, 500, 0)
        return EmbeddingResult(
            vector=[0.1, 0.2],
            tokens_in=500,
            model=self.model,
            provider=self.provider,
            cost_usd=cost,
        )


class _Catalog:
    async def supersession_links(self, *, tenant: str, entity_ids: list[str]):
        return {}, {}

    async def lexical_search(self, *, tenant: str, query: str, limit: int, **_kwargs):
        return []

    async def entity_states(self, *, entity_ids: list[str]) -> dict[str, EntityState]:
        return {eid: EntityState("default", None, "internal") for eid in entity_ids}


class _Vector:
    async def search(self, *, sources: Any, vector: list[float], limit: int, **_kwargs):
        return []


class _Audit:
    def __init__(self, fail: bool = False) -> None:
        self.rows: list[dict[str, Any]] = []
        self.fail = fail

    async def write(self, row: dict[str, Any]) -> int:
        if self.fail:
            raise RuntimeError("db down")
        self.rows.append(row)
        return len(self.rows)


def _client(*, embeddings=None, audit=None) -> tuple[TestClient, _Audit]:
    a = audit or _Audit()
    app = app_module.app
    app.state.cfg = openCGConfig()
    app.state.tracer = _PROVIDER.get_tracer("opencg-pipeline")
    app.state.catalog = _Catalog()
    app.state.vector = _Vector()
    app.state.embeddings = embeddings or _Embeddings()
    app.state.audit = a
    install(app)
    return TestClient(app, raise_server_exceptions=False), a


def _body(cid: str = "c-1") -> dict[str, Any]:
    return {
        "correlation_id": cid,
        "identity": {"principal": "p", "roles": ["reader"], "tenant": "default"},
        "tool": "retrieve_for_context",
        "query": "amber protocol",
    }


def _requests(outcome: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "opencg_requests_total", {"tool": "retrieve_for_context", "outcome": outcome}
        )
        or 0.0
    )


def _stage_count(stage: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value("opencg_stage_latency_seconds_count", {"stage": stage})
        or 0.0
    )


def test_retrieve_continues_incoming_trace_with_correlation_id_on_every_span():
    client, _ = _client()
    resp = client.post("/retrieve", json=_body("c-trace"), headers={"traceparent": TRACEPARENT})
    assert resp.status_code == 200
    spans = [s for s in _EXPORTER.get_finished_spans() if s.name.startswith("pipeline.")]
    assert {s.name for s in spans} >= {
        "pipeline.retrieve",
        "pipeline.identity",
        "pipeline.hybrid_retrieval",
        "pipeline.assemble",
    }
    assert all(format(s.context.trace_id, "032x") == TRACE_ID for s in spans)
    assert all(s.attributes.get("correlation_id") == "c-trace" for s in spans)


def test_retrieve_without_traceparent_starts_new_trace():
    client, _ = _client()
    assert client.post("/retrieve", json=_body()).status_code == 200
    spans = _EXPORTER.get_finished_spans()
    retrieve = next(s for s in spans if s.name == "pipeline.retrieve")
    in_trace = [s for s in spans if s.context.trace_id == retrieve.context.trace_id]
    roots = [s for s in in_trace if s.parent is None]
    assert len(roots) == 1
    assert format(retrieve.context.trace_id, "032x") != TRACE_ID


def test_framework_spans_inherit_correlation_id_from_header():
    client, _ = _client()
    resp = client.post(
        "/retrieve",
        json=_body("c-hdr"),
        headers={"traceparent": TRACEPARENT, "x-correlation-id": "c-hdr"},
    )
    assert resp.status_code == 200
    spans = [
        s for s in _EXPORTER.get_finished_spans() if format(s.context.trace_id, "032x") == TRACE_ID
    ]
    assert spans
    assert all(s.attributes.get("correlation_id") == "c-hdr" for s in spans), [
        (s.name, s.attributes.get("correlation_id")) for s in spans
    ]


def test_retrieve_usage_envelope_and_audit_carry_cost():
    client, audit = _client()
    usage = client.post("/retrieve", json=_body()).json()["usage"]
    assert usage["by_provider"] == [
        {
            "provider": "ollama",
            "model": "nomic-embed-text",
            "tokens_in": 500,
            "tokens_out": 0,
            "cost_usd": pytest.approx(0.001),
        }
    ]
    assert usage["estimated_cost_usd"] == pytest.approx(0.001)
    assert usage["cost_complete"] is True
    assert sum(p["tokens_in"] for p in usage["by_provider"]) == usage["total_tokens_in"]
    row = audit.rows[-1]
    assert row["estimated_cost_usd"] == pytest.approx(0.001)
    assert row["usage_by_provider"][0]["provider"] == "ollama"


def test_retrieve_with_unpriced_provider_flags_incomplete_cost():
    client, _ = _client(embeddings=_Embeddings(provider="my-embedder", model="x"))
    usage = client.post("/retrieve", json=_body()).json()["usage"]
    assert usage["by_provider"][0]["provider"] == "my-embedder"
    assert usage["by_provider"][0]["cost_usd"] is None
    assert usage["cost_complete"] is False
    stage = next(s for s in usage["by_stage"] if s["stage"] == "hybrid_retrieval")
    assert stage["provider"] == "my-embedder"


def test_retrieve_times_every_stage_and_counts_ok():
    client, _ = _client()
    before = {s: _stage_count(s) for s in ("identity", "hybrid_retrieval", "assemble")}
    ok_before = _requests("ok")
    client.post("/retrieve", json=_body())
    assert all(_stage_count(s) == before[s] + 1 for s in before)
    assert _requests("ok") == ok_before + 1


def test_retrieve_error_and_rejected_outcomes():
    client, _ = _client(audit=_Audit(fail=True))
    err_before, rej_before = _requests("error"), _requests("rejected")
    assert client.post("/retrieve", json=_body()).status_code == 500
    assert _requests("error") == err_before + 1
    assert client.post("/retrieve", json={"query": "missing fields"}).status_code == 422
    assert _requests("rejected") == rej_before + 1


@pytest.mark.parametrize("top_k", [0, -1, 201, 10_000])
def test_retrieve_rejects_top_k_outside_1_to_200(top_k):
    client, _ = _client()
    assert client.post("/retrieve", json={**_body(), "top_k": top_k}).status_code == 422


def test_retrieve_accepts_top_k_of_200():
    client, _ = _client()
    assert client.post("/retrieve", json={**_body(), "top_k": 200}).status_code == 200


# --- model-call spans and provider errors ------------------------------------------


@pytest.mark.asyncio
@respx.mock
async def test_embed_opens_model_span_with_cost_under_the_caller():
    respx.post("http://ollama:11434/api/embed").mock(
        return_value=Response(200, json={"embeddings": [[0.1]]})
    )
    client = OllamaEmbeddings(
        base_url="http://ollama:11434", model="nomic-embed-text", provider="ollama"
    )
    tracer = _PROVIDER.get_tracer("t")
    try:
        with tracer.start_as_current_span("pipeline.hybrid_retrieval") as parent:
            parent.set_attribute("correlation_id", "c-model")
            result = await client.embed("x" * 4000)
    finally:
        await client.close()
    assert result.cost_usd == pytest.approx(0.002)
    span = next(s for s in _EXPORTER.get_finished_spans() if s.name == "model.embed")
    assert span.parent.span_id == parent.get_span_context().span_id
    for key in ("provider", "model", "tokens_in", "tokens_out", "latency_ms", "cost_usd"):
        assert key in span.attributes
    assert span.attributes["correlation_id"] == "c-model"


@pytest.mark.asyncio
@respx.mock
async def test_chat_http_error_counts_provider_error():
    respx.post("https://ollama.com/api/chat").mock(return_value=Response(503))
    labels = {"provider": "ollama-cloud", "error_code": "503"}
    before = metrics.REGISTRY.get_sample_value("opencg_provider_errors_total", labels) or 0.0
    chat = OllamaChat(base_url="https://ollama.com", model="gemma3:4b", provider="ollama-cloud")
    try:
        with pytest.raises(httpx.HTTPStatusError):
            await chat.chat(system=None, user="hi")
    finally:
        await chat.close()
    assert metrics.REGISTRY.get_sample_value("opencg_provider_errors_total", labels) == before + 1


@pytest.mark.asyncio
@respx.mock
async def test_chat_timeout_counts_provider_error():
    respx.post("https://ollama.com/api/chat").mock(side_effect=httpx.ReadTimeout("slow"))
    labels = {"provider": "ollama-cloud", "error_code": "timeout"}
    before = metrics.REGISTRY.get_sample_value("opencg_provider_errors_total", labels) or 0.0
    chat = OllamaChat(base_url="https://ollama.com", model="gemma3:4b", provider="ollama-cloud")
    try:
        with pytest.raises(httpx.ReadTimeout):
            await chat.chat(system=None, user="hi")
    finally:
        await chat.close()
    assert metrics.REGISTRY.get_sample_value("opencg_provider_errors_total", labels) == before + 1


def test_no_hard_coded_provider_labels():
    """Provider labels come from configuration, never a literal at the call site."""
    import pathlib
    import re

    roots = [
        pathlib.Path(app_module.__file__).parent,
        pathlib.Path(app_module.__file__).parents[3] / "ingestion" / "src",
    ]
    offenders = []
    for root in roots:
        for path in root.rglob("*.py"):
            if path.name == "providers.py":
                continue  # Ollama and rerank adapter defaults; the registry always passes one
            text = path.read_text()
            for match in re.finditer(
                r'provider\s*=\s*"(ollama|ollama-cloud|llama-cpp|openai|vllm)"', text
            ):
                offenders.append(f"{path}:{match.group(0)}")
    assert offenders == []


# ----- Structured logs (add-log-aggregation) ---------------------------------


@pytest.fixture
def log_lines():
    """The pipeline's JSON log lines, captured in a buffer."""
    import io
    import json

    from opencg_shared.logs import configure_logging

    buf = io.StringIO()
    configure_logging("opencg-pipeline", stream=buf)

    def read() -> list[dict[str, Any]]:
        return [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]

    yield read
    configure_logging("opencg-pipeline")


def _request_line(lines: list[dict[str, Any]]) -> dict[str, Any]:
    (line,) = [entry for entry in lines if entry["message"] == "request"]
    return line


def test_request_line_carries_the_callers_trace(log_lines):
    client, _ = _client()
    resp = client.post(
        "/retrieve",
        json=_body("c-trace"),
        headers={"traceparent": TRACEPARENT, "x-correlation-id": "c-trace"},
    )
    assert resp.status_code == 200
    line = _request_line(log_lines())
    assert line["service"] == "opencg-pipeline"
    assert line["trace_id"] == TRACE_ID
    assert line["correlation_id"] == "c-trace"
    assert line["route"] == "/retrieve"
    assert line["status"] == 200
    retrieve = next(s for s in _EXPORTER.get_finished_spans() if s.name == "pipeline.retrieve")
    assert format(retrieve.context.trace_id, "032x") == TRACE_ID
    # The query never reaches a log line.
    assert all("amber protocol" not in json_line for json_line in map(str, log_lines()))


def test_request_line_without_traceparent_carries_the_new_trace(log_lines):
    client, _ = _client()
    assert client.post("/retrieve", json=_body("c-3")).status_code == 200
    line = _request_line(log_lines())
    retrieve = next(s for s in _EXPORTER.get_finished_spans() if s.name == "pipeline.retrieve")
    assert line["trace_id"] == format(retrieve.context.trace_id, "032x")
    assert line["trace_id"] != TRACE_ID
    # Without a header the request line has no correlation ID (the body's is on spans).
    assert "correlation_id" not in line


def test_line_inside_entitle_carries_its_span_and_correlation_id(log_lines):
    from authfakes import FakeOpa
    from opencg_pipeline.storage.catalog import CatalogHit

    class _OneHit(_Catalog):
        async def lexical_search(self, **_kwargs):
            hit = CatalogHit(
                entity_id="e1",
                source="git",
                source_uri="git://e1",
                title="e1",
                text="x" * 40,
                score=1.0,
                classification="internal",
            )
            return [hit]

    client, _ = _client()
    app_module.app.state.catalog = _OneHit()
    install(app_module.app, opa=FakeOpa(entitle_unavailable=True))
    resp = client.post("/retrieve", json=_body("c-2"))
    assert resp.status_code == 503
    (warning,) = [
        line for line in log_lines() if line["message"].startswith("entitlement unavailable")
    ]
    entitle_span = next(s for s in _EXPORTER.get_finished_spans() if s.name == "pipeline.entitle")
    assert warning["level"] == "warning"
    assert warning["trace_id"] == format(entitle_span.context.trace_id, "032x")
    assert warning["span_id"] == format(entitle_span.context.span_id, "016x")
    assert warning["correlation_id"] == "c-2"
    assert _request_line(log_lines())["status"] == 503
