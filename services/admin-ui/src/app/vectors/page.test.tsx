import { renderToString } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { VectorSearchResult } from "@/lib/api";
import { PipelineAuthError } from "@/lib/auth/errors";

const vectorSearch = vi.fn();
vi.mock("@/lib/api", () => ({
  getReadyz: vi.fn(async () => ({ status: "ok", tenant: "acme", embedding_model: "nomic-embed-text", vector_size: 768 })),
  vectorSearch: (...args: unknown[]) => vectorSearch(...args),
}));
// pageRead turns a 401 or 403 into navigation; here it only has to pass reads through.
vi.mock("@/lib/auth/interrupts", () => ({ pageRead: <T,>(read: () => Promise<T>) => read() }));
const session = { value: null as { tenant?: string } | null };
vi.mock("@/lib/auth/request", async (original) => ({
  ...(await original<typeof import("@/lib/auth/request")>()),
  currentSession: async () => session.value,
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }) }));
const fetchSite = { value: "same-origin" as string | null };
vi.mock("next/headers", () => ({
  headers: async () => new Headers(fetchSite.value ? { "sec-fetch-site": fetchSite.value } : {}),
}));

import VectorsPage from "./page";

const result: VectorSearchResult = {
  hits: [
    {
      entity_id: "ent-1",
      score: 0.91,
      source: "git",
      source_uri: "git://handbook/fees.md",
      title: "Fee schedule for card accounts",
      classification: "internal",
      snippet: "Annual fees are waived in the first year.",
    },
  ],
  model: "nomic-embed-text",
  provider: "ollama",
  tokens_in: 4,
  cost_usd: 0,
};

async function renderPage(searchParams: { q?: string | string[]; k?: string | string[] }) {
  return renderToString(await VectorsPage({ searchParams: Promise.resolve(searchParams) }));
}

beforeEach(() => {
  vectorSearch.mockReset();
  fetchSite.value = "same-origin";
  session.value = null;
});

describe("the vector page tenant", () => {
  it("shows the deployment tenant from /readyz when nobody is signed in", async () => {
    expect(await renderPage({})).toContain("tenant: <!-- -->acme");
  });

  it("shows the signed-in caller's tenant over the deployment tenant", async () => {
    session.value = { tenant: "default" };
    expect(await renderPage({})).toContain("tenant: <!-- -->default");
  });
});

describe("the vector page with a hand-off", () => {
  it("runs the search once, on the server, so the results are in the first render", async () => {
    vectorSearch.mockResolvedValue(result);
    const html = await renderPage({ q: "fee schedule" });
    expect(vectorSearch).toHaveBeenCalledOnce();
    expect(vectorSearch).toHaveBeenCalledWith({ query: "fee schedule", top_k: 10 });
    expect(html).toContain("Fee schedule for card accounts");
    expect(html).toContain('value="fee schedule"');
  });

  it("searches for nothing without q", async () => {
    const html = await renderPage({});
    expect(vectorSearch).not.toHaveBeenCalled();
    // The usage line renders only with a response.
    expect(html).not.toContain("Query tokens");
  });

  it("ignores a q that is only spaces", async () => {
    await renderPage({ q: "   " });
    expect(vectorSearch).not.toHaveBeenCalled();
  });

  it("shows a 403 as the inline permission notice, not the forbidden page", async () => {
    vectorSearch.mockRejectedValue(new PipelineAuthError(403, "run a vector search"));
    const html = await renderPage({ q: "fees" });
    expect(html).toContain("You don&#x27;t have permission to run a vector search.");
  });

  it("leaves a 401 to pageRead, which sends the user to sign in", async () => {
    vectorSearch.mockRejectedValue(new PipelineAuthError(401, "run a vector search"));
    await expect(renderPage({ q: "fees" })).rejects.toBeInstanceOf(PipelineAuthError);
  });

  it("shows any other failure as a failed search", async () => {
    vectorSearch.mockRejectedValue(new TypeError("fetch failed"));
    expect(await renderPage({ q: "fees" })).toContain("Search failed — see pipeline logs.");
    vectorSearch.mockResolvedValue(null);
    expect(await renderPage({ q: "fees" })).toContain("Search failed — see pipeline logs.");
  });

  it("runs a search the user asked for from the address bar or a bookmark", async () => {
    fetchSite.value = "none";
    vectorSearch.mockResolvedValue(result);
    await renderPage({ q: "fees" });
    expect(vectorSearch).toHaveBeenCalledOnce();
  });

  it.each(["cross-site", "same-site", null])(
    "only fills in a search from a %s link, without running it",
    async (site) => {
      fetchSite.value = site;
      const html = await renderPage({ q: "fees" });
      expect(vectorSearch).not.toHaveBeenCalled();
      expect(html).toContain('value="fees"');
      expect(html).toContain("Press Search to run it.");
      expect(html).not.toContain("Query tokens");
    },
  );

  it.each([
    [undefined, 10],
    ["20", 20],
    ["1", 1],
    ["100", 100],
    ["0", 1],
    ["-5", 1],
    ["500", 100],
    ["7.9", 7],
    ["many", 10],
    [["30", "40"], 30],
  ])("runs the search with k=%j as top_k %d", async (k, topK) => {
    vectorSearch.mockResolvedValue(result);
    await renderPage({ q: "fees", k });
    expect(vectorSearch).toHaveBeenCalledWith({ query: "fees", top_k: topK });
  });

  it("fills the form's result count from k", async () => {
    vectorSearch.mockResolvedValue(result);
    expect(await renderPage({ q: "fees", k: "500" })).toMatch(/name="top_k"[^>]*value="100"/);
  });

  it("shows the results grouped by document, in plain labels, with More like this keeping k", async () => {
    vectorSearch.mockResolvedValue(result);
    const html = await renderPage({ q: "fees", k: "20" });
    expect(html).toContain("1 passage from 1 document");
    expect(html).toContain('href="/entities/ent-1"');
    expect(html).toContain(`href="/vectors?q=${encodeURIComponent("Annual fees are waived in the first year.")}&amp;k=20"`);
    for (const label of ["Embedding model", "Provider", "Query tokens", "Estimated cost"]) expect(html).toContain(label);
    expect(html).not.toContain("tokens_in");
  });

  it("keys the explorer afresh on every render, so a repeated hand-off replaces a search typed since", async () => {
    vectorSearch.mockResolvedValue(result);
    const keys = await Promise.all(
      [1, 2].map(async () => {
        const tree = await VectorsPage({ searchParams: Promise.resolve({ q: "fees" }) });
        const explorer = (tree.props.children as { key: string | null }[]).find((child) => child?.key);
        return explorer?.key;
      }),
    );
    expect(keys[0]).toBeTruthy();
    expect(keys[0]).not.toBe(keys[1]);
  });
});
