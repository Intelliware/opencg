import { renderToString } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// pageRead turns a 401 or 403 into navigation; here it only passes reads through.
vi.mock("@/lib/auth/interrupts", () => ({ pageRead: <T,>(read: () => Promise<T>) => read() }));
vi.mock("@/lib/auth/request", () => ({ pipelineAuthHeaders: async () => ({}) }));

import HelpPage from "./page";
import { serviceStatus } from "@/lib/api";
import { PipelineAuthError } from "@/lib/auth/errors";

/** The pipeline's /readyz answers; the ingestion read through it fails as given. */
function pipelineWith(ingestion: () => Promise<Response>) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => (url.endsWith("/readyz") ? Response.json({ status: "ok" }) : ingestion())),
  );
}

const page = async () => renderToString(await HelpPage());

beforeEach(() => {
  vi.stubEnv("OPENCG__AUTH__MODE", "none");
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("serviceStatus", () => {
  it("answers for each service on its own", async () => {
    pipelineWith(async () => {
      throw new TypeError("fetch failed: connect ECONNREFUSED");
    });
    expect(await serviceStatus()).toEqual({ pipeline: "answering", ingestion: "not-answering" });
  });

  it("counts a non-OK status as not answering", async () => {
    pipelineWith(async () => new Response("bad gateway", { status: 502 }));
    expect(await serviceStatus()).toEqual({ pipeline: "answering", ingestion: "not-answering" });
  });

  it("leaves a 401 to pageRead, which sends the user to sign in", async () => {
    pipelineWith(async () => new Response("", { status: 401 }));
    await expect(serviceStatus()).rejects.toBeInstanceOf(PipelineAuthError);
  });
});

describe("the help page", () => {
  it("shows the pipeline answering and ingestion not, with no service stopped", async () => {
    pipelineWith(async () => {
      throw new TypeError("fetch failed");
    });
    const html = await page();
    expect(html).toMatch(/Pipeline[\s\S]*Answering/);
    expect(html).toMatch(/Ingestion[\s\S]*Not answering/);
  });

  it.each([["http://localhost:8181"], ["http://localhost:8181/"]])(
    "shows <base>/mcp for OPENCG__MCP__PUBLIC_URL=%s",
    async (base) => {
      vi.stubEnv("OPENCG__MCP__PUBLIC_URL", base);
      pipelineWith(async () => Response.json([]));
      const html = await page();
      expect(html).toContain("http://localhost:8181/mcp");
      expect(html).not.toContain("8181//mcp");
      expect(html).toContain("claude mcp add --transport http opencg http://localhost:8181/mcp");
    },
  );

  it("lets a keyboard user scroll the snippets, which are wider than a phone", async () => {
    vi.stubEnv("OPENCG__MCP__PUBLIC_URL", "http://localhost:8181");
    pipelineWith(async () => Response.json([]));
    const html = await page();
    for (const label of ["Claude Code command", "Claude Desktop configuration", "Cursor configuration"]) {
      expect(html).toMatch(new RegExp(`<pre[^>]*tabindex="0"[^>]*role="region"[^>]*aria-label="${label}"`));
    }
  });

  it("gives Claude Desktop the mcp-remote bridge and Cursor the URL, as docs/DEMO.md does", async () => {
    vi.stubEnv("OPENCG__MCP__PUBLIC_URL", "http://localhost:8181");
    pipelineWith(async () => Response.json([]));
    const html = await page();
    expect(html).toContain(
      "{ &quot;mcpServers&quot;: { &quot;opencg&quot;: { &quot;command&quot;: &quot;npx&quot;, &quot;args&quot;: [&quot;mcp-remote&quot;, &quot;http://localhost:8181/mcp&quot;] } } }",
    );
    expect(html).toContain("{ &quot;mcpServers&quot;: { &quot;opencg&quot;: { &quot;url&quot;: &quot;http://localhost:8181/mcp&quot; } } }");
  });

  it("says where to find the URL when the setting is unset", async () => {
    vi.stubEnv("OPENCG__MCP__PUBLIC_URL", "");
    pipelineWith(async () => Response.json([]));
    const html = await page();
    expect(html).toContain("has not been told the MCP server");
    expect(html).toContain("OPENCG__MCP__PUBLIC_URL");
  });

  it("adds the sign-in step in oidc mode", async () => {
    vi.stubEnv("OPENCG__AUTH__MODE", "oidc");
    vi.stubEnv("OPENCG__MCP__PUBLIC_URL", "http://localhost:8181");
    pipelineWith(async () => Response.json([]));
    expect(await page()).toContain("Authenticate");
  });

  it("lists every keyboard shortcut and marks hosted docs as external", async () => {
    pipelineWith(async () => Response.json([]));
    const html = await page();
    expect(html).toContain("Open or close the command palette");
    expect(html).toContain("Go to Help and status");
    expect(html).toMatch(/href="https:\/\/github\.com[^"]*DEMO\.md#3-connect-an-ai-tool"[^>]*target="_blank"/);
    expect(html).toContain("(external, opens GitHub in a new tab)");
  });
});
