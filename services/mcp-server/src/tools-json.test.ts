import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { TOOLS_JSON_PATH, renderToolsJson } from "./tools-json.js";
import { IMPLEMENTED_TOOLS, NotImplementedInMvpError, TOOL_DEFINITIONS, callTool } from "./tools.js";
import { loadConfig } from "./config.js";

describe("packages/shared/mcp-tools.json", () => {
  it("matches TOOL_DEFINITIONS (run `pnpm --filter @opencg/mcp-server gen:tools`)", () => {
    expect(readFileSync(TOOLS_JSON_PATH, "utf8")).toBe(renderToolsJson());
  });

  it("lists exactly the tools callTool runs", async () => {
    const config = loadConfig({ OPENCG__PIPELINE__URL: "http://unused" });
    const ctx = { config, pipeline: {} as never };
    for (const def of TOOL_DEFINITIONS) {
      const short = def.name.replace(/^opencg\//, "");
      const notImplemented = await callTool(def.name, {}, ctx).then(
        () => false,
        (error: unknown) => error instanceof NotImplementedInMvpError,
      );
      expect(notImplemented, short).toBe(!IMPLEMENTED_TOOLS.includes(short as never));
    }
  });
});
