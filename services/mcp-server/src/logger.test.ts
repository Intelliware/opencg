import { readFileSync } from "node:fs";
import { createServer, type Server as HttpServer } from "node:http";
import type { AddressInfo } from "node:net";
import { buildLogLine, redactLogFields, redactLogText } from "@opencg/shared";
import type { InMemorySpanExporter } from "@opentelemetry/sdk-trace";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { loadConfig } from "./config.js";
import { captureLogLinesForTests, log } from "./logger.js";
import { PipelineClient } from "./pipeline-client.js";
import { instrumentedCallTool } from "./server.js";
import {
  initTelemetry,
  installInMemoryExporterForTests,
  installInMemoryLogExporterForTests,
  logExportInstalled,
  shutdownTelemetry,
  withSpan,
} from "./telemetry.js";

interface Cases {
  text: { name: string; input: string; expected: string }[];
  fields: { name: string; input: Record<string, unknown>; expected: Record<string, unknown> }[];
}

const CASES = JSON.parse(
  readFileSync(new URL("../../../packages/shared/log-redaction-cases.json", import.meta.url), "utf8"),
) as Cases;

describe("redaction fixture (shared with the Python tests)", () => {
  it.each(CASES.text.map((c) => [c.name, c] as const))("text: %s", (_name, c) => {
    expect(redactLogText(c.input)).toBe(c.expected);
  });
  it.each(CASES.fields.map((c) => [c.name, c] as const))("fields: %s", (_name, c) => {
    expect(redactLogFields(c.input)).toEqual(c.expected);
  });
});

describe("buildLogLine", () => {
  it("keeps the reserved fields and leaves absent IDs out", () => {
    const line = buildLogLine({
      service: "opencg-mcp-server",
      level: "info",
      message: "upstream said: Authorization: Bearer abc.def.ghi",
      fields: { service: "evil", trace_id: "f".repeat(32), level: "debug", n: 1, query: "q" },
    });
    expect(line.service).toBe("opencg-mcp-server");
    expect(line.level).toBe("info");
    expect(line.message).toBe("upstream said: Authorization: Bearer [REDACTED]");
    expect(line).not.toHaveProperty("trace_id");
    expect(line).not.toHaveProperty("span_id");
    expect(line).not.toHaveProperty("correlation_id");
    expect(line.n).toBe(1);
    expect(line.query).toBe("[REDACTED]");
    expect(line.time).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/);
  });
});

describe("non-primitive field values", () => {
  it("are stringified and redacted", () => {
    const line = buildLogLine({
      service: "opencg-mcp-server",
      level: "info",
      message: "x",
      fields: { url: new URL("https://user:fake-pw@git.example.com/r.git"), err: new Error("Bearer abc") },
    });
    expect(line.url).toBe("https://[REDACTED]@git.example.com/r.git");
    expect(line.err).toBe("Error: Bearer [REDACTED]");
  });
});

describe("log", () => {
  let lines: string[];
  let restore: () => void;
  let spans: InMemorySpanExporter;

  beforeEach(() => {
    spans = installInMemoryExporterForTests({});
    lines = [];
    restore = captureLogLinesForTests(lines);
  });
  afterEach(() => restore());

  const parsed = () => lines.map((l) => JSON.parse(l) as Record<string, unknown>);

  it("writes to stderr, never stdout", () => {
    restore();
    const out = vi.spyOn(process.stdout, "write").mockImplementation(() => true);
    const err = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    try {
      log("warning", "hello");
      expect(out).not.toHaveBeenCalled();
      const written = String(err.mock.calls[0]?.[0]);
      expect(written.endsWith("\n")).toBe(true);
      expect(JSON.parse(written)).toMatchObject({
        level: "warning",
        service: "opencg-mcp-server",
        message: "hello",
      });
    } finally {
      out.mockRestore();
      err.mockRestore();
      restore = captureLogLinesForTests(lines);
    }
  });

  it("carries the active span's trace context", async () => {
    await withSpan("mcp.test", {}, async (span) => {
      log("info", "inside", {}, { correlationId: "c-1" });
      const [line] = parsed();
      expect(line!.trace_id).toBe(span.spanContext().traceId);
      expect(line!.span_id).toBe(span.spanContext().spanId);
      expect(line!.correlation_id).toBe("c-1");
    });
    expect(spans.getFinishedSpans()).toHaveLength(1);
  });

  it("exports the redacted record with its trace context when export is on", async () => {
    const records = installInMemoryLogExporterForTests({});
    await withSpan("mcp.test", {}, async (span) => {
      log("error", "failed with Bearer abcdefghijkl", { code: "error", text: "chunk" }, {
        correlationId: "c-9",
      });
      const [record] = records.getFinishedLogRecords();
      expect(record!.body).toBe("failed with Bearer [REDACTED]");
      expect(record!.severityText).toBe("ERROR");
      expect(record!.spanContext?.traceId).toBe(span.spanContext().traceId);
      expect(record!.attributes).toMatchObject({
        correlation_id: "c-9",
        code: "error",
        text: "[REDACTED]",
      });
      expect(record!.resource.attributes["service.name"]).toBe("opencg-mcp-server");
    });
  });
});

describe("log export switch", () => {
  afterEach(async () => {
    await shutdownTelemetry();
    installInMemoryExporterForTests({});
  });

  it("is off by default", () => {
    initTelemetry({ OTEL_EXPORTER_OTLP_ENDPOINT: "http://collector.invalid:4318" });
    expect(logExportInstalled()).toBe(false);
  });

  it.each(["true", "1", "YES", "on"])("is on for %s with an enabled endpoint", (value) => {
    initTelemetry({
      OTEL_EXPORTER_OTLP_ENDPOINT: "http://collector.invalid:4318",
      OPENCG__TELEMETRY__EXPORT_LOGS: value,
    });
    expect(logExportInstalled()).toBe(true);
  });

  it("stays off when the endpoint is disabled", () => {
    initTelemetry({ OTEL_EXPORTER_OTLP_ENDPOINT: "none", OPENCG__TELEMETRY__EXPORT_LOGS: "true" });
    expect(logExportInstalled()).toBe(false);
  });
});

describe("tool-call line", () => {
  let lines: string[];
  let restore: () => void;
  let server: HttpServer | null = null;

  beforeEach(() => {
    installInMemoryExporterForTests({});
    lines = [];
    restore = captureLogLinesForTests(lines);
  });
  afterEach(() => {
    restore();
    server?.close();
    server = null;
  });

  const config = () =>
    loadConfig({
      OPENCG__IDENTITY__PRINCIPAL: "t",
      OPENCG__IDENTITY__ROLES: "reader",
      OPENCG__PIPELINE__URL: "http://unused",
      OPENCG__ENVIRONMENT: "dev",
    });

  async function pipeline(status: number): Promise<string> {
    server = createServer((req, res) => {
      req.resume();
      req.on("end", () => {
        res.writeHead(status, { "content-type": "application/json" });
        res.end(status < 400 ? JSON.stringify({ fragments: [], usage: {} }) : '{"detail":"boom"}');
      });
    });
    await new Promise<void>((resolve) => server!.listen(0, "127.0.0.1", resolve));
    return `http://127.0.0.1:${(server!.address() as AddressInfo).port}`;
  }

  const toolLines = () =>
    lines.map((l) => JSON.parse(l) as Record<string, unknown>).filter((l) => l.message === "tool call");

  it("logs an ok call at info with trace and correlation IDs and no code", async () => {
    const ctx = { config: config(), pipeline: new PipelineClient(await pipeline(200)), correlationId: "c-ok" };
    await instrumentedCallTool("opencg/retrieve_for_context", { query: "amber-context protocol" }, ctx);
    const [line] = toolLines();
    expect(line).toMatchObject({
      level: "info",
      tool: "retrieve_for_context",
      outcome: "ok",
      auth_method: "none",
      correlation_id: "c-ok",
    });
    expect(line).not.toHaveProperty("code");
    expect(line!.trace_id).toMatch(/^[0-9a-f]{32}$/);
    expect(typeof line!.duration_ms).toBe("number");
    expect(lines.join("\n")).not.toContain("amber-context");
  });

  it("logs a rejected call with its code and none of its arguments", async () => {
    const ctx = { config: config(), pipeline: new PipelineClient("http://127.0.0.1:1"), correlationId: "c-rej" };
    await expect(
      instrumentedCallTool("opencg/retrieve_for_context", { query: "amber-context protocol", top_k: 999 }, ctx),
    ).rejects.toThrow();
    const [line] = toolLines();
    expect(line).toMatchObject({
      level: "info",
      tool: "retrieve_for_context",
      outcome: "rejected",
      code: "invalid_arguments",
      correlation_id: "c-rej",
    });
    expect(line!.trace_id).toMatch(/^[0-9a-f]{32}$/);
    expect(lines.join("\n")).not.toContain("amber-context");
    expect(lines.join("\n")).not.toContain("999");
  });

  it("logs an error call at warning without the error message", async () => {
    const ctx = { config: config(), pipeline: new PipelineClient(await pipeline(500)), correlationId: "c-err" };
    await expect(
      instrumentedCallTool("opencg/retrieve_for_context", { query: "q" }, ctx),
    ).rejects.toThrow(/pipeline 500/);
    const [line] = toolLines();
    expect(line).toMatchObject({ level: "warning", outcome: "error", code: "error" });
    expect(lines.join("\n")).not.toContain("boom");
  });
});
