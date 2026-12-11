"""The answer sandbox: `POST /sandbox/chat` (add-answer-sandbox).

A short agent loop on the configured chat model that offers the MCP server's
implemented tools, runs them in-process as the caller, and streams every step.
"""
