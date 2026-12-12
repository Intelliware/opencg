// Structured logs for the MCP server: one JSON line per record on stderr
// (stdout is the stdio JSON-RPC channel), with the active span's trace context.
// The same redacted record also goes to the OTel logs API, which exports it
// only when `initTelemetry` installed a logger provider (log export on).

import { context, isSpanContextValid, trace } from "@opentelemetry/api";
import { type LogAttributes, logs, SeverityNumber } from "@opentelemetry/api-logs";
import { buildLogLine, type LogFields, type LogLevel } from "@opencg/shared";

export const LOG_SERVICE_NAME = "opencg-mcp-server";

const SEVERITY: Record<LogLevel, [SeverityNumber, string]> = {
  debug: [SeverityNumber.DEBUG, "DEBUG"],
  info: [SeverityNumber.INFO, "INFO"],
  warning: [SeverityNumber.WARN, "WARN"],
  error: [SeverityNumber.ERROR, "ERROR"],
  critical: [SeverityNumber.FATAL, "FATAL"],
};

const RESERVED = new Set(["time", "level", "service", "message", "trace_id", "span_id"]);

let sink: (line: string) => void = (line) => {
  process.stderr.write(`${line}\n`);
};

/** Test hook: capture lines instead of writing them to stderr. Returns the restore function. */
export function captureLogLinesForTests(into: string[]): () => void {
  const previous = sink;
  sink = (line) => {
    into.push(line);
  };
  return () => {
    sink = previous;
  };
}

function attribute(value: unknown): LogAttributes[string] {
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return value;
  }
  return JSON.stringify(value);
}

export function log(
  level: LogLevel,
  message: string,
  fields: LogFields = {},
  options: { correlationId?: string } = {},
): void {
  const spanContext = trace.getActiveSpan()?.spanContext();
  const valid = spanContext && isSpanContextValid(spanContext) ? spanContext : undefined;
  const line = buildLogLine({
    service: LOG_SERVICE_NAME,
    level,
    message,
    fields,
    ...(valid ? { traceId: valid.traceId, spanId: valid.spanId } : {}),
    ...(options.correlationId ? { correlationId: options.correlationId } : {}),
  });
  sink(JSON.stringify(line));

  const attributes: LogAttributes = {};
  for (const [key, value] of Object.entries(line)) {
    if (!RESERVED.has(key) && value !== undefined && value !== null) {
      attributes[key] = attribute(value);
    }
  }
  const [severityNumber, severityText] = SEVERITY[level];
  try {
    logs.getLogger(LOG_SERVICE_NAME).emit({
      severityNumber,
      severityText,
      body: line.message,
      attributes,
      context: context.active(),
    });
  } catch {
    // Export must never fail the operation that logged.
  }
}
