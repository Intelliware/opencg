// @vitest-environment node
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SESSION_COOKIE, createSession } from "@/lib/auth/session";
import { MemoryStore, setSessionStoreForTests } from "@/lib/auth/store";
import { config, proxy } from "./proxy";

vi.mock("@/lib/auth/oidc", () => ({
  refreshTokens: vi.fn(async () => {
    throw Object.assign(new Error("revoked"), { error: "invalid_grant" });
  }),
}));

const write = (path: string, headers: Record<string, string>, method = "POST") =>
  new NextRequest(new URL(path, "http://localhost:3000"), { method, headers: { host: "localhost:3000", ...headers } });

const req = (path: string, cookie?: string) =>
  new NextRequest(new URL(path, "http://localhost:3000"), {
    headers: cookie ? { cookie: `${SESSION_COOKIE}=${cookie}` } : {},
  });

const passedThrough = (res: Response) => res.headers.get("x-middleware-next") === "1";

beforeEach(() => setSessionStoreForTests(new MemoryStore()));
afterEach(() => {
  vi.unstubAllEnvs();
  setSessionStoreForTests(undefined);
});

describe("admin UI proxy in none mode", () => {
  it("passes every request through", async () => {
    vi.stubEnv("OPENCG__AUTH__MODE", "");
    expect(passedThrough(await proxy(req("/api/proxy/entities/abc")))).toBe(true);
    expect(passedThrough(await proxy(req("/graph")))).toBe(true);
  });
});

describe("admin UI proxy in oidc mode", () => {
  beforeEach(() => {
    vi.stubEnv("OPENCG__AUTH__MODE", "oidc");
    vi.stubEnv("OPENCG__ADMIN_UI__PUBLIC_URL", "http://localhost:3300");
  });

  it("answers an unauthenticated /api/** call with 401 JSON", async () => {
    const res = await proxy(req("/api/proxy/entities/abc"));
    expect(res.status).toBe(401);
    expect(passedThrough(res)).toBe(false);
    expect(await res.json()).toMatchObject({ error: "signin_required" });
  });

  it("redirects an unauthenticated page view to sign-in with next", async () => {
    const res = await proxy(req("/graph?tab=map"));
    expect(res.status).toBe(307);
    const location = new URL(res.headers.get("location")!);
    expect(location.origin).toBe("http://localhost:3300");
    expect(location.pathname).toBe("/api/auth/signin");
    expect(location.searchParams.get("next")).toBe("/graph?tab=map");
  });

  it("lets a valid session through and records the path for re-sign-in", async () => {
    const session = await createSession({ accessToken: "at", refreshToken: "rt", expiresIn: 300 });
    const res = await proxy(req("/ingestion", session.id));
    expect(passedThrough(res)).toBe(true);
    expect(res.headers.get("x-middleware-request-x-opencg-path")).toBe("/ingestion");
  });

  it("rejects an unknown session id", async () => {
    const res = await proxy(req("/api/proxy/search/vector", "x".repeat(43)));
    expect(res.status).toBe(401);
  });

  it("treats a session whose refresh failed as signed out", async () => {
    const session = await createSession({ accessToken: "at", refreshToken: "rt", expiresIn: 10 });
    const res = await proxy(req("/ingestion", session.id));
    expect(res.status).toBe(307);
    expect(res.headers.get("location")).toContain("/api/auth/signin");
  });

  it.each(["/api/auth/signin", "/api/auth/callback", "/api/auth/signout", "/api/healthz"])(
    "leaves %s open",
    async (path) => {
      expect(passedThrough(await proxy(req(path)))).toBe(true);
    },
  );

  it("returns 503 when the session store is down", async () => {
    setSessionStoreForTests({
      get: async () => {
        throw new Error("ECONNREFUSED");
      },
      set: async () => undefined,
      del: async () => undefined,
    });
    const res = await proxy(req("/api/proxy/entities/abc", "y".repeat(43)));
    expect(res.status).toBe(503);
  });
});

describe("admin UI proxy: cross-origin writes", () => {
  afterEach(() => vi.unstubAllEnvs());

  it.each(["none", "oidc"])("refuses a cross-site POST in %s mode", async (mode) => {
    vi.stubEnv("OPENCG__AUTH__MODE", mode === "none" ? "" : mode);
    vi.stubEnv("OPENCG__ADMIN_UI__PUBLIC_URL", "http://localhost:3300");
    const res = await proxy(write("/api/proxy/ingestion/git/run", { "sec-fetch-site": "same-site" }));
    expect(res.status).toBe(403);
    expect(await res.json()).toMatchObject({ error: "cross_origin" });
  });

  it("refuses a foreign Origin when Sec-Fetch-Site is absent, including sign-out", async () => {
    const res = await proxy(write("/api/auth/signout", { origin: "http://evil.localhost:3000" }));
    expect(res.status).toBe(403);
  });

  it("allows same-origin writes, the configured public URL, and non-browser clients", async () => {
    vi.stubEnv("OPENCG__AUTH__MODE", "");
    vi.stubEnv("OPENCG__ADMIN_UI__PUBLIC_URL", "https://opencg.example.com");
    const cases: Record<string, string>[] = [
      { "sec-fetch-site": "same-origin" },
      { origin: "http://localhost:3000" },
      { origin: "https://opencg.example.com" },
      {},
    ];
    for (const headers of cases) {
      expect(passedThrough(await proxy(write("/api/proxy/graph/concepts/c1/promote", headers)))).toBe(true);
    }
  });

  it("leaves reads alone", async () => {
    vi.stubEnv("OPENCG__AUTH__MODE", "");
    const res = await proxy(write("/api/proxy/entities", { "sec-fetch-site": "cross-site" }, "GET"));
    expect(passedThrough(res)).toBe(true);
  });
});

// The matcher decides whether the proxy runs at all, so calling proxy() cannot
// test it: these assertions run the pattern Next compiles, by itself.
describe("the matcher", () => {
  const matches = (pathname: string) => new RegExp(`^${config.matcher[0]}$`).test(pathname);

  it("skips the public files the sign-in page needs", () => {
    expect(matches("/brand/opencg-mark-white.png")).toBe(false);
    expect(matches("/opencg-logo.png")).toBe(false);
    expect(matches("/favicon.ico")).toBe(false);
    expect(matches("/_next/static/chunks/main.js")).toBe(false);
  });

  it("still guards the pages and routes", () => {
    expect(matches("/")).toBe(true);
    expect(matches("/help")).toBe(true);
    expect(matches("/e2e-fault")).toBe(true);
    expect(matches("/api/proxy/entities")).toBe(true);
    // Not the exemption: only the brand/ directory is public.
    expect(matches("/brandish")).toBe(true);
  });
});
