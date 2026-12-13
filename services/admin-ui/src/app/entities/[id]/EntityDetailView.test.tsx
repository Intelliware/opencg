import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { Entity } from "@opencg/shared";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EntityDetailView } from "./EntityDetailView";

const { refresh, toast } = vi.hoisted(() => ({
  refresh: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn() },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));
vi.mock("sonner", () => ({ toast }));

const entity = {
  entity_id: "e1",
  tenant: "default",
  source: "git",
  source_uri: "git://x/y",
  title: "y",
  classification: "internal",
  freshness_state: "fresh",
  updated_at: "2026-06-11T12:00:00Z",
  tombstoned_at: null,
  body: "hello world",
  content_hash: "deadbeef" + "1234".repeat(8),
  metadata: { path: "y" },
  source_revision: "abc",
  parent_entity_id: null,
  created_at: "2026-06-11T12:00:00Z",
  ingested_at: "2026-06-11T12:00:00Z",
  last_verified_at: "2026-06-11T12:00:00Z",
  lineage: { parent: null, children: [] },
  audit_appearances: [],
} as unknown as Entity;

const fetchMock = vi.fn<typeof fetch>();
const confirmSpy = vi.fn(() => true);

beforeEach(() => {
  fetchMock.mockReset();
  refresh.mockReset();
  toast.success.mockReset();
  toast.error.mockReset();
  confirmSpy.mockClear();
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("confirm", confirmSpy);
});
afterEach(() => vi.unstubAllGlobals());

function tombstone() {
  render(<EntityDetailView entity={entity} />);
  fireEvent.click(screen.getByRole("button", { name: "Tombstone" }));
  const dialog = screen.getByRole("alertdialog", { name: "Tombstone this entity?" });
  expect(within(dialog).queryByLabelText("Reason (recorded in the audit log)")).toBeNull();
  fireEvent.click(within(dialog).getByRole("button", { name: "Tombstone" }));
}

describe("EntityDetailView", () => {
  it("Tombstone opens the shared dialog, not the browser's confirm()", () => {
    render(<EntityDetailView entity={entity} />);
    fireEvent.click(screen.getByRole("button", { name: "Tombstone" }));
    expect(screen.getByRole("alertdialog", { name: "Tombstone this entity?" })).toBeInTheDocument();
    expect(confirmSpy).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("confirming sends DELETE, toasts and refreshes", async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ entity_id: "e1" }), { status: 200 }));
    tombstone();
    await waitFor(() => expect(refresh).toHaveBeenCalled());
    expect(fetchMock).toHaveBeenCalledWith("/api/proxy/entities/e1", { method: "DELETE" });
    expect(toast.success).toHaveBeenCalledWith("Entity tombstoned");
  });

  it("a 503 policy_unavailable shows the policy-outage message inline and in a toast", async () => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ detail: { code: "policy_unavailable", message: "ConnectError: opa:8181" } }), {
        status: 503,
      }),
    );
    tombstone();
    expect(await screen.findByText(/policy service is unavailable/)).toBeInTheDocument();
    expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/policy service is unavailable/));
    expect(document.body.textContent).not.toContain("opa:8181");
    expect(refresh).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Tombstone" })).toBeEnabled();
  });

  it("a 403 keeps the inline permission-denied alert", async () => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ error: "permission_denied", action: "tombstone this entity" }), { status: 403 }),
    );
    tombstone();
    expect(
      await screen.findByRole("alert"),
    ).toHaveTextContent("You don't have permission to tombstone this entity.");
    expect(refresh).not.toHaveBeenCalled();
  });
});
