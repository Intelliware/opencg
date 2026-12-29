import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const write = vi.hoisted(() => vi.fn());
vi.mock("@/lib/admin-write", () => ({ adminWrite: write }));

const { EditTypeDialog } = await import("./EditTypeDialog");

const vocabulary = [
  { name: "depends_on", description: "Needs the other to work", directed: true },
  { name: "uses", description: "Calls on the other", directed: true },
  { name: "old_link", description: "Retired", directed: true, deprecated_at: "2026-01-01T00:00:00Z" },
];

function setup() {
  const onOpenChange = vi.fn();
  const onSaved = vi.fn();
  render(
    <EditTypeDialog
      open
      onOpenChange={onOpenChange}
      edgeId="e1"
      currentType="depends_on"
      fromName="Ledger"
      toName="Catalogue"
      vocabulary={vocabulary}
      onSaved={onSaved}
    />,
  );
  return { onOpenChange, onSaved };
}

beforeEach(() => write.mockReset());

describe("EditTypeDialog", () => {
  it("offers the active types with their descriptions, the current one chosen", () => {
    setup();
    expect(screen.getByRole("dialog", { name: "Change the relationship type" })).toHaveAccessibleDescription("Ledger depends on Catalogue.");
    expect(screen.getByRole("radio", { name: /depends_on/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /uses/ })).toHaveAccessibleName(/Calls on the other/);
    expect(screen.queryByRole("radio", { name: /old_link/ })).not.toBeInTheDocument();
  });

  it("can't submit until the type changes", () => {
    setup();
    expect(screen.getByRole("button", { name: "Change type" })).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: /uses/ }));
    expect(screen.getByRole("button", { name: "Change type" })).toBeEnabled();
    expect(screen.getByRole("dialog")).toHaveAccessibleDescription("Ledger uses Catalogue.");
  });

  it("patches the edge through the write helper and closes", async () => {
    write.mockResolvedValue({ ok: true, body: null });
    const { onOpenChange, onSaved } = setup();
    fireEvent.click(screen.getByRole("radio", { name: /uses/ }));
    fireEvent.click(screen.getByRole("button", { name: "Change type" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith("uses"));
    const [url, init, opts] = write.mock.calls[0];
    expect(url).toBe("/api/proxy/graph/edges/e1");
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(init.body)).toEqual({ type: "uses", reason: "admin edit" });
    expect(opts).toMatchObject({ success: "Relationship type changed" });
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("stays open when the pipeline refuses", async () => {
    write.mockResolvedValue({ ok: false, kind: "error", status: 422, message: "unknown type" });
    const { onOpenChange, onSaved } = setup();
    fireEvent.click(screen.getByRole("radio", { name: /uses/ }));
    fireEvent.click(screen.getByRole("button", { name: "Change type" }));
    await waitFor(() => expect(write).toHaveBeenCalled());
    expect(onSaved).not.toHaveBeenCalled();
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
  });
});
