// @vitest-environment node
import { InMemoryLogRecordExporter } from "@opentelemetry/sdk-logs";
import { afterEach, describe, expect, it, vi } from "vitest";

import { captureLogLinesForTests, log, newTraceContext, traceparent } from "./log";
import { installLogExport, logExportUrl, resetLogExportForTests } from "./log-export";

afterEach(async () => {
  await resetLogExportForTests();
});

describe("log", () => {
  it("writes one redacted JSON line to stderr, never stdout", () => {
    const out = vi.spyOn(process.stdout, "write").mockImplementation(() => true);
    const err = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    try {
      log("warning", "token refresh failed: refresh_token=fakeRefresh", { body: "x", n: 2 });
      expect(out).not.toHaveBeenCalled();
      const line = JSON.parse(String(err.mock.calls[0]?.[0]));
      expect(line).toMatchObject({
        level: "warning",
        service: "opencg-admin-ui",
        message: "token refresh failed: refresh_token=[REDACTED]",
        body: "[REDACTED]",
        n: 2,
      });
      expect(line).not.toHaveProperty("trace_id");
      expect(line).not.toHaveProperty("correlation_id");
    } finally {
      out.mockRestore();
      err.mockRestore();
    }
  });

  it("carries an explicit trace context and correlation ID", () => {
    const lines: string[] = [];
    const restore = captureLogLinesForTests(lines);
    const ids = newTraceContext();
    log("info", "pipeline call", {}, { correlationId: "c-1", trace: ids });
    restore();
    expect(JSON.parse(lines[0]!)).toMatchObject({
      trace_id: ids.traceId,
      span_id: ids.spanId,
      correlation_id: "c-1",
    });
  });
});

describe("trace context", () => {
  it("mints valid W3C IDs with the sampled flag", () => {
    const ids = newTraceContext();
    expect(ids.traceId).toMatch(/^[0-9a-f]{32}$/);
    expect(ids.spanId).toMatch(/^[0-9a-f]{16}$/);
    expect(traceparent(ids)).toBe(`00-${ids.traceId}-${ids.spanId}-01`);
    expect(newTraceContext().traceId).not.toBe(ids.traceId);
  });
});

describe("log export", () => {
  it("follows the switch and the endpoint", () => {
    expect(logExportUrl({})).toBeNull();
    expect(logExportUrl({ OPENCG__TELEMETRY__EXPORT_LOGS: "false" })).toBeNull();
    expect(logExportUrl({ OPENCG__TELEMETRY__EXPORT_LOGS: "TRUE" })).toBe("http://otel-collector:4318/v1/logs");
    expect(
      logExportUrl({ OPENCG__TELEMETRY__EXPORT_LOGS: "on", OTEL_EXPORTER_OTLP_ENDPOINT: "http://c:4318/" }),
    ).toBe("http://c:4318/v1/logs");
    expect(logExportUrl({ OPENCG__TELEMETRY__EXPORT_LOGS: "1", OTEL_EXPORTER_OTLP_ENDPOINT: "none" })).toBeNull();
    expect(installLogExport({})).toBe(false);
  });

  it("exports the redacted record with the minted trace context", () => {
    const exporter = new InMemoryLogRecordExporter();
    expect(installLogExport({ OPENCG__TELEMETRY__EXPORT_LOGS: "true" }, exporter)).toBe(true);
    const restore = captureLogLinesForTests([]);
    const ids = newTraceContext();
    log("info", "pipeline call", { action: "view entities", status: 200 }, { correlationId: "c-2", trace: ids });
    restore();
    const [record] = exporter.getFinishedLogRecords();
    expect(record!.body).toBe("pipeline call");
    expect(record!.spanContext?.traceId).toBe(ids.traceId);
    expect(record!.attributes).toMatchObject({ correlation_id: "c-2", action: "view entities", status: 200 });
    expect(record!.resource.attributes["service.name"]).toBe("opencg-admin-ui");
  });
});
