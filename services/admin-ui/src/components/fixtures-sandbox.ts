// Sample events for the sandbox stories and tests. Not shipped: only stories and tests import it.
import type {
  FragmentExplanation,
  GraphContextNode,
  RetrievalExplanation,
  RetrievalFunnel,
  SandboxEvent,
  SandboxGraphContextEvent,
  SandboxModel,
} from "@opencg/shared";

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

const explain = (label: string, patch: Partial<FragmentExplanation>): FragmentExplanation => ({
  label,
  entity_id: FRAGMENT.entity_id,
  final_rank: 1,
  dense_rank: 2,
  dense_score: 0.81,
  lexical_rank: 1,
  lexical_score: 7.42,
  fused_score: 0.0325,
  rerank_score: null,
  replaced_superseded: false,
  tokens: 21,
  ...patch,
});

/** One explanation per case the sentence builder handles. */
export const EXPLANATIONS = {
  bothLegs: explain("F1", {}),
  denseOnly: explain("F2", { final_rank: 2, dense_rank: 1, dense_score: 0.88, lexical_rank: null, lexical_score: null, fused_score: 0.0164 }),
  keywordOnly: explain("F3", { final_rank: 3, dense_rank: null, dense_score: null, lexical_rank: 3, lexical_score: 4.1, fused_score: 0.0156 }),
  reranked: explain("F4", { final_rank: 1, dense_rank: 5, dense_score: 0.62, lexical_rank: 4, lexical_score: 3.3, rerank_score: 0.94 }),
  superseded: explain("F5", { final_rank: 4, replaced_superseded: true }),
} as const;

/** A reader's funnel: no entitlement step, because the count is for callers allowed `audit.read`. */
export const READER_FUNNEL: RetrievalFunnel = {
  dense: 20,
  lexical: 14,
  fused: 26,
  entitlement_removed: null,
  superseded_removed: 1,
  beyond_top_k: 18,
  rerank_cut: 0,
  duplicate_removed: 0,
  budget_cut: 2,
  budget_cut_titles: ["Travel policy", "Expense rules"],
  returned: 5,
};

export const ADMIN_FUNNEL: RetrievalFunnel = { ...READER_FUNNEL, entitlement_removed: 3 };

/** The explanation of a single-fragment retrieval, matching `FRAGMENT`. */
export const EXPLANATION: RetrievalExplanation = {
  fragments: [EXPLANATIONS.bothLegs],
  funnel: { ...READER_FUNNEL, fused: 4, beyond_top_k: 0, budget_cut: 2, returned: 1 },
};

/** The same retrieval as an admin sees it. */
export const ADMIN_EXPLANATION: RetrievalExplanation = {
  fragments: EXPLANATION.fragments,
  funnel: { ...EXPLANATION.funnel, entitlement_removed: 3 },
};

const node = (concept_id: string, name: string, patch: Partial<GraphContextNode>): GraphContextNode => ({
  concept_id,
  name,
  kind: null,
  role: "linked",
  call_id: null,
  start_concept_id: null,
  depth: null,
  stage: null,
  fragments: [],
  ...patch,
});

const used = (id: string, name: string, depth: number, start = "c-onboarding") =>
  node(id, name, { role: "used", call_id: "t2", start_concept_id: start, depth });
const linked = (id: string, name: string, fragments: string[]) => node(id, name, { role: "linked", fragments });

/** Two used and five linked nodes, as in the spec's scenarios. */
export const GRAPH_TYPICAL: SandboxGraphContextEvent = {
  nodes: [
    used("c-onboarding", "Onboarding", 0),
    used("c-laptop", "Laptop policy", 1),
    linked("c-buddy", "Buddy programme", ["F1"]),
    linked("c-checklist", "Day-one checklist", ["F1", "F2"]),
    linked("c-wire", "Wire transfer", ["F2"]),
    linked("c-fees", "Fee schedule", ["F2", "F5"]),
    linked("c-expenses", "Expense rules", ["F5"]),
  ],
  edges: [
    { edge_id: "e1", source: "c-onboarding", target: "c-laptop", type: "RELATED_TO", role: "used", confirmed: true },
    { edge_id: "e2", source: "c-buddy", target: "c-checklist", type: "RELATED_TO", role: "linked", confirmed: true },
    { edge_id: "e3", source: "c-wire", target: "c-fees", type: "RELATED_TO", role: "linked", confirmed: false },
    { edge_id: "e4", source: "c-fees", target: "c-expenses", type: "RELATED_TO", role: "linked", confirmed: true },
  ],
  omitted_nodes: 0,
  omitted_edges: 0,
};

/** All three roles, for the day retrieval adds graph context. */
export const GRAPH_ALL_ROLES: SandboxGraphContextEvent = {
  ...GRAPH_TYPICAL,
  nodes: [...GRAPH_TYPICAL.nodes, node("c-payroll", "Payroll", { role: "retrieval", stage: "expansion", fragments: ["F1"] })],
  edges: [
    ...GRAPH_TYPICAL.edges,
    { edge_id: "e5", source: "c-payroll", target: "c-buddy", type: "RELATED_TO", role: "retrieval", confirmed: true },
  ],
};

/** Capped at 40 nodes: 120 concepts, so 80 are left out. */
export const GRAPH_CAPPED: SandboxGraphContextEvent = {
  nodes: [
    used("c-onboarding", "Onboarding", 0),
    ...Array.from({ length: 39 }, (_, i) => linked(`c-${i}`, `Concept ${i + 1}`, [`F${(i % 5) + 1}`])),
  ],
  edges: Array.from({ length: 38 }, (_, i) => ({
    edge_id: `e-${i}`,
    source: i === 0 ? "c-onboarding" : `c-${i - 1}`,
    target: `c-${i}`,
    type: "RELATED_TO",
    role: i === 0 ? ("used" as const) : ("linked" as const),
    confirmed: true,
  })),
  omitted_nodes: 80,
  omitted_edges: 42,
};

export const GRAPH_EMPTY: SandboxGraphContextEvent = { nodes: [], edges: [], omitted_nodes: 0, omitted_edges: 0 };

/** The graph the sample question touched: the model's traversal and what its one source supports. */
const GRAPH_SMALL: SandboxGraphContextEvent = {
  nodes: [
    used("c-onboarding", "Onboarding", 0),
    used("c-laptop", "Laptop policy", 1),
    linked("c-buddy", "Buddy programme", ["F1"]),
  ],
  edges: [{ edge_id: "e1", source: "c-onboarding", target: "c-laptop", type: "RELATED_TO", role: "used", confirmed: true }],
  omitted_nodes: 0,
  omitted_edges: 0,
};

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
    data: { call_id: "t1", tool: "retrieve_for_context", outcome: "ok", error_code: null, content: "[F1] Onboarding handbook\nNew staff get a laptop on day one.", tokens: 21, fragments: [FRAGMENT], audit_id: 42, correlation_id: "c-1", usage: null, explanation: EXPLANATION },
  },
  { event: "graph_context", data: GRAPH_SMALL },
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

const model = (over: Partial<SandboxModel> & Pick<SandboxModel, "id" | "label">): SandboxModel => ({
  provider: "ollama-cloud",
  model: "gemma4:31b",
  default: false,
  available: true,
  unavailable_reason: null,
  tools: true,
  thinking: false,
  priced: true,
  ...over,
});

/** `GET /sandbox/models` as the pickers see it. */
export const MODELS: SandboxModel[] = [
  model({ id: "gemma_cloud", label: "Gemma 4 31B (Ollama Cloud)", default: true }),
  model({ id: "qwen_local", label: "Qwen 3 14B (local)", provider: "ollama", model: "qwen3:14b", priced: false, thinking: true }),
];
export const ONE_MODEL: SandboxModel[] = [MODELS[0]];
export const MODELS_ONE_UNAVAILABLE: SandboxModel[] = [
  MODELS[0],
  model({ id: "big_hosted", label: "Big hosted model", model: "big:1", available: false, unavailable_reason: "no_tool_calling", tools: false }),
];
