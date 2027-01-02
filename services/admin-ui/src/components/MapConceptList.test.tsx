import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { MapConceptList } from "./MapConceptList";

const concepts = [
  { id: "b", name: "Ledger", state: "confirmed", connections: 1 },
  { id: "a", name: "Catalogue", state: "confirmed", connections: 3 },
  { id: "c", name: "Accounts", state: "candidate", connections: 1 },
];

describe("MapConceptList", () => {
  it("lists the concepts by connections, then name, under a count", () => {
    render(<MapConceptList concepts={concepts} currentId={null} onSelect={() => {}} />);
    expect(screen.getByRole("heading", { name: "Concepts on this map (3)" })).toBeInTheDocument();
    const names = within(screen.getByRole("list"))
      .getAllByRole("button")
      .map((b) => b.textContent);
    expect(names).toEqual(["Catalogueconfirmed3 connections", "Accountscandidate1 connection", "Ledgerconfirmed1 connection"]);
  });

  it("marks the focused concept", () => {
    render(<MapConceptList concepts={concepts} currentId="b" onSelect={() => {}} />);
    expect(screen.getByRole("button", { name: /Ledger/ })).toHaveAttribute("aria-current", "true");
    expect(screen.getByRole("button", { name: /Catalogue/ })).not.toHaveAttribute("aria-current");
  });

  it("hands the row to onSelect so focus can return to it", () => {
    const onSelect = vi.fn();
    render(<MapConceptList concepts={concepts} currentId={null} onSelect={onSelect} />);
    const row = screen.getByRole("button", { name: /Accounts/ });
    fireEvent.click(row);
    expect(onSelect).toHaveBeenCalledWith("c", row);
  });
});
