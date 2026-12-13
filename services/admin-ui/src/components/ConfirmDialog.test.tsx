import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ConfirmDialog, type ConfirmDialogProps } from "./ConfirmDialog";

function setup(props: Partial<ConfirmDialogProps> = {}) {
  const onConfirm = vi.fn();
  const onOpenChange = vi.fn();
  render(
    <ConfirmDialog
      open
      onOpenChange={onOpenChange}
      onConfirm={onConfirm}
      title="Delete this relationship?"
      description="It is tombstoned and leaves the candidate queue."
      confirmLabel="Delete"
      {...props}
    />,
  );
  return { onConfirm, onOpenChange };
}

describe("ConfirmDialog", () => {
  it("is an alert dialog naming the change, with focus on Cancel", () => {
    setup();
    const dialog = screen.getByRole("alertdialog", { name: "Delete this relationship?" });
    expect(dialog).toHaveAccessibleDescription("It is tombstoned and leaves the candidate queue.");
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
  });

  it("Cancel closes without confirming", () => {
    const { onConfirm, onOpenChange } = setup();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("Esc closes without confirming", () => {
    const { onConfirm, onOpenChange } = setup();
    fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "Escape" });
    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("confirm without a reason field passes undefined", () => {
    const { onConfirm } = setup();
    expect(screen.queryByLabelText("Reason (recorded in the audit log)")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(onConfirm).toHaveBeenCalledWith(undefined);
  });

  it("confirm passes the typed reason", () => {
    const { onConfirm } = setup({ reason: { defaultValue: "admin review" } });
    fireEvent.change(screen.getByLabelText("Reason (recorded in the audit log)"), {
      target: { value: "  duplicate of e2  " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(onConfirm).toHaveBeenCalledWith("duplicate of e2");
  });

  it("an empty reason sends the default", () => {
    const { onConfirm } = setup({ reason: { defaultValue: "admin review" } });
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(onConfirm).toHaveBeenCalledWith("admin review");
  });

  it("confirm is disabled while busy", () => {
    const { onConfirm } = setup({ busy: true, reason: { defaultValue: "admin review" } });
    const button = screen.getByRole("button", { name: "Delete" });
    expect(button).toBeDisabled();
    fireEvent.click(button);
    fireEvent.keyDown(screen.getByLabelText("Reason (recorded in the audit log)"), { key: "Enter" });
    expect(onConfirm).not.toHaveBeenCalled();
  });
});
