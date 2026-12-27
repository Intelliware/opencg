// The overview page, rendered on the server with a fake pipeline (tasks 4.1).
// React's streaming renderer awaits the async cards and their Suspense
// boundaries, so the HTML is what a browser would get once everything resolved.
import { renderToReadableStream } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const memos: Map<string, unknown>[] = [];
vi.mock("react", async (importOriginal) => ({
  ...(await importOriginal<typeof import("react")>()),
  cache: <A extends unknown[], R>(fn: (...args: A) => R) => {
    const memo = new Map<string, R>();
    memos.push(memo as Map<string, unknown>);
    return (...args: A): R => {
      const key = JSON.stringify(args);
      if (!memo.has(key)) memo.set(key, fn(...args));
      return memo.get(key) as R;
    };
  },
}));
vi.mock("@/lib/auth/interrupts", () => ({ pageRead: <T,>(read: () => Promise<T>) => read() }));
vi.mock("@/lib/auth/request", () => ({ pipelineAuthHeaders: async () => ({}) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => {} }) }));
// Tremor's chart measures the DOM; the page's own markup is what's under test.
vi.mock("@tremor/react", () => ({
  BarChart: ({ data }: { data: { day: string; queries: number }[] }) => (
    <div data-testid="chart" data-days={data.length} data-values={data.map((d) => d.queries).join(",")} />
  ),
}));

type Routes = Record<string, () => Response>;
const NOW = Date.parse("2026-12-18T12:00:00Z");
const hoursAgo = (h: number) => new Date(NOW - h * 3_600_000).toISOString();

function audit(id: number, created_at: string, extra: Record<string, unknown> = {}) {
  return { id, created_at, principal: "alice", query: `question ${id}`, outcome: "ok", ...extra };
}

const calls: string[] = [];
let routes: Routes;

function seeded(): Routes {
  return {
    "/audit/recent": () => Response.json({ items: [audit(2, hoursAgo(1)), audit(1, hoursAgo(30))] }),
    "/entities/sources": () =>
      Response.json({ items: [{ source: "git", count: 7573 }, { source: "wiki", count: 12 }], total: 7585 }),
    "/entities": () => Response.json({ items: [], total: 7585 }),
    "/graph/edges": () => Response.json({ items: [], total: 781 }),
    "/ingestion/connectors": () =>
      Response.json([
        { name: "git", supported: true },
        { name: "confluence", supported: false },
        { name: "sharepoint", supported: false },
        { name: "s3", supported: false },
      ]),
    "/ingestion/runs/recent": () =>
      Response.json([
        { run_id: "r1", connector: "git", repo: "juniper-bay-corpus", started_at: hoursAgo(2), status: "succeeded" },
      ]),
  };
}

vi.stubGlobal(
  "fetch",
  vi.fn(async (input: string | URL | Request) => {
    const path = new URL(String(input), "http://pipeline").pathname;
    calls.push(String(input).replace(/^https?:\/\/[^/]+/, ""));
    const route = routes[path];
    if (!route) throw new Error(`unexpected ${path}`);
    return route();
  }),
);

const { default: HomePage } = await import("./page");

async function render(): Promise<{ html: string; text: string }> {
  vi.setSystemTime(NOW);
  const stream = await renderToReadableStream(<HomePage />);
  await stream.allReady;
  const html = await new Response(stream).text();
  const text = html.replace(/<[^>]*>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ");
  return { html, text };
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  calls.length = 0;
  for (const memo of memos) memo.clear();
  routes = seeded();
});

describe("the overview page", () => {
  it("shows honest totals, the labels and the links", async () => {
    const { html, text } = await render();
    expect(text).toContain("7,585");
    expect(text).toContain("1 of 4 available");
    expect(text).toContain("781");
    for (const title of [
      "Entities",
      "Queries, last 7 days",
      "Relationships to review",
      "Connectors",
      "Query activity, last 14 days",
      "Entities by source",
      "Recent queries",
      "Recent ingestion runs",
    ]) {
      expect(text).toContain(title);
    }
    expect(text).not.toContain("Candidate edges");
    for (const href of ["/entities", "/queries", "/graph?tab=candidates", "/ingestion", "/queries/2"]) {
      expect(html).toContain(`href="${href.replace("&", "&amp;")}"`);
    }
    expect(html).toContain('href="/entities?source=git"');
    expect(text).toContain("Queries, last 7 days");
    expect(text).toMatch(/Queries, last 7 days.*?\b2\b/);
    expect(text).toContain("2h ago");
  });

  it("makes one read per endpoint, however many cards use it", async () => {
    await render();
    const byPath = (p: string) => calls.filter((c) => c.startsWith(p)).length;
    expect(byPath("/audit/recent?limit=200")).toBe(1);
    expect(byPath("/entities?limit=1")).toBe(1);
    expect(byPath("/entities/sources")).toBe(1);
  });

  it("shows the source total from the counts, not from a page of entities", async () => {
    routes["/entities"] = () =>
      Response.json({ items: Array.from({ length: 200 }, (_, i) => ({ entity_id: `e${i}`, source: "git" })), total: 7585 });
    const { text } = await render();
    expect(text).toContain("7,573");
    expect(text).not.toMatch(/\b200\b.*Entities by source/);
  });

  it("caps the query count at 200+ when every row read is inside the week", async () => {
    routes["/audit/recent"] = () =>
      Response.json({ items: Array.from({ length: 200 }, (_, i) => audit(i + 1, hoursAgo(1 + i * 0.1))) });
    const { text } = await render();
    expect(text).toContain("200+");
    expect(text).toContain("More than the overview reads");
  });

  it("draws every day of the chart, zero days included", async () => {
    const { html } = await render();
    expect(html).toContain('data-days="14"');
  });

  it("shows no text that tells you to run make", async () => {
    routes["/audit/recent"] = () => Response.json({ items: [] });
    routes["/entities"] = () => Response.json({ items: [], total: 0 });
    routes["/entities/sources"] = () => Response.json({ items: [], total: 0 });
    routes["/ingestion/runs/recent"] = () => Response.json([]);
    const { html, text } = await render();
    expect(text).not.toContain("make ");
    expect(text).toContain("No questions yet");
    expect(text).toContain("Nothing ingested yet");
    expect(text).toContain("No runs since ingestion started");
    expect(html).toContain('href="/ingestion#run-now"');
    expect(html).toContain('href="/help#connect"');
  });

  it("shows a failed ingestion read as a card error, never as 0", async () => {
    routes["/ingestion/connectors"] = () => new Response("bad gateway", { status: 502 });
    routes["/ingestion/runs/recent"] = () => new Response("bad gateway", { status: 502 });
    const { text } = await render();
    expect(text).toContain("Couldn't load");
    expect(text).toContain("Ingestion answered with an error.");
    expect(text).not.toContain("0 of 0");
    // The other cards still render.
    expect(text).toContain("7,585");
    expect(text).toContain("781");
  });

  it("names an unreachable pipeline on the cards it feeds", async () => {
    routes["/graph/edges"] = () => {
      throw new TypeError("fetch failed");
    };
    const { text } = await render();
    expect(text).toContain("The pipeline didn't answer.");
  });
});

describe("the getting-started checklist", () => {
  it("shows both steps open on an empty stack", async () => {
    routes["/audit/recent"] = () => Response.json({ items: [] });
    routes["/entities"] = () => Response.json({ items: [], total: 0 });
    const { text } = await render();
    expect(text).toContain("Get started");
    expect(text).toContain("Add a repository");
    expect(text.match(/Not done/g)).toHaveLength(2);
  });

  it("ticks the step that has data and keeps the other open", async () => {
    routes["/audit/recent"] = () => Response.json({ items: [] });
    const { text } = await render();
    expect(text).toContain("Get started");
    expect(text.match(/Not done/g)).toHaveLength(1);
    expect(text).toContain("Done");
  });

  it("renders nothing once both steps are done", async () => {
    const { text } = await render();
    expect(text).not.toContain("Get started");
  });

  it("says it couldn't check, not 'not done', when a read failed", async () => {
    routes["/audit/recent"] = () => new Response("no", { status: 500 });
    const { text } = await render();
    expect(text).toContain("Couldn't check");
  });
});
