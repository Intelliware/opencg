// The detail pages' titles and bodies both need the record. React's cache()
// only memoises inside a real server render, so it is replaced here by a plain
// memo: what this checks is that both go through the one cached read.
import { beforeEach, describe, expect, it, vi } from "vitest";

const memos: Map<string, unknown>[] = [];
vi.mock("react", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react")>();
  return {
    ...actual,
    cache: <A extends unknown[], R>(fn: (...args: A) => R) => {
      const memo = new Map<string, R>();
      memos.push(memo as Map<string, unknown>);
      return (...args: A): R => {
        const key = JSON.stringify(args);
        if (!memo.has(key)) memo.set(key, fn(...args));
        return memo.get(key) as R;
      };
    },
  };
});
vi.mock("@/lib/auth/interrupts", () => ({ pageRead: <T,>(read: () => Promise<T>) => read() }));
vi.mock("@/lib/auth/request", () => ({ pipelineAuthHeaders: async () => ({}) }));

const fetchMock = vi.fn(async (url: string) =>
  url.includes("/audit/")
    ? Response.json({ id: 7, tool: "retrieve_for_context", principal: "alice", outcome: "ok" })
    : Response.json({ entity_id: "e1", title: "Fees", source_uri: "git://fees.md", source: "git", classification: "internal", tombstoned_at: null }),
);
vi.stubGlobal("fetch", fetchMock);

const EntityPage = await import("./entities/[id]/page");
const AuditPage = await import("./queries/[id]/page");

beforeEach(() => {
  fetchMock.mockClear();
  for (const memo of memos) memo.clear();
});

describe("one pipeline read per detail view", () => {
  it("the entity page and its title share one read", async () => {
    const params = Promise.resolve({ id: "e1" });
    expect(await EntityPage.generateMetadata({ params })).toEqual({ title: "Fees" });
    await EntityPage.default({ params });
    expect(fetchMock).toHaveBeenCalledOnce();
  });

  it("the audit page and its title share one read", async () => {
    const params = Promise.resolve({ id: "7" });
    expect(await AuditPage.generateMetadata({ params })).toEqual({ title: "Audit #7" });
    await AuditPage.default({ params });
    expect(fetchMock).toHaveBeenCalledOnce();
  });
});
