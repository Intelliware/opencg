// Structured logs for the admin UI's server side: one JSON line per record on
// stderr, and the same redacted record through the OTel logs API, which exports
// it only when instrumentation-node.ts installed a logger provider (log export
// on). The admin UI isn't traced: a pipeline call mints its own trace context
// (newTraceContext) and passes it here, so its line and the pipeline's share IDs.

import { ROOT_CONTEXT, TraceFlags, trace } from "@opentelemetry/api";
import { type LogAttributes, logs, SeverityNumber } from "@opentelemetry/api-logs";
import { buildLogLine, type LogFields, type LogLevel } from "@opencg/shared";

export const LOG_SERVICE_NAME = "opencg-admin-ui";

export interface TraceIds {
  traceId: string;
  spanId: string;
}

const SEVERITY: Record<LogLevel, [SeverityNumber, string]> = {
  debug: [SeverityNumber.DEBUG, "DEBUG"],
  info: [SeverityNumber.INFO, "INFO"],
  warning: [SeverityNumber.WARN, "WARN"],
  error: [SeverityNumber.ERROR, "ERROR"],
  critical: [SeverityNumber.FATAL, "FATAL"],
};

const RESERVED = new Set(["time", "level", "service", "message", "trace_id", "span_id"]);

function writeStderr(line: string): void {
  if (typeof process !== "undefined" && typeof process.stderr?.write === "function") {
    process.stderr.write(`${line}\n`);
  } else {
    console.error(line);
  }
}

let sink: (line: string) => void = writeStderr;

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

function hex(bytes: number): string {
  const buf = new Uint8Array(bytes);
  do crypto.getRandomValues(buf);
  while (buf.every((b) => b === 0)); // all-zero IDs are invalid in W3C trace context
  return Array.from(buf, (b) => b.toString(16).padStart(2, "0")).join("");
}

/** A fresh W3C trace ID and span ID for one pipeline call. */
export function newTraceContext(): TraceIds {
  return { traceId: hex(16), spanId: hex(8) };
}

/** `traceparent` with the sampled flag, so the pipeline keeps recording its spans. */
export function traceparent(ids: TraceIds): string {
  return `00-${ids.traceId}-${ids.spanId}-01`;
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
  options: { correlationId?: string; trace?: TraceIds } = {},
): void {
  const line = buildLogLine({
    service: LOG_SERVICE_NAME,
    level,
    message,
    fields,
    ...(options.trace ? { traceId: options.trace.traceId, spanId: options.trace.spanId } : {}),
    ...(options.correlationId ? { correlationId: options.correlationId } : {}),
  });
  sink(JSON.stringify(line));

  const attributes: LogAttributes = {};
  for (const [key, value] of Object.entries(line)) {
    if (!RESERVED.has(key) && value !== undefined && value !== null) attributes[key] = attribute(value);
  }
  const [severityNumber, severityText] = SEVERITY[level];
  try {
    logs.getLogger(LOG_SERVICE_NAME).emit({
      severityNumber,
      severityText,
      body: line.message,
      attributes,
      ...(options.trace
        ? {
            context: trace.setSpanContext(ROOT_CONTEXT, {
              traceId: options.trace.traceId,
              spanId: options.trace.spanId,
              traceFlags: TraceFlags.SAMPLED,
            }),
          }
        : {}),
    });
  } catch {
    // Export must never fail the operation that logged.
  }
}
