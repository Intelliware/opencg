import { describe, expect, it } from "vitest";
import {
  CHATGPT_PLUGINS_URL,
  apiKeyOffered,
  claudeAiInstallLink,
  claudeCodeCommand,
  claudeDesktopConfig,
  clientFromParam,
  cloudReachabilityProblem,
  cursorConfig,
  cursorInstallLink,
  redirectUris,
  selfRegistrationLikely,
  vscodeConfig,
  vscodeInstallLink,
  type ConnectSettings,
} from "./mcp-clients";

const URL_ = "https://mcp.example.com/mcp";
const oidc: ConnectSettings = { endpoint: URL_, mode: "oidc", environment: "production" };
const open: ConnectSettings = { endpoint: "http://localhost:8181/mcp", mode: "none", environment: "dev" };
const choice = { clientId: "opencg-claude-code", port: "33418" };
const parse = (text: string) => JSON.parse(text);

describe("configuration, as docs/MCP.md documents it", () => {
  it("Claude Code: self-registering, client ID and API key forms", () => {
    expect(claudeCodeCommand(oidc)).toBe(`claude mcp add --transport http opencg ${URL_}`);
    expect(claudeCodeCommand(oidc, choice)).toBe(
      `claude mcp add --transport http --client-id opencg-claude-code --callback-port 33418 opencg ${URL_}`,
    );
    expect(claudeCodeCommand(open, undefined, true)).toBe(
      'claude mcp add --transport http --header "Authorization: Bearer <api-key>" opencg http://localhost:8181/mcp',
    );
  });

  it("Claude Desktop: mcp-remote, and its static client form", () => {
    expect(parse(claudeDesktopConfig(oidc))).toEqual({
      mcpServers: { opencg: { command: "npx", args: ["mcp-remote", URL_] } },
    });
    expect(parse(claudeDesktopConfig(oidc, choice)).mcpServers.opencg.args).toEqual([
      "-y",
      "mcp-remote",
      URL_,
      "33418",
      "--transport",
      "http-only",
      "--static-oauth-client-info",
      '{"client_id":"opencg-claude-code"}',
    ]);
  });

  it("Cursor and VS Code: url, client ID and header forms", () => {
    expect(parse(cursorConfig(oidc))).toEqual({ mcpServers: { opencg: { url: URL_ } } });
    expect(parse(cursorConfig(oidc, choice)).mcpServers.opencg.auth).toEqual({ CLIENT_ID: "opencg-claude-code" });
    expect(parse(cursorConfig(open, undefined, true)).mcpServers.opencg.headers).toEqual({
      Authorization: "Bearer <api-key>",
    });
    expect(parse(vscodeConfig(oidc))).toEqual({ servers: { opencg: { type: "http", url: URL_ } } });
    expect(parse(vscodeConfig(oidc, choice)).servers.opencg.oauth).toEqual({ clientId: "opencg-claude-code" });
  });

  it("keeps placeholders until the user fills them in", () => {
    const empty = { clientId: "", port: "" };
    expect(claudeCodeCommand({ ...oidc, endpoint: null }, empty)).toBe(
      "claude mcp add --transport http --client-id <client-id> --callback-port <port> opencg <mcp-url>",
    );
  });

  it("names each client's redirect URI", () => {
    expect(redirectUris("claude-code", choice)).toEqual(["http://localhost:33418/callback"]);
    expect(redirectUris("claude-desktop", choice)).toEqual(["http://localhost:33418/oauth/callback"]);
    expect(redirectUris("cursor", choice)).toEqual(["http://localhost:8787/callback"]);
    expect(redirectUris("vscode", choice)).toEqual(["http://127.0.0.1:33418/", "https://vscode.dev/redirect"]);
    expect(redirectUris("claude-ai", choice)).toEqual(["https://claude.ai/api/mcp/auth_callback"]);
  });
});

describe("install links", () => {
  it("VS Code: the URL-encoded entry with its name, and Insiders' scheme", () => {
    const link = vscodeInstallLink(URL_);
    expect(link.startsWith("vscode:mcp/install?")).toBe(true);
    expect(JSON.parse(decodeURIComponent(link.slice("vscode:mcp/install?".length)))).toEqual({
      name: "opencg",
      type: "http",
      url: URL_,
    });
    expect(vscodeInstallLink(URL_, undefined, true).startsWith("vscode-insiders:mcp/install?")).toBe(true);
    const withId = vscodeInstallLink(URL_, choice);
    expect(JSON.parse(decodeURIComponent(withId.split("?")[1])).oauth).toEqual({ clientId: "opencg-claude-code" });
  });

  it("Cursor: name and base64url config", () => {
    const link = new URL(cursorInstallLink(URL_, choice));
    expect(`${link.protocol}//${link.host}${link.pathname}`).toBe("cursor://anysphere.cursor-deeplink/mcp/install");
    expect(link.searchParams.get("name")).toBe("opencg");
    const config = link.searchParams.get("config")!;
    expect(config).toMatch(/^[A-Za-z0-9_-]+$/);
    const decoded = atob(config.replace(/-/g, "+").replace(/_/g, "/"));
    expect(JSON.parse(decoded)).toEqual({ url: URL_, auth: { CLIENT_ID: "opencg-claude-code" } });
  });

  it("claude.ai: the add-custom-connector dialog with the name and URL", () => {
    expect(claudeAiInstallLink(URL_)).toBe(
      "https://claude.ai/customize/connectors?modal=add-custom-connector&connectorName=openCG&connectorUrl=https%3A%2F%2Fmcp.example.com%2Fmcp",
    );
    expect(CHATGPT_PLUGINS_URL).toBe("https://chatgpt.com/plugins");
  });

  it("never carries a header or a key", () => {
    for (const link of [vscodeInstallLink(URL_, choice), cursorInstallLink(URL_, choice), claudeAiInstallLink(URL_)]) {
      expect(decodeURIComponent(link)).not.toMatch(/Authorization|Bearer|api-key/i);
    }
  });
});

describe("cloud reachability", () => {
  it.each([
    [null, "hasn't been told"],
    ["http://mcp.example.com/mcp", "isn't HTTPS"],
    ["https://localhost:8181/mcp", "local or private"],
    ["https://127.0.0.1/mcp", "local or private"],
    ["https://10.1.2.3/mcp", "local or private"],
    ["https://192.168.1.4/mcp", "local or private"],
    ["https://172.20.0.5/mcp", "local or private"],
    ["https://opencg.local/mcp", "local or private"],
    ["not a url", "valid URL"],
  ])("rules out %s", (endpoint, reason) => {
    expect(cloudReachabilityProblem(endpoint)).toContain(reason);
  });

  it("doesn't rule out a public HTTPS host", () => {
    expect(cloudReachabilityProblem(URL_)).toBeNull();
    expect(cloudReachabilityProblem("https://172.32.0.1/mcp")).toBeNull();
  });
});

describe("deployment", () => {
  it("reads the client, the environment and the API key offer", () => {
    expect(clientFromParam("vscode")).toBe("vscode");
    expect(clientFromParam("nope")).toBe("claude-code");
    expect(clientFromParam(null)).toBe("claude-code");
    expect(selfRegistrationLikely("dev")).toBe(true);
    expect(selfRegistrationLikely("production")).toBe(false);
    expect(apiKeyOffered(open)).toBe(true);
    expect(apiKeyOffered(oidc)).toBe(false);
  });
});
