// Log export for the admin UI's server (Node runtime only; loaded from
// instrumentation-node.ts). Same switch and endpoint rules as the other
// services: OPENCG__TELEMETRY__EXPORT_LOGS on (only the observability overlay
// sets it) and OTEL_EXPORTER_OTLP_ENDPOINT not disabled.

import { logs } from "@opentelemetry/api-logs";
import { OTLPLogExporter } from "@opentelemetry/exporter-logs-otlp-http";
import { resourceFromAttributes } from "@opentelemetry/resources";
import {
  BatchLogRecordProcessor,
  type LogRecordExporter,
  LoggerProvider,
  SimpleLogRecordProcessor,
} from "@opentelemetry/sdk-logs";
import { envFlag } from "@opencg/shared";

import { LOG_SERVICE_NAME } from "@/lib/log";

type Env = Record<string, string | undefined>;

const DEFAULT_ENDPOINT = "http://otel-collector:4318";
const DISABLED_ENDPOINTS = new Set(["none", "off", "disabled", ""]);

let provider: LoggerProvider | null = null;

/** The OTLP/HTTP logs URL, or null when log export is off. */
export function logExportUrl(env: Env = process.env): string | null {
  if (!envFlag(env.OPENCG__TELEMETRY__EXPORT_LOGS)) return null;
  const endpoint = env.OTEL_EXPORTER_OTLP_ENDPOINT ?? DEFAULT_ENDPOINT;
  if (DISABLED_ENDPOINTS.has(endpoint.trim().toLowerCase())) return null;
  return `${endpoint.replace(/\/+$/, "")}/v1/logs`;
}

/**
 * Install the global logger provider when log export is on. Returns whether
 * it did. `exporter` replaces the OTLP exporter in tests (exported synchronously).
 */
export function installLogExport(
  env: Env = process.env,
  exporter?: LogRecordExporter,
): boolean {
  const url = logExportUrl(env);
  if (url === null) return false;
  void provider?.shutdown().catch(() => undefined);
  logs.disable();
  const resource = resourceFromAttributes({
    "service.name": LOG_SERVICE_NAME,
    "service.namespace": (env.OPENCG__TELEMETRY__SERVICE_NAMESPACE ?? "").trim() || "opencg",
  });
  const processor = exporter
    ? new SimpleLogRecordProcessor({ exporter })
    : new BatchLogRecordProcessor({ exporter: new OTLPLogExporter({ url }) });
  provider = new LoggerProvider({ resource, processors: [processor] });
  logs.setGlobalLoggerProvider(provider);
  return true;
}

/** Test hook: remove the provider. */
export async function resetLogExportForTests(): Promise<void> {
  await provider?.shutdown().catch(() => undefined);
  provider = null;
  logs.disable();
}
