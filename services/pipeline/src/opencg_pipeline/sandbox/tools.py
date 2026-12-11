"""The tools the sandbox offers: the MCP server's implemented ones (design D2).

`packages/shared/mcp-tools.json` is generated from the MCP server's
`TOOL_DEFINITIONS`; the pipeline reads it once, so the sandbox offers the
same names, descriptions and input schemas an MCP client sees.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

TOOLS_FILE_ENV = "OPENCG_MCP_TOOLS_FILE"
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
    """The implemented MCP tools, in the file's order."""
    doc = json.loads(tools_file().read_text())
    implemented = set(doc["implemented"])
    return tuple(
        ToolSpec(name=t["name"], description=t["description"], input_schema=t["inputSchema"])
        for t in doc["tools"]
        if t["name"] in implemented
    )
