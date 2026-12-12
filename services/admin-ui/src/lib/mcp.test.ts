import { describe, expect, it } from "vitest";

import { mcpEndpoint } from "./mcp";

describe("mcpEndpoint", () => {
  it.each([
    ["http://localhost:8181", "http://localhost:8181/mcp"],
    ["http://localhost:8181/", "http://localhost:8181/mcp"],
    ["https://mcp.example.com//", "https://mcp.example.com/mcp"],
    ["  http://localhost:8181  ", "http://localhost:8181/mcp"],
  ])("turns %s into %s", (base, endpoint) => {
    expect(mcpEndpoint(base)).toBe(endpoint);
  });

  it.each([[undefined], [""], ["   "], ["/"]])("is null for %j", (base) => {
    expect(mcpEndpoint(base)).toBeNull();
  });
});
