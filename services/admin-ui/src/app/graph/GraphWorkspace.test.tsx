import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("./GraphConceptPanel", () => ({
  GraphConceptPanel: ({ onShowCommunity }: { onShowCommunity: (id: string) => void }) => (
    <button type="button" onClick={() => onShowCommunity("c9")}>
      panel show community
    </button>
  ),
}));
vi.mock("./GraphExplorer", () => ({
  GraphExplorer: ({ communityOf, onCommunityChange }: { communityOf: string | null; onCommunityChange: (id: string | null) => void }) => (
    <div>
      <span data-testid="community">{communityOf ?? "none"}</span>
      <button type="button" onClick={() => onCommunityChange(null)}>
        back
      </button>
    </div>
  ),
}));

const { GraphWorkspace } = await import("./GraphWorkspace");

const explorer = { initialFocus: "c1", initialDepth: 2, initialCandidates: false };

describe("GraphWorkspace", () => {
  it("passes the panel's Show community choice to the map as a prop", () => {
    render(
      <GraphWorkspace tab="map" canWrite initialCommunity={null} explorer={explorer}>
        other
      </GraphWorkspace>,
    );
    expect(screen.getByTestId("community")).toHaveTextContent("none");
    fireEvent.click(screen.getByText("panel show community"));
    expect(screen.getByTestId("community")).toHaveTextContent("c9");
    fireEvent.click(screen.getByText("back"));
    expect(screen.getByTestId("community")).toHaveTextContent("none");
  });

  it("opens the map on the shared-link community", () => {
    render(
      <GraphWorkspace tab="map" canWrite initialCommunity="c3" explorer={explorer}>
        other
      </GraphWorkspace>,
    );
    expect(screen.getByTestId("community")).toHaveTextContent("c3");
  });

  it("renders the children instead of the map on other tabs, inside the tab panel", () => {
    render(
      <GraphWorkspace tab="concepts" canWrite initialCommunity={null} explorer={explorer}>
        other
      </GraphWorkspace>,
    );
    expect(screen.getByRole("tabpanel")).toHaveTextContent("other");
    expect(screen.queryByTestId("community")).not.toBeInTheDocument();
  });
});
