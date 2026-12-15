// @vitest-environment node
import { afterEach, describe, expect, it, vi } from "vitest";

import { PipelineAuthError } from "@/lib/auth/errors";

const pipelineFetch = vi.fn();
vi.mock("@/lib/api", () => ({ pipelineFetch: (...args: unknown[]) => pipelineFetch(...args) }));

const { POST } = await import("./route");

const run = (controller = new AbortController()) =>
  new Request("http://localhost:3000/api/proxy/sandbox/agent", {
    method: "POST",
    body: JSON.stringify({ goal: "g", input: "i" }),
    signal: controller.signal,
  });

afterEach(() => pipelineFetch.mockReset());

describe("POST /api/proxy/sandbox/agent", () => {
  it("streams the upstream body without buffering and forwards the abort signal", async () => {
    let push: (s: string) => void = () => {};
    const stream = new ReadableStream<Uint8Array>({
      start(c) {
        push = (s) => c.enqueue(new TextEncoder().encode(s));
      },
    });
    pipelineFetch.mockResolvedValue(
      new Response(stream, { status: 200, headers: { "content-type": "text/event-stream" } }),
    );
    const controller = new AbortController();
    const res = await POST(run(controller));
    expect(res.status).toBe(200);
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(res.headers.get("content-type")).toBe("text/event-stream");
    // the first event is readable before the upstream finishes
    push("event: start\ndata: {}\n\n");
    const reader = res.body!.getReader();
    const first = await reader.read();
    expect(new TextDecoder().decode(first.value)).toContain("event: start");
    const [path, , init] = pipelineFetch.mock.calls[0];
    expect(path).toBe("/sandbox/agent");
    expect(init.method).toBe("POST");
    expect(init.signal).toBeInstanceOf(AbortSignal);
    await reader.cancel();
  });

  it("passes refusals through with Retry-After", async () => {
    pipelineFetch.mockResolvedValue(
      Response.json(
        { detail: { code: "sandbox_rate_limited", message: "m" } },
        { status: 429, headers: { "retry-after": "120" } },
      ),
    );
    const res = await POST(run());
    expect(res.status).toBe(429);
    expect(res.headers.get("retry-after")).toBe("120");
    expect((await res.json()).detail.code).toBe("sandbox_rate_limited");
  });

  it("turns a pipeline 403 into the permission-denied body", async () => {
    pipelineFetch.mockRejectedValue(new PipelineAuthError(403, "run an agent in the sandbox"));
    const res = await POST(run());
    expect(res.status).toBe(403);
    expect((await res.json()).error).toBe("permission_denied");
  });

  it("answers 502 when the pipeline is unreachable", async () => {
    pipelineFetch.mockRejectedValue(new TypeError("fetch failed"));
    const res = await POST(run());
    expect(res.status).toBe(502);
  });
});
