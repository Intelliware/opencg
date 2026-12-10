import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-force-graph-2d", () => ({
  default: ({ graphData }: { graphData: { nodes: { id: string; name: string }[] } }) => (
    <ul data-testid="force-graph">
      {graphData.nodes.map((node) => (
        <li key={node.id}>{node.name}</li>
      ))}
    </ul>
  ),
}));

const { GraphExplorer } = await import("./GraphExplorer");

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("GraphExplorer", () => {
  it("shows the policy outage and no nodes when traversal returns 503 policy_unavailable", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json({ detail: { code: "policy_unavailable" } }, { status: 503 })),
    );
    render(<GraphExplorer initialFocus="c1" initialDepth={2} initialCandidates={false} />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Access policy unavailable.");
    expect(screen.queryByTestId("force-graph")).not.toBeInTheDocument();
    expect(screen.queryByText("Could not load the graph.")).not.toBeInTheDocument();
  });

  it("draws the traversal when the policy answers", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) =>
        url.includes("/traverse")
          ? Response.json({
              nodes: [{ concept_id: "c1", name: "Payments API", state: "confirmed" }],
              edges: [],
            })
          : Response.json({ detail: "concept not found" }, { status: 404 }),
      ),
    );
    render(<GraphExplorer initialFocus="c1" initialDepth={2} initialCandidates={false} />);

    expect(await screen.findByText("Payments API")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
