/**
 * The static header of each list page. The page and its loading.tsx both read
 * it, so the header that appears on the navigation's first frame is the one
 * the data replaces it with, word for word (design D7).
 */
export const PAGES = {
  overview: {
    title: "Overview",
    description: "Live snapshot of retrievals, catalogue, and the knowledge graph.",
  },
  graph: {
    title: "Knowledge graph",
    description: "Concepts and relationships extracted from the catalogue, and candidates waiting for review.",
  },
  ontology: {
    title: "Ontology",
    description: "Browse the domain's vocabulary by kind, review what induction proposed, and trace any concept to its documents.",
  },
  kinds: {
    title: "Kinds",
    description: "Review the kinds that induction proposed, confirm or reject them, and tidy the ones you keep.",
  },
  vectors: {
    title: "Vector search",
    description:
      "Search the embedded catalogue. Every request reuses the pipeline's embeddings client; vector search is admin-only and does not write an audit row.",
  },
  chat: {
    title: "Chat",
    description:
      "Ask a question and see exactly what the model was given: the tools it called, the context it read and the fragments it cited.",
  },
  agent: {
    title: "Agent",
    description:
      "Give an agent a goal and some input, then watch it plan, search the catalogue and the graph, and report what it found.",
  },
  entities: { title: "Entities" },
  queries: {
    title: "Queries",
    // Static, so the loading header wraps exactly as the loaded one does; the
    // list itself shows how many there are.
    description:
      "Most recent audited retrievals from the pipeline. Click a row to see the full audit record and the assembled context.",
  },
  ingestion: {
    title: "Ingestion",
    description:
      "Connectors configured in this deploy.",
  },
  connect: {
    title: "Connect an AI tool",
    description: "Add openCG to Claude, ChatGPT, VS Code, Cursor or any MCP client, with this deployment's address filled in.",
  },
  help: {
    title: "Help and status",
    description: "Whether the services are answering, how to connect an AI tool, and every keyboard shortcut.",
  },
} as const;
