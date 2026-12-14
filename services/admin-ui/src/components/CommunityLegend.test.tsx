import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CommunityLegend } from "./CommunityLegend";

const communities = [
  { id: "k1", label: "Payments", size: 14 },
  { id: "k2", label: "Identity", size: 9 },
];

describe("CommunityLegend", () => {
  it("lists each community with its label and visible size", () => {
    render(<CommunityLegend communities={communities} activeId={null} onSelect={vi.fn()} />);
    expect(screen.getAllByRole("button")).toHaveLength(2);
    expect(screen.getByRole("button", { name: /Payments\s*14/ })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: /Identity\s*9/ })).toBeInTheDocument();
  });

  it("highlights on choose and clears on choosing the active one again", () => {
    const onSelect = vi.fn();
    const { rerender } = render(<CommunityLegend communities={communities} activeId={null} onSelect={onSelect} />);
    fireEvent.click(screen.getByRole("button", { name: /Identity/ }));
    expect(onSelect).toHaveBeenLastCalledWith("k2");
    rerender(<CommunityLegend communities={communities} activeId="k2" onSelect={onSelect} />);
    expect(screen.getByRole("button", { name: /Identity/ })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: /Identity/ }));
    expect(onSelect).toHaveBeenLastCalledWith(null);
  });

  it("renders nothing when no community is in view", () => {
    const { container } = render(<CommunityLegend communities={[]} activeId={null} onSelect={vi.fn()} />);
    expect(container).toBeEmptyDOMElement();
  });
});
