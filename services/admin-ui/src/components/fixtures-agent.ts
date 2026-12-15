// Sample agent runs for the Agent stories and tests. Not shipped: only stories and tests import it.
// The run simulates an orchestrator: three real openCG lookups, a dead end and a repeat,
// two simulated actions and an orchestration plan of three work items. F3 is never used.
import type {
  GraphContextNode,
  SandboxEvent,
  SandboxFragment,
  SandboxGraphContextEvent,
  SandboxReportEvent,
  SandboxStepEvent,
} from "@opencg/shared";

import { ADMIN_EXPLANATION, EXPLANATIONS } from "./fixtures-sandbox";

const fragment = (label: string, id: string, title: string, uri: string, text: string, score: number): SandboxFragment => ({
  label,
  entity_id: id,
  source: "git",
  source_uri: `git://demo/${uri}`,
  title,
  text,
  score,
  tokens: 16,
  classification: "internal",
});

export const AGENT_FRAGMENTS: SandboxFragment[] = [
  fragment("F1", "22222222-2222-2222-2222-222222222222", "Payment approval policy", "payments/approval-policy.md", "Wires over $10,000 need enhanced due diligence before release.", 0.84),
  fragment("F2", "33333333-3333-3333-3333-333333333333", "Fee schedule", "payments/fee-schedule.md", "External wires carry a flat fee of $35.", 0.77),
  fragment("F3", "55555555-5555-5555-5555-555555555555", "Holiday calendar", "hr/holiday-calendar.md", "The office is closed on public holidays.", 0.41),
  fragment("F4", "44444444-4444-4444-4444-444444444444", "Large transfer approval matrix", "payments/approval-matrix.md", "Transfers over $100,000 need two approvers.", 0.8),
];

const node = (concept_id: string, name: string, label: string | null, first_step: number | null): GraphContextNode => ({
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

/** Seven visits: three sources, two concepts, a fourth source, and the wire concept revisited. */
export const AGENT_GRAPH: SandboxGraphContextEvent = {
  nodes: [
    node("c-wire", "Wire transfer", "N1", 2),
    node("c-edd", "Enhanced due diligence", "N2", 2),
    { ...node("c-fees", "Fee schedule", null, null), role: "linked", call_id: null, start_concept_id: null, depth: null, fragments: ["F2"] },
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
    { order: 3, kind: "fragment", label: "F3", call_id: "t1", step: 1 },
    { order: 4, kind: "node", label: "N1", call_id: "t2", step: 2 },
    { order: 5, kind: "node", label: "N2", call_id: "t2", step: 2 },
    { order: 6, kind: "fragment", label: "F4", call_id: "t3", step: 3 },
    { order: 7, kind: "node", label: "N1", call_id: "t4", step: 4 },
  ],
};

export const AGENT_REPORT: SandboxReportEvent = {
  outcome: "partial",
  findings: [
    { text: "A $250,000 external transfer needs enhanced due diligence and two approvers.", citations: ["F1", "F4"] },
    { text: "The external wire fee is $35 <b>flat</b>.", citations: ["F2", "F9"] },
  ],
  work_items: [
    { id: "W1", agent: "payments-agent", action: "hold_payment", inputs: { amount_usd: 250000, reason: "enhanced due diligence" }, context: ["F1", "N2", "F4"], depends_on: [] },
    { id: "W2", agent: "notify-agent", action: "notify_client", inputs: { topic: "fee and timing" }, context: ["F2"], depends_on: ["W1"] },
    { id: "W3", agent: "case-agent", action: "open_case", inputs: { type: "enhanced due diligence" }, context: ["N1", "N2"], depends_on: ["W1"] },
  ],
  gaps: ["The client's risk rating was not in the input."],
  next_actions: ["Ask compliance to confirm the due diligence checklist."],
  citations: [
    { label: "F1", kind: "fragment", target_id: AGENT_FRAGMENTS[0].entity_id, title: "Payment approval policy" },
    { label: "F2", kind: "fragment", target_id: AGENT_FRAGMENTS[1].entity_id, title: "Fee schedule" },
    { label: "F4", kind: "fragment", target_id: AGENT_FRAGMENTS[3].entity_id, title: "Large transfer approval matrix" },
    { label: "N1", kind: "node", target_id: "c-wire", title: "Wire transfer" },
    { label: "N2", kind: "node", target_id: "c-edd", title: "Enhanced due diligence" },
  ],
  unknown_citations: ["F9"],
  reason: null,
  budget_reached: false,
};

const step = (n: number, call_id: string, tool: string, intent: string | null, patch: Partial<SandboxStepEvent> = {}): SandboxStepEvent => ({
  step: n,
  call_id,
  tool,
  intent,
  dead_end: false,
  repeat: false,
  over_budget: false,
  ...patch,
});

export const AGENT_STEPS: SandboxStepEvent[] = [
  step(1, "t1", "retrieve_for_context", "A large external transfer: I'll look up the approval rule and the fees."),
  step(2, "t2", "traverse_graph", null),
  step(3, "t3", "retrieve_for_context", "Check who must approve a transfer this large."),
  step(4, "t4", "traverse_graph", "Look at the wire concept's neighbours again.", { repeat: true }),
  step(5, "t5", "retrieve_for_context", "Look for the client's risk rating.", { dead_end: true }),
  step(6, "t6", "simulate_action", "Hold the payment until the checks are done.", { simulated: true, agent: "payments-agent" }),
  step(7, "t7", "simulate_action", "Tell the client about the fee and the timing.", { simulated: true, agent: "notify-agent" }),
  step(8, "t8", "retrieve_for_context", "One more search.", { over_budget: true }),
];

const result = (call_id: string, tool: string, content: string, fragments: SandboxFragment[] = [], explained = false) => ({
  event: "tool_result" as const,
  data: {
    call_id,
    tool,
    outcome: "ok" as const,
    error_code: null,
    content,
    tokens: 30,
    fragments,
    audit_id: fragments.length ? 70 + fragments.length : null,
    correlation_id: "agent-1",
    usage: null,
    explanation: explained
      ? { ...ADMIN_EXPLANATION, fragments: fragments.map((f, i) => ({ ...EXPLANATIONS.bothLegs, label: f.label, entity_id: f.entity_id, final_rank: i + 1 })) }
      : null,
  },
});

const call = (call_id: string, turn: number, tool: string, args: Record<string, unknown>): SandboxEvent => ({
  event: "tool_call",
  data: { call_id, turn, tool, arguments: args, raw_arguments: null },
});

export const AGENT_EVENTS: SandboxEvent[] = [
  {
    event: "start",
    data: {
      correlation_id: "agent-1",
      model: "gemma4:31b",
      provider: "ollama",
      prompt_version: "agent-prompt/v2",
      reasoning_requested: false,
      tools: ["retrieve_for_context", "traverse_graph", "lookup_graph", "simulate_action", "submit_report"],
      limits: { max_tool_calls: 4, max_history_turns: 6, max_question_chars: 2000, turns_per_hour: 30 },
      mode: "agent",
      agent_limits: { max_tool_calls: 12, max_seconds: 180, runs_per_hour: 10, max_goal_chars: 1000, max_input_chars: 20000, max_agents: 20 },
    },
  },
  { event: "plan", data: { revision: 0, turn: 1, steps: ["Find the approval rule and fees", "Walk the graph from the wire concept", "Hand the work to the payments, notify and case agents"], reason: null } },
  call("t1", 1, "retrieve_for_context", { query: "external wire approval policy and fees" }),
  { event: "step", data: AGENT_STEPS[0] },
  result("t1", "retrieve_for_context", "[F1] Payment approval policy\n[F2] Fee schedule\n[F3] Holiday calendar", AGENT_FRAGMENTS.slice(0, 3), true),
  { event: "context", data: { turn: 2, total_tokens: 520, tools_offered: ["retrieve_for_context", "traverse_graph", "simulate_action"], blocks: [{ role: "system", kind: "system", tokens: 300, text: "You are an orchestrator." }, { role: "user", kind: "question", tokens: 40, text: "Goal: plan the transfer." }, { role: "tool", kind: "tool_result", tokens: 180, text: "[F1] Payment approval policy" }] } },
  { event: "plan", data: { revision: 1, turn: 2, steps: ["Walk the graph from the wire concept", "Find the approval matrix", "Hand the work over"], reason: "The sources name a concept worth walking." } },
  call("t2", 2, "traverse_graph", { concept_id: "c-wire", depth: 1 }),
  { event: "step", data: AGENT_STEPS[1] },
  result("t2", "traverse_graph", "Wire transfer -> Enhanced due diligence"),
  call("t3", 3, "retrieve_for_context", { query: "approval matrix for large transfers" }),
  { event: "step", data: AGENT_STEPS[2] },
  result("t3", "retrieve_for_context", "[F4] Large transfer approval matrix", [AGENT_FRAGMENTS[3]], true),
  call("t4", 4, "traverse_graph", { concept_id: "c-wire", depth: 1 }),
  { event: "step", data: AGENT_STEPS[3] },
  result("t4", "traverse_graph", "Wire transfer -> Enhanced due diligence"),
  { event: "graph_context", data: AGENT_GRAPH },
  call("t5", 5, "retrieve_for_context", { query: "client risk rating" }),
  { event: "step", data: AGENT_STEPS[4] },
  result("t5", "retrieve_for_context", "No fragments matched."),
  call("t6", 6, "simulate_action", { agent: "payments-agent", action: "hold_payment", inputs: { amount_usd: 250000 }, rationale: "Checks must finish first.", context: ["F1", "F4"] }),
  { event: "step", data: AGENT_STEPS[5] },
  result("t6", "simulate_action", "Simulated, not executed: the orchestrator's harness would hand this to payments-agent outside openCG."),
  call("t7", 7, "simulate_action", { agent: "notify-agent", action: "notify_client", inputs: { topic: "fee and timing" }, rationale: "The client should know.", context: ["F2"] }),
  { event: "step", data: AGENT_STEPS[6] },
  result("t7", "simulate_action", "Simulated, not executed: the orchestrator's harness would hand this to notify-agent outside openCG."),
  call("t8", 8, "retrieve_for_context", { query: "more" }),
  { event: "step", data: AGENT_STEPS[7] },
  { event: "context", data: { turn: 9, total_tokens: 900, tools_offered: ["submit_report"], blocks: [{ role: "system", kind: "system", tokens: 300, text: "You are an orchestrator." }, { role: "assistant", kind: "assistant", tokens: 120, text: "I will submit the plan." }] } },
  { event: "report", data: { ...AGENT_REPORT, budget_reached: true } },
  { event: "usage", data: { usage: { total_tokens_in: 2400, total_tokens_out: 310, total_latency_ms: 21400, by_stage: [], estimated_cost_usd: 0.0062, cost_complete: true } } },
];
