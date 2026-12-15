import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const panel = vi.hoisted(() => ({ open: vi.fn() }));
vi.mock("@/lib/concept-panel", () => ({ useConceptPanel: () => panel }));

import { ConceptRow } from "./ConceptRow";

const concept = { concept_id: "c1", tenant: "default", name: "Caching", state: "confirmed" as const, confidence: 0.9, aliases: [], updated_at: "2026-06-12T00:00:00Z" };

describe("ConceptRow", () => {
  it("links to the concept's panel, for a new tab or a shared link", () => {
    render(<ConceptRow concept={concept} />);
    expect(screen.getByRole("link")).toHaveAttribute("href", "/graph?tab=concepts&concept=c1");
  });

  it("opens the panel in place on a plain click, returning focus to the row", () => {
    render(<ConceptRow concept={concept} />);
    const link = screen.getByRole("link");
    const event = fireEvent.click(link);
    expect(event).toBe(false); // default prevented: no navigation
    expect(panel.open).toHaveBeenCalledWith("c1", link);
  });

  it("leaves a modified click to the browser", () => {
    panel.open.mockClear();
    render(<ConceptRow concept={concept} />);
    const link = screen.getByRole("link");
    // jsdom can't open a new tab; the row's own handler runs first either way.
    link.addEventListener("click", (event) => event.preventDefault());
    fireEvent.click(link, { metaKey: true });
    expect(panel.open).not.toHaveBeenCalled();
  });
});
