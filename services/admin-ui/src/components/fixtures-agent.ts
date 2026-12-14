// Sample agent runs for the Agent stories and tests. Not shipped: only stories and tests import it.
import type {
  GraphContextNode,
  SandboxEvent,
  SandboxFragment,
  SandboxGraphContextEvent,
  SandboxReportEvent,
  SandboxStepEvent,
} from "@opencg/shared";

import { ADMIN_EXPLANATION, EXPLANATIONS } from "./fixtures-sandbox";

export const AGENT_FRAGMENTS: SandboxFragment[] = [
  {
    label: "F1",
    entity_id: "22222222-2222-2222-2222-222222222222",
    source: "git",
    source_uri: "git://demo/payments/approval-policy.md",
    title: "Payment approval policy",
    text: "Wires over $10,000 need enhanced due diligence before release.",
    score: 0.84,
    tokens: 18,
    classification: "internal",
  },
  {
    label: "F2",
    entity_id: "33333333-3333-3333-3333-333333333333",
    source: "git",
    source_uri: "git://demo/payments/fee-schedule.md",
    title: "Fee schedule",
    text: "Overseas wires carry a flat fee of $35.",
    score: 0.77,
    tokens: 12,
    classification: "internal",
  },
];

const node = (concept_id: string, name: string, label: string, first_step: number): GraphContextNode => ({
  concept_id,
  name,
  kind: null,
  role: "used",
  label,
  first_step,
  call_id: "t2",
  start_concept_id: "c-wire",
  depth: label === "N1" ? 0 : 1,
  stage: null,
  fragments: [],
});

/** Five visits: two fragments, then three node visits (one a revisit). */
export const AGENT_GRAPH: SandboxGraphContextEvent = {
  nodes: [
    node("c-wire", "Wire transfer", "N1", 2),
    node("c-edd", "Enhanced due diligence", "N2", 2),
    { ...node("c-fees", "Fee schedule", "N3", 2), role: "linked", call_id: null, start_concept_id: null, depth: null, fragments: ["F2"] },
  ],
  edges: [
    { edge_id: "e1", source: "c-wire", target: "c-edd", type: "REQUIRES", role: "used", confirmed: true },
    { edge_id: "e2", source: "c-wire", target: "c-fees", type: "RELATED_TO", role: "linked", confirmed: false },
  ],
  omitted_nodes: 0,
  omitted_edges: 0,
  path: [
    { order: 1, kind: "fragment", label: "F1", call_id: "t1", step: 1 },
    { order: 2, kind: "fragment", label: "F2", call_id: "t1", step: 1 },
    { order: 3, kind: "node", label: "N1", call_id: "t2", step: 2 },
    { order: 4, kind: "node", label: "N2", call_id: "t2", step: 2 },
    { order: 5, kind: "node", label: "N1", call_id: "t3", step: 3 },
  ],
};

export const AGENT_REPORT: SandboxReportEvent = {
  outcome: "partial",
  findings: [
    { text: "A $12,500 overseas wire needs enhanced due diligence before release.", citations: ["F1", "N2"] },
    { text: "The overseas wire fee is $35 <b>flat</b>.", citations: ["F2", "F9"] },
  ],
  gaps: ["The customer's risk rating was not in the input."],
  next_actions: ["Ask compliance to confirm the due diligence checklist."],
  citations: [
    { label: "F1", kind: "fragment", target_id: AGENT_FRAGMENTS[0].entity_id, title: "Payment approval policy" },
    { label: "F2", kind: "fragment", target_id: AGENT_FRAGMENTS[1].entity_id, title: "Fee schedule" },
    { label: "N2", kind: "node", target_id: "c-edd", title: "Enhanced due diligence" },
  ],
  unknown_citations: ["F9"],
  reason: null,
  budget_reached: false,
};

export const AGENT_STEPS: SandboxStepEvent[] = [
  { step: 1, call_id: "t1", tool: "retrieve_for_context", intent: "The input is a wire over $10,000, so I'll look up the approval rule and the fees.", dead_end: false, repeat: false, over_budget: false },
  { step: 2, call_id: "t2", tool: "traverse_graph", intent: null, dead_end: false, repeat: false, over_budget: false },
  { step: 3, call_id: "t3", tool: "traverse_graph", intent: "Check the neighbours again.", dead_end: false, repeat: true, over_budget: false },
  { step: 4, call_id: "t4", tool: "retrieve_for_context", intent: "Look for the customer's risk rating.", dead_end: true, repeat: false, over_budget: false },
  { step: 5, call_id: "t5", tool: "retrieve_for_context", intent: "One more search.", dead_end: false, repeat: false, over_budget: true },
];

const result = (call_id: string, tool: string, content: string, fragments: SandboxFragment[] = []) => ({
  event: "tool_result" as const,
  data: { call_id, tool, outcome: "ok" as const, error_code: null, content, tokens: 30, fragments, audit_id: call_id === "t1" ? 77 : null, correlation_id: "agent-1", usage: null, explanation: call_id === "t1" ? { ...ADMIN_EXPLANATION, fragments: [EXPLANATIONS.bothLegs, { ...EXPLANATIONS.denseOnly, label: "F2" }] } : null },
});

export const AGENT_EVENTS: SandboxEvent[] = [
  {
    event: "start",
    data: {
      correlation_id: "agent-1",
      model: "gemma4:31b",
      provider: "ollama",
      prompt_version: "agent-prompt/v1",
      reasoning_requested: false,
      tools: ["retrieve_for_context", "traverse_graph", "lookup_graph", "submit_report"],
      limits: { max_tool_calls: 4, max_history_turns: 6, max_question_chars: 2000, turns_per_hour: 30 },
      mode: "agent",
      agent_limits: { max_tool_calls: 12, max_seconds: 180, runs_per_hour: 10, max_goal_chars: 2000, max_input_chars: 20000 },
    },
  },
  { event: "plan", data: { revision: 0, turn: 1, steps: ["Find the approval rule", "Find the fee", "Walk the graph from the wire concept"], reason: null } },
  { event: "tool_call", data: { call_id: "t1", turn: 1, tool: "retrieve_for_context", arguments: { query: "wire approval fees" }, raw_arguments: null } },
  { event: "step", data: AGENT_STEPS[0] },
  result("t1", "retrieve_for_context", "[F1] Payment approval policy\n[F2] Fee schedule", AGENT_FRAGMENTS),
  { event: "context", data: { turn: 2, total_tokens: 520, tools_offered: ["retrieve_for_context", "traverse_graph"], blocks: [{ role: "system", kind: "system", tokens: 300, text: "You are an agent." }, { role: "user", kind: "question", tokens: 40, text: "Goal: decide whether this payment needs review." }, { role: "tool", kind: "tool_result", tokens: 180, text: "[F1] Payment approval policy" }] } },
  { event: "plan", data: { revision: 1, turn: 2, steps: ["Walk the graph from the wire concept", "Look for the customer's risk rating"], reason: "The sources name a concept worth walking." } },
  { event: "tool_call", data: { call_id: "t2", turn: 2, tool: "traverse_graph", arguments: { concept_id: "c-wire", depth: 1 }, raw_arguments: null } },
  { event: "step", data: AGENT_STEPS[1] },
  result("t2", "traverse_graph", "Wire transfer -> Enhanced due diligence"),
  { event: "tool_call", data: { call_id: "t3", turn: 3, tool: "traverse_graph", arguments: { concept_id: "c-wire", depth: 1 }, raw_arguments: null } },
  { event: "step", data: AGENT_STEPS[2] },
  result("t3", "traverse_graph", "Wire transfer -> Enhanced due diligence"),
  { event: "graph_context", data: AGENT_GRAPH },
  { event: "tool_call", data: { call_id: "t4", turn: 4, tool: "retrieve_for_context", arguments: { query: "customer risk rating" }, raw_arguments: null } },
  { event: "step", data: AGENT_STEPS[3] },
  result("t4", "retrieve_for_context", "No fragments matched."),
  { event: "tool_call", data: { call_id: "t5", turn: 5, tool: "retrieve_for_context", arguments: { query: "more" }, raw_arguments: null } },
  { event: "step", data: AGENT_STEPS[4] },
  { event: "context", data: { turn: 6, total_tokens: 900, tools_offered: ["submit_report"], blocks: [{ role: "system", kind: "system", tokens: 300, text: "You are an agent." }, { role: "assistant", kind: "assistant", tokens: 120, text: "I will submit what I have." }] } },
  { event: "report", data: { ...AGENT_REPORT, budget_reached: true } },
  { event: "usage", data: { usage: { total_tokens_in: 2400, total_tokens_out: 310, total_latency_ms: 21400, by_stage: [], estimated_cost_usd: 0.0062, cost_complete: true } } },
];
