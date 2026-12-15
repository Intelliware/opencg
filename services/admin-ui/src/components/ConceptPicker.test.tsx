import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

import { ConceptPicker } from "./ConceptPicker";

const fetchMock = vi.fn<typeof fetch>();
const T = "2026-12-01T00:00:00Z";

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  fetchMock.mockReset();
  fetchMock.mockImplementation(async (input) =>
    String(input).startsWith("/api/proxy/graph/concepts?search=")
      ? Response.json({
          items: [
            { concept_id: "gl", tenant: "t", name: "General ledger", state: "candidate", aliases: [], updated_at: T },
            { concept_id: "ledger", tenant: "t", name: "Ledger", state: "confirmed", aliases: [], updated_at: T },
          ],
        })
      : Response.json({}),
  );
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("ConceptPicker", () => {
  it("picks concepts by name and merges them into this one", async () => {
    const onMerged = vi.fn();
    const onOpenChange = vi.fn();
    render(<ConceptPicker open onOpenChange={onOpenChange} into={{ id: "ledger", name: "Ledger" }} onMerged={onMerged} />);
    expect(screen.getByRole("button", { name: "Merge" })).toBeDisabled();

    fireEvent.change(screen.getByRole("textbox", { name: "Find a concept to merge" }), { target: { value: "ledg" } });
    await act(() => vi.advanceTimersByTimeAsync(300));
    fireEvent.click(await screen.findByRole("button", { name: /General ledger/ }));
    // This concept itself can't be picked.
    fireEvent.change(screen.getByRole("textbox", { name: "Find a concept to merge" }), { target: { value: "ledg" } });
    await act(() => vi.advanceTimersByTimeAsync(300));
    fireEvent.click(await screen.findByRole("button", { name: /^Ledger/ }));

    fireEvent.click(screen.getByRole("button", { name: "Merge 1 concept into Ledger" }));
    await waitFor(() => expect(onMerged).toHaveBeenCalled());
    const [url, init] = fetchMock.mock.calls.at(-1)!;
    expect(url).toBe("/api/proxy/graph/concepts/merge");
    expect(JSON.parse(String(init?.body))).toEqual({ into_id: "ledger", from_ids: ["gl"], reason: "admin merge" });
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("removes a picked concept", () => {
    render(
      <ConceptPicker
        open
        onOpenChange={() => {}}
        into={{ id: "ledger", name: "Ledger" }}
        onMerged={() => {}}
        initialPicked={[{ id: "gl", name: "General ledger" }]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Remove General ledger" }));
    expect(screen.getByRole("button", { name: "Merge" })).toBeDisabled();
  });
});
