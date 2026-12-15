import { describe, expect, it } from "vitest";

import { AGENT_EVENTS, AGENT_GRAPH, AGENT_REPORT } from "@/components/fixtures-agent";
import { agentFailure, agentView, citationKind, conceptOfLabel, contextUse, gatheredContext, inputsSummary, isSimulated, labelOfConcept, resultSummary, visitNumbers } from "./agent";
import { SandboxEventParser } from "./sandbox";

const view = agentView(AGENT_EVENTS);

describe("agentView", () => {
  it("orders plan revisions and keeps their reasons", () => {
    expect(view.plans.map((p) => p.revision)).toEqual([0, 1]);
    expect(view.plans[1].reason).toBe("The sources name a concept worth walking.");
  });

  it("joins each step to its tool call and result", () => {
    expect(view.steps).toHaveLength(8);
    expect(view.steps[0].call?.arguments).toEqual({ query: "external wire approval policy and fees" });
    expect(view.steps[0].result?.fragments).toHaveLength(3);
    expect(view.steps[7].result).toBeNull();
  });

  it("keeps the latest graph, its path, the report, usage and budget", () => {
    expect(view.path).toHaveLength(7);
    expect(view.workItems.map((w) => w.id)).toEqual(["W1", "W2", "W3"]);
    expect(view.report?.outcome).toBe("partial");
    expect(view.usage?.total_tokens_in).toBe(2400);
    expect(view.contexts).toHaveLength(2);
    expect(view.budget).toEqual({ used: 7, max: 12, maxSeconds: 180 });
  });

  it("does not count submit_report against the budget", () => {
    const v = agentView([
      { event: "step", data: { step: 1, call_id: "a", tool: "submit_report", intent: null, dead_end: false, repeat: false, over_budget: false } },
    ]);
    expect(v.budget.used).toBe(0);
    expect(v.budget.max).toBeNull();
  });

  it("parses plan, step and report events from the stream", () => {
    const parser = new SandboxEventParser();
    const text = [
      `event: plan\ndata: ${JSON.stringify({ revision: 0, turn: 1, steps: ["a"], reason: null })}\n\n`,
      `event: step\ndata: ${JSON.stringify({ step: 1, call_id: "t", tool: "x", intent: null, dead_end: false, repeat: false, over_budget: false })}\n\n`,
      `event: report\ndata: ${JSON.stringify(AGENT_REPORT)}\n\n`,
    ].join("");
    expect(parser.push(text).map((e) => e.event)).toEqual(["plan", "step", "report"]);
  });
});

describe("resultSummary", () => {
  it("names fragments, dead ends, over-budget calls and pending results from what came back", () => {
    expect(resultSummary(view.steps[0])).toBe("3 fragments: F1, F2, F3");
    expect(resultSummary(view.steps[4])).toBe("Found nothing");
    expect(resultSummary(view.steps[7])).toBe("Not run: over the budget");
    expect(resultSummary(view.steps[5])).toBe("Simulated, not executed: the harness would hand this to payments-agent outside openCG");
    expect(resultSummary({ ...view.steps[1], result: null })).toBe("Running…");
    expect(resultSummary(view.steps[1])).toBe("Wire transfer -> Enhanced due diligence");
  });
});

describe("path helpers", () => {
  it("numbers each node's visits", () => {
    expect(visitNumbers(AGENT_GRAPH)).toEqual(new Map([["c-wire", [4, 7]], ["c-edd", [5]]]));
    expect(visitNumbers(null).size).toBe(0);
  });

  it("maps labels and concepts both ways", () => {
    expect(conceptOfLabel(AGENT_GRAPH, "N2")).toBe("c-edd");
    expect(labelOfConcept(AGENT_GRAPH, "c-wire")).toBe("N1");
    expect(conceptOfLabel(AGENT_GRAPH, "N9")).toBeNull();
  });

  it("tells a fragment chip from a node chip", () => {
    expect(citationKind(AGENT_REPORT, "F1")).toBe("fragment");
    expect(citationKind(AGENT_REPORT, "N2")).toBe("node");
    expect(citationKind(AGENT_REPORT, "F9")).toBeNull();
  });
});

describe("simulated steps", () => {
  it("tells a simulated action from an openCG lookup", () => {
    expect(view.steps.filter((s) => isSimulated(s.step)).map((s) => s.step.agent)).toEqual(["payments-agent", "notify-agent"]);
    expect(isSimulated({ ...view.steps[0].step, tool: "simulate_action", simulated: undefined })).toBe(true);
    expect(isSimulated(view.steps[0].step)).toBe(false);
  });
});

describe("contextUse", () => {
  const use = contextUse(AGENT_REPORT);

  it("maps each label to the work items and findings that rely on it", () => {
    expect(use.get("F1")).toEqual({ workItems: ["W1"], findings: [1] });
    expect(use.get("N2")).toEqual({ workItems: ["W1", "W3"], findings: [] });
    expect(use.get("F2")).toEqual({ workItems: ["W2"], findings: [2] });
  });

  it("leaves unused context out, and copes with no report", () => {
    expect(use.has("F3")).toBe(false);
    expect(contextUse(null).size).toBe(0);
  });
});

describe("gatheredContext", () => {
  const groups = gatheredContext(view);

  it("groups new fragments and first-reached nodes by the step that retrieved them", () => {
    expect(groups.map((g) => [g.step.step.step, g.fragments.map((f) => f.label), g.nodes.map((n) => n.label)])).toEqual([
      [1, ["F1", "F2", "F3"], []],
      [2, [], ["N1", "N2"]],
      [3, ["F4"], []],
    ]);
  });

  it("is empty before anything is retrieved", () => {
    expect(gatheredContext(agentView([]))).toEqual([]);
  });
});

describe("inputsSummary", () => {
  it("is one line, truncated when long", () => {
    expect(inputsSummary({ amount_usd: 250000, reason: "edd" })).toBe("amount_usd: 250000, reason: edd");
    expect(inputsSummary(null)).toBe("none");
    expect(inputsSummary({ a: "x".repeat(200) })).toHaveLength(121);
  });
});

describe("agentFailure", () => {
  it("maps refusals to states", () => {
    expect(agentFailure(503, "sandbox_unavailable", undefined, null).kind).toBe("not_configured");
    expect(agentFailure(429, undefined, undefined, 60)).toEqual({ kind: "rate_limited", retryAfter: 60 });
    expect(agentFailure(409, undefined, undefined, null).kind).toBe("busy");
    expect(agentFailure(403, undefined, "no", null).kind).toBe("refused");
    expect(agentFailure(500, "x", "boom", null)).toEqual({ kind: "provider_error", message: "boom" });
  });
});
