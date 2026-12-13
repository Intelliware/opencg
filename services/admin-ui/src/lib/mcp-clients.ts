// What each MCP client needs to reach this deployment: its configuration,
// its install link, and its OAuth redirect URI. docs/MCP.md documents the same
// forms; mcp-clients.test.ts pins them.

export const SERVER_NAME = "opencg";
export const DISPLAY_NAME = "openCG";
export const URL_PLACEHOLDER = "<mcp-url>";
export const API_KEY_PLACEHOLDER = "<api-key>";

export type AuthMode = "none" | "oidc";

export interface ConnectSettings {
  /** `${OPENCG__MCP__PUBLIC_URL}/mcp`, or null when the admin UI wasn't told. */
  endpoint: string | null;
  mode: AuthMode;
  environment: string;
}

/** A client ID from the administrator, and the callback port it was registered with. */
export interface ClientIdChoice {
  clientId: string;
  port: string;
}

export const MCP_CLIENTS = [
  { id: "claude-code", name: "Claude Code" },
  { id: "claude-desktop", name: "Claude Desktop" },
  { id: "cursor", name: "Cursor" },
  { id: "vscode", name: "VS Code" },
  { id: "claude-ai", name: "claude.ai" },
  { id: "chatgpt", name: "ChatGPT" },
  { id: "other", name: "Other clients" },
] as const;

export type McpClientId = (typeof MCP_CLIENTS)[number]["id"];

/** The client a `?client=` value names; anything else is Claude Code. */
export function clientFromParam(value: string | null | undefined): McpClientId {
  return MCP_CLIENTS.find((c) => c.id === value)?.id ?? "claude-code";
}

/** The bundled Keycloak lets local clients register themselves only in dev and test. */
export function selfRegistrationLikely(environment: string): boolean {
  return environment === "dev" || environment === "test";
}

/** Open mode has no sign-in to lock `/mcp` down; API keys are accepted only in dev. */
export function apiKeyOffered(settings: ConnectSettings): boolean {
  return settings.mode === "none" && settings.environment === "dev";
}

const url = (s: ConnectSettings) => s.endpoint ?? URL_PLACEHOLDER;
const idOf = (c: ClientIdChoice) => c.clientId.trim() || "<client-id>";
const portOf = (c: ClientIdChoice) => c.port.trim() || "<port>";
const json = (value: unknown) => JSON.stringify(value, null, 2);
const bearer = `Bearer ${API_KEY_PLACEHOLDER}`;

// --- configuration ---------------------------------------------------------

export function claudeCodeCommand(s: ConnectSettings, choice?: ClientIdChoice, apiKey = false): string {
  if (apiKey) return `claude mcp add --transport http --header "Authorization: ${bearer}" ${SERVER_NAME} ${url(s)}`;
  if (choice) {
    return `claude mcp add --transport http --client-id ${idOf(choice)} --callback-port ${portOf(choice)} ${SERVER_NAME} ${url(s)}`;
  }
  return `claude mcp add --transport http ${SERVER_NAME} ${url(s)}`;
}

export function claudeDesktopConfig(s: ConnectSettings, choice?: ClientIdChoice): string {
  const args = choice
    ? [
        "-y",
        "mcp-remote",
        url(s),
        portOf(choice),
        "--transport",
        "http-only",
        "--static-oauth-client-info",
        JSON.stringify({ client_id: idOf(choice) }),
      ]
    : ["mcp-remote", url(s)];
  return json({ mcpServers: { [SERVER_NAME]: { command: "npx", args } } });
}

function cursorEntry(s: ConnectSettings, choice?: ClientIdChoice, apiKey = false): Record<string, unknown> {
  if (apiKey) return { url: url(s), headers: { Authorization: bearer } };
  if (choice) return { url: url(s), auth: { CLIENT_ID: idOf(choice) } };
  return { url: url(s) };
}

export function cursorConfig(s: ConnectSettings, choice?: ClientIdChoice, apiKey = false): string {
  return json({ mcpServers: { [SERVER_NAME]: cursorEntry(s, choice, apiKey) } });
}

function vscodeEntry(s: ConnectSettings, choice?: ClientIdChoice, apiKey = false): Record<string, unknown> {
  if (apiKey) return { type: "http", url: url(s), headers: { Authorization: bearer } };
  if (choice) return { type: "http", url: url(s), oauth: { clientId: idOf(choice) } };
  return { type: "http", url: url(s) };
}

export function vscodeConfig(s: ConnectSettings, choice?: ClientIdChoice, apiKey = false): string {
  return json({ servers: { [SERVER_NAME]: vscodeEntry(s, choice, apiKey) } });
}

/** The redirect URIs a client ID must allow, per client. */
export function redirectUris(client: McpClientId, choice: ClientIdChoice): string[] {
  switch (client) {
    case "claude-code":
      return [`http://localhost:${portOf(choice)}/callback`];
    case "claude-desktop":
      return [`http://localhost:${portOf(choice)}/oauth/callback`];
    case "cursor":
      return ["http://localhost:8787/callback"];
    case "vscode":
      return ["http://127.0.0.1:33418/", "https://vscode.dev/redirect"];
    case "claude-ai":
      return ["https://claude.ai/api/mcp/auth_callback"];
    default:
      return [];
  }
}

// --- install links ---------------------------------------------------------

/** Base64url of UTF-8 text, the same in the browser and on the server. */
function base64url(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** VS Code's `mcp/install` link; never carries a header. */
export function vscodeInstallLink(endpoint: string, choice?: ClientIdChoice, insiders = false): string {
  const entry = vscodeEntry({ endpoint, mode: "oidc", environment: "" }, choice?.clientId.trim() ? choice : undefined);
  const scheme = insiders ? "vscode-insiders" : "vscode";
  return `${scheme}:mcp/install?${encodeURIComponent(JSON.stringify({ name: SERVER_NAME, ...entry }))}`;
}

/** Cursor's install deeplink; never carries a header. */
export function cursorInstallLink(endpoint: string, choice?: ClientIdChoice): string {
  const entry = cursorEntry({ endpoint, mode: "oidc", environment: "" }, choice?.clientId.trim() ? choice : undefined);
  return `cursor://anysphere.cursor-deeplink/mcp/install?name=${SERVER_NAME}&config=${base64url(JSON.stringify(entry))}`;
}

/** claude.ai's Add custom connector dialog, prefilled; Claude Desktop shares its connectors. */
export function claudeAiInstallLink(endpoint: string): string {
  const qs = new URLSearchParams({
    modal: "add-custom-connector",
    connectorName: DISPLAY_NAME,
    connectorUrl: endpoint,
  });
  return `https://claude.ai/customize/connectors?${qs.toString().replace(/\+/g, "%20")}`;
}

/** ChatGPT has no install link; this opens the page where custom MCP servers are added. */
export const CHATGPT_PLUGINS_URL = "https://chatgpt.com/plugins";

// --- reachability ----------------------------------------------------------

const PRIVATE_HOST = [
  /^localhost$/i,
  /\.localhost$/i,
  /\.local$/i,
  /^127\./,
  /^10\./,
  /^192\.168\./,
  /^172\.(1[6-9]|2\d|3[01])\./,
  /^169\.254\./,
  /^0\.0\.0\.0$/,
  /^\[?::1\]?$/,
  /^\[?f[cd][0-9a-f]{2}:/i,
];

/**
 * Why a cloud client (claude.ai, ChatGPT) can't reach the endpoint, or null
 * when nothing rules it out. It never claims the address is reachable.
 */
export function cloudReachabilityProblem(endpoint: string | null): string | null {
  if (!endpoint) return "The admin UI hasn't been told the MCP server's address.";
  let parsed: URL;
  try {
    parsed = new URL(endpoint);
  } catch {
    return "The MCP server's address isn't a valid URL.";
  }
  if (parsed.protocol !== "https:") return "The address isn't HTTPS.";
  if (PRIVATE_HOST.some((re) => re.test(parsed.hostname))) {
    return "The address is local or private, so the internet can't reach it.";
  }
  return null;
}
