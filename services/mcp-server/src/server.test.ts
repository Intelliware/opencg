import { createServer, type Server as HttpServer } from "node:http";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { request as undiciRequest } from "undici";
import { afterEach, describe, expect, it } from "vitest";
import { Authenticator } from "./auth.js";
import { loadConfig } from "./config.js";
import { buildMcpServer, handleMcpHttp } from "./server.js";

function ctx(httpToken: string | null = null) {
  const config = loadConfig({
    OPENCG__IDENTITY__PRINCIPAL: "t",
    OPENCG__IDENTITY__ROLES: "reader",
    OPENCG__PIPELINE__URL: "http://unused",
    OPENCG__ENVIRONMENT: "dev",
    ...(httpToken ? { OPENCG__MCP__HTTP_TOKEN: httpToken } : {}),
  });
  const pipeline = {
    retrieve: async () => ({}),
    traverse: async () => ({ nodes: [], edges: [] }),
    health: async () => true,
  } as never;
  return { config, pipeline, authenticator: new Authenticator(config) };
}

const FIVE_TOOLS = [
  "opencg/get_entity",
  "opencg/retrieve_for_context",
  "opencg/search",
  "opencg/submit_feedback",
  "opencg/traverse_graph",
];

describe("buildMcpServer", () => {
  it("advertises the five opencg tools over an in-memory client", async () => {
    const server = buildMcpServer(ctx());
    const [clientTransport, serverTransport] = InMemoryTransport.createLinkedPair();
    await server.connect(serverTransport);
    const client = new Client({ name: "test", version: "0" }, { capabilities: {} });
    await client.connect(clientTransport);
    const { tools } = await client.listTools();
    expect(tools.map((t) => t.name).sort()).toEqual([...FIVE_TOOLS].sort());
    await client.close();
  });
});

describe("handleMcpHttp", () => {
  let http: HttpServer | null = null;

  afterEach(() => {
    http?.close();
    http = null;
  });

  async function start(token: string | null) {
    const c = ctx(token);
    http = createServer((req, res) => {
      if ((req.url ?? "").split("?")[0] === "/mcp") void handleMcpHttp(req, res, c);
      else {
        res.writeHead(404);
        res.end();
      }
    });
    await new Promise<void>((resolve) => http!.listen(0, resolve));
    const addr = http!.address();
    const port = typeof addr === "object" && addr ? addr.port : 0;
    return `http://127.0.0.1:${port}/mcp`;
  }

  const initBody = JSON.stringify({
    jsonrpc: "2.0",
    id: 1,
    method: "initialize",
    params: { protocolVersion: "2024-11-05", capabilities: {}, clientInfo: { name: "t", version: "0" } },
  });
  const headers = { "content-type": "application/json", accept: "application/json, text/event-stream" };

  it("completes initialize then tools/list over a session (open mode)", async () => {
    const url = await start(null);
    const res = await undiciRequest(url, { method: "POST", headers, body: initBody });
    expect(res.statusCode).toBe(200);
    const sessionId = res.headers["mcp-session-id"] as string | undefined;
    expect(sessionId).toBeTruthy();
    expect(await res.body.text()).toContain("opencg");

    // Follow-up request on the same session must reach an initialized server.
    const res2 = await undiciRequest(url, {
      method: "POST",
      headers: { ...headers, "mcp-session-id": sessionId! },
      body: JSON.stringify({ jsonrpc: "2.0", id: 2, method: "tools/list" }),
    });
    expect(res2.statusCode).toBe(200);
    const text2 = await res2.body.text();
    for (const tool of FIVE_TOOLS) expect(text2).toContain(tool);
  });

  it("rejects a follow-up with no/unknown session", async () => {
    const url = await start(null);
    const res = await undiciRequest(url, {
      method: "POST",
      headers,
      body: JSON.stringify({ jsonrpc: "2.0", id: 9, method: "tools/list" }),
    });
    expect(res.statusCode).toBe(400);
    await res.body.text();
  });

  it("returns 401 when a token is set and the bearer is missing", async () => {
    const url = await start("s3cret");
    const res = await undiciRequest(url, { method: "POST", headers, body: initBody });
    expect(res.statusCode).toBe(401);
    await res.body.text();
  });

  it("accepts the request when the correct bearer is provided", async () => {
    const url = await start("s3cret");
    const res = await undiciRequest(url, {
      method: "POST",
      headers: { ...headers, authorization: "Bearer s3cret" },
      body: initBody,
    });
    expect(res.statusCode).toBe(200);
    expect(await res.body.text()).toContain("serverInfo");
  });
});

describe("toolResult (improve-retrieval-basics D7)", () => {
  it("keeps usage out of retrieve_for_context's text and puts it in _meta", async () => {
    const { toolResult } = await import("./server.js");
    const usage = { total_tokens_in: 3, total_tokens_out: 0, total_latency_ms: 9, by_stage: [] };
    const result = toolResult("opencg/retrieve_for_context", {
      correlation_id: "c1",
      fragments: [{ entity_id: "e1", text: "t" }],
      usage,
      final_context_hash: "h",
    });
    expect(Object.keys(JSON.parse(result.content[0]!.text)).sort()).toEqual([
      "correlation_id",
      "fragments",
    ]);
    expect(result._meta).toEqual({ "opencg/usage": usage, "opencg/final_context_hash": "h" });
  });

  it("puts the pipeline's coverage in the text the model reads (add-answerability-check)", async () => {
    const { toolResult } = await import("./server.js");
    const usage = { total_tokens_in: 3, total_tokens_out: 0, total_latency_ms: 9, by_stage: [] };
    const coverage = {
      level: "partial",
      terms: [
        { term: "Kestrel", fragments: 0 },
        { term: "fee", fragments: 2 },
      ],
      term_coverage: 0.5,
      top_dense_score: 0.71,
      note: 'No fragment mentions "Kestrel". If the answer depends on them, say you cannot find it rather than give a nearby value.',
    };
    const result = toolResult("opencg/retrieve_for_context", {
      correlation_id: "c1",
      fragments: [{ entity_id: "e1", text: "t" }],
      coverage,
      usage,
      final_context_hash: "h",
    });
    const text = JSON.parse(result.content[0]!.text);
    expect(Object.keys(text).sort()).toEqual(["correlation_id", "coverage", "fragments"]);
    expect(text.coverage).toEqual(coverage);
    expect(result._meta).toEqual({ "opencg/usage": usage, "opencg/final_context_hash": "h" });
  });

  it("leaves coverage out of the text when the pipeline returns null", async () => {
    const { toolResult } = await import("./server.js");
    const result = toolResult("opencg/retrieve_for_context", {
      correlation_id: "c1",
      fragments: [],
      coverage: null,
      usage: { total_tokens_in: 0, total_tokens_out: 0, total_latency_ms: 1, by_stage: [] },
      final_context_hash: "h",
    });
    expect(result.content[0]!.text).toBe(
      JSON.stringify({ correlation_id: "c1", fragments: [] }, null, 2),
    );
  });

  it("puts the pipeline's routing in the text the model reads (add-structured-data-routing)", async () => {
    const { toolResult } = await import("./server.js");
    const usage = { total_tokens_in: 3, total_tokens_out: 0, total_latency_ms: 9, by_stage: [] };
    const coverage = {
      level: "none",
      terms: [],
      term_coverage: null,
      top_dense_score: null,
      note: "No fragments were returned for this question. Say you cannot find the answer rather than guess.",
    };
    const routing = {
      server: "auto-ontology",
      tool: "ask",
      description: "Deposits and lending data",
      status: "forwarded",
      note: 'openCG asked the structured-data server "auto-ontology" this question as you; its answer is in "result".',
      result: "1,204 accounts",
      truncated: false,
    };
    const result = toolResult("opencg/retrieve_for_context", {
      correlation_id: "c1",
      fragments: [],
      coverage,
      routing,
      usage,
      final_context_hash: "h",
    });
    const text = JSON.parse(result.content[0]!.text);
    expect(Object.keys(text)).toEqual(["correlation_id", "fragments", "coverage", "routing"]);
    expect(text.routing).toEqual(routing);
    expect(result._meta).toEqual({ "opencg/usage": usage, "opencg/final_context_hash": "h" });
  });

  it("leaves routing out of the text when the pipeline returns null", async () => {
    const { toolResult } = await import("./server.js");
    const result = toolResult("opencg/retrieve_for_context", {
      correlation_id: "c1",
      fragments: [],
      coverage: null,
      routing: null,
      usage: { total_tokens_in: 0, total_tokens_out: 0, total_latency_ms: 1, by_stage: [] },
      final_context_hash: "h",
    });
    expect(Object.keys(JSON.parse(result.content[0]!.text))).toEqual(["correlation_id", "fragments"]);
  });

  it("lists retrieve_for_context without any mention of coverage or routing", async () => {
    const { TOOL_DEFINITIONS } = await import("./tools.js");
    const tool = TOOL_DEFINITIONS.find((t) => t.name === "opencg/retrieve_for_context")!;
    expect(JSON.stringify(tool).toLowerCase()).not.toContain("coverage");
    expect(JSON.stringify(tool).toLowerCase()).not.toContain("routing");
  });

  it("passes fragment versions through to the text the model reads", async () => {
    const { toolResult } = await import("./server.js");
    const version = {
      document_id: "fee",
      version: "1.5",
      effective: "2026-09-01",
      status: "current",
      supersedes: ["fee-v1"],
      superseded_by: [],
    };
    const result = toolResult("opencg/retrieve_for_context", {
      correlation_id: "c1",
      fragments: [{ entity_id: "e1", text: "t", version }, { entity_id: "e2", text: "u" }],
      usage: { total_tokens_in: 0, total_tokens_out: 0, total_latency_ms: 1, by_stage: [] },
      final_context_hash: "h",
    });
    const [first, second] = JSON.parse(result.content[0]!.text).fragments;
    expect(first.version).toEqual(version);
    expect(second).not.toHaveProperty("version");
  });

  it("leaves other tools' results whole", async () => {
    const { toolResult } = await import("./server.js");
    const result = toolResult("opencg/traverse_graph", { nodes: [], edges: [] });
    expect(JSON.parse(result.content[0]!.text)).toEqual({ nodes: [], edges: [] });
    expect(result._meta).toBeUndefined();
  });

  it("maps validation and pipeline 422 errors to invalid_arguments", async () => {
    const { toolErrorCode } = await import("./server.js");
    const { ToolValidationError } = await import("./tools.js");
    const { PipelineRequestError } = await import("./pipeline-client.js");
    expect(toolErrorCode(new ToolValidationError("x"))).toBe("invalid_arguments");
    expect(
      toolErrorCode(
        new PipelineRequestError(422, JSON.stringify({ detail: { code: "invalid_arguments" } })),
      ),
    ).toBe("invalid_arguments");
    expect(toolErrorCode(new PipelineRequestError(422, "{}"))).toBe("error");
  });
});
