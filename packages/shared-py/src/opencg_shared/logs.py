"""Structured JSON logging for the Python services.

Every record becomes one JSON object per line on stderr (stdout carries the
ingestion CLI's summary), with `trace_id` / `span_id` from the active span and
`correlation_id` from the request or run in scope. With log export on,
`setup_otel` also installs `OtlpLogHandler`, which sends the same redacted
record to the collector.

Logs never carry document content (query text, chunk text, bodies, model
output); the redactor below is a second line of defence for secrets. Its rules
are mirrored in `packages/shared/src/logging.ts`, and both implementations run
the cases in `packages/shared/log-redaction-cases.json`.

Structured fields go in `extra={"fields": {...}}`.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
import time
import traceback
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import IO, Any

from opentelemetry import context as otel_context
from opentelemetry import propagate, trace
from opentelemetry._logs import LogRecord, SeverityNumber

REDACTED = "[REDACTED]"
MAX_FIELD_DEPTH = 3


def _mask_pair(match: re.Match[str]) -> str:
    value = match.group(3)
    quote = value[0] if value[:1] in ("'", '"') else ""
    return f"{match.group(1)}{match.group(2)}{quote}{REDACTED}{quote}"


_TEXT_RULES: tuple[tuple[re.Pattern[str], Any], ...] = (
    (re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*"), REDACTED),
    (re.compile(r"\b(?:sk-|ock_)[A-Za-z0-9_-]{16,}"), REDACTED),
    (re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)[^/\s@]+@"), r"\1" + REDACTED + "@"),
    (re.compile(r"\b(bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE), r"\1" + REDACTED),
    (
        # `name=value`, `name: value`, `"name": "value"` or `'name': 'value'`;
        # a quoted value is masked whole, spaces and all.
        re.compile(
            r"\b(password|passwd|secret|client_secret|api_key|api-key|apikey|token"
            r"|access_token|refresh_token|id_token)"
            r"([\"']?\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s\"',;&]+)",
            re.IGNORECASE,
        ),
        _mask_pair,
    ),
)

SENSITIVE_FIELDS = frozenset(
    {
        "authorization",
        "cookie",
        "set_cookie",
        "password",
        "passwd",
        "secret",
        "client_secret",
        "token",
        "access_token",
        "refresh_token",
        "id_token",
        "api_key",
        "apikey",
        "x_api_key",
        "query",
        "text",
        "content",
        "body",
        "fragments",
        "prompt",
        "response",
    }
)

RESERVED_FIELDS = frozenset(
    {
        "time",
        "level",
        "service",
        "message",
        "logger",
        "trace_id",
        "span_id",
        "correlation_id",
        "exception",
    }
)

_LEVELS = {
    logging.DEBUG: "debug",
    logging.INFO: "info",
    logging.WARNING: "warning",
    logging.ERROR: "error",
    logging.CRITICAL: "critical",
}
_SEVERITY = {
    logging.DEBUG: (SeverityNumber.DEBUG, "DEBUG"),
    logging.INFO: (SeverityNumber.INFO, "INFO"),
    logging.WARNING: (SeverityNumber.WARN, "WARN"),
    logging.ERROR: (SeverityNumber.ERROR, "ERROR"),
    logging.CRITICAL: (SeverityNumber.FATAL, "FATAL"),
}

CORRELATION_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_CORRELATION: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "opencg_correlation_id", default=None
)


# ----- Redaction ------------------------------------------------------------


def redact_text(text: str) -> str:
    for pattern, replacement in _TEXT_RULES:
        text = pattern.sub(replacement, text)
    return text


def _sensitive(key: str) -> bool:
    return key.lower().replace("-", "_") in SENSITIVE_FIELDS


def _redact_value(value: Any, depth: int) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        if depth > MAX_FIELD_DEPTH:
            return REDACTED
        return {
            str(k): REDACTED if _sensitive(str(k)) else _redact_value(v, depth + 1)
            for k, v in value.items()
        }
    if isinstance(value, list | tuple | set | frozenset):
        return [_redact_value(v, depth) for v in value]
    if value is None or isinstance(value, bool | int | float):
        return value
    # URLs, paths, exceptions, ...: what `json.dumps(default=str)` would print, redacted.
    return redact_text(str(value))


def redact_fields(fields: Mapping[str, Any]) -> dict[str, Any]:
    """Mask sensitive field names and apply the text rules to every string."""
    return _redact_value(fields, 1)


# ----- Context ----------------------------------------------------------------


def valid_correlation_id(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value if CORRELATION_ID_RE.match(value) else None


@contextmanager
def correlation_scope(correlation_id: str | None) -> Iterator[None]:
    """Lines logged inside carry `correlation_id` (ignored when invalid or None)."""
    token = _CORRELATION.set(valid_correlation_id(correlation_id))
    try:
        yield
    finally:
        _CORRELATION.reset(token)


def current_log_correlation_id() -> str | None:
    """The scope's ID, else the current span's `correlation_id` attribute.

    Both are checked against the header rule (a `/retrieve` body can carry any
    string) and redacted, so a line never carries free text or a key as its ID.
    """
    from opencg_shared.otel import current_correlation_id

    value = _CORRELATION.get() or valid_correlation_id(current_correlation_id())
    return redact_text(value) if value else None


def _format_exception(record: logging.LogRecord) -> str:
    """The record's traceback; for uvicorn's records, frames and type only.

    Uvicorn logs an unhandled request exception with its message, which can
    quote request input or document text. The request line already records the
    500; the frames and the exception type are what an operator needs.
    """
    exc_type, exc, tb = record.exc_info  # type: ignore[misc]
    if record.name.startswith("uvicorn"):
        frames = "".join(traceback.format_tb(tb)).rstrip()
        name = getattr(exc_type, "__name__", "Exception")
        return f"Traceback (most recent call last):\n{frames}\n{name} (message not logged)"
    return "".join(traceback.format_exception(exc_type, exc, tb)).rstrip()


class ContextFilter(logging.Filter):
    """Redact a record once and attach its trace and correlation context.

    Attached to every handler this module installs, so it runs in the logging
    thread, where the caller's span and context variables are current.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if getattr(record, "_opencg_ready", False):
            return True
        try:
            message = record.getMessage()
        except Exception:  # bad format args: keep the template
            message = str(record.msg)
        record.msg = redact_text(message)
        record.args = None
        fields = getattr(record, "fields", None)
        record.fields = redact_fields(fields) if isinstance(fields, Mapping) else {}
        if record.exc_info and record.exc_info[0] is not None:
            record.exc_text = redact_text(_format_exception(record))
            record.exc_info = None
        elif record.exc_info:
            record.exc_info = None
            if record.exc_text == "NoneType: None":
                record.exc_text = None
        elif record.exc_text:
            record.exc_text = redact_text(record.exc_text)
        if record.stack_info:
            record.stack_info = redact_text(record.stack_info)
        span_context = trace.get_current_span().get_span_context()
        if span_context.is_valid:
            record.trace_id = format(span_context.trace_id, "032x")
            record.span_id = format(span_context.span_id, "016x")
        else:
            record.trace_id = None
            record.span_id = None
        record.correlation_id = current_log_correlation_id()
        record._opencg_ready = True
        return True


# ----- Output -----------------------------------------------------------------


def _iso(created: float) -> str:
    return (
        datetime.fromtimestamp(created, UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


class JsonFormatter(logging.Formatter):
    def __init__(self, service_name: str) -> None:
        super().__init__()
        self.service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        ContextFilter().filter(record)
        line: dict[str, Any] = {
            "time": _iso(record.created),
            "level": _LEVELS.get(record.levelno, record.levelname.lower()),
            "service": self.service_name,
            "message": record.msg,
            "logger": record.name,
        }
        for key in ("trace_id", "span_id", "correlation_id"):
            value = getattr(record, key, None)
            if value:
                line[key] = value
        for key, value in record.fields.items():
            if key not in RESERVED_FIELDS:
                line[key] = value
        if record.exc_text:
            line["exception"] = record.exc_text
        return json.dumps(line, default=str, ensure_ascii=False)


def _attribute(value: Any) -> Any:
    if isinstance(value, str | bool | int | float):
        return value
    return json.dumps(value, default=str, ensure_ascii=False)


class OtlpLogHandler(logging.Handler):
    """Send redacted records to an OTel `LoggerProvider` (the collector, then Loki).

    The SDK's own `LoggingHandler` is deprecated and exports the raw traceback,
    so this one builds the record from what `ContextFilter` left.
    """

    def __init__(self, logger_provider: Any, level: int = logging.NOTSET) -> None:
        super().__init__(level=level)
        self.logger_provider = logger_provider
        self.addFilter(ContextFilter())

    def filter(self, record: logging.LogRecord) -> bool:
        # The exporter's own failures must not feed back into the exporter.
        if record.name.startswith("opentelemetry"):
            return False
        return bool(super().filter(record))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            attributes: dict[str, Any] = {"logger": record.name}
            if getattr(record, "correlation_id", None):
                attributes["correlation_id"] = record.correlation_id
            for key, value in getattr(record, "fields", {}).items():
                if key not in RESERVED_FIELDS and value is not None:
                    attributes[key] = _attribute(value)
            if record.exc_text:
                attributes["exception"] = record.exc_text
            number, text = _SEVERITY.get(record.levelno, (SeverityNumber.INFO, "INFO"))
            self.logger_provider.get_logger(record.name).emit(
                LogRecord(
                    timestamp=int(record.created * 1e9),
                    observed_timestamp=time.time_ns(),
                    context=otel_context.get_current(),
                    severity_number=number,
                    severity_text=text,
                    body=record.msg,
                    attributes=attributes,
                )
            )
        except Exception:
            self.handleError(record)


def _is_ours(handler: logging.Handler, kind: str) -> bool:
    return getattr(handler, "_opencg_handler", None) == kind


def configure_logging(
    service_name: str, *, level: int = logging.INFO, stream: IO[str] | None = None
) -> None:
    """JSON lines on stderr for the whole process. Idempotent.

    Routes uvicorn through the root logger, turns uvicorn's access log off
    (`request_log_middleware` replaces it, without query strings) and quiets
    httpx, which logs every request URL at INFO.
    """
    root = logging.getLogger()
    for handler in list(root.handlers):
        if _is_ours(handler, "stderr"):
            root.removeHandler(handler)
    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.setFormatter(JsonFormatter(service_name))
    handler.addFilter(ContextFilter())
    handler._opencg_handler = "stderr"  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    access = logging.getLogger("uvicorn.access")
    access.handlers.clear()
    access.propagate = False
    access.disabled = True
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def has_log_export() -> bool:
    return any(_is_ours(h, "otlp") for h in logging.getLogger().handlers)


def install_log_export(logger_provider: Any) -> bool:
    """Attach one `OtlpLogHandler` to the root logger; False if one is already there."""
    if has_log_export():
        return False
    root = logging.getLogger()
    handler = OtlpLogHandler(logger_provider)
    handler._opencg_handler = "otlp"  # type: ignore[attr-defined]
    root.addHandler(handler)
    return True


# ----- Request lines ----------------------------------------------------------

PROBE_PATHS = frozenset({"/healthz", "/readyz", "/metrics"})
_request_log = logging.getLogger("opencg.request")


def _route_template(request: Any) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "unmatched"


async def request_log_middleware(request: Any, call_next: Any) -> Any:
    """One line per request: method, route template, status, duration.

    Never logs the raw path or query string (entity IDs, search text). A valid
    incoming `traceparent` is the request's trace context while no span is
    active, so its lines (this one included) carry the caller's trace ID and
    the spans the route opens stay children of the caller's span.
    """
    from opencg_shared.otel import CORRELATION_HEADER, tag_request_span

    correlation_id = valid_correlation_id(request.headers.get(CORRELATION_HEADER))
    tag_request_span(correlation_id)
    token = None
    if not trace.get_current_span().get_span_context().is_valid:
        parent = propagate.extract(dict(request.headers))
        if trace.get_current_span(parent).get_span_context().is_valid:
            token = otel_context.attach(parent)
    started = time.perf_counter()
    probe = request.url.path in PROBE_PATHS
    status = 500
    raised = True
    try:
        with correlation_scope(correlation_id):
            try:
                response = await call_next(request)
                status = response.status_code
                raised = False
                return response
            finally:
                if raised:
                    level = logging.ERROR
                elif probe:
                    level = logging.DEBUG
                else:
                    level = logging.INFO
                _request_log.log(
                    level,
                    "request",
                    extra={
                        "fields": {
                            "method": request.method,
                            "route": _route_template(request),
                            "status": status,
                            "duration_ms": int((time.perf_counter() - started) * 1000),
                        }
                    },
                )
    finally:
        if token is not None:
            otel_context.detach(token)
