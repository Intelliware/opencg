import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ContextGraph } from "./ContextGraph";
import { GRAPH_ALL_ROLES, GRAPH_CAPPED, GRAPH_EMPTY, GRAPH_TYPICAL } from "./fixtures-sandbox";

vi.mock("react-force-graph-2d", () => ({ default: () => null }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

describe("ContextGraph", () => {
  it("names each role in a legend", () => {
    render(<ContextGraph graph={GRAPH_TYPICAL} />);
    const legend = within(screen.getByRole("list", { name: "Legend" }));
    expect(legend.getByText("Used by the model")).toBeInTheDocument();
    expect(legend.getByText("Added by retrieval")).toBeInTheDocument();
    expect(legend.getByText("Linked to your sources (not used to build this answer)")).toBeInTheDocument();
  });

  it("groups the nodes by role, with each reason and a link to the graph page", () => {
    render(<ContextGraph graph={GRAPH_TYPICAL} />);
    const used = within(screen.getByRole("region", { name: "Used by the model" }));
    expect(used.getAllByRole("listitem")).toHaveLength(2);
    expect(used.getByText("The model asked for neighbours of Onboarding (depth 1)")).toBeInTheDocument();
    const linked = within(screen.getByRole("region", { name: "Linked to your sources (not used to build this answer)" }));
    expect(linked.getAllByRole("listitem")).toHaveLength(5);
    expect(linked.getByText("Supported by F2 and F5")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Added by retrieval" })).toBeNull();
    expect(screen.getByRole("link", { name: "Open on the graph page for Wire transfer" })).toHaveAttribute("href", "/graph?concept=c-wire");
  });

  it("says retrieval doesn't add graph context yet when no node has that role", () => {
    const { unmount } = render(<ContextGraph graph={GRAPH_TYPICAL} />);
    expect(screen.getByText(/Retrieval doesn't add graph context yet/)).toBeInTheDocument();
    unmount();
    render(<ContextGraph graph={GRAPH_ALL_ROLES} />);
    expect(screen.queryByText(/Retrieval doesn't add graph context yet/)).toBeNull();
    expect(screen.getByRole("region", { name: "Added by retrieval" })).toBeInTheDocument();
  });

  it("says how many were left out", () => {
    render(<ContextGraph graph={GRAPH_CAPPED} />);
    expect(screen.getByText(/80 more concepts were left out/)).toBeInTheDocument();
  });

  it("explains an empty graph", () => {
    render(<ContextGraph graph={GRAPH_EMPTY} />);
    expect(screen.getByText("No concepts were involved in this answer.")).toBeInTheDocument();
    expect(screen.queryAllByRole("listitem").filter((li) => li.closest("section"))).toHaveLength(0);
  });

  it("reaches every node through buttons and links, each naming its role", () => {
    const onSelect = vi.fn();
    render(<ContextGraph graph={GRAPH_TYPICAL} onSelect={onSelect} />);
    const button = screen.getByRole("button", { name: /^Wire transfer.*Linked to your sources \(not used to build this answer\)$/ });
    expect(button.tabIndex).toBe(0);
    fireEvent.click(button);
    expect(onSelect).toHaveBeenCalledWith("c-wire");
  });

  it("marks the selected and highlighted nodes", () => {
    render(<ContextGraph graph={GRAPH_TYPICAL} selectedId="c-wire" highlightedIds={new Set(["c-fees"])} />);
    expect(screen.getByRole("button", { name: /Wire transfer/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /Fee schedule/ }).closest("li")).toHaveAttribute("data-highlighted", "true");
  });
});
