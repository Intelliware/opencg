// Writes packages/shared/mcp-tools.json from TOOL_DEFINITIONS (add-answer-sandbox D2).
import { writeFileSync } from "node:fs";
import { TOOLS_JSON_PATH, renderToolsJson } from "./tools-json.js";

writeFileSync(TOOLS_JSON_PATH, renderToolsJson());
console.log(`wrote ${TOOLS_JSON_PATH}`);
