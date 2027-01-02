import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ShortcutsDialog, SingleKeyToggle } from "./ShortcutsDialog";
import { SHORTCUTS, SINGLE_KEYS_STORAGE_KEY } from "@/lib/shortcuts";

afterEach(() => {
  window.localStorage.clear();
  vi.restoreAllMocks();
});

describe("ShortcutsDialog", () => {
  it("lists every shortcut in the map", () => {
    render(<ShortcutsDialog open onOpenChange={() => {}} />);
    const dialog = screen.getByRole("dialog", { name: "Keyboard shortcuts" });
    const listed = within(dialog)
      .getAllByRole("term")
      .map((term) => term.textContent);
    expect(listed).toEqual(
      expect.arrayContaining(SHORTCUTS.map((s) => s.description)),
    );
    expect(listed).toHaveLength(SHORTCUTS.length);
  });

  it("lists the candidate review keys under their own heading", () => {
    render(<ShortcutsDialog open onOpenChange={() => {}} />);
    const section = screen.getByRole("heading", { name: "Candidate review" }).closest("section") as HTMLElement;
    const listed = within(section)
      .getAllByRole("term")
      .map((term) => term.textContent);
    expect(listed).toEqual([
      "Next candidate",
      "Previous candidate",
      "Promote the current candidate",
      "Reject the current candidate",
      "Select or clear the current candidate",
      "Select from the last selected candidate to the current one",
    ]);
  });

  it("opens with focus on the dialog, so a stray Space cannot flip the switch", async () => {
    render(<ShortcutsDialog open onOpenChange={() => {}} />);
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("dialog")));
    expect(screen.getByRole("switch")).not.toHaveFocus();
  });

  it("fits the viewport and scrolls inside itself, so Close and the switch stay reachable", () => {
    render(<ShortcutsDialog open onOpenChange={() => {}} />);
    const dialog = screen.getByRole("dialog");
    expect(dialog.className).toContain("max-h-[calc(100dvh-2rem)]");
    expect(dialog.className).toContain("overflow-y-auto");
    expect(within(dialog).getByRole("button", { name: "Close" })).toBeInTheDocument();
  });

  it("shows each shortcut's keys beside it", () => {
    render(<ShortcutsDialog open onOpenChange={() => {}} />);
    const row = screen.getByText("Go to Entities").closest("div");
    expect(row?.querySelectorAll("kbd")).toHaveLength(2);
    expect(row?.textContent).toContain("GE");
  });
});

describe("the single-key switch", () => {
  it("turns single-key shortcuts off, and says so in the list", () => {
    render(<ShortcutsDialog open onOpenChange={() => {}} />);
    const toggle = screen.getByRole("switch", { name: "Single-key shortcuts" });
    expect(toggle).toBeChecked();

    fireEvent.click(toggle);
    expect(toggle).not.toBeChecked();
    expect(window.localStorage.getItem(SINGLE_KEYS_STORAGE_KEY)).toBe("off");
    expect(screen.getByText("Go to Entities").textContent).toContain("(turned off)");
    // The palette chord stays on.
    expect(screen.getByText("Open or close the command palette").textContent).not.toContain("turned off");
    // Dimmed with the tested token, not opacity, which would take the caps below 4.5:1.
    const offKeys = screen.getByText("Go to Entities").closest("div")!.querySelector("dd")!;
    expect(offKeys.className).toContain("[&_kbd]:text-fg-dimmed");
    expect(offKeys.className).not.toMatch(/opacity/);
  });

  it("renders the same on the server whatever was saved, then shows the saved choice after a reload", async () => {
    const onServer = renderToString(<SingleKeyToggle />);
    window.localStorage.setItem(SINGLE_KEYS_STORAGE_KEY, "off");
    // The server never sees the browser's storage: same markup either way.
    expect(renderToString(<SingleKeyToggle />)).toBe(onServer);

    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    const container = document.createElement("div");
    container.innerHTML = onServer;
    document.body.append(container);
    await act(async () => {
      hydrateRoot(container, <SingleKeyToggle />);
    });

    expect(errors).not.toHaveBeenCalled();
    expect(within(container).getByRole("switch")).not.toBeChecked();
    container.remove();
  });
});
