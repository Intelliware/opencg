## ADDED Requirements

### Requirement: Multi-turn chat with tools

The pipeline's chat client SHALL send a list of messages with optional tool definitions to Ollama's `/api/chat`, and SHALL return the model's text, its tool calls with parsed arguments, its reasoning text when present, the stop reason, and tokens in and out. Unparseable tool arguments MUST be returned as an error the caller can show, not raised.

#### Scenario: Tool call parsed

- **WHEN** the provider returns a message with a `tool_calls` entry for `retrieve_for_context` with arguments `{"query": "loan limits"}`
- **THEN** the client returns one tool call named `retrieve_for_context` with those arguments

#### Scenario: Malformed arguments

- **WHEN** a tool call's arguments are a string that is not valid JSON
- **THEN** the client returns that tool call marked unparseable, with the raw text

### Requirement: Chat model capabilities

The pipeline SHALL read the chat model's capabilities from Ollama's `/api/show` once at start-up and SHALL request reasoning text (`think: true`) only when they include `thinking`. A failed capability read MUST be logged and treated as no `thinking`.

#### Scenario: Capability read fails

- **WHEN** `/api/show` returns an error at start-up
- **THEN** the pipeline starts, logs a warning, and sends no `think` flag
