import { describe, expect, it } from "vitest";
import type { SandboxEvent, SandboxFragment } from "@opencg/shared";

import { EVENTS, EXPLANATIONS, GRAPH_ALL_ROLES, GRAPH_TYPICAL, READER_FUNNEL } from "@/components/fixtures-sandbox";
import {
  SandboxEventParser,
  answerSegments,
  fragmentExplanations,
  fragmentsOf,
  fragmentsOfNode,
  nodeReason,
  nodesOfFragment,
  ordinal,
  readSandboxStream,
  selectionSentence,
  turnView,
} from "./sandbox";

const frag = (label: string, entity_id: string): SandboxFragment => ({
  label,
  entity_id,
  source: "git",
  source_uri: `git://${entity_id}`,
  title: entity_id,
  text: "t",
  score: 1,
  tokens: 1,
  classification: "internal",
});

describe("SandboxEventParser", () => {
  it("joins events split across chunks and ignores comments and unknown names", () => {
    const parser = new SandboxEventParser();
    expect(parser.push('event: start\ndata: {"correlation_')).toEqual([]);
    const events = parser.push(
      'id":"sbx-1"}\n\n: keep-alive\n\nevent: nope\ndata: {}\n\nevent: error\r\ndata: {"code":"x","message":"m"}\r\n\r\n',
    );
    expect(events).toEqual([
      { event: "start", data: { correlation_id: "sbx-1" } },
      { event: "error", data: { code: "x", message: "m" } },
    ]);
  });

  it("skips a block whose data is not JSON", () => {
    expect(new SandboxEventParser().push("event: answer\ndata: {oops\n\n")).toEqual([]);
  });
});

describe("readSandboxStream", () => {
  it("delivers each event as its bytes arrive", async () => {
    const enc = new TextEncoder();
    const parts = ['event: usage\ndata: {"usage":{}}\n', '\nevent: answer\ndata: {"text":"a"}'];
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const p of parts) controller.enqueue(enc.encode(p));
        controller.close();
      },
    });
    const seen: string[] = [];
    await readSandboxStream(body, (e) => seen.push(e.event));
    expect(seen).toEqual(["usage", "answer"]);
  });
});

describe("answerSegments", () => {
  it("maps citations to fragments and keeps unknown labels", () => {
    const segs = answerSegments({ text: "Amber [F2]. See [F1, F9]." }, [frag("F1", "a"), frag("F2", "b")]);
    expect(segs).toEqual([
      { kind: "text", text: "Amber " },
      { kind: "citation", label: "F2", fragment: frag("F2", "b") },
      { kind: "text", text: ". See " },
      { kind: "citation", label: "F1", fragment: frag("F1", "a") },
      { kind: "citation", label: "F9", fragment: null },
      { kind: "text", text: "." },
    ]);
  });

  it("leaves markup as plain text", () => {
    const text = "<img src=x onerror=alert(1)> [F1]";
    const segs = answerSegments({ text }, [frag("F1", "a")]);
    expect(segs[0]).toEqual({ kind: "text", text: "<img src=x onerror=alert(1)> " });
  });
});

describe("fragmentsOf", () => {
  it("collects each label once, in order", () => {
    const result = (fragments: SandboxFragment[]): SandboxEvent => ({
      event: "tool_result",
      data: {
        call_id: "c",
        tool: "retrieve_for_context",
        outcome: "ok",
        error_code: null,
        content: "",
        tokens: 0,
        fragments,
        audit_id: 1,
        correlation_id: "sbx",
        usage: null,
      },
    });
    const events = [result([frag("F1", "a"), frag("F2", "b")]), result([frag("F2", "b"), frag("F3", "c")])];
    expect(fragmentsOf(events).map((f) => f.label)).toEqual(["F1", "F2", "F3"]);
  });
});

describe("graph_context and explanations", () => {
  const graph = { nodes: [], edges: [], omitted_nodes: 0, omitted_edges: 0 };

  it("parses a graph_context event", () => {
    const parser = new SandboxEventParser();
    expect(parser.push(`event: graph_context\ndata: ${JSON.stringify(graph)}\n\n`)).toEqual([{ event: "graph_context", data: graph }]);
  });

  it("keeps the latest graph_context and each tool result's explanation", () => {
    const first = { ...graph, omitted_nodes: 1 };
    const view = turnView([
      { event: "tool_result", data: { ...(EVENTS[3] as Extract<SandboxEvent, { event: "tool_result" }>).data, call_id: "t1" } },
      { event: "graph_context", data: first },
      { event: "graph_context", data: graph },
    ]);
    expect(view.graph).toEqual(graph);
    expect([...view.explanations.keys()]).toEqual(["t1"]);
    expect(turnView([]).graph).toBeNull();
  });

  it("indexes fragment explanations by label, first retrieval winning", () => {
    const a = { ...EXPLANATIONS.bothLegs, final_rank: 1 };
    const b = { ...EXPLANATIONS.bothLegs, final_rank: 2 };
    const out = fragmentExplanations([{ fragments: [a], funnel: READER_FUNNEL }, { fragments: [b], funnel: READER_FUNNEL }]);
    expect(out.get("F1")?.final_rank).toBe(1);
  });
});

describe("ordinal", () => {
  it.each([[1, "1st"], [2, "2nd"], [3, "3rd"], [4, "4th"], [11, "11th"], [12, "12th"], [21, "21st"], [112, "112th"]])("%i is %s", (n, text) => {
    expect(ordinal(n)).toBe(text);
  });
});

describe("selectionSentence", () => {
  it("names both legs", () => {
    expect(selectionSentence(EXPLANATIONS.bothLegs)).toBe("2nd by meaning (0.81), 1st by keywords; kept within the budget");
  });

  it("says what a missing leg means", () => {
    expect(selectionSentence(EXPLANATIONS.denseOnly)).toBe("1st by meaning (0.88), no keyword match; kept within the budget");
    expect(selectionSentence(EXPLANATIONS.keywordOnly)).toBe("Not found by meaning, 3rd by keywords; kept within the budget");
  });

  it("mentions the rerank and the superseded version", () => {
    expect(selectionSentence(EXPLANATIONS.reranked)).toContain("reranked to 1st (0.94)");
    expect(selectionSentence(EXPLANATIONS.superseded)).toContain("replaced an older version");
  });
});

describe("nodeReason", () => {
  const nodes = GRAPH_ALL_ROLES.nodes;
  const byId = (id: string) => nodes.find((n) => n.concept_id === id)!;

  it("resolves the start concept's name for a used node", () => {
    expect(nodeReason(byId("c-laptop"), nodes)).toBe("The model asked for neighbours of Onboarding (depth 1)");
  });

  it("lists supporting fragments for a linked node", () => {
    expect(nodeReason(byId("c-fees"), nodes)).toBe("Supported by F2 and F5");
    expect(nodeReason(byId("c-checklist"), nodes)).toBe("Supported by F1 and F2");
    expect(nodeReason(byId("c-wire"), nodes)).toBe("Supported by F2");
  });

  it("names the stage for a retrieval node", () => {
    expect(nodeReason(byId("c-payroll"), nodes)).toBe("Added by retrieval (expansion)");
  });
});

describe("node and fragment links", () => {
  it("maps both ways", () => {
    expect(nodesOfFragment(GRAPH_TYPICAL, "F2")).toEqual(["c-checklist", "c-wire", "c-fees"]);
    expect(fragmentsOfNode(GRAPH_TYPICAL, "c-fees")).toEqual(["F2", "F5"]);
    expect(nodesOfFragment(null, "F2")).toEqual([]);
    expect(fragmentsOfNode(GRAPH_TYPICAL, "nope")).toEqual([]);
  });
});
