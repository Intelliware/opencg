// @vitest-environment node
import { afterEach, describe, expect, it, vi } from "vitest";

import { PipelineAuthError } from "@/lib/auth/errors";

const pipelineFetch = vi.fn();
vi.mock("@/lib/api", () => ({ pipelineFetch: (...args: unknown[]) => pipelineFetch(...args) }));

const { GET } = await import("./route");

const list = () => new Request("http://localhost:3000/api/proxy/sandbox/models");

afterEach(() => pipelineFetch.mockReset());

describe("GET /api/proxy/sandbox/models", () => {
  it("passes the list through, uncached", async () => {
    pipelineFetch.mockResolvedValue(Response.json([{ id: "gemma_cloud" }]));
    const res = await GET(list());
    expect(res.status).toBe(200);
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(await res.json()).toEqual([{ id: "gemma_cloud" }]);
    expect(pipelineFetch.mock.calls[0][0]).toBe("/sandbox/models");
  });

  it("passes a refusal's status and body through", async () => {
    pipelineFetch.mockResolvedValue(Response.json({ detail: { code: "forbidden" } }, { status: 403 }));
    const res = await GET(list());
    expect(res.status).toBe(403);
    expect(await res.json()).toEqual({ detail: { code: "forbidden" } });
  });

  it("answers 502 when the pipeline is unreachable", async () => {
    pipelineFetch.mockRejectedValue(new Error("down"));
    const res = await GET(list());
    expect(res.status).toBe(502);
    expect((await res.json()).detail.code).toBe("pipeline_unreachable");
  });

  it("turns a missing session into the auth response", async () => {
    pipelineFetch.mockRejectedValue(new PipelineAuthError(403, "list the sandbox models"));
    const res = await GET(list());
    expect(res.status).toBe(403);
  });
});
