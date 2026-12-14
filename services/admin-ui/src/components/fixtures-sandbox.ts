// Sample events for the sandbox stories and tests. Not shipped: only stories and tests import it.
import type { SandboxEvent } from "@opencg/shared";

export const FRAGMENT = {
  label: "F1",
  entity_id: "11111111-1111-1111-1111-111111111111",
  source: "git",
  source_uri: "git://example/handbook/onboarding.md",
  title: "Onboarding handbook",
  text: "New staff get a laptop on day one.\nThey meet their buddy on day two.",
  score: 0.8123,
  tokens: 21,
  classification: "internal",
} as const;

export const EVENTS: SandboxEvent[] = [
  {
    event: "start",
    data: {
      correlation_id: "c-1",
      model: "gemma4:31b",
      provider: "ollama",
      prompt_version: "sandbox-prompt/v1",
      reasoning_requested: false,
      tools: ["retrieve_for_context", "traverse_graph"],
      limits: { max_tool_calls: 4, max_history_turns: 6, max_question_chars: 2000, turns_per_hour: 30 },
    },
  },
  {
    event: "model_turn",
    data: { turn: 1, text: "", reasoning: null, tool_calls: [{ call_id: "t1", tool: "retrieve_for_context" }], tools_offered: true, stop_reason: "tool_calls", tokens_in: 400, tokens_out: 30, latency_ms: 900, cost_usd: null },
  },
  { event: "tool_call", data: { call_id: "t1", turn: 1, tool: "retrieve_for_context", arguments: { query: "onboarding" }, raw_arguments: null } },
  {
    event: "tool_result",
    data: { call_id: "t1", tool: "retrieve_for_context", outcome: "ok", error_code: null, content: "[F1] Onboarding handbook\nNew staff get a laptop on day one.", tokens: 21, fragments: [FRAGMENT], audit_id: 42, correlation_id: "c-1", usage: null },
  },
  {
    event: "context",
    data: {
      turn: 2,
      total_tokens: 460,
      tools_offered: ["retrieve_for_context", "traverse_graph"],
      blocks: [
        { role: "system", kind: "system", tokens: 300, text: "You answer from retrieved fragments only." },
        { role: "user", kind: "question", tokens: 12, text: "How does onboarding work?" },
        { role: "tool", kind: "tool_result", tokens: 148, text: "[F1] Onboarding handbook" },
      ],
    },
  },
  {
    event: "answer",
    data: {
      text: "Staff get a laptop on day one [F1]. <b>Bold</b> is not markup here. See [F9].",
      citations: [{ label: "F1", entity_id: FRAGMENT.entity_id, title: FRAGMENT.title, source_uri: FRAGMENT.source_uri }],
      unknown_citations: ["F9"],
      unused: [],
      abstained: false,
    },
  },
  { event: "usage", data: { usage: { total_tokens_in: 860, total_tokens_out: 90, total_latency_ms: 2100, by_stage: [], estimated_cost_usd: 0.0021, cost_complete: true } } },
];
