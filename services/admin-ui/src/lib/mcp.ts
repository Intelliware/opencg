/**
 * The Streamable HTTP endpoint for an MCP server base URL. Clients connect to
 * `<base>/mcp`, not to the base itself, and a trailing slash on the setting
 * must not produce `//mcp`. Null when the setting is unset or blank.
 */
export function mcpEndpoint(base: string | undefined): string | null {
  const trimmed = base?.trim().replace(/\/+$/, "");
  return trimmed ? `${trimmed}/mcp` : null;
}
