import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { LinkEditorDialog, type LinkEditorDialogProps } from "./LinkEditorDialog";

const props = (over: Partial<LinkEditorDialogProps> = {}): LinkEditorDialogProps => ({
  open: true,
  onOpenChange: vi.fn(),
  mode: "create",
  linkTypes: [{ name: "documented_in", description: "d" }, { name: "old", description: "o", deprecated_at: "2026-01-01" }],
  shortlist: [{ entity_id: "e1", title: "Doc one" }],
  onSubmit: vi.fn().mockResolvedValue({ ok: true }),
  ...over,
});

const save = () => screen.getByRole("button", { name: "Save" });

describe("LinkEditorDialog", () => {
  it("keeps Save disabled until exactly one target is set", () => {
    render(<LinkEditorDialog {...props()} />);
    expect(save()).toBeDisabled();
    fireEvent.click(screen.getByLabelText(/Doc one/));
    expect(save()).toBeEnabled();
    fireEvent.click(screen.getByLabelText("External resource"));
    expect(save()).toBeDisabled();
    const iri = screen.getByLabelText("Web address (https)");
    fireEvent.change(iri, { target: { value: "http://insecure.example" } });
    expect(save()).toBeDisabled();
    fireEvent.change(iri, { target: { value: "https://ok.example/x" } });
    expect(save()).toBeEnabled();
  });

  it("sends only one target", async () => {
    const onSubmit = vi.fn().mockResolvedValue({ ok: true });
    render(<LinkEditorDialog {...props({ onSubmit })} />);
    fireEvent.click(screen.getByLabelText(/Doc one/));
    fireEvent.click(screen.getByLabelText("External resource"));
    fireEvent.change(screen.getByLabelText("Web address (https)"), { target: { value: "https://ok.example/x" } });
    fireEvent.change(screen.getByLabelText("Label (optional)"), { target: { value: "Policy" } });
    fireEvent.click(save());
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(onSubmit).toHaveBeenCalledWith({ link_type: "documented_in", entity_id: null, target_iri: "https://ok.example/x", label: "Policy" });
  });

  it("shows the duplicate message on 409 and the fallback on 422", async () => {
    const onSubmit = vi.fn().mockResolvedValueOnce({ ok: false, status: 409 }).mockResolvedValueOnce({ ok: false, status: 422 });
    render(<LinkEditorDialog {...props({ onSubmit })} />);
    fireEvent.click(screen.getByLabelText(/Doc one/));
    fireEvent.click(save());
    expect(await screen.findByText("A link of this type to this target already exists.")).toBeInTheDocument();
    fireEvent.click(save());
    expect(await screen.findByText("The link needs exactly one target.")).toBeInTheDocument();
  });

  it("shows the 404 preview message and keeps Save disabled", async () => {
    render(<LinkEditorDialog {...props({ loadEntity: async () => ({ status: "missing" }) })} />);
    fireEvent.change(screen.getByLabelText("Or paste an entity ID"), { target: { value: "nope" } });
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    expect(await screen.findByText("No document with this ID")).toBeInTheDocument();
    expect(save()).toBeDisabled();
  });
});
