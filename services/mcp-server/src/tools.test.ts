import { describe, expect, it } from "vitest";
import {
  ConceptNotFoundError,
  NotImplementedInMvpError,
  TOOL_DEFINITIONS,
  callTool,
} from "./tools.js";
import { loadConfig } from "./config.js";
import type { PipelineClient } from "./pipeline-client.js";
import { PipelineRequestError } from "./pipeline-client.js";

const config = loadConfig({
  OPENCG__IDENTITY__PRINCIPAL: "alice",
  OPENCG__IDENTITY__ROLES: "reader",
  OPENCG__PIPELINE__URL: "http://unused",
});

class FakePipeline {
  public lastRequest: any = null;
  public traverseError: Error | null = null;
  async retrieve(req: any) {
    this.lastRequest = req;
    return {
      correlation_id: req.correlation_id,
      fragments: [],
      usage: { total_tokens_in: 0, total_tokens_out: 0, total_latency_ms: 1, by_stage: [] },
      final_context_hash: "deadbeef",
    };
  }
  async health() {
    return true;
  }
  async traverse(req: any) {
    this.lastRequest = req;
    if (this.traverseError) throw this.traverseError;
    return {
      nodes: [{ concept_id: req.concept_id, name: "Start" }],
      edges: [],
    };
  }
}

describe("tools/list", () => {
  it("includes all five v0 tools, all under opencg/ namespace", () => {
    const names = TOOL_DEFINITIONS.map((t) => t.name);
    expect(names).toContain("opencg/retrieve_for_context");
    expect(names).toContain("opencg/search");
    expect(names).toContain("opencg/get_entity");
    expect(names).toContain("opencg/traverse_graph");
    expect(names).toContain("opencg/submit_feedback");
    for (const t of TOOL_DEFINITIONS) {
      expect(t.name.startsWith("opencg/")).toBe(true);
      expect(t.inputSchema).toBeTypeOf("object");
    }
  });
});

describe("retrieve_for_context", () => {
  it("propagates identity and generates a correlation id when none supplied", async () => {
    const pipeline = new FakePipeline() as unknown as PipelineClient;
    const result = await callTool(
      "opencg/retrieve_for_context",
      { query: "hello" },
      { config, pipeline },
    );
    const sent = (pipeline as any).lastRequest;
    expect(sent.identity.principal).toBe("alice");
    expect(sent.identity.tenant).toBe("default");
    expect(sent.identity.roles).toEqual(["reader"]);
    expect(sent.correlation_id).toBeTypeOf("string");
    expect((result as any).correlation_id).toEqual(sent.correlation_id);
  });

  it("preserves a caller-supplied correlation id", async () => {
    const pipeline = new FakePipeline() as unknown as PipelineClient;
    await callTool(
      "opencg/retrieve_for_context",
      { query: "hello" },
      { config, pipeline, correlationId: "cid-123" },
    );
    expect((pipeline as any).lastRequest.correlation_id).toBe("cid-123");
  });

  it("rejects empty queries", async () => {
    const pipeline = new FakePipeline() as unknown as PipelineClient;
    await expect(
      callTool("opencg/retrieve_for_context", { query: " " }, { config, pipeline }),
    ).rejects.toThrow(/required/);
  });
});

describe("stub tools", () => {
  it.each([
    "opencg/search",
    "opencg/get_entity",
    "opencg/submit_feedback",
  ])("%s throws NotImplementedInMvpError", async (name) => {
    const pipeline = new FakePipeline() as unknown as PipelineClient;
    await expect(callTool(name, {}, { config, pipeline })).rejects.toBeInstanceOf(
      NotImplementedInMvpError,
    );
  });
});

describe("traverse_graph", () => {
  it("forwards traversal arguments and returns the pipeline payload", async () => {
    const pipeline = new FakePipeline() as unknown as PipelineClient;
    const result = await callTool(
      "opencg/traverse_graph",
      {
        concept_id: "c1",
        types: ["depends_on"],
        depth: 3,
        limit: 25,
        include_candidates: true,
      },
      { config, pipeline },
    );

    expect((pipeline as any).lastRequest).toEqual({
      concept_id: "c1",
      types: ["depends_on"],
      depth: 3,
      limit: 25,
      include_candidates: true,
    });
    expect((result as any).nodes[0].concept_id).toBe("c1");
  });

  it("maps a pipeline 404 to concept_not_found", async () => {
    const fake = new FakePipeline();
    fake.traverseError = new PipelineRequestError(404, '{"detail":"not found"}');
    const pipeline = fake as unknown as PipelineClient;

    await expect(
      callTool(
        "opencg/traverse_graph",
        { concept_id: "missing" },
        { config, pipeline },
      ),
    ).rejects.toBeInstanceOf(ConceptNotFoundError);
  });

  it("rejects a missing concept id", async () => {
    const pipeline = new FakePipeline() as unknown as PipelineClient;
    await expect(
      callTool("opencg/traverse_graph", {}, { config, pipeline }),
    ).rejects.toThrow(/concept_id/);
  });
});

describe("retrieve_for_context top_k", () => {
  const ctx = (pipeline: FakePipeline) => ({
    config,
    pipeline: pipeline as unknown as PipelineClient,
  });

  it("advertises 1 to 200", () => {
    const tool = TOOL_DEFINITIONS.find((t) => t.name === "opencg/retrieve_for_context")!;
    const topK = (tool.inputSchema.properties as any).top_k;
    expect([topK.minimum, topK.maximum]).toEqual([1, 200]);
  });

  it.each([1, 200])("forwards %j", async (top_k) => {
    const pipeline = new FakePipeline();
    await callTool("opencg/retrieve_for_context", { query: "q", top_k }, ctx(pipeline));
    expect(pipeline.lastRequest.top_k).toBe(top_k);
  });

  it.each([0, 201, 2.5, "10"])("rejects %j without calling the pipeline", async (top_k) => {
    const pipeline = new FakePipeline();
    await expect(
      callTool("opencg/retrieve_for_context", { query: "q", top_k }, ctx(pipeline)),
    ).rejects.toMatchObject({ code: "invalid_arguments" });
    expect(pipeline.lastRequest).toBeNull();
  });
});

describe("retrieve_for_context filters (improve-retrieval-basics D6)", () => {
  const ctx = (pipeline: FakePipeline) => ({
    config,
    pipeline: pipeline as unknown as PipelineClient,
  });

  it("declares only source and classification", () => {
    const tool = TOOL_DEFINITIONS.find((t) => t.name === "opencg/retrieve_for_context")!;
    const filters = (tool.inputSchema.properties as any).filters;
    expect(Object.keys(filters.properties).sort()).toEqual(["classification", "source"]);
    expect(filters.additionalProperties).toBe(false);
  });

  it("advertises the same non-empty rule the call enforces", () => {
    const tool = TOOL_DEFINITIONS.find((t) => t.name === "opencg/retrieve_for_context")!;
    const filters = (tool.inputSchema.properties as any).filters;
    for (const key of ["source", "classification"]) {
      expect(filters.properties[key]).toEqual({
        oneOf: [
          { type: "string", minLength: 1 },
          { type: "array", minItems: 1, items: { type: "string", minLength: 1 } },
        ],
      });
    }
  });

  it("forwards valid filters", async () => {
    const pipeline = new FakePipeline();
    await callTool(
      "opencg/retrieve_for_context",
      { query: "q", filters: { classification: ["public", "internal"], source: "git" } },
      ctx(pipeline),
    );
    expect(pipeline.lastRequest.filters).toEqual({
      classification: ["public", "internal"],
      source: "git",
    });
  });

  it.each([
    [{ owner: "x" }],
    [{ source: 3 }],
    [{ source: "" }],
    [{ classification: [] }],
    [{ classification: ["public", ""] }],
    [["source"]],
  ])(
    "rejects %j without calling the pipeline",
    async (filters) => {
      const pipeline = new FakePipeline();
      await expect(
        callTool("opencg/retrieve_for_context", { query: "q", filters }, ctx(pipeline)),
      ).rejects.toMatchObject({ code: "invalid_arguments" });
      expect(pipeline.lastRequest).toBeNull();
    },
  );
});

describe("retrieve_for_context include_superseded (add-supersession-aware-retrieval D7)", () => {
  const ctx = (pipeline: FakePipeline) => ({
    config,
    pipeline: pipeline as unknown as PipelineClient,
  });

  it("advertises a boolean that defaults to false", () => {
    const tool = TOOL_DEFINITIONS.find((t) => t.name === "opencg/retrieve_for_context")!;
    const arg = (tool.inputSchema.properties as any).include_superseded;
    expect([arg.type, arg.default]).toEqual(["boolean", false]);
    expect(arg.description).toMatch(/earlier versions/);
  });

  it.each([true, false])("forwards %j", async (include_superseded) => {
    const pipeline = new FakePipeline();
    await callTool(
      "opencg/retrieve_for_context",
      { query: "q", include_superseded },
      ctx(pipeline),
    );
    expect(pipeline.lastRequest.include_superseded).toBe(include_superseded);
  });

  it("sends no key when the caller leaves it out", async () => {
    const pipeline = new FakePipeline();
    await callTool("opencg/retrieve_for_context", { query: "q" }, ctx(pipeline));
    expect(pipeline.lastRequest).not.toHaveProperty("include_superseded");
  });

  it.each(["yes", "true", 1, null])("rejects %j without calling the pipeline", async (value) => {
    const pipeline = new FakePipeline();
    await expect(
      callTool(
        "opencg/retrieve_for_context",
        { query: "q", include_superseded: value },
        ctx(pipeline),
      ),
    ).rejects.toMatchObject({ code: "invalid_arguments" });
    expect(pipeline.lastRequest).toBeNull();
  });
});
