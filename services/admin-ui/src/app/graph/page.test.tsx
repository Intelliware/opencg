import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { PolicyUnavailableError } from "@/lib/policy";

const api = vi.hoisted(() => ({
  listGraphConcepts: vi.fn(),
  listGraphEdges: vi.fn(),
  listGraphVocabulary: vi.fn(),
  getGraphConcept: vi.fn(),
}));
vi.mock("@/lib/api", () => api);
vi.mock("./GraphActions", () => ({ VocabCreateForm: () => null }));
vi.mock("./GraphExplorer", () => ({ GraphExplorer: () => <div>map</div> }));
vi.mock("./GraphConceptPanel", () => ({ GraphConceptPanel: () => null }));
vi.mock("@/lib/auth/config", () => ({ authMode: () => "none" }));
vi.mock("@/lib/auth/request", () => ({ currentSession: async () => null }));
vi.mock("@/lib/concept-panel", () => ({
  ConceptPanelProvider: ({ children }: { children: React.ReactNode }) => children,
  useConceptPanel: () => ({ open: () => {} }),
}));

const { default: GraphPage } = await import("./page");

async function renderPage(params: Record<string, string>) {
  render(await GraphPage({ searchParams: Promise.resolve(params) }));
}

describe("graph page", () => {
  it("shows the policy outage on the concepts tab instead of 'No concepts'", async () => {
    api.listGraphConcepts.mockRejectedValue(new PolicyUnavailableError());
    api.listGraphEdges.mockRejectedValue(new PolicyUnavailableError());
    api.listGraphVocabulary.mockRejectedValue(new PolicyUnavailableError());
    api.getGraphConcept.mockResolvedValue(null);

    await renderPage({ tab: "concepts", search: "falcon" });

    expect(screen.getByRole("alert")).toHaveTextContent("Access policy unavailable.");
    expect(screen.queryByText("No concepts.")).not.toBeInTheDocument();
    expect(screen.queryByText("map")).not.toBeInTheDocument();
  });

  it("shows the policy outage on the map", async () => {
    api.listGraphConcepts.mockRejectedValue(new PolicyUnavailableError());
    api.listGraphEdges.mockResolvedValue({ items: [], total: 0 });
    api.listGraphVocabulary.mockResolvedValue([]);

    await renderPage({ tab: "map", focus: "c1" });

    expect(screen.getByRole("alert")).toHaveTextContent("Access policy unavailable.");
    expect(screen.queryByText("map")).not.toBeInTheDocument();
  });

  it("keeps the empty state for a search with no visible matches", async () => {
    api.listGraphConcepts.mockResolvedValue({ items: [], total: 0, has_more: false });
    api.listGraphEdges.mockResolvedValue({ items: [], total: 0 });
    api.listGraphVocabulary.mockResolvedValue([]);

    await renderPage({ tab: "concepts", search: "falcon" });

    expect(screen.getByText("No concepts.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("opens an old concept_id link on the Concepts tab", async () => {
    api.listGraphConcepts.mockResolvedValue({
      items: [{ concept_id: "c1", tenant: "t", name: "Ledger", state: "confirmed", aliases: [], updated_at: "2026-12-01T00:00:00Z" }],
      total: 1,
      has_more: false,
    });
    api.listGraphEdges.mockResolvedValue({ items: [], total: 0 });
    api.listGraphVocabulary.mockResolvedValue([]);

    await renderPage({ concept_id: "c1" });

    expect(screen.getByRole("heading", { name: "Concepts" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ledger/ })).toHaveAttribute("href", "/graph?tab=concepts&concept=c1");
    expect(screen.queryByText("map")).not.toBeInTheDocument();
  });
});
