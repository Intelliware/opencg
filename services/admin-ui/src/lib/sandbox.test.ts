import { describe, expect, it } from "vitest";
import type { SandboxEvent, SandboxFragment } from "@opencg/shared";

import { SandboxEventParser, answerSegments, fragmentsOf, readSandboxStream } from "./sandbox";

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
