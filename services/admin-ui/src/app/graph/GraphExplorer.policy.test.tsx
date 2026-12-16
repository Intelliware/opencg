import { render, screen, within } from "@testing-library/react";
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
    render(<GraphExplorer initialFocus="c1" initialDepth={2} initialCandidates={false} communityOf={null} onCommunityChange={() => {}} />);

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
    render(<GraphExplorer initialFocus="c1" initialDepth={2} initialCandidates={false} communityOf={null} onCommunityChange={() => {}} />);

    expect(within(await screen.findByTestId("force-graph")).getByText("Payments API")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows the legend for the communities a traversal returns", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) =>
        url.includes("/traverse")
          ? Response.json({
              nodes: [
                { concept_id: "c1", name: "Payments API", state: "confirmed", community_id: "k1" },
                { concept_id: "c2", name: "Login", state: "confirmed", community_id: "k2" },
              ],
              edges: [],
              communities: [
                { id: "k1", label: "Payments", size: 1 },
                { id: "k2", label: "Identity", size: 1 },
              ],
            })
          : Response.json({ detail: "concept not found" }, { status: 404 }),
      ),
    );
    render(<GraphExplorer initialFocus="c1" initialDepth={2} initialCandidates={false} communityOf={null} onCommunityChange={() => {}} />);

    const legend = await screen.findByRole("list", { name: "Communities in view" });
    expect(within(legend).getByRole("button", { name: /Payments/ })).toBeInTheDocument();
    expect(within(legend).getByRole("button", { name: /Identity/ })).toBeInTheDocument();
  });

  it("renders a shared ?community= link from the community route, not a traversal", async () => {
    const fetchMock = vi.fn(async (url: string) =>
      url.includes("/community")
        ? Response.json({
            community: {
              id: "k1",
              label: "Payments",
              size: 1,
              member_ids: ["c1"],
              summary: null,
              nodes: [{ concept_id: "c1", name: "Payments API", state: "confirmed" }],
              edges: [],
            },
          })
        : Response.json({ detail: "concept not found" }, { status: 404 }),
    );
    vi.stubGlobal("fetch", fetchMock);
    render(<GraphExplorer initialFocus="c1" initialDepth={2} initialCandidates={false} communityOf="c1" onCommunityChange={() => {}} />);

    expect(within(await screen.findByTestId("force-graph")).getByText("Payments API")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Payments\s*1/ })).toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes("/traverse"))).toBe(false);
  });

  it("shows Access policy unavailable when the community read returns 503", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) =>
        url.includes("/community")
          ? Response.json({ detail: { code: "policy_unavailable" } }, { status: 503 })
          : Response.json({ detail: "concept not found" }, { status: 404 }),
      ),
    );
    render(<GraphExplorer initialFocus="c1" initialDepth={2} initialCandidates={false} communityOf="c1" onCommunityChange={() => {}} />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Access policy unavailable.");
    expect(screen.queryByTestId("force-graph")).not.toBeInTheDocument();
  });
});
