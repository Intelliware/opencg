// Client state for an agent run (add-agent-sandbox D2, D3, D6): the event stream
// folded into what the page shows. Pure functions, so they can be tested.

import type {
  GraphPathVisit,
  SandboxContextEvent,
  SandboxEvent,
  SandboxFragment,
  SandboxGraphContextEvent,
  SandboxPlanEvent,
  SandboxReportEvent,
  SandboxStartEvent,
  SandboxStepEvent,
  SandboxToolCallEvent,
  SandboxToolResultEvent,
  RetrievalExplanation,
} from "@opencg/shared";

import { turnView, type SandboxTurnView } from "@/lib/sandbox";

/** The step the agent took, joined to the tool call it made and what came back. */
export interface AgentStepView {
  step: SandboxStepEvent;
  call: SandboxToolCallEvent | null;
  result: SandboxToolResultEvent | null;
}

export interface AgentBudget {
  /** Tool calls run, not counting `submit_report`, which is free. */
  used: number;
  max: number | null;
  maxSeconds: number | null;
}

export interface AgentRunView {
  start: SandboxStartEvent | null;
  plans: SandboxPlanEvent[];
  steps: AgentStepView[];
  graph: SandboxGraphContextEvent | null;
  path: readonly GraphPathVisit[];
  report: SandboxReportEvent | null;
  usage: SandboxTurnView["usage"];
  error: SandboxTurnView["error"];
  model: string | null;
  fragments: SandboxFragment[];
  explanations: Map<string, RetrievalExplanation>;
  /** One per model call, in order. */
  contexts: SandboxContextEvent[];
  budget: AgentBudget;
}

/** Fold an agent's events into the run as the page shows it. */
export function agentView(events: readonly SandboxEvent[]): AgentRunView {
  const base = turnView(events);
  const calls = new Map<string, SandboxToolCallEvent>();
  const results = new Map<string, SandboxToolResultEvent>();
  const plans: SandboxPlanEvent[] = [];
  const steps: SandboxStepEvent[] = [];
  const contexts: SandboxContextEvent[] = [];
  let start: SandboxStartEvent | null = null;
  let report: SandboxReportEvent | null = null;
  for (const e of events) {
    if (e.event === "start") start = e.data;
    else if (e.event === "tool_call") calls.set(e.data.call_id, e.data);
    else if (e.event === "tool_result") results.set(e.data.call_id, e.data);
    else if (e.event === "plan") plans.push(e.data);
    else if (e.event === "step") steps.push(e.data);
    else if (e.event === "context") contexts.push(e.data);
    else if (e.event === "report") report = e.data;
  }
  const joined = steps.map((step) => ({ step, call: calls.get(step.call_id) ?? null, result: results.get(step.call_id) ?? null }));
  return {
    start,
    plans: [...plans].sort((a, b) => a.revision - b.revision),
    steps: joined,
    graph: base.graph,
    path: base.graph?.path ?? [],
    report,
    usage: base.usage,
    error: base.error,
    model: base.model,
    fragments: base.fragments,
    explanations: base.explanations,
    contexts,
    budget: {
      used: steps.filter((s) => s.tool !== "submit_report" && !s.over_budget).length,
      max: start?.agent_limits?.max_tool_calls ?? null,
      maxSeconds: start?.agent_limits?.max_seconds ?? null,
    },
  };
}

/** One line for a step's result, built from what came back and never from the model's words. */
export function resultSummary(item: AgentStepView): string {
  if (item.step.over_budget) return "Not run: over the budget";
  const result = item.result;
  if (!result) return "Running…";
  if (result.outcome === "error") return `Error: ${result.error_code ?? "unknown"}`;
  if (result.fragments.length) return `${result.fragments.length} fragment${result.fragments.length === 1 ? "" : "s"}: ${result.fragments.map((f) => f.label).join(", ")}`;
  if (item.step.dead_end) return "Found nothing";
  const text = result.content.replace(/\s+/g, " ").trim();
  return text.length > 140 ? `${text.slice(0, 140)}…` : text || "Empty result";
}

/** The visits to each node, as `{ concept_id: [1, 4] }`, by matching a visit's label to a node's. */
export function visitNumbers(graph: SandboxGraphContextEvent | null): Map<string, number[]> {
  const out = new Map<string, number[]>();
  if (!graph) return out;
  const byLabel = new Map(graph.nodes.flatMap((n) => (n.label ? [[n.label, n.concept_id] as const] : [])));
  for (const visit of graph.path ?? []) {
    if (visit.kind !== "node") continue;
    const id = byLabel.get(visit.label);
    if (id) out.set(id, [...(out.get(id) ?? []), visit.order]);
  }
  return out;
}

/** The concept a node label (`N4`) names, or null. */
export function conceptOfLabel(graph: SandboxGraphContextEvent | null, label: string): string | null {
  return graph?.nodes.find((n) => n.label === label)?.concept_id ?? null;
}

/** The label (`N4`) of a concept, or null. */
export function labelOfConcept(graph: SandboxGraphContextEvent | null, conceptId: string): string | null {
  return graph?.nodes.find((n) => n.concept_id === conceptId)?.label ?? null;
}

/** What a report chip is: a fragment (`F2`) or a node (`N4`), from the report's own citation list. */
export function citationKind(report: SandboxReportEvent, label: string): "fragment" | "node" | null {
  return report.citations.find((c) => c.label === label)?.kind ?? null;
}

export const OUTCOME_LABEL: Record<SandboxReportEvent["outcome"], string> = {
  done: "Done",
  partial: "Partial",
  cannot_complete: "Cannot complete",
};

/** Runs the same refusals the Chat page handles. */
export function agentFailure(status: number, code: string | undefined, message: string | undefined, retryAfter: number | null) {
  if (status === 503 && code === "sandbox_unavailable") return { kind: "not_configured" as const };
  if (status === 429) return { kind: "rate_limited" as const, retryAfter };
  if (status === 409) return { kind: "busy" as const };
  if (status === 401 || status === 403) return { kind: "refused" as const, message };
  return { kind: "provider_error" as const, message };
}
