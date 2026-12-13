import { renderToString } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ConnectPage from "./page";

const page = async (params: Record<string, string> = {}) =>
  renderToString(await ConnectPage({ searchParams: Promise.resolve(params) }));
const text = (html: string) => html.replace(/<!-- -->/g, "").replace(/&quot;/g, '"').replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");

beforeEach(() => {
  vi.stubEnv("OPENCG__AUTH__MODE", "none");
  vi.stubEnv("OPENCG__ENVIRONMENT", "dev");
  vi.stubEnv("OPENCG__MCP__PUBLIC_URL", "http://localhost:8181");
});
afterEach(() => vi.unstubAllEnvs());

describe("connect page", () => {
  it("shows the endpoint and Claude Code's command by default", async () => {
    const html = text(await page());
    expect(html).toContain("http://localhost:8181/mcp");
    expect(html).toContain("claude mcp add --transport http opencg http://localhost:8181/mcp");
  });

  it("in open mode on dev: local-only warning, no sign-in step, the API key variant", async () => {
    const html = text(await page());
    expect(html).toContain("This stack is unauthenticated");
    expect(html).not.toContain("Authenticate");
    expect(html).toContain("make api-key");
    expect(html).not.toContain("My administrator gave me a client ID");
  });

  it("in signed-in mode in production: sign-in steps and the client ID fields open", async () => {
    vi.stubEnv("OPENCG__AUTH__MODE", "oidc");
    vi.stubEnv("OPENCG__ENVIRONMENT", "production");
    vi.stubEnv("OPENCG__MCP__PUBLIC_URL", "https://mcp.example.com");
    const html = text(await page());
    expect(html).toContain("opencg → Authenticate");
    expect(html).toMatch(/<details[^>]*open=""[^>]*>\s*<summary[^>]*>My administrator gave me a client ID/);
    expect(html).not.toContain("make api-key");
    expect(html).toContain("--client-id <client-id> --callback-port <port>");
  });

  it("starts with the client ID fields closed in dev", async () => {
    vi.stubEnv("OPENCG__AUTH__MODE", "oidc");
    const html = text(await page());
    expect(html).toMatch(/<details class[^>]*>\s*<summary[^>]*>My administrator gave me a client ID/);
    expect(html).toContain("claude mcp add --transport http opencg http://localhost:8181/mcp");
  });

  it("says how to find the endpoint when the setting is unset", async () => {
    vi.stubEnv("OPENCG__MCP__PUBLIC_URL", "");
    const html = text(await page());
    expect(html).toContain("hasn’t been told the MCP server’s address");
    expect(html).toContain("claude mcp add --transport http opencg <mcp-url>");
  });

  it("opens the client in the URL, and flags a local endpoint for claude.ai", async () => {
    vi.stubEnv("OPENCG__AUTH__MODE", "oidc");
    const html = text(await page({ client: "claude-ai" }));
    expect(html).toMatch(/aria-selected="true"[^>]*>claude\.ai</);
    expect(html).toContain("claude.ai can’t reach this address.");
    expect(html).toMatch(/aria-disabled="true"[^>]*>Add to Claude</);
  });

  it("links a public endpoint straight into claude.ai's connector dialog", async () => {
    vi.stubEnv("OPENCG__AUTH__MODE", "oidc");
    vi.stubEnv("OPENCG__MCP__PUBLIC_URL", "https://mcp.example.com");
    const html = text(await page({ client: "claude-ai" }));
    expect(html).toContain(
      'href="https://claude.ai/customize/connectors?modal=add-custom-connector&connectorName=openCG&connectorUrl=https%3A%2F%2Fmcp.example.com%2Fmcp"',
    );
  });
});
