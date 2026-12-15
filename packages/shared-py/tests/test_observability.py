"""Pricing, provider labels, metrics, usage summaries and span helpers."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from opencg_shared import metrics, pricing
from opencg_shared.config import PriceEntry, load_config
from opencg_shared.otel import extract_context, resolve_endpoint, stage_span
from opencg_shared.types import StageUsage, summarise_by_provider
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import ValidationError

REPO_ROOT = Path(__file__).resolve().parents[3]


def _entry(provider: str, model: str, i: float, o: float) -> PriceEntry:
    return PriceEntry(
        provider=provider,
        model=model,
        input_usd_per_1k=i,
        output_usd_per_1k=o,
        source="test",
        as_of=date(2026, 11, 12),
    )


@pytest.fixture(autouse=True)
def _price_table():
    pricing.configure(
        [
            _entry("ollama", "nomic-embed-text", 0, 0),
            _entry("anthropic", "claude-haiku", 0.001, 0.005),
        ]
    )
    yield
    pricing.reset()


def _sample(name: str, labels: dict[str, str]) -> float:
    value = metrics.REGISTRY.get_sample_value(name, labels)
    return value or 0.0


# --- pricing ----------------------------------------------------------------


def test_priced_call_cost():
    assert pricing.cost_usd("anthropic", "claude-haiku", 500, 100) == pytest.approx(0.001)


def test_zero_priced_is_zero_not_unpriced():
    assert pricing.cost_usd("ollama", "nomic-embed-text", 1000, 0) == 0.0


def test_unpriced_is_none_and_warns_once(caplog):
    with caplog.at_level("WARNING"):
        assert pricing.cost_usd("ollama-cloud", "gemma3:4b", 10, 10) is None
        assert pricing.cost_usd("ollama-cloud", "gemma3:4b", 10, 10) is None
    warnings = [r for r in caplog.records if "gemma3:4b" in r.getMessage()]
    assert len(warnings) == 1


def test_cost_rounds_to_six_places():
    pricing.configure([_entry("p", "m", 0.0000001, 0)])
    assert pricing.cost_usd("p", "m", 1, 0) == 0.0


@pytest.mark.parametrize("missing", ["source", "as_of"])
def test_price_entry_requires_provenance(missing):
    data = {
        "provider": "p",
        "model": "m",
        "input_usd_per_1k": 0,
        "output_usd_per_1k": 0,
        "source": "x",
        "as_of": "2026-11-12",
    }
    del data[missing]
    with pytest.raises(ValidationError):
        PriceEntry.model_validate(data)


def test_checked_in_price_table_loads():
    cfg = load_config(REPO_ROOT / "opencg.yaml")
    keys = {(e.provider, e.model) for e in cfg.observability.pricing}
    assert ("ollama", "nomic-embed-text") in keys
    assert all(e.source and e.as_of for e in cfg.observability.pricing)
    assert any(p == "ollama-cloud" for p, _ in keys)


# --- provider labels ----------------------------------------------------------


def test_default_config_labels_cloud_chat_apart(monkeypatch):
    monkeypatch.delenv("OPENCG__PROVIDERS__CHAT__PROVIDER", raising=False)
    cfg = load_config(REPO_ROOT / "opencg.yaml")
    assert cfg.providers.chat.provider == "ollama-cloud"
    assert cfg.embeddings_endpoint().provider == "ollama"


def test_legacy_ollama_label_on_cloud_url_resolves(tmp_path):
    f = tmp_path / "opencg.yaml"
    f.write_text(
        "providers:\n  chat:\n    provider: ollama\n    base_url: https://ollama.com\n"
        "    model: gemma3:4b\n"
    )
    assert load_config(f).providers.chat.provider == "ollama-cloud"


def test_local_ollama_label_unchanged(tmp_path):
    f = tmp_path / "opencg.yaml"
    f.write_text(
        "providers:\n  chat:\n    provider: ollama\n    base_url: http://ollama:11434\n"
        "    model: gemma3:4b\n"
    )
    assert load_config(f).providers.chat.provider == "ollama"


def test_custom_embeddings_label(tmp_path):
    f = tmp_path / "opencg.yaml"
    f.write_text(
        "ollama:\n  base_url: http://ollama:11434\n  embedding_model: e\n"
        "providers:\n  embeddings:\n    provider: my-embedder\n"
        "    base_url: http://ollama:11434\n    model: e\n"
    )
    assert load_config(f).embeddings_endpoint().provider == "my-embedder"


# --- metrics ------------------------------------------------------------------


def test_record_stage_tokens_pairs_cost():
    labels = {"provider": "anthropic", "model": "claude-haiku", "tenant": "t-cost"}
    before = _sample("opencg_cost_usd_total", labels)
    cost = metrics.record_stage_tokens(
        stage="s",
        tenant="t-cost",
        tokens_in=500,
        tokens_out=100,
        model="claude-haiku",
        provider="anthropic",
    )
    assert cost == pytest.approx(0.001)
    assert _sample("opencg_cost_usd_total", labels) - before == pytest.approx(0.001)


def test_unpriced_tokens_counted_separately():
    unpriced = {"provider": "ollama-cloud", "model": "unpriced-model"}
    before = _sample("opencg_cost_unpriced_tokens_total", unpriced)
    cost = metrics.record_stage_tokens(
        stage="s",
        tenant="t-unpriced",
        tokens_in=7,
        tokens_out=3,
        model="unpriced-model",
        provider="ollama-cloud",
    )
    assert cost is None
    assert _sample("opencg_cost_unpriced_tokens_total", unpriced) - before == 10
    assert (
        _sample(
            "opencg_cost_usd_total",
            {"provider": "ollama-cloud", "model": "unpriced-model", "tenant": "t-unpriced"},
        )
        == 0
    )


def test_ingestion_run_and_audit_helpers():
    metrics.record_ingestion_run(
        connector="git-test", status="succeeded", documents=2, chunks=5, duration_seconds=1.5
    )
    metrics.record_audit_write("retrieval-test", "ok")
    metrics.record_provider_error("ollama-test", 503)
    assert _sample("opencg_ingestion_runs_total", {"connector": "git-test", "status": "succeeded"})
    assert _sample("opencg_ingestion_chunks_total", {"connector": "git-test"}) >= 5
    assert _sample("opencg_audit_writes_total", {"log": "retrieval-test", "outcome": "ok"})
    assert _sample("opencg_provider_errors_total", {"provider": "ollama-test", "error_code": "503"})


def test_run_record_errors_are_counted_by_operation():
    before = _sample("opencg_ingestion_run_record_errors_total", {"op": "prune"}) or 0
    metrics.record_run_record_error("prune")
    assert _sample("opencg_ingestion_run_record_errors_total", {"op": "prune"}) == before + 1


def test_record_coverage_counts_by_tenant_and_level():
    labels = {"tenant": "coverage-test", "level": "partial"}
    before = _sample("opencg_retrieval_coverage_total", labels)
    metrics.record_coverage("coverage-test", "partial")
    assert _sample("opencg_retrieval_coverage_total", labels) == before + 1
    assert b"opencg_retrieval_coverage_total" in metrics.render_latest()


def test_record_structured_routing_counts_by_tenant_and_outcome():
    labels = {"tenant": "routing-test", "outcome": "no_credential"}
    before = _sample("opencg_structured_routing_total", labels)
    metrics.record_structured_routing("routing-test", "no_credential")
    assert _sample("opencg_structured_routing_total", labels) == before + 1
    assert b"opencg_structured_routing_total" in metrics.render_latest()


def test_ingestion_tombstoned_counter_counts_swept_entities():
    labels = {"connector": "git-tombstone-test"}
    before = _sample("opencg_ingestion_tombstoned_total", labels)
    metrics.record_ingestion_run(connector="git-tombstone-test", status="succeeded", tombstoned=7)
    metrics.record_ingestion_run(connector="git-tombstone-test", status="succeeded", tombstoned=0)
    assert _sample("opencg_ingestion_tombstoned_total", labels) == before + 7


def test_record_superseded_counts_by_action_and_skips_zero():
    labels = {"tenant": "sup-test", "action": "excluded"}
    before = _sample("opencg_retrieval_superseded_total", labels)
    metrics.record_superseded("sup-test", "excluded", 2)
    metrics.record_superseded("sup-test", "demoted", 0)
    assert _sample("opencg_retrieval_superseded_total", labels) == before + 2
    assert (
        metrics.REGISTRY.get_sample_value(
            "opencg_retrieval_superseded_total", {"tenant": "sup-test", "action": "demoted"}
        )
        is None
    )


def test_multiprocess_counters_survive_the_writing_process(tmp_path, monkeypatch):
    """A counter bumped by a short-lived process shows up in the server's scrape."""
    env = {**os.environ, "PROMETHEUS_MULTIPROC_DIR": str(tmp_path)}
    code = (
        "from opencg_shared.metrics import record_ingestion_run;"
        "record_ingestion_run(connector='git', status='succeeded', documents=1, chunks=3)"
    )
    subprocess.run([sys.executable, "-c", code], env=env, check=True)
    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", str(tmp_path))
    body = metrics.render_latest().decode()
    assert 'opencg_ingestion_runs_total{connector="git",status="succeeded"} 1.0' in body
    assert 'opencg_ingestion_chunks_total{connector="git"} 3.0' in body


# --- usage summary ------------------------------------------------------------


def test_summarise_by_provider_sums_and_flags_unpriced():
    stages = [
        StageUsage(stage="identity"),
        StageUsage(stage="a", provider="ollama", model="e", tokens_in=5, cost_usd=0.0),
        StageUsage(stage="b", provider="ollama", model="e", tokens_in=3, cost_usd=0.0),
        StageUsage(
            stage="c", provider="cloud", model="c", tokens_in=2, tokens_out=4, cost_usd=0.01
        ),
        StageUsage(stage="d", provider="cloud", model="x", tokens_in=1, cost_usd=None),
    ]
    by_provider, total, complete = summarise_by_provider(stages)
    assert [(p.provider, p.model, p.tokens_in) for p in by_provider] == [
        ("ollama", "e", 8),
        ("cloud", "c", 2),
        ("cloud", "x", 1),
    ]
    assert by_provider[2].cost_usd is None
    assert total == pytest.approx(0.01)
    assert complete is False
    assert sum(p.tokens_in for p in by_provider) == 11


def test_summarise_all_priced_is_complete():
    _, total, complete = summarise_by_provider(
        [StageUsage(stage="a", provider="p", model="m", tokens_in=1, cost_usd=0.002)]
    )
    assert complete is True
    assert total == pytest.approx(0.002)


# --- tracing helpers ------------------------------------------------------------


def test_stage_span_continues_incoming_trace_and_sets_correlation_id():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("test")
    trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    ctx = extract_context({"traceparent": f"00-{trace_id}-00f067aa0ba902b7-01"})
    with stage_span(tracer, "pipeline.retrieve", "c-1", context=ctx):
        with stage_span(tracer, "pipeline.identity", "c-1"):
            pass
    spans = exporter.get_finished_spans()
    assert {s.name for s in spans} == {"pipeline.retrieve", "pipeline.identity"}
    assert all(format(s.context.trace_id, "032x") == trace_id for s in spans)
    assert all(s.attributes["correlation_id"] == "c-1" for s in spans)


def test_endpoint_falls_back_to_config(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert resolve_endpoint("http://collector:4318") == "http://collector:4318"
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "none")
    assert resolve_endpoint("http://collector:4318") == "none"


def span_text(span) -> str:
    """Serialise every user-visible text field of a ReadableSpan for leak assertions."""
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


def test_sanitising_exporter_strips_urls_errors_and_preserves_fields():
    import inspect

    from opencg_shared.otel import SanitisingSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import ReadableSpan
    from opentelemetry.trace import Link, SpanKind, Status, StatusCode

    marker = "LEAK_MARKER_UNIT_9481"
    raw_exporter = InMemorySpanExporter()
    sanitised_exporter = InMemorySpanExporter()
    provider = TracerProvider(resource=Resource.create({"service.name": "unit-svc"}))
    provider.add_span_processor(SimpleSpanProcessor(raw_exporter))
    provider.add_span_processor(SimpleSpanProcessor(SanitisingSpanExporter(sanitised_exporter)))
    tracer = provider.get_tracer("unit-tracer")

    with tracer.start_as_current_span("parent") as parent_span:
        link = Link(
            parent_span.get_span_context(),
            attributes={
                "url.path": f"/entities/{marker}",
                "http.target": f"/x?q={marker}",
                "exception.stacktrace": f"trace {marker}",
                "kept_link": "yes",
            },
        )
        with tracer.start_as_current_span(
            "GET /graph/concepts", kind=SpanKind.SERVER, links=[link]
        ) as span:
            span.set_attribute("http.route", "/graph/concepts")
            span.set_attribute("http.response.status_code", 500)
            span.set_attribute("correlation_id", "c-san")
            span.set_attribute("error.type", "ValueError")
            span.set_attribute("url.query", f"search={marker}")
            span.set_attribute("url.full", f"http://pipeline:8000/graph/concepts?search={marker}")
            span.set_attribute("url.path", f"/entities/{marker}")
            span.set_attribute("http.url", f"http://pipeline:8000/entities/{marker}")
            span.set_attribute("http.target", f"/entities/{marker}?q={marker}")
            span.set_attribute("exception.message", f"attr {marker}")
            span.set_attribute("exception.stacktrace", f"attr-tb {marker}")
            span.record_exception(ValueError(f"boom {marker}"), attributes={"extra": marker})
            span.add_event(
                "custom",
                attributes={
                    "url.query": f"q={marker}",
                    "exception.message": f"ev {marker}",
                    "kept": "ok",
                },
            )
            span.set_status(Status(StatusCode.ERROR, f"status failed: {marker}"))

    raw = next(s for s in raw_exporter.get_finished_spans() if s.name == "GET /graph/concepts")
    san = next(
        s for s in sanitised_exporter.get_finished_spans() if s.name == "GET /graph/concepts"
    )

    assert marker in span_text(raw)
    assert marker not in span_text(san)

    assert dict(san.attributes) == {
        "http.route": "/graph/concepts",
        "http.response.status_code": 500,
        "correlation_id": "c-san",
        "error.type": "ValueError",
    }
    assert san.status.status_code == StatusCode.ERROR
    assert san.status.description is None

    exc_event = next(e for e in san.events if e.name == "exception")
    assert set(exc_event.attributes.keys()) <= {"exception.type", "exception.escaped"}
    assert exc_event.attributes["exception.type"] == "ValueError"

    custom_event = next(e for e in san.events if e.name == "custom")
    assert dict(custom_event.attributes) == {"kept": "ok"}

    assert len(san.links) == 1
    assert san.links[0].context == raw.links[0].context
    assert dict(san.links[0].attributes) == {"kept_link": "yes"}

    # Every other ReadableSpan field is copied unchanged.
    assert san.name == raw.name
    assert san.context == raw.context
    assert san.parent == raw.parent
    assert san.resource == raw.resource
    assert san.kind == raw.kind
    assert san.start_time == raw.start_time
    assert san.end_time == raw.end_time
    assert san.instrumentation_scope == raw.instrumentation_scope
    assert [e.timestamp for e in san.events] == [e.timestamp for e in raw.events]
    assert [e.name for e in san.events] == [e.name for e in raw.events]

    # Guard against an OTel SDK upgrade adding a constructor field silently dropped by sanitise_span.
    expected_params = {
        "name",
        "context",
        "parent",
        "resource",
        "attributes",
        "events",
        "links",
        "kind",
        "status",
        "start_time",
        "end_time",
        "instrumentation_scope",
    }
    actual_params = set(inspect.signature(ReadableSpan.__init__).parameters) - {
        "self",
        "instrumentation_info",
    }
    assert actual_params == expected_params


def test_sanitising_exporter_delegates_shutdown_and_force_flush():
    from opencg_shared.otel import SanitisingSpanExporter
    from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

    class _Inner(SpanExporter):
        def __init__(self) -> None:
            self.shutdown_called = False
            self.flush_timeout: int | None = None

        def export(self, spans):
            return SpanExportResult.SUCCESS

        def shutdown(self) -> None:
            self.shutdown_called = True

        def force_flush(self, timeout_millis: int = 30000) -> bool:
            self.flush_timeout = timeout_millis
            return True

    inner = _Inner()
    wrapper = SanitisingSpanExporter(inner)
    assert wrapper.force_flush(1234) is True
    assert inner.flush_timeout == 1234
    wrapper.shutdown()
    assert inner.shutdown_called is True


def test_setup_otel_wraps_otlp_exporter_in_sanitiser(monkeypatch):
    from opencg_shared import otel
    from opencg_shared.otel import SanitisingSpanExporter, setup_otel
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    captured: list[TracerProvider] = []
    monkeypatch.setattr(otel.trace, "set_tracer_provider", captured.append)
    monkeypatch.setattr(otel.trace, "get_tracer_provider", lambda: otel.trace.ProxyTracerProvider())
    monkeypatch.setattr(otel, "_SETUP_DONE", [])

    setup_otel("test-svc", config_endpoint="http://127.0.0.1:4318")
    assert len(captured) == 1
    provider = captured[0]
    try:
        processors = provider._active_span_processor._span_processors
        batch = [p for p in processors if isinstance(p, BatchSpanProcessor)]
        assert len(batch) == 1
        assert isinstance(batch[0].span_exporter, SanitisingSpanExporter)
        assert isinstance(batch[0].span_exporter.inner, OTLPSpanExporter)
    finally:
        provider.shutdown()


def test_policy_unavailable_counter_records_service_and_action():
    before = _sample(
        "opencg_policy_unavailable_total", {"service": "pipeline", "action": "retrieve"}
    )
    metrics.record_policy_unavailable("pipeline", "retrieve")
    assert (
        _sample("opencg_policy_unavailable_total", {"service": "pipeline", "action": "retrieve"})
        == before + 1.0
    )
    assert metrics.POLICY_UNAVAILABLE._labelnames == ("service", "action")


def test_connector_counters(tmp_path, monkeypatch):
    metrics.record_ingestion_run(connector="fixture-m", status="succeeded", tombstoned=3)
    metrics.record_ingestion_skip(connector="fixture-m", reason="fetch_error")
    metrics.record_ingestion_skip(connector="fixture-m", reason="unsupported", count=2)
    metrics.record_ingestion_retry(connector="fixture-m")
    assert _sample("opencg_ingestion_tombstoned_total", {"connector": "fixture-m"}) == 3
    assert (
        _sample(
            "opencg_ingestion_skipped_total", {"connector": "fixture-m", "reason": "unsupported"}
        )
        == 2
    )
    assert _sample("opencg_ingestion_retries_total", {"connector": "fixture-m"}) == 1

    env = {**os.environ, "PROMETHEUS_MULTIPROC_DIR": str(tmp_path)}
    code = (
        "from opencg_shared import metrics as m;"
        "m.record_ingestion_skip(connector='git', reason='outside_prefix');"
        "m.record_ingestion_retry(connector='git');"
        "m.record_ingestion_run(connector='git', status='succeeded', tombstoned=2)"
    )
    subprocess.run([sys.executable, "-c", code], env=env, check=True)
    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", str(tmp_path))
    body = metrics.render_latest().decode()
    assert 'opencg_ingestion_skipped_total{connector="git",reason="outside_prefix"} 1.0' in body
    assert 'opencg_ingestion_retries_total{connector="git"} 1.0' in body
    assert 'opencg_ingestion_tombstoned_total{connector="git"} 2.0' in body


def test_document_link_counters():
    """add-document-links D4: one import outcome, plus the links it added and removed."""
    before_ok = _sample("opencg_document_link_writes_total", {"outcome": "ok"}) or 0
    before_added = _sample("opencg_document_links_changed_total", {"change": "added"}) or 0
    metrics.record_document_link_write("ok", added=3, removed=1)
    metrics.record_document_link_write("stale")
    assert _sample("opencg_document_link_writes_total", {"outcome": "ok"}) == before_ok + 1
    assert _sample("opencg_document_link_writes_total", {"outcome": "stale"}) >= 1
    assert _sample("opencg_document_links_changed_total", {"change": "added"}) == before_added + 3
    assert _sample("opencg_document_links_changed_total", {"change": "removed"}) >= 1


def test_record_intent_classification_only_labels_a_configured_intent():
    def count(intent: str) -> float:
        return _sample(
            "opencg_intent_classifications_total",
            {"tenant": "intent-test", "intent": intent, "outcome": "classified"},
        )

    lookup, none, billing = count("lookup"), count("none"), count("billing")
    metrics.record_intent_classification("intent-test", "lookup", "classified")
    metrics.record_intent_classification("intent-test", "billing", "classified")
    metrics.record_intent_classification("intent-test", None, "classified")
    assert count("lookup") == lookup + 1
    assert count("none") == none + 2
    assert count("billing") == billing
