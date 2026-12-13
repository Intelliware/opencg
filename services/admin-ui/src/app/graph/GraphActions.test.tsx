import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ConceptActions, VocabCreateForm } from "./GraphActions";

const { router, toast } = vi.hoisted(() => ({
  router: { refresh: vi.fn(), push: vi.fn() },
  toast: { success: vi.fn(), error: vi.fn() },
}));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("sonner", () => ({ toast }));

const fetchMock = vi.fn<typeof fetch>();
const ok = () => new Response(JSON.stringify({}), { status: 200 });
const policyDown = () =>
  new Response(JSON.stringify({ detail: { code: "policy_unavailable", message: "ConnectError: opa:8181" } }), {
    status: 503,
  });

beforeEach(() => {
  fetchMock.mockReset();
  router.refresh.mockReset();
  router.push.mockReset();
  toast.success.mockReset();
  toast.error.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

function confirmButton(name: string) {
  return within(screen.getByRole("alertdialog")).getByRole("button", { name });
}

describe("ConceptActions", () => {
  it("a successful promote toasts and refreshes", async () => {
    fetchMock.mockResolvedValue(ok());
    render(<ConceptActions conceptId="c1" />);
    fireEvent.click(screen.getByRole("button", { name: "Promote" }));
    await waitFor(() => expect(router.refresh).toHaveBeenCalled());
    expect(toast.success).toHaveBeenCalledWith("Concept promoted");
  });

  it("a failed demote shows the policy-outage message and doesn't refresh", async () => {
    fetchMock.mockResolvedValue(policyDown());
    render(<ConceptActions conceptId="c1" />);
    fireEvent.click(screen.getByRole("button", { name: "Demote" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(toast.error.mock.calls[0][0]).toMatch(/policy service is unavailable/);
    expect(toast.error.mock.calls[0][0]).not.toContain("opa:8181");
    expect(router.refresh).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Demote" })).toBeEnabled();
  });

  it("merge keeps its prompt and goes through the helper", async () => {
    vi.spyOn(window, "prompt").mockReturnValue("c2, c3");
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ detail: "concept not found" }), { status: 404 }));
    render(<ConceptActions conceptId="c1" />);
    fireEvent.click(screen.getByRole("button", { name: "Merge into…" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("concept not found"));
    expect(JSON.parse(fetchMock.mock.calls[0][1]!.body as string)).toEqual({
      into_id: "c1",
      from_ids: ["c2", "c3"],
      reason: "admin merge",
    });
    expect(router.refresh).not.toHaveBeenCalled();
  });

  it("Tombstone asks first; Esc sends nothing", () => {
    render(<ConceptActions conceptId="c1" />);
    fireEvent.click(screen.getByRole("button", { name: "Tombstone" }));
    fireEvent.keyDown(screen.getByRole("alertdialog", { name: "Tombstone this concept?" }), { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("confirming with an empty reason sends the default and goes to /graph", async () => {
    fetchMock.mockResolvedValue(ok());
    render(<ConceptActions conceptId="c1" />);
    fireEvent.click(screen.getByRole("button", { name: "Tombstone" }));
    fireEvent.click(confirmButton("Tombstone"));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/graph"));
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/proxy/graph/concepts/c1");
    expect(init).toMatchObject({ method: "DELETE", body: JSON.stringify({ reason: "admin review" }) });
    expect(toast.success).toHaveBeenCalledWith("Concept tombstoned");
  });

  it("a failed tombstone stays on the page", async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ detail: "invalid concept state" }), { status: 400 }));
    render(<ConceptActions conceptId="c1" />);
    fireEvent.click(screen.getByRole("button", { name: "Tombstone" }));
    fireEvent.click(confirmButton("Tombstone"));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("invalid concept state"));
    expect(router.push).not.toHaveBeenCalled();
    expect(router.refresh).not.toHaveBeenCalled();
  });
});

describe("VocabCreateForm", () => {
  function fill() {
    render(<VocabCreateForm />);
    fireEvent.change(screen.getByLabelText("Relationship name"), { target: { value: "depends_on" } });
    fireEvent.change(screen.getByLabelText("Relationship description"), { target: { value: "A needs B" } });
    fireEvent.click(screen.getByRole("button", { name: "Add type" }));
  }

  it("a successful create toasts, clears the inputs and refreshes", async () => {
    fetchMock.mockResolvedValue(ok());
    fill();
    await waitFor(() => expect(router.refresh).toHaveBeenCalled());
    expect(toast.success).toHaveBeenCalledWith("Relationship type added");
    expect(screen.getByLabelText("Relationship name")).toHaveValue("");
  });

  it("a failed create keeps the inputs and doesn't refresh", async () => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ detail: { code: "invalid_arguments", message: "name already exists" } }), {
        status: 422,
      }),
    );
    fill();
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("name already exists"));
    expect(router.refresh).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Relationship name")).toHaveValue("depends_on");
    expect(screen.getByLabelText("Relationship description")).toHaveValue("A needs B");
  });
});
