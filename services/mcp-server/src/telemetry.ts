// OpenTelemetry bootstrap for the MCP server. Mirrors `setup_otel()` in
// `opencg_shared.otel`: the same endpoint env var, default and disable values.
//
// Nothing here writes to stdout (stdout is the MCP stdio channel). The OTel
// diag logger is left at its no-op default, so a missing collector never
// produces log lines; the exporter drops failed batches without logging.

import {
  type Attributes,
  context,
  propagation,
  type Span,
  SpanStatusCode,
  trace,
} from "@opentelemetry/api";
import { logs } from "@opentelemetry/api-logs";
import { AsyncLocalStorageContextManager } from "@opentelemetry/context-async-hooks";
import { W3CTraceContextPropagator } from "@opentelemetry/core";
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
  SimpleSpanProcessor,
  type SpanProcessor,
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
    const exporter = new OTLPTraceExporter({ url: `${base}/v1/traces` });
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
  install([new SimpleSpanProcessor({ exporter })], env);
  return exporter;
}

export function tracer() {
  return trace.getTracer(SERVICE_NAME);
}

/** Run `fn` inside a new active span; records exceptions and ends the span. */
export async function withSpan<T>(
  name: string,
  attributes: Attributes,
  fn: (span: Span) => Promise<T>,
): Promise<T> {
  return tracer().startActiveSpan(name, { attributes }, async (span) => {
    try {
      return await fn(span);
    } catch (err) {
      span.recordException(err instanceof Error ? err : String(err));
      span.setStatus({
        code: SpanStatusCode.ERROR,
        message: err instanceof Error ? err.message : String(err),
      });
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
