// The MCP tool list as JSON, for the pipeline's answer sandbox (add-answer-sandbox D2).
// `pnpm --filter @opencg/mcp-server gen:tools` writes it to packages/shared/mcp-tools.json;
// tools-json.test.ts fails when the committed copy differs.

import { fileURLToPath } from "node:url";
import { IMPLEMENTED_TOOLS, TOOL_DEFINITIONS } from "./tools.js";

export const TOOLS_JSON_PATH = fileURLToPath(
  new URL("../../../packages/shared/mcp-tools.json", import.meta.url),
);

/** The committed file's exact text: implemented tool names plus every definition. */
export function renderToolsJson(): string {
  const doc = {
    $comment:
      "Generated from services/mcp-server/src/tools.ts by `pnpm --filter @opencg/mcp-server gen:tools`. Do not edit.",
    implemented: [...IMPLEMENTED_TOOLS],
    tools: TOOL_DEFINITIONS.map((t) => ({
      name: t.name.replace(/^opencg\//, ""),
      mcp_name: t.name,
      description: t.description,
      inputSchema: t.inputSchema,
    })),
  };
  return `${JSON.stringify(doc, null, 2)}\n`;
}
