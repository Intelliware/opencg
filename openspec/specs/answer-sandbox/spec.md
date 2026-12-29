# answer-sandbox Specification

## Purpose
Let a signed-in user ask a question in the admin UI and watch openCG's whole path to an answer: the configured chat model calls openCG's MCP tools as that caller, and the trace shows each tool call, the fragments and graph context returned and why each was chosen, the context window the model received, and the answer with each citation tied to a fragment.

## Requirements

### Requirement: Sandbox chat route

The pipeline SHALL serve `POST /sandbox/chat`, which takes a question and up to `max_history_turns` earlier question-and-answer pairs and answers with a `text/event-stream` trace. The route MUST map to the `sandbox.chat` action, and the conversation MUST NOT be stored by the pipeline.

#### Scenario: A reader asks a question

- **WHEN** a caller with the `reader` role sends `POST /sandbox/chat` with a question
- **THEN** the response has content type `text/event-stream`
- **AND** its first event is `start` and its last is `answer` or `error`

#### Scenario: A caller without the action is refused

- **WHEN** OPA data grants `sandbox.chat` to no role the caller holds
- **THEN** the route returns 403 before any model call

#### Scenario: No transcript is kept

- **WHEN** a question has been answered
- **THEN** no table holds the question or answer text, and no log line contains them

### Requirement: Sandbox tools match the MCP server

The sandbox SHALL offer the model the MCP server's implemented tools that the sandbox can run (today `retrieve_for_context` and `traverse_graph`), with the definitions in `packages/shared/mcp-tools.json`, which MUST be generated from the MCP server's `TOOL_DEFINITIONS`. A test MUST fail when the committed file differs from the definitions.

#### Scenario: Tools offered today

- **WHEN** the sandbox calls the model
- **THEN** the tools offered are `retrieve_for_context` and `traverse_graph`, with the MCP server's descriptions and input schemas

#### Scenario: Definitions drift

- **WHEN** a tool's description changes in `services/mcp-server/src/tools.ts` and `packages/shared/mcp-tools.json` is not regenerated
- **THEN** the MCP server's test suite fails

### Requirement: Tools run as the caller

The sandbox SHALL run every tool call in-process with the caller's identity, so entitlement applies as it does for MCP. Each retrieval MUST write its normal audit row with tool `sandbox`, and every retrieval for one question MUST share that question's correlation ID.

#### Scenario: Retrieval is audited

- **WHEN** the model calls `retrieve_for_context` during a question
- **THEN** an audit row exists with tool `sandbox` and the correlation ID from the `start` event
- **AND** the `tool_result` event carries that audit row's ID

#### Scenario: Confidential content stays hidden

- **WHEN** `demo-reader` asks a question whose best match is a `confidential:legal` document
- **THEN** no event contains text, a title or a URI from a `confidential:legal` document

#### Scenario: Same fragments as retrieve

- **WHEN** the model calls `retrieve_for_context` with a query
- **THEN** the fragments in the `tool_result` event equal those `POST /retrieve` returns for the same query, arguments and identity

### Requirement: Bounded agent loop

The sandbox SHALL run at most `max_tool_calls` tool calls per question (default 4), then make one final model call with no tools. A tool error MUST be returned to the model as the tool's result and shown in the trace; a provider error MUST end the question with an `error` event and no answer.

#### Scenario: Tool-call limit

- **WHEN** the model asks for a fifth tool call in one question
- **THEN** the call is not run, and the next model call offers no tools

#### Scenario: Tool error

- **WHEN** the model calls `traverse_graph` with an unknown concept ID
- **THEN** a `tool_result` event has outcome `error`, and the loop continues

#### Scenario: Provider timeout

- **WHEN** the chat provider times out
- **THEN** the stream ends with an `error` event with code `provider_timeout` and no `answer` event

### Requirement: Trace events

The trace SHALL contain `start`, `model_turn`, `tool_call`, `tool_result`, `graph_context`, `context`, `answer`, `usage` and `error` events as design D6 defines. A `context` event MUST precede every model call and list each block the model receives, in order, with its role, kind, token count and text.

#### Scenario: The context window is shown

- **WHEN** the model is called after a retrieval
- **THEN** the preceding `context` event lists the system prompt, the history, the question, the assistant's tool call and the tool result, in that order

#### Scenario: Usage is reported

- **WHEN** a question is answered
- **THEN** a `usage` event reports tokens and estimated cost per stage, including `sandbox_answer` and retrieval's embedding stage

### Requirement: Fragment labels and citations

The sandbox SHALL label each fragment a question receives `F1`, `F2` and onward, in the order the model first receives it, and the model's tool results MUST show those labels. The `answer` event MUST map each `[Fn]` in the answer to its fragment, list unknown labels separately, and mark uncited fragments unused.

#### Scenario: Citations resolve

- **WHEN** the answer contains `[F2]`
- **THEN** the `answer` event maps `F2` to the second fragment the model received, with its entity ID

#### Scenario: Unknown citation

- **WHEN** the answer contains `[F9]` and the question received four fragments
- **THEN** the `answer` event lists `F9` under unknown citations

### Requirement: Model reasoning is shown only when the provider returns it

The sandbox SHALL request reasoning text only when the chat model reports a `thinking` capability, and SHALL show it in `model_turn` events labelled as the model's own account. The sandbox MUST NOT generate an explanation of an answer with another model call.

#### Scenario: Model without thinking

- **WHEN** the configured model's capabilities lack `thinking`
- **THEN** `model_turn` events have no reasoning text, and no extra model call is made

### Requirement: Sandbox limits

The sandbox SHALL refuse with 422, before any model call, a question over `max_question_chars` (default 2,000) or history over `max_history_turns` (default 6) turns or `max_history_chars` (default 20,000) characters in total across the earlier questions and answers. It SHALL return 429 `sandbox_rate_limited` with `Retry-After` past `turns_per_hour` per principal (default 30), and 409 `sandbox_busy` while that principal has a question in flight.

#### Scenario: Hourly limit

- **WHEN** a principal sends a 31st question within an hour with the default limit
- **THEN** the route returns 429 with code `sandbox_rate_limited` and a `Retry-After` header

#### Scenario: One question at a time

- **WHEN** a principal sends a question while their previous one is still streaming
- **THEN** the route returns 409 with code `sandbox_busy`

### Requirement: Sandbox availability

The route SHALL return 503 `sandbox_unavailable` when `sandbox.enabled` is false or no chat provider is configured, without calling any model.

#### Scenario: No chat provider

- **WHEN** the pipeline starts with no chat provider configured
- **THEN** `POST /sandbox/chat` returns 503 with code `sandbox_unavailable`

### Requirement: Sandbox token accounting

Every sandbox model call SHALL increment `opencg_tokens_total` with `stage="sandbox_answer"` and set token span attributes, and every question SHALL increment `opencg_sandbox_turns_total` with its outcome (`answered`, `abstained`, `error` or `rate_limited`).

#### Scenario: Tokens counted

- **WHEN** a question makes three model calls
- **THEN** `opencg_tokens_total{stage="sandbox_answer"}` rises by the input and output tokens of all three

### Requirement: Sandbox smoke check

The smoke suite SHALL ask the sandbox one question against the deterministic chat stub, which calls `retrieve_for_context` once and then answers citing `[F1]`, and MUST check that the stream ends with an `answer` whose `F1` resolves to a fragment and whose audit row has tool `sandbox`.

#### Scenario: Smoke passes

- **WHEN** `make smoke` runs against the stack with the chat stub
- **THEN** the sandbox check passes

### Requirement: Retrieval explanations in the trace

For each retrieval tool call, the sandbox SHALL ask retrieval for its explanation and add it to that call's `tool_result` event, keyed by fragment label. The tool result passed to the model MUST NOT contain the explanation.

#### Scenario: Explanation added to the trace only

- **WHEN** the model calls `retrieve_for_context` and retrieval returns fragments `F1` to `F4`
- **THEN** the `tool_result` event carries an explanation for each of `F1` to `F4` and the request's funnel
- **AND** the `context` event's tool-result block contains no explanation text

### Requirement: Graph context event

After each tool call that returns fragments or graph data, the sandbox SHALL emit a `graph_context` event with the nodes and edges involved in the question so far. Each node MUST have exactly one role, `used`, `retrieval` or `linked`, and a reason.

#### Scenario: One event per tool call

- **WHEN** a question makes a retrieval call and then a traversal call
- **THEN** the trace contains two `graph_context` events, the second including the nodes of the first

### Requirement: Graph context roles

A node SHALL be `used` when it is in the result of a `traverse_graph` call the model made, with that call's ID, start concept and depth as its reason. It SHALL be `retrieval` when retrieval added it through the graph, with the stage that added it. It SHALL be `linked` when its evidence includes the entity of a fragment in the context, with those fragments' labels. `linked` edges MUST be confirmed edges between two nodes in the event.

#### Scenario: Traversed nodes are marked used

- **WHEN** the model calls `traverse_graph` from concept `Fee schedule` at depth 1 and gets three neighbours
- **THEN** the next `graph_context` event marks `Fee schedule` and the three neighbours `used`, with that call's ID and depth

#### Scenario: Concepts supported by sources are marked linked

- **WHEN** retrieval returns `F2`, and concept `Wire transfer` has evidence in `F2`'s entity
- **THEN** the next `graph_context` event contains `Wire transfer` as `linked` with reason fragments `["F2"]`

#### Scenario: No retrieval role while retrieval ignores the graph

- **WHEN** retrieval adds no graph context
- **THEN** no node in the event has role `retrieval`

### Requirement: Graph context entitlement and size

Every node and edge in a `graph_context` event SHALL pass the same graph entitlement as the `/graph` routes for the caller. The event MUST hold at most 40 nodes and 80 edges, `used` first, then `retrieval`, then `linked`, and report how many more were left out.

#### Scenario: A reader never sees a confidential-only concept

- **WHEN** a principal with roles `["reader"]` asks a question, and a concept's only evidence is in a confidential entity
- **THEN** no `graph_context` event contains that concept or its edges

#### Scenario: Large neighbourhoods are capped

- **WHEN** the fragments link to 120 concepts
- **THEN** the event holds at most 40 nodes and reports how many were left out

### Requirement: Trace explanations come from the pipeline

Every reason in the trace SHALL come from retrieval's explanation, the tool calls or graph evidence. The sandbox MUST NOT call a model to explain a choice.

#### Scenario: No extra model calls

- **WHEN** a question needs two tool calls and a final answer
- **THEN** the chat model is called exactly three times, the same as without explanations

### Requirement: Sandbox runs lookup_graph

The sandbox SHALL run the MCP server's `lookup_graph` tool in-process as the caller, under the same action and entitlement as an MCP client, so both the Chat and Agent pages offer it. Graph nodes it returns MUST be labelled `N1`, `N2` and so on in the order the question or run first reaches them.

#### Scenario: Offered to the model

- **WHEN** a Chat question or an agent run starts
- **THEN** the tools offered to the model include `lookup_graph` with the MCP server's description and input schema

#### Scenario: Node labels

- **WHEN** a `lookup_graph` call returns two concepts
- **THEN** its `tool_result` event labels them `N1` and `N2`

### Requirement: Navigation path in graph context

Every node in a `graph_context` event SHALL carry its label and the step at which it was first reached. The event SHALL also carry a path: the ordered visits to fragments and nodes, each with the tool call that reached it. Visits MUST follow the order of the tool calls.

#### Scenario: Path follows the calls

- **WHEN** an agent looks up `Wire transfer`, traverses to `Enhanced due diligence`, then retrieves the procedure for it
- **THEN** the path lists `Wire transfer`, `Enhanced due diligence` and the procedure's fragments in that order, each with its tool call

### Requirement: Sandbox model list

The pipeline SHALL serve `GET /sandbox/models`, allowed to a caller holding the `sandbox.chat` action or the `sandbox.agent` action, returning the catalogue entries offered to the caller's tenant, the tenant's default first and the rest in configuration order. Each item SHALL have `id`, `label`, `provider`, `model`, `default`, `available`, `unavailable_reason`, `tools`, `thinking` and `priced`. The response MUST NOT contain any entry's `base_url` or `api_key`.

#### Scenario: Two models offered

- **WHEN** `bob` in tenant `default` requests the list and two entries are offered to `default`, one marked default
- **THEN** the response lists both, the default first, then the other, with exactly one `default: true`

#### Scenario: No secrets in the list

- **WHEN** an entry has an API key configured
- **THEN** the serialised response contains no `base_url` or `api_key` field and not the key's value

#### Scenario: Caller with only the agent action

- **WHEN** a caller holding `sandbox.agent` but not `sandbox.chat` requests the list
- **THEN** the route returns the list

#### Scenario: Caller with only the chat action

- **WHEN** a caller holding `sandbox.chat` but not `sandbox.agent` requests the list
- **THEN** the route returns the list

#### Scenario: Caller with neither sandbox action

- **WHEN** a caller holding neither `sandbox.chat` nor `sandbox.agent` requests the list
- **THEN** the route returns 403

### Requirement: Sandbox model choice

`POST /sandbox/chat` SHALL accept an optional `model` ID. Without one, the question SHALL use the caller's tenant default, and every model call for the question SHALL go to the chosen entry.

#### Scenario: Chosen model answers

- **WHEN** `bob` sends a question with `model: "qwen_local"` and that entry is offered to bob's tenant and available
- **THEN** every model call for that question goes to `qwen_local`'s endpoint and model

#### Scenario: Default model

- **WHEN** a question has no `model` field
- **THEN** it uses the entry that is default for the caller's tenant

### Requirement: Sandbox model refusal

The route SHALL resolve the model before counting the question against rate limits and before any model call, and SHALL return 422 with code `sandbox_model_unavailable` when the ID is unknown, not offered to the caller's tenant, or unavailable. The refusal MUST be the same for an ID that exists only for another tenant as for one that does not exist. When no model is offered to the caller's tenant, the route SHALL return 503 `sandbox_unavailable`.

#### Scenario: Model from another tenant

- **WHEN** a caller in tenant `default` sends `model: "acme_only"`, an entry offered only to tenant `acme`
- **THEN** the route returns 422 `sandbox_model_unavailable` with no model call, the question does not count against the caller's hourly limit, and the response body is the same as for an unknown ID

#### Scenario: No model for the tenant

- **WHEN** no catalogue entry is offered to the caller's tenant
- **THEN** `POST /sandbox/chat` returns 503 `sandbox_unavailable` with no model call

### Requirement: Chosen model in the trace and accounting

The `start` event SHALL carry the chosen model's `id`, `label`, `provider` and `model`. Every model call for the question SHALL record tokens, spans and cost under the chosen entry's `provider` and `model`. A model with no price entry SHALL show its cost as unpriced, not zero.

#### Scenario: Tokens labelled by the chosen model

- **WHEN** a question runs on entry `qwen_local` with provider `ollama` and model `qwen3:14b`
- **THEN** `opencg_tokens_total{stage="sandbox_answer",provider="ollama",model="qwen3:14b"}` rises by that question's tokens

#### Scenario: Unpriced model

- **WHEN** a question runs on a model with no price entry
- **THEN** the trace's usage event marks the cost unpriced
