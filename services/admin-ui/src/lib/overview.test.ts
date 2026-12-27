// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MemoryStore, setSessionStoreForTests } from "@/lib/auth/store";

vi.mock("next/headers", () => ({
  cookies: async () => ({ get: () => undefined }),
  headers: async () => new Headers(),
}));
vi.mock("next/navigation", () => ({
  forbidden: () => {
    throw new Error("NEXT_FORBIDDEN");
  },
  redirect: (url: string) => {
    throw new Error(`NEXT_REDIRECT ${url}`);
  },
}));
vi.mock("@/lib/auth/oidc", () => ({ refreshTokens: vi.fn() }));

// React's cache() is a pass-through outside a server render; memoise like a
// render does, with a store the test can reset to begin a "new render".
const renderCache = new Map<unknown, unknown>();
vi.mock("react", async (importOriginal) => ({
  ...(await importOriginal<typeof import("react")>()),
  cache: <T extends (...args: never[]) => unknown>(fn: T) =>
    ((...args: never[]) => {
      if (!renderCache.has(fn)) renderCache.set(fn, fn(...args));
      return renderCache.get(fn);
    }) as T,
}));

const reads = await import("./overview");

const fetchMock = vi.fn<typeof fetch>();
const paths = () => fetchMock.mock.calls.map(([url]) => String(url).replace("http://pipeline:8000", ""));

beforeEach(() => {
  setSessionStoreForTests(new MemoryStore());
  renderCache.clear();
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

describe("overview reads", () => {
  it("make one call per path however many cards read it in one render", async () => {
    fetchMock.mockImplementation(async () => Response.json({ items: [], total: 0 }));
    await Promise.all([
      reads.readAudits(), // Queries card
      reads.readAudits(), // chart
      reads.readAudits(), // Recent queries
      reads.readAudits(), // checklist
      reads.readEntityTotal(),
      reads.readEntityTotal(),
    ]);
    expect(paths()).toEqual(["/audit/recent?limit=200", "/entities?limit=1"]);
    renderCache.clear(); // the next render reads again
    await reads.readAudits();
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("read the expected endpoint and parse the data", async () => {
    fetchMock.mockImplementation(async (url) => {
      const path = String(url);
      if (path.includes("/entities/sources")) return Response.json({ items: [{ source: "git", count: 7 }], total: 7 });
      if (path.includes("/entities?")) return Response.json({ items: [], total: 7573, limit: 1, offset: 0 });
      if (path.includes("/graph/edges")) return Response.json({ items: [], total: 781 });
      if (path.includes("/connectors")) return Response.json([{ name: "git", supported: true }]);
      if (path.includes("/runs/recent")) return Response.json([{ run_id: "r1", connector: "git", status: "succeeded", started_at: "x" }]);
      return Response.json({ items: [{ id: 1 }] });
    });
    expect(await reads.readEntityTotal()).toEqual({ ok: true, data: 7573 });
    expect(await reads.readEntitySources()).toEqual({ ok: true, data: [{ source: "git", count: 7 }] });
    expect(await reads.readCandidateTotal()).toEqual({ ok: true, data: 781 });
    expect(await reads.readConnectors()).toEqual({ ok: true, data: [{ name: "git", supported: true }] });
    expect(await reads.readRecentRuns()).toMatchObject({ ok: true, data: [{ run_id: "r1" }] });
    expect(await reads.readAudits()).toEqual({ ok: true, data: [{ id: 1 }] });
    expect(paths()).toContain("/graph/edges?state=candidate&limit=1");
    expect(paths()).toContain("/ingestion/runs/recent");
  });

  it("classify a refused connection as unreachable", async () => {
    fetchMock.mockRejectedValue(new TypeError("fetch failed"));
    expect(await reads.readEntityTotal()).toEqual({ ok: false, service: "pipeline", reason: "unreachable" });
  });

  it("classify a non-OK status as an error", async () => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 500 }));
    expect(await reads.readAudits()).toEqual({ ok: false, service: "pipeline", reason: "error" });
  });

  it("classify an answer that isn't the expected shape as an error", async () => {
    fetchMock.mockResolvedValue(Response.json({ nope: true }));
    expect(await reads.readEntityTotal()).toEqual({ ok: false, service: "pipeline", reason: "error" });
    renderCache.clear();
    fetchMock.mockResolvedValue(new Response("<html>", { status: 200 }));
    expect(await reads.readAudits()).toEqual({ ok: false, service: "pipeline", reason: "error" });
  });

  it("classify a slow read as a timeout, with a 5 s limit", async () => {
    fetchMock.mockRejectedValue(new DOMException("The operation timed out.", "TimeoutError"));
    expect(await reads.readCandidateTotal()).toEqual({ ok: false, service: "pipeline", reason: "timeout" });
    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect(init.signal).toBeInstanceOf(AbortSignal);
    expect(reads.OVERVIEW_READ_TIMEOUT_MS).toBe(5000);
  });

  it("name ingestion for the /ingestion/* reads, and the pipeline otherwise", async () => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 502 }));
    expect(await reads.readConnectors()).toEqual({ ok: false, service: "ingestion", reason: "error" });
    expect(await reads.readRecentRuns()).toEqual({ ok: false, service: "ingestion", reason: "error" });
    expect(await reads.readEntitySources()).toEqual({ ok: false, service: "pipeline", reason: "error" });
  });

  it("let a 401 or 403 reach pageRead() instead of becoming a card error", async () => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 403 }));
    await expect(reads.readAudits()).rejects.toThrow("NEXT_FORBIDDEN");
    renderCache.clear();
    fetchMock.mockResolvedValue(new Response("{}", { status: 401 }));
    await expect(reads.readConnectors()).rejects.toThrow(/NEXT_REDIRECT|requires a token/);
  });
});
