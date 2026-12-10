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
});
