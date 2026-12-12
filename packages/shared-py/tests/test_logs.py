"""Structured JSON logs: redaction, line shape, context, export and request lines."""

from __future__ import annotations

import io
import json
import logging
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from opencg_shared import otel
from opencg_shared.logs import (
    REDACTED,
    OtlpLogHandler,
    configure_logging,
    correlation_scope,
    has_log_export,
    redact_fields,
    redact_text,
    request_log_middleware,
)
from opencg_shared.otel import extract_context, setup_otel, stage_span
from opentelemetry import trace
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

REPO_ROOT = Path(__file__).resolve().parents[3]
CASES = json.loads((REPO_ROOT / "packages/shared/log-redaction-cases.json").read_text())

# One global SDK provider, as setup_otel installs in the services. It also turns
# on FastAPI's native request span, which the services run with.
if not isinstance(trace.get_tracer_provider(), TracerProvider):
    _global = TracerProvider()
    _global.add_span_processor(otel.CorrelationIdSpanProcessor())
    trace.set_tracer_provider(_global)
SPANS = InMemorySpanExporter()
_PROVIDER = trace.get_tracer_provider()
_PROVIDER.add_span_processor(SimpleSpanProcessor(SPANS))
TRACER = _PROVIDER.get_tracer("test")

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
PARENT_SPAN_ID = "00f067aa0ba902b7"
TRACEPARENT = f"00-{TRACE_ID}-{PARENT_SPAN_ID}-01"


@pytest.fixture
def stream():
    """configure_logging into a buffer; restore the root logger afterwards."""
    root = logging.getLogger()
    saved_handlers, saved_level = list(root.handlers), root.level
    access = logging.getLogger("uvicorn.access")
    buf = io.StringIO()
    configure_logging("opencg-test", stream=buf)
    yield buf
    root.handlers[:] = saved_handlers
    root.setLevel(saved_level)
    access.disabled = False
    access.propagate = True


def _lines(buf: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]


# ----- Redaction fixture (shared with the TypeScript tests) ------------------


@pytest.mark.parametrize("case", CASES["text"], ids=[c["name"] for c in CASES["text"]])
def test_text_redaction_cases(case):
    assert redact_text(case["input"]) == case["expected"]


@pytest.mark.parametrize("case", CASES["fields"], ids=[c["name"] for c in CASES["fields"]])
def test_field_redaction_cases(case):
    assert redact_fields(case["input"]) == case["expected"]


# ----- Line shape -------------------------------------------------------------


def test_line_is_json_with_required_fields(stream):
    logging.getLogger("opencg_test.x").warning("disk at %d%%", 91)
    (line,) = _lines(stream)
    assert line["level"] == "warning"
    assert line["service"] == "opencg-test"
    assert line["message"] == "disk at 91%"
    assert line["logger"] == "opencg_test.x"
    assert line["time"].endswith("Z") and "T" in line["time"]
    # No context: the keys are absent, not null.
    for key in ("trace_id", "span_id", "correlation_id"):
        assert key not in line


def test_reserved_fields_cannot_be_overwritten(stream):
    with TRACER.start_as_current_span("s") as span:
        logging.getLogger("t").info(
            "x",
            extra={"fields": {"service": "evil", "trace_id": "f" * 32, "level": "debug", "n": 1}},
        )
    (line,) = _lines(stream)
    assert line["service"] == "opencg-test"
    assert line["level"] == "info"
    assert line["trace_id"] == format(span.get_span_context().trace_id, "032x")
    assert line["n"] == 1


def test_message_fields_and_traceback_are_redacted(stream):
    try:
        raise RuntimeError("upstream said: Authorization: Bearer abc.def.ghi")
    except RuntimeError:
        logging.getLogger("t").exception(
            "call to https://user:fake-pw@git.example.com/r.git failed",
            extra={"fields": {"query": "amber-context protocol", "repo": "x"}},
        )
    (line,) = _lines(stream)
    text = json.dumps(line)
    assert "fake-pw" not in text
    assert "abc.def.ghi" not in text
    assert "amber-context" not in text
    assert line["query"] == REDACTED
    assert "RuntimeError" in line["exception"]
    assert "Bearer [REDACTED]" in line["exception"]


def test_default_stream_is_stderr_not_stdout(capsys):
    root = logging.getLogger()
    saved = list(root.handlers), root.level
    try:
        configure_logging("opencg-test")
        logging.getLogger("t").warning("hello")
        out, err = capsys.readouterr()
    finally:
        root.handlers[:] = saved[0]
        root.setLevel(saved[1])
        logging.getLogger("uvicorn.access").disabled = False
    assert out == ""
    assert json.loads(err.strip().splitlines()[-1])["message"] == "hello"


def test_configure_logging_is_idempotent(stream):
    configure_logging("opencg-test", stream=stream)
    logging.getLogger("t").info("once")
    assert len(_lines(stream)) == 1


def test_uvicorn_access_off_and_httpx_quiet(stream):
    logging.getLogger("uvicorn.access").info('"GET /x?search=secret HTTP/1.1" 200')
    logging.getLogger("httpx").info("HTTP Request: GET http://pipeline/x?q=secret")
    logging.getLogger("uvicorn.error").info("Started server process")
    lines = _lines(stream)
    assert [line["message"] for line in lines] == ["Started server process"]


# ----- Trace and correlation context ------------------------------------------


def test_line_inside_span_carries_trace_and_span(stream):
    with TRACER.start_as_current_span("pipeline.entitle") as span:
        logging.getLogger("t").warning("inside")
    (line,) = _lines(stream)
    ctx = span.get_span_context()
    assert line["trace_id"] == format(ctx.trace_id, "032x")
    assert line["span_id"] == format(ctx.span_id, "016x")
    assert len(line["trace_id"]) == 32 and len(line["span_id"]) == 16


def test_correlation_from_scope_and_from_span(stream):
    with correlation_scope("c-1"):
        logging.getLogger("t").info("scoped")
    with stage_span(TRACER, "pipeline.entitle", "c-2"):
        logging.getLogger("t").info("span")
    with correlation_scope("bad id with spaces"):
        logging.getLogger("t").info("invalid")
    scoped, spanned, invalid = _lines(stream)
    assert scoped["correlation_id"] == "c-1"
    assert spanned["correlation_id"] == "c-2"
    assert "correlation_id" not in invalid


# ----- Export -------------------------------------------------------------------


@pytest.fixture
def exported():
    """An OtlpLogHandler on the root logger, exporting to memory."""
    exporter = InMemoryLogRecordExporter()
    provider = LoggerProvider()
    provider.add_log_record_processor(SimpleLogRecordProcessor(exporter))
    handler = OtlpLogHandler(provider)
    root = logging.getLogger()
    saved_level = root.level
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    yield exporter
    root.removeHandler(handler)
    root.setLevel(saved_level)
    provider.shutdown()


def test_export_record_carries_redacted_line_and_context(exported):
    with stage_span(TRACER, "mcp.call", "c-9") as span:
        try:
            raise ValueError("password=hunter2fake")
        except ValueError:
            logging.getLogger("opencg_test").error(
                "failed with Bearer abcdefghijkl",
                exc_info=True,
                extra={"fields": {"route": "/retrieve", "text": "chunk body", "n": 3}},
            )
    (data,) = exported.get_finished_logs()
    record = data.log_record
    assert record.body == "failed with Bearer [REDACTED]"
    assert record.trace_id == span.get_span_context().trace_id
    assert record.span_id == span.get_span_context().span_id
    assert record.severity_text == "ERROR"
    attrs = dict(record.attributes)
    assert attrs["correlation_id"] == "c-9"
    assert attrs["route"] == "/retrieve"
    assert attrs["text"] == REDACTED
    assert attrs["n"] == 3
    assert "hunter2fake" not in attrs["exception"]
    assert "password=[REDACTED]" in attrs["exception"]


def test_opentelemetry_records_are_not_exported(exported):
    logging.getLogger("opentelemetry.exporter.otlp").warning("export failed")
    logging.getLogger("opencg_test").warning("kept")
    bodies = [d.log_record.body for d in exported.get_finished_logs()]
    assert bodies == ["kept"]


@pytest.fixture
def clean_export(monkeypatch):
    """Route setup_otel's log exporter to memory and remove its handler afterwards."""
    import opentelemetry.exporter.otlp.proto.http._log_exporter as mod

    created: list[InMemoryLogRecordExporter] = []

    def fake(endpoint=None, **_):
        exporter = InMemoryLogRecordExporter()
        exporter.endpoint = endpoint
        created.append(exporter)
        return exporter

    monkeypatch.setattr(mod, "OTLPLogExporter", fake)
    # Each test is a fresh process as far as setup_otel is concerned.
    monkeypatch.setattr(otel, "_SETUP_DONE", [])
    yield created
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, "_opencg_handler", None) == "otlp":
            root.removeHandler(handler)
            handler.logger_provider.shutdown()


def test_export_off_by_default(monkeypatch, clean_export):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4318")
    setup_otel("opencg-test")
    assert not has_log_export()
    assert clean_export == []


def test_disabled_endpoint_wins(monkeypatch, clean_export):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "none")
    setup_otel("opencg-test", export_logs=True)
    assert not has_log_export()
    assert clean_export == []


def test_first_setup_call_owns_log_export(monkeypatch, clean_export):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4318")
    setup_otel("opencg-test", export_logs=False)
    setup_otel("opencg-test", export_logs=True)
    assert not has_log_export()
    assert clean_export == []


def test_one_exporter_per_process(monkeypatch, clean_export):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4318/")
    setup_otel("opencg-test", export_logs=True)
    setup_otel("opencg-test", export_logs=True)
    handlers = [
        h for h in logging.getLogger().handlers if getattr(h, "_opencg_handler", None) == "otlp"
    ]
    assert len(handlers) == 1
    assert len(clean_export) == 1
    assert clean_export[0].endpoint == "http://collector:4318/v1/logs"


# ----- Request lines ------------------------------------------------------------


def _app(**kwargs) -> FastAPI:
    app = FastAPI(**kwargs)
    app.middleware("http")(request_log_middleware)

    @app.get("/entities/{entity_id}")
    def entity(entity_id: str):
        return {"id": entity_id}

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.get("/boom")
    def boom():
        raise RuntimeError("boom")

    @app.post("/retrieve")
    async def retrieve(request: Request):
        body = await request.json()
        with stage_span(
            TRACER,
            "pipeline.retrieve",
            body.get("correlation_id"),
            context=extract_context(request.headers),
        ):
            with stage_span(TRACER, "pipeline.entitle", body.get("correlation_id")):
                logging.getLogger("opencg_test.route").warning("inside entitle")
        return {"ok": True}

    return app


def _request_lines(buf: io.StringIO) -> list[dict]:
    return [line for line in _lines(buf) if line["message"] == "request"]


def test_request_line_uses_route_template(stream):
    client = TestClient(_app())
    client.get("/entities/git:repo:secret-plan.md?x=1", headers={"x-correlation-id": "c-1"})
    (line,) = _request_lines(stream)
    assert line["route"] == "/entities/{entity_id}"
    assert line["method"] == "GET"
    assert line["status"] == 200
    assert isinstance(line["duration_ms"], int)
    assert line["correlation_id"] == "c-1"
    raw = stream.getvalue()
    assert "secret-plan" not in raw and "x=1" not in raw


def test_unmatched_route(stream):
    TestClient(_app()).get("/nope/secret")
    (line,) = _request_lines(stream)
    assert line["route"] == "unmatched"
    assert line["status"] == 404
    assert "secret" not in stream.getvalue()


def test_probes_log_at_debug_only(stream):
    TestClient(_app()).get("/healthz")
    assert _request_lines(stream) == []
    logging.getLogger().setLevel(logging.DEBUG)
    TestClient(_app()).get("/healthz")
    (line,) = _request_lines(stream)
    assert line["level"] == "debug"


def test_unhandled_error_logs_500_and_reraises(stream):
    client = TestClient(_app(), raise_server_exceptions=True)
    with pytest.raises(RuntimeError):
        client.get("/boom")
    (line,) = _request_lines(stream)
    assert line["level"] == "error"
    assert line["status"] == 500


@pytest.mark.parametrize("bad", ["has space", "x" * 129])
def test_invalid_correlation_header_ignored(stream, bad):
    TestClient(_app()).get("/entities/e1", headers={"x-correlation-id": bad})
    (line,) = _request_lines(stream)
    assert "correlation_id" not in line


def _span(name: str):
    return next(s for s in SPANS.get_finished_spans() if s.name == name)


def test_traceparent_continued_on_request_line_and_route_span(stream):
    """FastAPI's request span continues the header; every line carries its trace."""
    SPANS.clear()
    TestClient(_app()).post(
        "/retrieve",
        json={"correlation_id": "c-3", "query": "amber-context protocol"},
        headers={"traceparent": TRACEPARENT},
    )
    (request_line,) = _request_lines(stream)
    server = _span("POST /retrieve")
    assert request_line["trace_id"] == TRACE_ID
    assert request_line["span_id"] == format(server.context.span_id, "016x")
    assert format(server.parent.span_id, "016x") == PARENT_SPAN_ID
    # The header-less request line has no correlation ID; the line inside the span does.
    assert "correlation_id" not in request_line
    (inside,) = [line for line in _lines(stream) if line["message"] == "inside entitle"]
    assert inside["trace_id"] == TRACE_ID
    assert inside["correlation_id"] == "c-3"
    assert format(_span("pipeline.retrieve").context.trace_id, "032x") == TRACE_ID
    assert "amber-context" not in stream.getvalue()


def test_without_traceparent_lines_share_the_new_trace(stream):
    SPANS.clear()
    TestClient(_app()).post("/retrieve", json={"correlation_id": "c-4"})
    (request_line,) = _request_lines(stream)
    retrieve = _span("pipeline.retrieve")
    trace_id = format(retrieve.context.trace_id, "032x")
    assert trace_id != TRACE_ID
    assert _span("POST /retrieve").parent is None
    assert request_line["trace_id"] == trace_id
    (inside,) = [line for line in _lines(stream) if line["message"] == "inside entitle"]
    assert inside["trace_id"] == trace_id


def test_middleware_continues_traceparent_without_a_framework_span(stream):
    """With FastAPI's tracing off, the middleware attaches the header's context itself."""
    SPANS.clear()
    TestClient(_app(telemetry={"tracing": False})).post(
        "/retrieve", json={"correlation_id": "c-5"}, headers={"traceparent": TRACEPARENT}
    )
    (request_line,) = _request_lines(stream)
    assert request_line["trace_id"] == TRACE_ID
    assert request_line["span_id"] == PARENT_SPAN_ID
    retrieve = _span("pipeline.retrieve")
    assert format(retrieve.parent.span_id, "016x") == PARENT_SPAN_ID
    SPANS.clear()
    TestClient(_app(telemetry={"tracing": False})).post("/retrieve", json={})
    (_, request_line) = _request_lines(stream)
    assert "trace_id" not in request_line
    assert _span("pipeline.retrieve").parent is None


def test_log_export_leaves_global_logger_provider_unset(monkeypatch, clean_export):
    """FastAPI exports unredacted exception logs through a global logger provider."""
    from opentelemetry import _logs

    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4318")
    setup_otel("opencg-test", export_logs=True)
    assert has_log_export()
    assert not isinstance(_logs.get_logger_provider(), LoggerProvider)


# ----- Review round 1: failure paths ---------------------------------------------


def test_uvicorn_exception_logs_frames_and_type_not_the_message(stream, exported):
    message = " ".join(["query was", "amber-context", "protocol"])  # not in the frame's source line
    try:
        raise ValueError(message)
    except ValueError:
        logging.getLogger("uvicorn.error").exception("Exception in ASGI application")
    (line,) = _lines(stream)
    assert "amber-context" not in json.dumps(line)
    assert "ValueError (message not logged)" in line["exception"]
    assert "test_logs.py" in line["exception"]
    (data,) = exported.get_finished_logs()
    assert "amber-context" not in json.dumps(dict(data.log_record.attributes))


def test_span_correlation_id_must_be_a_valid_token(stream):
    with stage_span(TRACER, "pipeline.retrieve", "free text with spaces"):
        logging.getLogger("t").info("bad")
    with stage_span(TRACER, "pipeline.retrieve", "sk-fake-abcdefghijklmnop0123"):
        logging.getLogger("t").info("key-like")
    bad, keylike = _lines(stream)
    assert "correlation_id" not in bad
    assert keylike["correlation_id"] == REDACTED


def test_non_primitive_field_values_are_redacted(stream):
    import httpx

    logging.getLogger("t").info(
        "x",
        extra={
            "fields": {
                "url": httpx.URL("https://user:fake-pw@git.example.com/r.git"),
                "path": Path("/tmp/a"),
                "err": RuntimeError("Bearer abcdefghijkl"),
            }
        },
    )
    (line,) = _lines(stream)
    assert line["url"] == "https://[REDACTED]@git.example.com/r.git"
    assert line["path"] == "/tmp/a"
    assert line["err"] == "Bearer [REDACTED]"


def test_failing_probe_logs_error_and_handled_5xx_logs_info(stream):
    from fastapi.responses import JSONResponse

    app = _app()

    @app.get("/readyz")
    def readyz():
        raise RuntimeError("backend down")

    @app.get("/busy")
    def busy():
        return JSONResponse({"detail": "x"}, status_code=503)

    client = TestClient(app, raise_server_exceptions=False)
    client.get("/readyz")
    client.get("/busy")
    probe, busy_line = _request_lines(stream)
    assert probe["level"] == "error" and probe["status"] == 500
    assert busy_line["level"] == "info" and busy_line["status"] == 503


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1", True),
        ("TRUE", True),
        (" yes ", True),
        ("on", True),
        ("0", False),
        ("off", False),
        ("", False),
    ],
)
def test_export_switch_values_match_typescript(value, expected):
    from opencg_shared.config import TelemetryCfg

    assert TelemetryCfg(export_logs=value).export_logs is expected


@pytest.mark.parametrize("value", ["t", "y", "maybe"])
def test_export_switch_rejects_other_values(value):
    from opencg_shared.config import TelemetryCfg
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        TelemetryCfg(export_logs=value)


def test_exc_info_true_outside_except_emits_no_exception_field(stream):
    logging.getLogger("uvicorn.error").info("no active exception", exc_info=True)
    line = json.loads(stream.getvalue().strip())
    assert "exception" not in line


def test_otlp_handler_defaults_to_notset_so_root_level_governs():
    handler = OtlpLogHandler(object())
    assert handler.level == logging.NOTSET
