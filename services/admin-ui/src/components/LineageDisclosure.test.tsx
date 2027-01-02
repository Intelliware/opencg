import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { LineageDisclosure } from "./LineageDisclosure";

describe("LineageDisclosure", () => {
  it("loads once, on first open", async () => {
    const load = vi.fn().mockResolvedValue([]);
    render(<LineageDisclosure load={load} />);
    expect(load).not.toHaveBeenCalled();
    const button = screen.getByRole("button", { name: "Where this came from" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(button);
    await screen.findByText("No lineage to show");
    fireEvent.click(button);
    fireEvent.click(button);
    expect(load).toHaveBeenCalledOnce();
  });

  it("says so when the lineage can't load", async () => {
    render(<LineageDisclosure load={() => Promise.reject(new Error("x"))} />);
    fireEvent.click(screen.getByRole("button", { name: "Where this came from" }));
    await waitFor(() => expect(screen.getByText("Lineage could not be loaded.")).toBeInTheDocument());
  });
});
