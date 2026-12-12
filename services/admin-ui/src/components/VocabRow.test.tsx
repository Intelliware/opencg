import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { VocabRow } from "./VocabRow";

const { refresh, toast } = vi.hoisted(() => ({
  refresh: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn() },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));
vi.mock("sonner", () => ({ toast }));

const item = { name: "depends_on", description: "dependency", directed: true };
const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  fetchMock.mockReset();
  refresh.mockReset();
  toast.success.mockReset();
  toast.error.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

describe("VocabRow", () => {
  it("renders editable description", () => {
    render(<VocabRow item={item} />);
    expect(screen.getByDisplayValue("dependency")).toBeInTheDocument();
  });

  it("a successful save toasts and refreshes", async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({}), { status: 200 }));
    render(<VocabRow item={item} />);
    fireEvent.change(screen.getByLabelText("depends_on description"), { target: { value: "A needs B" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(refresh).toHaveBeenCalled());
    expect(toast.success).toHaveBeenCalledWith("Description saved");
    expect(fetchMock.mock.calls[0][1]).toMatchObject({ method: "PATCH", body: JSON.stringify({ description: "A needs B" }) });
  });

  it("a failed save keeps the typed text and doesn't refresh", async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ detail: "vocabulary entry not found" }), { status: 404 }));
    render(<VocabRow item={item} />);
    fireEvent.change(screen.getByLabelText("depends_on description"), { target: { value: "A needs B" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("vocabulary entry not found"));
    expect(refresh).not.toHaveBeenCalled();
    expect(screen.getByLabelText("depends_on description")).toHaveValue("A needs B");
  });

  it("Deprecate asks first and sends the typed reason", async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({}), { status: 200 }));
    render(<VocabRow item={item} />);
    fireEvent.click(screen.getByRole("button", { name: "Deprecate" }));
    const dialog = screen.getByRole("alertdialog", { name: "Deprecate depends_on?" });
    fireEvent.change(within(dialog).getByLabelText("Reason (recorded in the audit log)"), {
      target: { value: "replaced by requires" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Deprecate" }));
    await waitFor(() => expect(refresh).toHaveBeenCalled());
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/proxy/graph/vocab/depends_on/deprecate");
    expect(init).toMatchObject({ method: "POST", body: JSON.stringify({ reason: "replaced by requires" }) });
    expect(toast.success).toHaveBeenCalledWith("Relationship type deprecated");
  });

  it("cancelling Deprecate sends nothing", () => {
    render(<VocabRow item={item} />);
    fireEvent.click(screen.getByRole("button", { name: "Deprecate" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("a failed Deprecate reports the error and doesn't refresh", async () => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ detail: { code: "policy_unavailable", message: "opa:8181" } }), { status: 503 }),
    );
    render(<VocabRow item={item} />);
    fireEvent.click(screen.getByRole("button", { name: "Deprecate" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Deprecate" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/policy service is unavailable/)));
    expect(refresh).not.toHaveBeenCalled();
  });
});
