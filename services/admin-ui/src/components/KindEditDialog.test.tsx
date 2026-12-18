import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { KindEditDialog } from "./KindEditDialog";

const kind = { name: "Payment rail", definition: "Moves money." };

describe("KindEditDialog", () => {
  it("rename: shows the notice and alias sentence, and disables Save until changed", () => {
    render(<KindEditDialog open onOpenChange={() => {}} mode="rename" kind={kind} onSubmit={async () => ({ ok: true })} />);
    expect(screen.getByText("The old name becomes an alias of this kind.")).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent(/A name you write is shown to everyone/);
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Kind name"), { target: { value: "" } });
    expect(save).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Kind name"), { target: { value: "Rail" } });
    expect(save).toBeEnabled();
  });

  it("definition: uses the definition notice", () => {
    render(<KindEditDialog open onOpenChange={() => {}} mode="definition" kind={kind} onSubmit={async () => ({ ok: true })} />);
    expect(screen.getByRole("note")).toHaveTextContent("Text you write here is shown to everyone who can see this kind.");
    expect(screen.queryByText("The old name becomes an alias of this kind.")).toBeNull();
  });

  it("submits the value and closes on success", async () => {
    const onSubmit = vi.fn(async () => ({ ok: true as const }));
    const onOpenChange = vi.fn();
    render(<KindEditDialog open onOpenChange={onOpenChange} mode="rename" kind={kind} onSubmit={onSubmit} />);
    fireEvent.change(screen.getByLabelText("Kind name"), { target: { value: "Rail" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(onSubmit).toHaveBeenCalledWith("Rail");
  });

  it("shows an inline error on failure and stays open", async () => {
    const onOpenChange = vi.fn();
    render(
      <KindEditDialog open onOpenChange={onOpenChange} mode="rename" kind={kind} onSubmit={async () => ({ ok: false, message: "Name taken." })} />,
    );
    fireEvent.change(screen.getByLabelText("Kind name"), { target: { value: "Rail" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Name taken.");
    expect(onOpenChange).not.toHaveBeenCalled();
  });
});
