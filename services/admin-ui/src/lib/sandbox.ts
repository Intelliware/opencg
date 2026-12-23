// Client helpers for the answer sandbox's event stream (add-answer-sandbox D5, D6).
// Pure functions, so the page and its components can share and test them.

import type {
  FragmentExplanation,
  GraphContextNode,
  RetrievalExplanation,
  SandboxAnswerEvent,
  SandboxEvent,
  SandboxEventName,
  SandboxFragment,
  SandboxGraphContextEvent,
} from "@opencg/shared";

const EVENT_NAMES: ReadonlySet<string> = new Set<SandboxEventName>([
  "start",
  "model_turn",
  "tool_call",
  "tool_result",
  "graph_context",
  "plan",
  "step",
  "report",
  "context",
  "answer",
  "usage",
  "error",
]);

/** Incremental server-sent events parser: push text as it arrives, get whole events. */
export class SandboxEventParser {
  private buffer = "";

  push(text: string): SandboxEvent[] {
    this.buffer += text.replace(/\r\n?/g, "\n");
    const events: SandboxEvent[] = [];
    let end = this.buffer.indexOf("\n\n");
    while (end !== -1) {
      const block = this.buffer.slice(0, end);
      this.buffer = this.buffer.slice(end + 2);
      const event = parseBlock(block);
      if (event) events.push(event);
      end = this.buffer.indexOf("\n\n");
    }
    return events;
  }
}

function parseBlock(block: string): SandboxEvent | null {
  let name = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    const value = colon === -1 ? "" : line.slice(colon + 1).replace(/^ /, "");
    if (field === "event") name = value;
    else if (field === "data") data.push(value);
  }
  if (!EVENT_NAMES.has(name) || data.length === 0) return null;
  try {
    return { event: name, data: JSON.parse(data.join("\n")) } as SandboxEvent;
  } catch {
    return null;
  }
}

/** Read a streamed response body, calling `onEvent` for each event as it arrives. */
export async function readSandboxStream(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: SandboxEvent) => void,
): Promise<void> {
  const parser = new SandboxEventParser();
  const decoder = new TextDecoder();
  const reader = body.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    for (const event of parser.push(decoder.decode(value, { stream: true }))) onEvent(event);
  }
  for (const event of parser.push(`${decoder.decode()}\n\n`)) onEvent(event);
}

export type AnswerSegment =
  | { kind: "text"; text: string }
  | { kind: "citation"; label: string; fragment: SandboxFragment | null };

const CITATION = /\[\s*(F\d+(?:\s*[,;]\s*F\d+)*)\s*\]/g;

/**
 * Split an answer into plain text and citation chips. A chip whose label
 * matches no fragment carries `fragment: null` (an unknown citation).
 * Text stays text: the caller renders it as React text, never as HTML.
 */
export function answerSegments(
  answer: Pick<SandboxAnswerEvent, "text">,
  fragments: readonly SandboxFragment[],
): AnswerSegment[] {
  const byLabel = new Map(fragments.map((f) => [f.label, f]));
  const out: AnswerSegment[] = [];
  let last = 0;
  for (const match of answer.text.matchAll(CITATION)) {
    const start = match.index ?? 0;
    if (start > last) out.push({ kind: "text", text: answer.text.slice(last, start) });
    for (const label of match[1].match(/F\d+/g) ?? []) {
      out.push({ kind: "citation", label, fragment: byLabel.get(label) ?? null });
    }
    last = start + match[0].length;
  }
  if (last < answer.text.length) out.push({ kind: "text", text: answer.text.slice(last) });
  return out;
}

/** Every distinct fragment the question received, by label, from its tool results. */
export function fragmentsOf(events: readonly SandboxEvent[]): SandboxFragment[] {
  const seen = new Map<string, SandboxFragment>();
  for (const e of events) {
    if (e.event !== "tool_result") continue;
    for (const f of e.data.fragments) if (!seen.has(f.label)) seen.set(f.label, f);
  }
  return [...seen.values()];
}

/** Retrieval's explanation per tool call, for the calls that carry one. */
export function explanationsOf(events: readonly SandboxEvent[]): Map<string, RetrievalExplanation> {
  const out = new Map<string, RetrievalExplanation>();
  for (const e of events) {
    if (e.event === "tool_result" && e.data.explanation) out.set(e.data.call_id, e.data.explanation);
  }
  return out;
}

/** Each fragment's explanation by label, across the question's retrievals. */
export function fragmentExplanations(explanations: Iterable<RetrievalExplanation>): Map<string, FragmentExplanation> {
  const out = new Map<string, FragmentExplanation>();
  for (const explanation of explanations) {
    for (const f of explanation.fragments) if (!out.has(f.label)) out.set(f.label, f);
  }
  return out;
}

/** What the page knows about one question, derived from its events as they arrive. */
export interface SandboxTurnView {
  answer: SandboxAnswerEvent | null;
  fragments: SandboxFragment[];
  /** Retrieval's explanation for each tool call that had one, by call ID. */
  explanations: Map<string, RetrievalExplanation>;
  /** The graph involved so far; each event is cumulative, so the last one is the whole. */
  graph: SandboxGraphContextEvent | null;
  /** The last model call's context window. */
  context: Extract<SandboxEvent, { event: "context" }>["data"] | null;
  usage: Extract<SandboxEvent, { event: "usage" }>["data"]["usage"] | null;
  model: string | null;
  /** The catalogue label of the model that ran, falling back to its name. */
  modelLabel: string | null;
  error: { code: string; message: string } | null;
}

export function turnView(events: readonly SandboxEvent[]): SandboxTurnView {
  const view: SandboxTurnView = {
    answer: null,
    fragments: fragmentsOf(events),
    explanations: explanationsOf(events),
    graph: null,
    context: null,
    usage: null,
    model: null,
    modelLabel: null,
    error: null,
  };
  for (const e of events) {
    if (e.event === "answer") view.answer = e.data;
    else if (e.event === "graph_context") view.graph = e.data;
    else if (e.event === "context") view.context = e.data;
    else if (e.event === "usage") view.usage = e.data.usage;
    else if (e.event === "start") {
      view.model = e.data.model;
      view.modelLabel = e.data.label || e.data.model;
    }
    else if (e.event === "error") view.error = e.data;
  }
  return view;
}

/** Seconds to wait from a `Retry-After` header (whole seconds), or null. */
export function retryAfterSeconds(header: string | null): number | null {
  if (!header) return null;
  const n = Number(header);
  return Number.isFinite(n) && n >= 0 ? Math.ceil(n) : null;
}

/** The trace "Copy trace" puts on the clipboard: the events as JSON. */
export function traceJson(events: readonly SandboxEvent[]): string {
  return JSON.stringify(events, null, 2);
}

/** Tokens by block kind, in the order the kinds first appear, for the stacked bar. */
export function tokensByKind(blocks: readonly { kind: string; tokens: number }[]): { kind: string; tokens: number }[] {
  const totals = new Map<string, number>();
  for (const b of blocks) totals.set(b.kind, (totals.get(b.kind) ?? 0) + b.tokens);
  return [...totals].map(([kind, tokens]) => ({ kind, tokens }));
}

const ORDINAL_SUFFIX = ["th", "st", "nd", "rd"];

/** 1 -> "1st", 12 -> "12th", 22 -> "22nd". */
export function ordinal(n: number): string {
  const rest = n % 100;
  const suffix = rest >= 11 && rest <= 13 ? "th" : (ORDINAL_SUFFIX[n % 10] ?? "th");
  return `${n}${suffix}`;
}

/** One plain sentence for why retrieval returned a fragment (design D17). Numbers are the explanation's own. */
export function selectionSentence(e: FragmentExplanation): string {
  const meaning =
    e.dense_rank === null
      ? "not found by meaning"
      : `${ordinal(e.dense_rank)} by meaning${e.dense_score === null ? "" : ` (${e.dense_score.toFixed(2)})`}`;
  const keywords = e.lexical_rank === null ? "no keyword match" : `${ordinal(e.lexical_rank)} by keywords`;
  const notes: string[] = [];
  if (e.rerank_score !== null) notes.push(`reranked to ${ordinal(e.final_rank)} (${e.rerank_score.toFixed(2)})`);
  if (e.replaced_superseded) notes.push("replaced an older version");
  notes.push("kept within the budget");
  const sentence = `${meaning}, ${keywords}; ${notes.join(", ")}`;
  return sentence.charAt(0).toUpperCase() + sentence.slice(1);
}

function joinLabels(labels: readonly string[]): string {
  if (labels.length <= 1) return labels.join("");
  return `${labels.slice(0, -1).join(", ")} and ${labels[labels.length - 1]}`;
}

/** Why a node is in the graph, from its structured fields. Names come from the event's own nodes. */
export function nodeReason(node: GraphContextNode, nodes: readonly GraphContextNode[]): string {
  if (node.role === "used") {
    const depth = node.depth === null ? "" : ` (depth ${node.depth})`;
    if (node.start_concept_id === node.concept_id) return `The concept the model asked about${depth}`;
    const start = nodes.find((n) => n.concept_id === node.start_concept_id)?.name ?? "a concept";
    return `The model asked for neighbours of ${start}${depth}`;
  }
  if (node.role === "retrieval") return node.stage ? `Added by retrieval (${node.stage})` : "Added by retrieval";
  return node.fragments.length ? `Supported by ${joinLabels(node.fragments)}` : "Linked to your sources";
}

/** The nodes that cite a fragment label. */
export function nodesOfFragment(graph: SandboxGraphContextEvent | null, label: string): string[] {
  return graph?.nodes.filter((n) => n.fragments.includes(label)).map((n) => n.concept_id) ?? [];
}

/** The fragment labels a node is linked to. */
export function fragmentsOfNode(graph: SandboxGraphContextEvent | null, conceptId: string): string[] {
  return [...(graph?.nodes.find((n) => n.concept_id === conceptId)?.fragments ?? [])];
}
