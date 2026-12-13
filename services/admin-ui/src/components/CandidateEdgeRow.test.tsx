import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CandidateEdgeRow } from "./CandidateEdgeRow";

const { refresh, toast } = vi.hoisted(() => ({
  refresh: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn() },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));
vi.mock("sonner", () => ({ toast }));

const edge = { edge_id: "e1", tenant: "default", type: "depends_on", from_concept_id: "c1", to_concept_id: "c2", state: "candidate" as const, confidence: 0.7, created_at: "2026-06-12T00:00:00Z", updated_at: "2026-06-12T00:00:00Z" };
const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  fetchMock.mockReset();
  refresh.mockReset();
  toast.success.mockReset();
  toast.error.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

describe("CandidateEdgeRow", () => {
  it("renders relation and review actions", () => {
    render(<CandidateEdgeRow edge={edge} />);
    expect(screen.getByText("depends_on")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Promote" })).toBeInTheDocument();
  });

  it("a successful promote toasts and refreshes", async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ edge_id: "e1" }), { status: 200 }));
    render(<CandidateEdgeRow edge={edge} />);
    fireEvent.click(screen.getByRole("button", { name: "Promote" }));
    await waitFor(() => expect(refresh).toHaveBeenCalled());
    expect(toast.success).toHaveBeenCalledWith("Relationship promoted");
    expect(fetchMock).toHaveBeenCalledWith("/api/proxy/graph/edges/e1/promote", expect.objectContaining({ method: "POST" }));
  });

  it("a failed promote shows the error, keeps the row and doesn't refresh", async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ detail: "edge not found" }), { status: 404 }));
    render(<CandidateEdgeRow edge={edge} />);
    fireEvent.click(screen.getByRole("button", { name: "Promote" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("edge not found"));
    expect(refresh).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Promote" })).toBeEnabled();
  });

  it("Delete asks first; Cancel sends nothing", () => {
    render(<CandidateEdgeRow edge={edge} />);
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(screen.getByRole("alertdialog", { name: "Delete this relationship?" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("confirming Delete sends the typed reason, toasts and refreshes", async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({}), { status: 200 }));
    render(<CandidateEdgeRow edge={edge} />);
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.change(screen.getByLabelText("Reason (recorded in the audit log)"), { target: { value: "duplicate" } });
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(refresh).toHaveBeenCalled());
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/proxy/graph/edges/e1");
    expect(init).toMatchObject({ method: "DELETE", body: JSON.stringify({ reason: "duplicate" }) });
    expect(toast.success).toHaveBeenCalledWith("Relationship deleted");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  });

  it("a failed Delete closes the dialog, reports the error and doesn't refresh", async () => {
    fetchMock.mockResolvedValue(new Response("<html>oops</html>", { status: 500 }));
    render(<CandidateEdgeRow edge={edge} />);
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Couldn't tombstone this relationship (HTTP 500)."));
    expect(refresh).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  });
});
