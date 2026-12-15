"""Trace redaction tests for the ingestion service."""

from __future__ import annotations

import pytest
from conftest import MemoryRunStore
from fastapi.testclient import TestClient
from opencg_ingestion import server as srv
from opencg_shared import openCGConfig
from opencg_shared.otel import CorrelationIdSpanProcessor, SanitisingSpanExporter, stage_span
from opencg_shared.testing import install
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, StatusCode

# One global SDK provider per process: OTel allows setting it once, so attach
# our sanitised exporter to an existing SDK provider if another test module
# already installed one in the same pytest session.
_EXPORTER = InMemorySpanExporter()
_existing_provider = trace.get_tracer_provider()
if isinstance(_existing_provider, TracerProvider):
    _PROVIDER = _existing_provider
else:
    _PROVIDER = TracerProvider()
    _PROVIDER.add_span_processor(CorrelationIdSpanProcessor())  # as setup_otel does
    trace.set_tracer_provider(_PROVIDER)
_PROVIDER.add_span_processor(SimpleSpanProcessor(SanitisingSpanExporter(_EXPORTER)))


@pytest.fixture(autouse=True)
def _clear_spans():
    _EXPORTER.clear()
    yield


def _span_text(span) -> str:
    parts = [span.name]
    if span.attributes:
        parts.extend(f"{k}={v}" for k, v in span.attributes.items())
    for event in span.events:
        parts.append(event.name)
        if event.attributes:
            parts.extend(f"{k}={v}" for k, v in event.attributes.items())
    for link in span.links:
        if link.attributes:
            parts.extend(f"{k}={v}" for k, v in link.attributes.items())
    if span.status and span.status.description:
        parts.append(span.status.description)
    return "\n".join(parts)


def _client(*, runs=None) -> TestClient:
    app = srv.app
    app.state.cfg = openCGConfig.model_validate(
        {"ingestion": {"git": {"allowed_hosts": ["example.com"]}}}
    )
    app.state.runs = runs if runs is not None else MemoryRunStore()
    install(app)
    return TestClient(app, raise_server_exceptions=False)


def test_ingestion_query_string_stays_out_of_spans():
    marker = "LEAK_INGESTION_QUERY_8241"
    client = _client()
    resp = client.get(f"/connectors?q={marker}")
    assert resp.status_code == 200
    spans = _EXPORTER.get_finished_spans()
    assert spans
    assert all(marker not in _span_text(s) for s in spans)
    req_span = next(s for s in spans if s.kind == SpanKind.SERVER)
    assert req_span.attributes.get("http.route") == "/connectors"


def test_ingestion_route_failure_message_stays_out_of_spans():
    marker = "LEAK_INGESTION_ROUTE_ERR_3190"

    class _FailingRuns:
        async def list_recent(self, tenant=None):
            raise RuntimeError(f"runs store failed: {marker}")

    client = _client(runs=_FailingRuns())
    resp = client.get("/runs/recent")
    assert resp.status_code == 500
    spans = _EXPORTER.get_finished_spans()
    assert spans
    assert all(marker not in _span_text(s) for s in spans)
    req_span = next(s for s in spans if s.kind == SpanKind.SERVER)
    assert req_span.attributes.get("http.route") == "/runs/recent"
    assert req_span.attributes.get("error.type") == "RuntimeError"


def test_ingestion_escaping_stage_exception_strips_message():
    marker = "LEAK_INGESTION_STAGE_ERR_5507"
    tracer = _PROVIDER.get_tracer("opencg-ingestion")
    with pytest.raises(RuntimeError):
        with stage_span(tracer, "ingestion.run", "c-ing"):
            raise RuntimeError(f"clone failed: {marker}")

    spans = _EXPORTER.get_finished_spans()
    span = next(s for s in spans if s.name == "ingestion.run")
    assert span.status.status_code == StatusCode.ERROR
    assert span.status.description is None
    exc_event = next(e for e in span.events if e.name == "exception")
    assert exc_event.attributes.get("exception.type") == "RuntimeError"
    assert "exception.message" not in exc_event.attributes
    assert "exception.stacktrace" not in exc_event.attributes
    assert all(marker not in _span_text(s) for s in spans)
