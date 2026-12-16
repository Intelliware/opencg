import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// The canvas stands in as a list of node buttons, so a click reaches onNodeClick.
vi.mock("react-force-graph-2d", () => ({
  default: ({
    graphData,
    onNodeClick,
  }: {
    graphData: { nodes: { id: string; name: string }[] };
    onNodeClick: (node: { id: string }) => void;
  }) => (
    <ul>
      {graphData.nodes.map((node) => (
        <li key={node.id}>
          <button type="button" onClick={() => onNodeClick(node)}>
            {node.name}
          </button>
        </li>
      ))}
    </ul>
  ),
}));

const panel = vi.hoisted(() => ({ conceptId: null as string | null, open: vi.fn() }));
vi.mock("@/lib/concept-panel", () => ({ useConceptPanel: () => panel }));

const { GraphExplorer } = await import("./GraphExplorer");

const node = (id: string, name: string) => ({ concept_id: id, name, state: "confirmed" });
const traversed: string[] = [];

beforeEach(() => {
  panel.conceptId = null;
  panel.open.mockReset();
  traversed.length = 0;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const focus = new URL(url, "http://x").searchParams.get("concept_id") ?? "";
      traversed.push(focus);
      return Response.json({ nodes: [node("c1", "Ledger"), node("c2", "General ledger")], edges: [] });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("GraphExplorer and the concept panel", () => {
  it("has no inline detail column", async () => {
    render(<GraphExplorer initialFocus="c1" initialDepth={2} initialCandidates={false} communityOf={null} onCommunityChange={() => {}} />);
    await screen.findByRole("button", { name: "Ledger" });
    expect(document.querySelector("aside")).toBeNull();
  });

  it("opens the panel from a node and refocuses the map on it", async () => {
    render(<GraphExplorer initialFocus="c1" initialDepth={2} initialCandidates={false} communityOf={null} onCommunityChange={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "General ledger" }));
    expect(panel.open).toHaveBeenCalledWith("c2", expect.any(HTMLElement));
    await waitFor(() => expect(traversed).toContain("c2"));
  });

  it("moves the map's focus into the URL before the panel adds its entry", async () => {
    panel.open.mockImplementation(() => {
      expect(new URLSearchParams(window.location.search).get("focus")).toBe("c2");
    });
    render(<GraphExplorer initialFocus="c1" initialDepth={2} initialCandidates={false} communityOf={null} onCommunityChange={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "General ledger" }));
    expect(panel.open).toHaveBeenCalled();
  });

  it("follows the panel when it walks to another concept", async () => {
    const view = render(<GraphExplorer initialFocus="c1" initialDepth={2} initialCandidates={false} communityOf={null} onCommunityChange={() => {}} />);
    await screen.findByRole("button", { name: "Ledger" });
    panel.conceptId = "c2";
    view.rerender(<GraphExplorer initialFocus="c1" initialDepth={2} initialCandidates={false} communityOf={null} onCommunityChange={() => {}} />);
    await waitFor(() => expect(traversed.at(-1)).toBe("c2"));
  });
});

describe("GraphExplorer's text alternative and controls", () => {
  const explorer = <GraphExplorer initialFocus="c1" initialDepth={2} initialCandidates={false} communityOf={null} onCommunityChange={() => {}} />;

  it("focuses a concept from the list as a node click does, returning focus to the row", async () => {
    render(explorer);
    await screen.findByRole("button", { name: "Ledger" });
    const row = screen.getByRole("button", { name: /^General ledger\s*confirmed/ });
    fireEvent.click(row);
    expect(panel.open).toHaveBeenCalledWith("c2", row);
    expect(new URLSearchParams(window.location.search).get("focus")).toBe("c2");
    await waitFor(() => expect(traversed.at(-1)).toBe("c2"));
  });

  it("marks the focused concept in the list", async () => {
    render(explorer);
    await screen.findByRole("button", { name: "Ledger" });
    expect(screen.getByRole("heading", { name: "Concepts on this map (2)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Ledger\s*confirmed/ })).toHaveAttribute("aria-current", "true");
  });

  it("summarises the canvas in its label", async () => {
    render(explorer);
    await screen.findByRole("button", { name: "Ledger" });
    expect(screen.getByRole("img", { name: "Map of 2 concepts and 0 relationships around Ledger" })).toBeInTheDocument();
  });

  it("shows candidate relationships through a switch", async () => {
    const calls = vi.mocked(fetch);
    render(explorer);
    const toggle = screen.getByRole("switch", { name: "Show candidate relationships" });
    expect(toggle).not.toBeChecked();
    fireEvent.click(toggle);
    expect(toggle).toBeChecked();
    await waitFor(() => expect(String(calls.mock.calls.at(-1)?.[0])).toContain("include_candidates=true"));
    expect(screen.queryByRole("button", { name: /Candidates: o/ })).not.toBeInTheDocument();
  });

  it("explains candidates and links to their review", async () => {
    render(explorer);
    expect(screen.getByRole("link", { name: "Candidates tab" })).toHaveAttribute("href", "/graph?tab=candidates");
  });
});

describe("GraphExplorer community view props", () => {
  it("shows a Back control that calls onCommunityChange(null) in community view", async () => {
    const onCommunityChange = vi.fn();
    render(<GraphExplorer initialFocus="c1" initialDepth={2} initialCandidates={false} communityOf="c1" onCommunityChange={onCommunityChange} />);
    const back = await screen.findByRole("button", { name: /neighbourhood|back|map/i });
    fireEvent.click(back);
    expect(onCommunityChange).toHaveBeenCalledWith(null);
  });
});
