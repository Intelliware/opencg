"""The tools the sandbox offers: the MCP server's implemented ones it can run (design D2).

`packages/shared/mcp-tools.json` is generated from the MCP server's
`TOOL_DEFINITIONS`; the pipeline reads it once, so the sandbox offers the
same names, descriptions and input schemas an MCP client sees. Only tools the
sandbox executor runs (`TOOL_ACTIONS`) are offered, so a newly implemented MCP
tool is not offered until the sandbox has a handler for it.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

TOOLS_FILE_ENV = "OPENCG_MCP_TOOLS_FILE"
# MCP tool name -> the action OPA is asked about; the tools the sandbox can run.
TOOL_ACTIONS = {
    "retrieve_for_context": "retrieve",
    "lookup_graph": "graph.read",
    "traverse_graph": "graph.read",
}
# Implemented MCP tools the sandbox never offers. submit_feedback writes usage signals
# that feed ranking; a test page must not change what retrieval returns for everyone.
NOT_OFFERED = frozenset({"submit_feedback"})
_RELATIVE = Path("packages/shared/mcp-tools.json")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]

    def ollama(self) -> dict[str, Any]:
        """The tool in Ollama's `/api/chat` `tools` shape."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.input_schema,
            },
        }


def tools_file() -> Path:
    """`$OPENCG_MCP_TOOLS_FILE`, else the repo (or image) root's copy above this module."""
    override = os.environ.get(TOOLS_FILE_ENV)
    if override:
        return Path(override)
    for parent in Path(__file__).resolve().parents:
        candidate = parent / _RELATIVE
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"{_RELATIVE} not found above {__file__}; set {TOOLS_FILE_ENV}")


@lru_cache(maxsize=1)
def offered_tools() -> tuple[ToolSpec, ...]:
    """The implemented MCP tools the sandbox can run, in the file's order."""
    doc = json.loads(tools_file().read_text())
    implemented = set(doc["implemented"])
    return tuple(
        ToolSpec(name=t["name"], description=t["description"], input_schema=t["inputSchema"])
        for t in doc["tools"]
        if t["name"] in implemented and t["name"] in TOOL_ACTIONS
    )
