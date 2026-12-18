import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { KindMergeDialog } from "./KindMergeDialog";
import { fixtureKinds } from "./ontology-kind-fixtures";

function setup(onMerge = vi.fn(async () => ({ ok: true as const }))) {
  const onOpenChange = vi.fn();
  render(
    <KindMergeDialog open onOpenChange={onOpenChange} kind={{ kind_id: "rail", name: "Payment rail" }} kinds={fixtureKinds} onMerge={onMerge} />,
  );
  return { onMerge, onOpenChange };
}

describe("KindMergeDialog", () => {
  it("states what happens and never shows a count", () => {
    setup();
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent(
      "Every concept of this kind moves to the target, this kind is removed, and its names become aliases of the target.",
    );
    // The only digits allowed come from nowhere: no count of concepts.
    expect(dialog.textContent).not.toMatch(/\d/);
  });

  it("focuses Cancel first and keeps Merge disabled until a target is chosen", () => {
    setup();
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
    expect(screen.getByRole("button", { name: "Merge" })).toBeDisabled();
  });

  it("excludes the kind and its descendants from the targets", () => {
    setup();
    const shown = screen.getAllByRole("option").map((o) => o.textContent).join("|");
    expect(shown).not.toContain("Payment rail");
    expect(shown).not.toContain("Wire");
    expect(shown).toContain("Card");
  });

  it("merges into the chosen target and closes", async () => {
    const { onMerge, onOpenChange } = setup();
    fireEvent.click(screen.getByRole("option", { name: "Card" }));
    fireEvent.click(screen.getByRole("button", { name: "Merge" }));
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(onMerge).toHaveBeenCalledWith("card");
  });
});
