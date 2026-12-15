import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { VocabCreateForm } from "./GraphActions";

const { router, toast } = vi.hoisted(() => ({
  router: { refresh: vi.fn(), push: vi.fn() },
  toast: { success: vi.fn(), error: vi.fn() },
}));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("sonner", () => ({ toast }));

const fetchMock = vi.fn<typeof fetch>();
const ok = () => new Response(JSON.stringify({}), { status: 200 });

beforeEach(() => {
  fetchMock.mockReset();
  router.refresh.mockReset();
  router.push.mockReset();
  toast.success.mockReset();
  toast.error.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => vi.unstubAllGlobals());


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
