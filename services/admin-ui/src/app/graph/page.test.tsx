import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PolicyUnavailableError } from "@/lib/policy";

const api = vi.hoisted(() => ({
  listGraphConcepts: vi.fn(),
  listGraphEdges: vi.fn(),
  listGraphVocabulary: vi.fn(),
  getGraphConcept: vi.fn(),
}));
vi.mock("@/lib/api", () => api);
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("./GraphActions", () => ({ VocabCreateForm: () => null }));
vi.mock("./GraphExplorer", () => ({
  GraphExplorer: ({ initialFocus, initialCandidates }: { initialFocus: string | null; initialCandidates: boolean }) => (
    <div data-testid="explorer" data-focus={initialFocus ?? ""} data-candidates={String(initialCandidates)}>
      map
    </div>
  ),
}));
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

const ledger = { concept_id: "c1", tenant: "t", name: "Ledger", state: "confirmed", aliases: [], updated_at: "2026-12-01T00:00:00Z" };

beforeEach(() => {
  for (const fn of Object.values(api)) fn.mockReset();
  api.listGraphConcepts.mockResolvedValue({ items: [], total: 0, has_more: false });
  api.listGraphEdges.mockResolvedValue({ items: [], total: 0, has_more: false });
  api.listGraphVocabulary.mockResolvedValue([]);
});

describe("graph page", () => {
  it("shows the policy outage on the concepts tab instead of 'No concepts'", async () => {
    api.listGraphConcepts.mockRejectedValue(new PolicyUnavailableError());

    await renderPage({ tab: "concepts", search: "falcon" });

    expect(screen.getByRole("alert")).toHaveTextContent("Access policy unavailable.");
    expect(screen.queryByText("No concepts.")).not.toBeInTheDocument();
    expect(screen.queryByText("map")).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Concepts" })).toHaveAttribute("aria-selected", "true");
  });

  it("shows the policy outage on the map when it can't pick a starting concept", async () => {
    api.listGraphConcepts.mockRejectedValue(new PolicyUnavailableError());
    api.listGraphEdges.mockRejectedValue(new PolicyUnavailableError());

    await renderPage({ tab: "map" });

    expect(screen.getByRole("alert")).toHaveTextContent("Access policy unavailable.");
    expect(screen.queryByText("map")).not.toBeInTheDocument();
  });

  it("keeps the empty state for a search with no visible matches", async () => {
    await renderPage({ tab: "concepts", search: "falcon" });

    expect(screen.getByText("No concepts.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("reads only the active view's data", async () => {
    await renderPage({ tab: "vocabulary" });

    expect(api.listGraphVocabulary).toHaveBeenCalledOnce();
    expect(api.listGraphConcepts).not.toHaveBeenCalled();
    expect(api.listGraphEdges).not.toHaveBeenCalled();
  });

  it.each<Record<string, string>>([{ concept_id: "c1" }, { tab: "concepts", concept_id: "c1" }])("opens an old concept_id link on the Concepts tab (%o)", async (params) => {
    api.listGraphConcepts.mockResolvedValue({ items: [ledger], total: 1, has_more: false });

    await renderPage(params);

    expect(screen.getByRole("tab", { name: "Concepts" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("heading", { name: "Concepts" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ledger/ })).toHaveAttribute("href", "/graph?tab=concepts&concept=c1");
    expect(screen.queryByText("map")).not.toBeInTheDocument();
  });

  it("pages the concept list through ?page=", async () => {
    api.listGraphConcepts.mockResolvedValue({ items: [ledger], total: 51, has_more: false });

    await renderPage({ tab: "concepts", search: "led", page: "2" });

    expect(api.listGraphConcepts).toHaveBeenCalledWith({ state: "confirmed,candidate", search: "led", limit: 50, offset: 50 });
    expect(screen.getByText("Showing 51–51")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Previous" })).toHaveAttribute("href", "/graph?tab=concepts&search=led");
  });

  it("reads the candidate queue as the URL filters it, with counts", async () => {
    await renderPage({ tab: "candidates", type: "depends_on", document: "d1", extractor: "x/v1", sort: "newest", page: "2" });

    expect(api.listGraphEdges).toHaveBeenCalledWith({
      state: "candidate",
      type: "depends_on",
      document_id: "d1",
      extractor_version: "x/v1",
      sort: "newest",
      include: "facets",
      limit: 50,
      offset: 50,
    });
    expect(api.listGraphVocabulary).toHaveBeenCalledOnce();
  });

  it("groups candidates by document unless the URL picks another sort", async () => {
    await renderPage({ tab: "candidates", sort: "bogus" });

    expect(api.listGraphEdges).toHaveBeenCalledWith(expect.objectContaining({ sort: "document", offset: 0 }));
    expect(screen.getByRole("heading", { name: "Nothing to review" })).toBeInTheDocument();
  });

  describe("the map's starting concept", () => {
    const edge = (from: string, to: string) => ({ edge_id: `${from}-${to}`, from_concept_id: from, to_concept_id: to });

    it("focuses the busiest concept among confirmed relationships", async () => {
      api.listGraphEdges.mockImplementation(async ({ state }: { state: string }) => ({
        items: state === "confirmed" ? [edge("a", "b"), edge("c", "b")] : [],
        total: 2,
      }));

      await renderPage({});

      expect(api.listGraphEdges).toHaveBeenCalledWith({ state: "confirmed", limit: 50 });
      expect(screen.getByTestId("explorer")).toHaveAttribute("data-focus", "b");
      expect(screen.getByTestId("explorer")).toHaveAttribute("data-candidates", "false");
      expect(screen.queryByText(/shows candidates/)).not.toBeInTheDocument();
    });

    it("falls back to candidates, turned on, with a note", async () => {
      api.listGraphEdges.mockImplementation(async ({ state }: { state: string }) => ({
        items: state === "candidate" ? [edge("a", "b")] : [],
        total: 1,
      }));

      await renderPage({ tab: "map" });

      expect(screen.getByTestId("explorer")).toHaveAttribute("data-focus", "a");
      expect(screen.getByTestId("explorer")).toHaveAttribute("data-candidates", "true");
      expect(screen.getByText("No confirmed relationships yet, so the map shows candidates.")).toBeInTheDocument();
    });

    it("lists concepts to start from when there are no relationships", async () => {
      api.listGraphConcepts.mockResolvedValue({ items: [ledger], total: 1 });

      await renderPage({ tab: "map" });

      expect(screen.getByRole("heading", { name: "No relationships yet" })).toBeInTheDocument();
      expect(screen.getByRole("link", { name: "Ledger" })).toHaveAttribute("href", "/graph?tab=map&focus=c1");
      expect(screen.getByRole("link", { name: "Concepts tab" })).toHaveAttribute("href", "/graph?tab=concepts");
      expect(screen.queryByTestId("explorer")).not.toBeInTheDocument();
    });

    it("keeps the empty map with no concepts at all", async () => {
      await renderPage({ tab: "map" });

      expect(screen.getByTestId("explorer")).toHaveAttribute("data-focus", "");
      expect(screen.queryByText("No relationships yet")).not.toBeInTheDocument();
    });

    it("reads nothing to seed a map whose URL names a focus", async () => {
      await renderPage({ tab: "map", focus: "c9" });

      expect(api.listGraphEdges).not.toHaveBeenCalled();
      expect(screen.getByTestId("explorer")).toHaveAttribute("data-focus", "c9");
    });
  });

  it("says a page past the end has no more results", async () => {
    await renderPage({ tab: "concepts", page: "7" });

    expect(screen.getByText(/No more results/)).toBeInTheDocument();
    expect(screen.queryByText("No concepts.")).not.toBeInTheDocument();
  });
});
