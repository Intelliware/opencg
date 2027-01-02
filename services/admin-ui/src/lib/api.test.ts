// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SESSION_COOKIE, createSession } from "@/lib/auth/session";
import { MemoryStore, setSessionStoreForTests } from "@/lib/auth/store";
import { captureLogLinesForTests } from "@/lib/log";

const cookieJar = new Map<string, string>();
const requestHeaders = new Headers();

vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (name: string) => (cookieJar.has(name) ? { name, value: cookieJar.get(name)! } : undefined) }),
  headers: async () => requestHeaders,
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

const {
  listEntities,
  listEntitySources,
  topSources,
  tombstoneEntity,
  runGit,
  listGraphConcepts,
  traverseGraph,
  getGraphConcept,
  listKinds,
  getKind,
  listConceptsByKind,
  getConceptLinks,
  getLineage,
  listLinkVocab,
} = await import("./api");
const { PolicyUnavailableError } = await import("./policy");
const { DELETE, GET: getEntityRoute, PATCH } = await import("@/app/api/proxy/entities/[id]/route");
const graphRoute = await import("@/app/api/proxy/graph/[...path]/route");

const fetchMock = vi.fn<typeof fetch>();

function sentAuthorization(call = 0): string | undefined {
  const init = fetchMock.mock.calls[call][1] as RequestInit;
  return (init.headers as Record<string, string>).authorization;
}

beforeEach(() => {
  setSessionStoreForTests(new MemoryStore());
  cookieJar.clear();
  requestHeaders.delete("x-opencg-path");
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  setSessionStoreForTests(undefined);
});

async function signIn(createdAgoMs = 60_000): Promise<void> {
  const session = await createSession(
    { accessToken: "alice-token", refreshToken: "rt", expiresIn: 300 },
    Date.now() - createdAgoMs,
  );
  cookieJar.set(SESSION_COOKIE, session.id);
}

describe("pipeline calls in none mode", () => {
  it("send no Authorization header", async () => {
    fetchMock.mockResolvedValue(Response.json({ items: [], total: 0, limit: 50, offset: 0 }));
    await listEntities();
    expect(sentAuthorization()).toBeUndefined();
  });

  it("render the permission-denied page on a pipeline 403", async () => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 403 }));
    await expect(listEntities()).rejects.toThrow("NEXT_FORBIDDEN");
  });
});

describe("pipeline calls in oidc mode", () => {
  beforeEach(() => vi.stubEnv("OPENCG__AUTH__MODE", "oidc"));

  it("attach the session's access token to server-component reads", async () => {
    await signIn();
    fetchMock.mockResolvedValue(Response.json({ items: [], total: 0, limit: 50, offset: 0 }));
    await listEntities({ limit: 5 });
    expect(fetchMock.mock.calls[0][0]).toBe("http://pipeline:8000/entities?limit=5");
    expect(sentAuthorization()).toBe("Bearer alice-token");
  });

  it("attach the token to proxy route handlers and keep content headers", async () => {
    await signIn();
    fetchMock.mockResolvedValue(Response.json({ ok: true }));
    const { NextRequest } = await import("next/server");
    const req = new NextRequest("http://localhost:3000/api/proxy/graph/edges/e1/promote", {
      method: "POST",
      body: JSON.stringify({ reason: "r" }),
    });
    const res = await graphRoute.POST(req, { params: Promise.resolve({ path: ["edges", "e1", "promote"] }) });
    expect(res.status).toBe(200);
    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect(init.headers).toEqual({
      "content-type": "application/json",
      authorization: "Bearer alice-token",
      "x-correlation-id": expect.any(String),
      traceparent: expect.stringMatching(/^00-[0-9a-f]{32}-[0-9a-f]{16}-01$/),
    });
  });

  it("send the user to sign in again on a pipeline 401 from a page read", async () => {
    await signIn();
    requestHeaders.set("x-opencg-path", "/entities?source=git");
    fetchMock.mockResolvedValue(new Response("{}", { status: 401 }));
    await expect(listEntities()).rejects.toThrow("NEXT_REDIRECT /api/auth/signin?next=%2Fentities%3Fsource%3Dgit");
  });

  it("fail loudly instead of looping when a fresh token is rejected", async () => {
    await signIn(1_000);
    fetchMock.mockResolvedValue(new Response("{}", { status: 401 }));
    await expect(listEntities()).rejects.toThrow(/OPENCG__AUTH__OIDC__AUDIENCE/);
  });

  it("turn a 403 on tombstone into a permission-denied JSON response naming the action", async () => {
    await signIn();
    fetchMock.mockResolvedValue(new Response("{}", { status: 403 }));
    await expect(tombstoneEntity("e1")).rejects.toMatchObject({ status: 403 });
    const res = await DELETE(new Request("http://x"), { params: Promise.resolve({ id: "e1" }) });
    expect(res.status).toBe(403);
    expect(await res.json()).toEqual({
      error: "permission_denied",
      action: "tombstone this entity",
      message: "You don't have permission to tombstone this entity.",
    });
  });

  it("forwards a description edit with the token and passes the pipeline's answer through", async () => {
    await signIn();
    fetchMock.mockResolvedValue(
      Response.json({ detail: { code: "invalid_arguments", message: "too long" } }, { status: 422 }),
    );
    const req = new Request("http://x", { method: "PATCH", body: JSON.stringify({ description: "New." }) });
    const res = await PATCH(req, { params: Promise.resolve({ id: "e1" }) });
    expect(res.status).toBe(422);
    expect((await res.json()).detail.code).toBe("invalid_arguments");
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toMatch(/\/entities\/e1$/);
    expect(init.method).toBe("PATCH");
    expect(init.body).toBe('{"description":"New."}');
    expect(sentAuthorization()).toBe("Bearer alice-token");
  });

  it("forwards an entity read with the token and passes a 404 through", async () => {
    await signIn();
    fetchMock.mockResolvedValue(Response.json({ detail: "entity not found" }, { status: 404 }));
    const res = await getEntityRoute(new Request("http://x"), { params: Promise.resolve({ id: "e/1" }) });
    expect(res.status).toBe(404);
    expect(await res.json()).toEqual({ detail: "entity not found" });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toMatch(/\/entities\/e%2F1$/);
    expect(init.method ?? "GET").toBe("GET");
    expect(sentAuthorization()).toBe("Bearer alice-token");
  });

  it("names the description edit in a 403 from the entity proxy", async () => {
    await signIn();
    fetchMock.mockResolvedValue(new Response("{}", { status: 403 }));
    const req = new Request("http://x", { method: "PATCH", body: JSON.stringify({ description: null }) });
    const res = await PATCH(req, { params: Promise.resolve({ id: "e1" }) });
    expect(res.status).toBe(403);
    expect((await res.json()).action).toBe("edit this entity's description");
  });

  it("pass a pipeline 503 policy_unavailable on tombstone through with its status and body", async () => {
    await signIn();
    const body = { detail: { code: "policy_unavailable", message: "ConnectError: opa:8181" } };
    fetchMock.mockResolvedValue(new Response(JSON.stringify(body), { status: 503 }));
    const res = await DELETE(new Request("http://x"), { params: Promise.resolve({ id: "e1" }) });
    expect(res.status).toBe(503);
    expect(await res.json()).toEqual(body);
  });

  it("pass a pipeline 404 on tombstone through with its status and body", async () => {
    await signIn();
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ detail: "entity not found" }), { status: 404 }));
    const res = await DELETE(new Request("http://x"), { params: Promise.resolve({ id: "missing" }) });
    expect(res.status).toBe(404);
    expect(await res.json()).toEqual({ detail: "entity not found" });
  });

  it("answer 502 on tombstone when the pipeline can't be reached", async () => {
    await signIn();
    fetchMock.mockRejectedValue(new TypeError("fetch failed"));
    const res = await DELETE(new Request("http://x"), { params: Promise.resolve({ id: "e1" }) });
    expect(res.status).toBe(502);
    expect(await res.json()).toEqual({ error: "Pipeline is unreachable." });
  });

  it("names graph actions in a 403 from the graph proxy", async () => {
    await signIn();
    fetchMock.mockResolvedValue(new Response("{}", { status: 403 }));
    const { NextRequest } = await import("next/server");
    const req = new NextRequest("http://localhost:3000/api/proxy/graph/edges/e1/promote", { method: "POST", body: "{}" });
    const res = await graphRoute.POST(req, { params: Promise.resolve({ path: ["edges", "e1", "promote"] }) });
    expect(res.status).toBe(403);
    expect((await res.json()).message).toBe("You don't have permission to promote this relationship.");
  });

  it("propagate an auth failure from runGit instead of reporting the pipeline unreachable", async () => {
    await signIn();
    fetchMock.mockResolvedValue(new Response("{}", { status: 403 }));
    await expect(runGit("https://github.com/a/b")).rejects.toMatchObject({ status: 403 });
  });

  it("keeps a 503 from runGit as 503 and folds other 5xx into 502", async () => {
    await signIn();
    fetchMock.mockResolvedValue(new Response("{}", { status: 503 }));
    await expect(runGit("https://github.com/a/b")).resolves.toMatchObject({ ok: false, status: 503 });
    fetchMock.mockResolvedValue(new Response("{}", { status: 500 }));
    await expect(runGit("https://github.com/a/b")).resolves.toMatchObject({ ok: false, status: 502 });
  });
});

describe("graph reads during a policy outage", () => {
  const outage = () =>
    Response.json(
      { detail: { code: "policy_unavailable", message: "access policy unavailable" } },
      { status: 503 },
    );

  it("throw PolicyUnavailableError instead of returning an empty graph", async () => {
    fetchMock.mockImplementation(async () => outage());
    await expect(listGraphConcepts({ search: "falcon" })).rejects.toBeInstanceOf(PolicyUnavailableError);
    await expect(traverseGraph({ conceptId: "c1" })).rejects.toBeInstanceOf(PolicyUnavailableError);
    await expect(getGraphConcept("c1")).rejects.toBeInstanceOf(PolicyUnavailableError);
  });

  it("keep other failures as an empty result", async () => {
    fetchMock.mockImplementation(async () => Response.json({ detail: "boom" }, { status: 503 }));
    await expect(listGraphConcepts()).resolves.toEqual({ items: [], total: 0 });
    fetchMock.mockImplementation(async () => Response.json({ detail: "concept not found" }, { status: 404 }));
    await expect(getGraphConcept("hidden")).resolves.toBeNull();
  });

  it("pass has_more through on a list", async () => {
    fetchMock.mockResolvedValue(Response.json({ items: [], total: 0, has_more: false, limit: 50, offset: 0 }));
    await expect(listGraphConcepts()).resolves.toMatchObject({ total: 0, has_more: false });
  });
});

describe("entity source counts", () => {
  it("read GET /entities/sources and map the top five to ranked rows", async () => {
    const items = [
      { source: "git", count: 5600 },
      { source: "confluence", count: 40 },
      { source: "a b", count: 9 },
      { source: "d", count: 3 },
      { source: "e", count: 2 },
      { source: "f", count: 1 },
    ];
    fetchMock.mockResolvedValue(Response.json({ items, total: 5655 }));
    const sources = await listEntitySources();
    expect(fetchMock.mock.calls[0][0]).toBe("http://pipeline:8000/entities/sources");
    expect(sources?.total).toBe(5655);
    const rows = topSources(sources);
    expect(rows).toHaveLength(5);
    expect(rows[0]).toEqual({ label: "git", value: 5600, href: "/entities?source=git" });
    expect(rows[2].href).toBe("/entities?source=a%20b");
  });

  it("return null on a failed read, which maps to no rows", async () => {
    fetchMock.mockResolvedValue(Response.json({ detail: { code: "policy_unavailable" } }, { status: 503 }));
    const sources = await listEntitySources();
    expect(sources).toBeNull();
    expect(topSources(sources)).toEqual([]);
  });
});

describe("pipeline-call log line", () => {
  let lines: string[];
  let restore: () => void;
  beforeEach(() => {
    lines = [];
    restore = captureLogLinesForTests(lines);
  });
  afterEach(() => restore());

  const callLines = () =>
    lines.map((l) => JSON.parse(l) as Record<string, unknown>).filter((l) => l.message === "pipeline call");

  it("sends a correlation ID and a sampled traceparent, and logs both without the path", async () => {
    fetchMock.mockResolvedValue(Response.json({ items: [], total: 0, limit: 50, offset: 0 }));
    await listEntities({ source: "secret-plan" });
    const headers = (fetchMock.mock.calls[0][1] as RequestInit).headers as Record<string, string>;
    expect(headers["x-correlation-id"]).toMatch(/^[0-9a-f-]{36}$/);
    const match = /^00-([0-9a-f]{32})-([0-9a-f]{16})-01$/.exec(headers.traceparent ?? "");
    expect(match).not.toBeNull();
    const [line] = callLines();
    expect(line).toMatchObject({
      level: "info",
      action: "view entities",
      method: "GET",
      status: 200,
      correlation_id: headers["x-correlation-id"],
      trace_id: match![1],
      span_id: match![2],
    });
    expect(typeof line!.duration_ms).toBe("number");
    expect(lines.join("\n")).not.toContain("secret-plan");
    expect(lines.join("\n")).not.toContain("/entities");
  });

  it("logs a failed fetch at error", async () => {
    fetchMock.mockRejectedValue(new TypeError("fetch failed"));
    await expect(tombstoneEntity("git:repo:secret-plan.md")).resolves.toMatchObject({ status: 502 });
    const [line] = callLines();
    expect(line).toMatchObject({ level: "error", action: "tombstone this entity", method: "DELETE", error_type: "TypeError" });
    expect(line).not.toHaveProperty("status");
    expect(lines.join("\n")).not.toContain("secret-plan");
  });
});

describe("ontology readers", () => {
  const readers: [string, () => Promise<{ status: string }>, string][] = [
    ["listKinds", () => listKinds(), "/graph/kinds?state=confirmed%2Ccandidate&limit=500"],
    ["getKind", () => getKind("k1"), "/graph/kinds/k1"],
    ["listConceptsByKind", () => listConceptsByKind({ kindId: "k1", offset: 50 }), "/graph/concepts?kind_id=k1&limit=50&offset=50"],
    ["getConceptLinks", () => getConceptLinks("c1"), "/graph/concepts/c1/links"],
    ["getLineage", () => getLineage("concept", "c1"), "/graph/lineage/concept/c1"],
    ["listLinkVocab", () => listLinkVocab(), "/graph/link-vocab"],
  ];

  it.each(readers)("%s returns ok with the body on 200", async (_name, read, path) => {
    fetchMock.mockResolvedValue(Response.json({ items: [], total: 0 }));
    const result = await read();
    expect(result).toEqual({ status: "ok", data: { items: [], total: 0 } });
    expect(fetchMock.mock.calls[0][0]).toBe(`http://pipeline:8000${path}`);
  });

  it.each(readers)("%s returns missing on 404", async (_name, read) => {
    fetchMock.mockResolvedValue(Response.json({ detail: "not found" }, { status: 404 }));
    expect(await read()).toEqual({ status: "missing" });
  });

  it.each(readers)("%s returns policy_unavailable on a 503 policy outage", async (_name, read) => {
    fetchMock.mockResolvedValue(Response.json({ detail: { code: "policy_unavailable" } }, { status: 503 }));
    expect(await read()).toEqual({ status: "policy_unavailable" });
  });

  it.each(readers)("%s throws on any other 503", async (_name, read) => {
    fetchMock.mockResolvedValue(Response.json({ detail: "down" }, { status: 503 }));
    await expect(read()).rejects.toThrow("503");
  });

  it.each(readers)("%s sends a 403 to the permission-denied page", async (_name, read) => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 403 }));
    await expect(read()).rejects.toThrow("NEXT_FORBIDDEN");
  });

  it("listConceptsByKind asks for unkinded concepts and a search", async () => {
    fetchMock.mockResolvedValue(Response.json({ items: [], total: 0 }));
    await listConceptsByKind({ unkinded: true, search: "wire", state: "confirmed" });
    expect(fetchMock.mock.calls[0][0]).toBe(
      "http://pipeline:8000/graph/concepts?unkinded=true&search=wire&state=confirmed&limit=50&offset=0",
    );
  });
});
