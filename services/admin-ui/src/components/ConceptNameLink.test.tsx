import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const panel = vi.hoisted(() => ({ available: true, open: vi.fn() }));
vi.mock("@/lib/concept-panel", () => ({ useConceptPanel: () => panel }));

import { ConceptNameLink } from "./ConceptNameLink";

describe("ConceptNameLink", () => {
  it("opens the panel on a plain click, and keeps the page as its href", () => {
    panel.available = true;
    panel.open.mockReset();
    render(<ConceptNameLink conceptId="c 1">Ledger</ConceptNameLink>);
    const link = screen.getByRole("link", { name: "Ledger" });
    expect(link).toHaveAttribute("href", "/ontology/concepts/c%201");
    fireEvent.click(link);
    expect(panel.open).toHaveBeenCalledWith("c 1", link);
  });

  it("leaves a modified click to the browser", () => {
    panel.available = true;
    panel.open.mockReset();
    render(<ConceptNameLink conceptId="c1">Ledger</ConceptNameLink>);
    fireEvent.click(screen.getByRole("link"), { ctrlKey: true });
    expect(panel.open).not.toHaveBeenCalled();
  });

  it("is a plain link where there is no panel", () => {
    panel.available = false;
    panel.open.mockReset();
    render(<ConceptNameLink conceptId="c1">Ledger</ConceptNameLink>);
    fireEvent.click(screen.getByRole("link"));
    expect(panel.open).not.toHaveBeenCalled();
  });
});
