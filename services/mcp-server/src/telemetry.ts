// OpenTelemetry bootstrap for the MCP server. Mirrors `setup_otel()` in
// `opencg_shared.otel`: the same endpoint env var, default and disable values.
//
// Nothing here writes to stdout (stdout is the MCP stdio channel). The OTel
// diag logger is left at its no-op default, so a missing collector never
// produces log lines; the exporter drops failed batches without logging.

import {
  type Attributes,
  context,
  type Link,
  propagation,
  type Span,
  SpanStatusCode,
  trace,
} from "@opentelemetry/api";
import { logs } from "@opentelemetry/api-logs";
import { AsyncLocalStorageContextManager } from "@opentelemetry/context-async-hooks";
import { type ExportResult, W3CTraceContextPropagator } from "@opentelemetry/core";
import { OTLPLogExporter } from "@opentelemetry/exporter-logs-otlp-http";
import { OTLPTraceExporter } from "@opentelemetry/exporter-trace-otlp-http";
import { defaultResource, type Resource, resourceFromAttributes } from "@opentelemetry/resources";
import {
  BatchLogRecordProcessor,
  InMemoryLogRecordExporter,
  type LogRecordProcessor,
  LoggerProvider,
  SimpleLogRecordProcessor,
} from "@opentelemetry/sdk-logs";
import { envFlag } from "@opencg/shared";
import {
  BatchSpanProcessor,
  InMemorySpanExporter,
  type ReadableSpan,
  SimpleSpanProcessor,
  type SpanExporter,
  type SpanProcessor,
  type TimedEvent,
  TracerProvider,
} from "@opentelemetry/sdk-trace";

export const SERVICE_NAME = "opencg-mcp-server";
export const DEFAULT_ENDPOINT = "http://otel-collector:4318";
const DISABLED_ENDPOINTS = new Set(["none", "off", "disabled", ""]);

/** `OTEL_EXPORTER_OTLP_ENDPOINT` when set (even to empty), else the compose default. */
export function resolveEndpoint(env: NodeJS.ProcessEnv = process.env): string {
  const value = env.OTEL_EXPORTER_OTLP_ENDPOINT;
  return value === undefined ? DEFAULT_ENDPOINT : value;
}

export function exportDisabled(endpoint: string): boolean {
  return DISABLED_ENDPOINTS.has(endpoint.trim().toLowerCase());
}

export function serviceNamespace(env: NodeJS.ProcessEnv = process.env): string {
  return (env.OPENCG__TELEMETRY__SERVICE_NAMESPACE ?? "").trim() || "opencg";
}


export const REDACTED_ATTRIBUTES = new Set<string>([
  "url.query",
  "url.full",
  "url.path",
  "http.url",
  "http.target",
  "exception.message",
  "exception.stacktrace",
]);

const EXCEPTION_EVENT_ALLOWED_ATTRIBUTES = new Set<string>([
  "exception.type",
  "exception.escaped",
]);

function filterAttributes(attributes: Attributes): Attributes {
  const kept: Attributes = {};
  for (const [key, value] of Object.entries(attributes)) {
    if (!REDACTED_ATTRIBUTES.has(key)) {
      kept[key] = value;
    }
  }
  return kept;
}

function sanitiseEvent(event: TimedEvent): TimedEvent {
  const copy: TimedEvent = {
    time: event.time,
    name: event.name,
  };
  if (event.attributes !== undefined) {
    if (event.name === "exception") {
      const kept: Attributes = {};
      for (const [key, value] of Object.entries(event.attributes)) {
        if (EXCEPTION_EVENT_ALLOWED_ATTRIBUTES.has(key)) {
          kept[key] = value;
        }
      }
      copy.attributes = kept;
    } else {
      copy.attributes = filterAttributes(event.attributes);
    }
  }
  if (event.droppedAttributesCount !== undefined) {
    copy.droppedAttributesCount = event.droppedAttributesCount;
  }
  return copy;
}

function sanitiseLink(link: Link): Link {
  const copy: Link = {
    context: link.context,
  };
  if (link.attributes !== undefined) {
    copy.attributes = filterAttributes(link.attributes);
  }
  if (link.droppedAttributesCount !== undefined) {
    copy.droppedAttributesCount = link.droppedAttributesCount;
  }
  return copy;
}

/** Return a copy of `span` stripped of URL paths/queries and error-message text. */
export function sanitiseSpan(span: ReadableSpan): ReadableSpan {
  const ctx = span.spanContext();
  return {
    name: span.name,
    kind: span.kind,
    spanContext: () => ctx,
    ...(span.parentSpanContext !== undefined ? { parentSpanContext: span.parentSpanContext } : {}),
    startTime: span.startTime,
    endTime: span.endTime,
    status: { code: span.status.code },
    attributes: filterAttributes(span.attributes),
    links: span.links.map(sanitiseLink),
    events: span.events.map(sanitiseEvent),
    duration: span.duration,
    ended: span.ended,
    resource: span.resource,
    instrumentationScope: span.instrumentationScope,
    droppedAttributesCount: span.droppedAttributesCount,
    droppedEventsCount: span.droppedEventsCount,
    droppedLinksCount: span.droppedLinksCount,
  };
}

/** Wrap a `SpanExporter` to drop raw URL paths, queries and error messages. */
export class SanitisingSpanExporter implements SpanExporter {
  readonly inner: SpanExporter;

  constructor(inner: SpanExporter) {
    this.inner = inner;
  }

  export(spans: ReadableSpan[], resultCallback: (result: ExportResult) => void): void {
    this.inner.export(spans.map(sanitiseSpan), resultCallback);
  }

  shutdown(): Promise<void> {
    return this.inner.shutdown();
  }

  forceFlush(): Promise<void> {
    return this.inner.forceFlush ? this.inner.forceFlush() : Promise.resolve();
  }
}

/** Log export: `OPENCG__TELEMETRY__EXPORT_LOGS` is 1/true/yes/on (only the observability overlay sets it). */
export function exportLogsEnabled(env: NodeJS.ProcessEnv = process.env): boolean {
  return envFlag(env.OPENCG__TELEMETRY__EXPORT_LOGS);
}

let provider: TracerProvider | null = null;
let loggerProvider: LoggerProvider | null = null;
let contextManager: AsyncLocalStorageContextManager | null = null;

function resourceFor(env: NodeJS.ProcessEnv): Resource {
  return defaultResource().merge(
    resourceFromAttributes({
      "service.name": SERVICE_NAME,
      "service.namespace": serviceNamespace(env),
    }),
  );
}

/** Replace the global logger provider; none when `processors` is empty (logs API no-op). */
function installLogs(processors: LogRecordProcessor[], env: NodeJS.ProcessEnv): void {
  void loggerProvider?.shutdown().catch(() => undefined);
  loggerProvider = null;
  logs.disable();
  if (processors.length === 0) return;
  loggerProvider = new LoggerProvider({ resource: resourceFor(env), processors });
  logs.setGlobalLoggerProvider(loggerProvider);
}

function install(processors: SpanProcessor[], env: NodeJS.ProcessEnv): TracerProvider {
  // Tear down any earlier install so the global setters accept the new one.
  void provider?.shutdown().catch(() => undefined);
  contextManager?.disable();
  trace.disable();
  context.disable();
  propagation.disable();

  const resource = resourceFor(env);
  provider = new TracerProvider({ resource, spanProcessors: processors });
  contextManager = new AsyncLocalStorageContextManager().enable();
  context.setGlobalContextManager(contextManager);
  propagation.setGlobalPropagator(new W3CTraceContextPropagator());
  trace.setGlobalTracerProvider(provider);
  return provider;
}

/**
 * Initialise tracing once at start-up (both transports). When export is
 * disabled a provider is still installed without any processor, so spans get
 * real IDs and `traceparent` still flows to the pipeline, but nothing leaves
 * the process.
 */
export function initTelemetry(env: NodeJS.ProcessEnv = process.env): void {
  const endpoint = resolveEndpoint(env);
  const base = endpoint.replace(/\/+$/, "");
  const processors: SpanProcessor[] = [];
  const logProcessors: LogRecordProcessor[] = [];
  if (!exportDisabled(endpoint)) {
    const exporter = new SanitisingSpanExporter(
      new OTLPTraceExporter({ url: `${base}/v1/traces` }),
    );
    processors.push(new BatchSpanProcessor({ exporter }));
    if (exportLogsEnabled(env)) {
      const logExporter = new OTLPLogExporter({ url: `${base}/v1/logs` });
      logProcessors.push(new BatchLogRecordProcessor({ exporter: logExporter }));
    }
  }
  install(processors, env);
  installLogs(logProcessors, env);
}

/** True when a log exporter is installed (tests). */
export function logExportInstalled(): boolean {
  return loggerProvider !== null;
}

/** Flush pending spans and log records and stop the exporters (best effort). */
export async function shutdownTelemetry(): Promise<void> {
  try {
    await provider?.shutdown();
  } catch {
    // Collector unreachable at shutdown: drop silently.
  }
  try {
    await loggerProvider?.shutdown();
  } catch {
    // Same for log records.
  }
}

/** Test hook: export log records to memory, as `initTelemetry` does with log export on. */
export function installInMemoryLogExporterForTests(
  env: NodeJS.ProcessEnv = process.env,
): InMemoryLogRecordExporter {
  const exporter = new InMemoryLogRecordExporter();
  installLogs([new SimpleLogRecordProcessor({ exporter })], env);
  return exporter;
}

/** Test hook: install a provider that records spans in memory. */
export function installInMemoryExporterForTests(
  env: NodeJS.ProcessEnv = process.env,
): InMemorySpanExporter {
  const exporter = new InMemorySpanExporter();
  install([new SimpleSpanProcessor({ exporter: new SanitisingSpanExporter(exporter) })], env);
  return exporter;
}

export function tracer() {
  return trace.getTracer(SERVICE_NAME);
}

/** Run `fn` inside a new active span; sets `error.type` on failure and ends the span. */
export async function withSpan<T>(
  name: string,
  attributes: Attributes,
  fn: (span: Span) => Promise<T>,
): Promise<T> {
  return tracer().startActiveSpan(name, { attributes }, async (span) => {
    try {
      return await fn(span);
    } catch (err) {
      const errorType =
        err instanceof Error && err.constructor?.name ? err.constructor.name : "Error";
      span.setAttribute("error.type", errorType);
      span.setStatus({ code: SpanStatusCode.ERROR });
      throw err;
    } finally {
      span.end();
    }
  });
}

/** W3C `traceparent` / `tracestate` for the active context (empty if none). */
export function traceHeaders(): Record<string, string> {
  const carrier: Record<string, string> = {};
  propagation.inject(context.active(), carrier);
  return carrier;
}
