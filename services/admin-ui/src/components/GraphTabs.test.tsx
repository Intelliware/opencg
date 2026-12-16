import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { push, search } = vi.hoisted(() => ({ push: vi.fn(), search: { value: "" } }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
  useSearchParams: () => new URLSearchParams(search.value),
}));

const { GraphTabs, graphTabOf } = await import("./GraphTabs");

beforeEach(() => {
  push.mockReset();
  search.value = "";
});

describe("GraphTabs", () => {
  it("lists the four views in order, with the current one selected", () => {
    render(<GraphTabs tab="concepts">list</GraphTabs>);
    const tabs = screen.getAllByRole("tab");
    expect(tabs.map((t) => t.textContent)).toEqual(["Map", "Concepts", "Candidates", "Vocabulary"]);
    expect(screen.getByRole("tab", { name: "Concepts" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel")).toHaveTextContent("list");
  });

  it("moves focus with the arrow keys without opening a view", async () => {
    render(<GraphTabs tab="map">map</GraphTabs>);
    const map = screen.getByRole("tab", { name: "Map" });
    act(() => map.focus());
    fireEvent.keyDown(map, { key: "ArrowRight" });
    await waitFor(() => expect(screen.getByRole("tab", { name: "Concepts" })).toHaveFocus());
    expect(push).not.toHaveBeenCalled();
    fireEvent.keyDown(document.activeElement!, { key: "ArrowLeft" });
    await waitFor(() => expect(map).toHaveFocus());
  });

  it("goes to the first and last tab with Home and End", async () => {
    render(<GraphTabs tab="concepts">list</GraphTabs>);
    const concepts = screen.getByRole("tab", { name: "Concepts" });
    act(() => concepts.focus());
    fireEvent.keyDown(concepts, { key: "End" });
    await waitFor(() => expect(screen.getByRole("tab", { name: "Vocabulary" })).toHaveFocus());
    fireEvent.keyDown(document.activeElement!, { key: "Home" });
    await waitFor(() => expect(screen.getByRole("tab", { name: "Map" })).toHaveFocus());
    expect(push).not.toHaveBeenCalled();
  });

  it("opens the focused view on Enter, showing it selected with a skeleton until it arrives", async () => {
    const view = render(<GraphTabs tab="map">map content</GraphTabs>);
    const map = screen.getByRole("tab", { name: "Map" });
    act(() => map.focus());
    fireEvent.keyDown(map, { key: "ArrowRight" });
    const concepts = screen.getByRole("tab", { name: "Concepts" });
    await waitFor(() => expect(concepts).toHaveFocus());
    fireEvent.keyDown(concepts, { key: "Enter" });
    expect(push).toHaveBeenCalledWith("/graph?tab=concepts");
    expect(screen.getByRole("tab", { name: "Concepts" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel")).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByText("map content")).not.toBeInTheDocument();

    view.rerender(<GraphTabs tab="concepts">concepts content</GraphTabs>);
    expect(screen.getByRole("tabpanel")).toHaveTextContent("concepts content");
  });

  it("does nothing when the current view is activated again", () => {
    render(<GraphTabs tab="map">map</GraphTabs>);
    const map = screen.getByRole("tab", { name: "Map" });
    act(() => map.focus());
    fireEvent.keyDown(map, { key: "Enter" });
    expect(push).not.toHaveBeenCalled();
  });

  it("reads the view from the URL in the route's loading state", () => {
    search.value = "tab=candidates";
    render(<GraphTabs pending />);
    expect(screen.getByRole("tab", { name: "Candidates" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel")).toHaveAttribute("aria-busy", "true");
  });
});

describe("graphTabOf", () => {
  it("defaults to the Map and sends old concept_id links to Concepts", () => {
    expect(graphTabOf({})).toBe("map");
    expect(graphTabOf({ tab: "nonsense" })).toBe("map");
    expect(graphTabOf({ tab: "vocabulary" })).toBe("vocabulary");
    expect(graphTabOf({ concept_id: "c1" })).toBe("concepts");
    expect(graphTabOf({ tab: "map", concept_id: "c1" })).toBe("concepts");
  });
});
