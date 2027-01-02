import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { KindSheet } from "./KindSheet";

describe("KindSheet", () => {
  it("names the selected kind on its button and opens the tree in a dialog", () => {
    render(<KindSheet label="Payment rail"><nav aria-label="Kinds">tree</nav></KindSheet>);
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Kind: Payment rail" }));
    expect(screen.getByRole("dialog", { name: "Kinds" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Kinds" })).toBeInTheDocument();
  });
});
