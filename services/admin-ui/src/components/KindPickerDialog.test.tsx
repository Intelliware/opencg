import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { KindPickerDialog } from "./KindPickerDialog";
import { fixtureKinds } from "./ontology-kind-fixtures";

afterEach(() => vi.restoreAllMocks());

function setup(props: Partial<React.ComponentProps<typeof KindPickerDialog>> = {}) {
  const onPick = vi.fn();
  render(
    <KindPickerDialog open onOpenChange={() => {}} kinds={fixtureKinds} title="Pick" description="Choose." onPick={onPick} {...props} />,
  );
  return onPick;
}

const names = () => screen.getAllByRole("option").map((o) => o.textContent);

describe("KindPickerDialog", () => {
  it("lists confirmed kinds in tree order, then candidates with a text badge, never tombstoned", () => {
    setup();
    expect(names()).toEqual(["Code", "Product", "Card", "Payment rail", "Wire", "Regulatory controlCandidate"]);
    expect(screen.queryByText("Retired kind")).toBeNull();
  });

  it("filters without any request", () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    setup();
    fireEvent.change(screen.getByRole("combobox", { name: "Find a kind" }), { target: { value: "wir" } });
    expect(names()).toEqual(["Wire"]);
    fireEvent.change(screen.getByRole("combobox", { name: "Find a kind" }), { target: { value: "zzz" } });
    expect(screen.getByText("No kinds to show")).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("excludes the kind and its descendants", () => {
    setup({ excludeKindId: "rail" });
    const shown = names().join("|");
    expect(shown).not.toContain("Payment rail");
    expect(shown).not.toContain("Wire");
    expect(shown).toContain("Product");
  });

  it("picks a kind id, or null for none", () => {
    const onPick = setup({ allowNone: true, noneLabel: "No parent" });
    fireEvent.click(screen.getByRole("option", { name: "Card" }));
    expect(onPick).toHaveBeenLastCalledWith("card");
    fireEvent.click(screen.getByRole("option", { name: /^No parent/ }));
    expect(onPick).toHaveBeenLastCalledWith(null);
  });
});
