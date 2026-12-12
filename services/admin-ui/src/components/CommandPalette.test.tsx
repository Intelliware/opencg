import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const push = vi.fn();
let pathname = "/queries";
const setTheme = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => pathname }));
vi.mock("next-themes", () => ({ useTheme: () => ({ setTheme }) }));

import { CommandPalette, paletteSections } from "./CommandPalette";
import { ShortcutsDialog } from "./ShortcutsDialog";
import { handOverFocus } from "@/lib/focus";
import { MAIN_ID } from "@/lib/shell";

beforeEach(() => {
  push.mockClear();
  setTheme.mockClear();
  pathname = "/queries";
});

// Elements a test adds outside React; RTL's own cleanup unmounts the rest.
const extras: Element[] = [];
afterEach(() => {
  extras.splice(0).forEach((element) => element.remove());
  // A test whose onOpenShortcuts opens no dialog leaves the palette's hand-over unclaimed.
  handOverFocus(null);
});

// Radix hands focus back, or over, in a timeout after the dialog unmounts, and
// commands that run on close run there too.
const settled = (assertion: () => void) => waitFor(assertion);

/** A shell in miniature: an opener, the content element, and the palette. */
function Harness({
  signedIn = false,
  onToggleSidebar = () => {},
  onOpenShortcuts = () => {},
}: {
  signedIn?: boolean;
  onToggleSidebar?: () => void;
  onOpenShortcuts?: () => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Search or jump to…
      </button>
      <main id={MAIN_ID} tabIndex={-1} />
      <CommandPalette
        open={open}
        onOpenChange={setOpen}
        signedIn={signedIn}
        onToggleSidebar={onToggleSidebar}
        onOpenShortcuts={onOpenShortcuts}
      />
    </>
  );
}

async function openFromButton() {
  const opener = screen.getByRole("button", { name: "Search or jump to…" });
  opener.focus();
  await act(async () => fireEvent.click(opener));
  return { opener, input: screen.getByRole("combobox") };
}

const activeOption = () => screen.getAllByRole("option").find((o) => o.getAttribute("aria-selected") === "true");

async function type(input: HTMLElement, text: string) {
  await act(async () => fireEvent.change(input, { target: { value: text } }));
}

async function pressEnter(input: HTMLElement) {
  await act(async () => fireEvent.keyDown(input, { key: "Enter" }));
}

describe("CommandPalette", () => {
  it("opens with the search field focused", async () => {
    render(<Harness />);
    const { input } = await openFromButton();
    expect(document.activeElement).toBe(input);
  });

  it("makes Go to Entities the active result for ent, and goes there on Enter", async () => {
    render(<Harness />);
    const { input } = await openFromButton();
    await type(input, "ent");
    expect(activeOption()).toHaveTextContent("Go to Entities");
    // Focus stays in the field, so the ring is the only sign of what Enter runs.
    expect(activeOption()?.className).toContain("data-[selected=true]:ring-ring");

    await pressEnter(input);
    expect(push).toHaveBeenCalledWith("/entities");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("puts focus on the page's content after a command, not back on the opener", async () => {
    render(<Harness />);
    const { input } = await openFromButton();
    await type(input, "entities");
    await pressEnter(input);
    await settled(() => expect(document.activeElement?.id).toBe(MAIN_ID));
  });

  it("returns focus to the opener when closed with Esc", async () => {
    render(<Harness />);
    const { opener, input } = await openFromButton();
    await act(async () => fireEvent.keyDown(input, { key: "Escape" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    await settled(() => expect(document.activeElement).toBe(opener));
    expect(push).not.toHaveBeenCalled();
  });

  it("has a Close button, for touch screens with no Esc key, that returns focus to the opener", async () => {
    render(<Harness />);
    const { opener } = await openFromButton();
    await act(async () => fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Close" })));
    expect(screen.queryByRole("dialog")).toBeNull();
    await settled(() => expect(document.activeElement).toBe(opener));
  });

  it("makes no request to open or filter", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    render(<Harness />);
    const { input } = await openFromButton();
    await type(input, "fee schedule");
    expect(fetchSpy).not.toHaveBeenCalled();
    // Links would be prefetched as soon as they render; the items are not links.
    expect(screen.getByRole("dialog").querySelector("a")).toBeNull();
    fetchSpy.mockRestore();
  });

  it("starts empty every time it opens", async () => {
    render(<Harness />);
    let { input } = await openFromButton();
    await type(input, "graph");
    await act(async () => fireEvent.keyDown(input, { key: "Escape" }));
    ({ input } = await openFromButton());
    expect(input).toHaveValue("");
  });
});

describe("hand-off commands", () => {
  it("search vectors for the typed text", async () => {
    render(<Harness />);
    const { input } = await openFromButton();
    await type(input, "fee schedule");
    // Matches no command, so the hand-offs lead and the first is active.
    expect(activeOption()).toHaveTextContent("Search vectors for “fee schedule”");
    await pressEnter(input);
    expect(push).toHaveBeenCalledWith("/vectors?q=fee%20schedule");
  });

  it("find a concept by the typed text", async () => {
    render(<Harness />);
    const { input } = await openFromButton();
    await type(input, "catalogue");
    await act(async () => fireEvent.click(screen.getByRole("option", { name: "Find concept “catalogue”" })));
    expect(push).toHaveBeenCalledWith("/graph?tab=concepts&search=catalogue");
  });

  it("follow the matching commands rather than displacing them", () => {
    const headings = paletteSections("ent", false).map((s) => s.heading);
    expect(headings[0]).toBe("Navigation");
    expect(headings.at(-1)).toBe("With “ent”");
  });
});

describe("actions", () => {
  it("start a git ingestion run from another page", async () => {
    render(<Harness />);
    const { input } = await openFromButton();
    await type(input, "ingestion run");
    await act(async () => fireEvent.click(screen.getByRole("option", { name: "Start a git ingestion run" })));
    await settled(() => expect(push).toHaveBeenCalledWith("/ingestion#run-now"));
  });

  it("focus the Run-now field when already on /ingestion, after the palette lets go of focus", async () => {
    pathname = "/ingestion";
    render(<Harness />);
    const field = document.createElement("input");
    field.id = "run-now-repo-url";
    document.body.append(field);
    extras.push(field);
    const { input } = await openFromButton();
    await type(input, "ingestion run");
    await act(async () => fireEvent.click(screen.getByRole("option", { name: "Start a git ingestion run" })));
    await settled(() => expect(document.activeElement).toBe(field));
    expect(push).not.toHaveBeenCalled();
  });

  it("switch the theme", async () => {
    render(<Harness />);
    const { input } = await openFromButton();
    await type(input, "dark");
    await act(async () => fireEvent.click(screen.getByRole("option", { name: "Switch to dark theme" })));
    await settled(() => expect(setTheme).toHaveBeenCalledWith("dark"));
  });

  it("collapse the sidebar and open the shortcuts dialog through the shell", async () => {
    const onToggleSidebar = vi.fn();
    const onOpenShortcuts = vi.fn();
    render(<Harness onToggleSidebar={onToggleSidebar} onOpenShortcuts={onOpenShortcuts} />);
    let { input } = await openFromButton();
    await type(input, "sidebar");
    await pressEnter(input);
    await settled(() => expect(onToggleSidebar).toHaveBeenCalledOnce());

    ({ input } = await openFromButton());
    await type(input, "keyboard");
    await pressEnter(input);
    await settled(() => expect(onOpenShortcuts).toHaveBeenCalledOnce());
  });
});

/** The palette and the shortcuts dialog, as the shell wires them. */
function ShellHarness() {
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setPaletteOpen(true)}>
        Search or jump to…
      </button>
      <main id={MAIN_ID} tabIndex={-1} />
      <CommandPalette
        open={paletteOpen}
        onOpenChange={setPaletteOpen}
        signedIn={false}
        onToggleSidebar={() => {}}
        onOpenShortcuts={() => {
          setPaletteOpen(false);
          setShortcutsOpen(true);
        }}
      />
      <ShortcutsDialog open={shortcutsOpen} onOpenChange={setShortcutsOpen} />
    </>
  );
}

describe("opening Keyboard shortcuts from the palette", () => {
  it("hands the palette's opener to the dialog, so Esc returns focus there", async () => {
    render(<ShellHarness />);
    const { opener, input } = await openFromButton();
    await type(input, "keyboard");
    await pressEnter(input);
    const dialog = await screen.findByRole("dialog", { name: "Keyboard shortcuts" });
    await settled(() => expect(document.activeElement).toBe(dialog));
    await act(async () => fireEvent.keyDown(dialog, { key: "Escape" }));
    await settled(() => expect(screen.queryByRole("dialog")).toBeNull());
    await settled(() => expect(document.activeElement).toBe(opener));
  });
});

describe("focus after a command that does not move it", () => {
  it.each([
    ["dark", "Switch to dark theme"],
    ["sidebar", "Collapse or expand sidebar"],
  ])("returns to the opener after %s", async (query, name) => {
    render(<Harness />);
    const { opener, input } = await openFromButton();
    await type(input, query);
    await act(async () => fireEvent.click(screen.getByRole("option", { name })));
    await settled(() => expect(document.activeElement).toBe(opener));
  });
});

describe("the hand-off group", () => {
  it("is the same element from one keystroke to the next, not remounted", async () => {
    render(<Harness />);
    const { input } = await openFromButton();
    await type(input, "fee");
    const group = screen.getByRole("option", { name: "Search vectors for “fee”" }).closest("[cmdk-group]");
    await type(input, "fees");
    expect(screen.getByRole("option", { name: "Search vectors for “fees”" }).closest("[cmdk-group]")).toBe(group);
  });
});

describe("auth modes", () => {
  it("lists no Sign out in none mode", async () => {
    render(<Harness />);
    const { input } = await openFromButton();
    await type(input, "sign out");
    expect(screen.queryByRole("option", { name: "Sign out" })).toBeNull();
  });

  it("signs out by submitting the shell's form in oidc mode", async () => {
    const form = document.createElement("form");
    form.id = "signout-form";
    form.requestSubmit = vi.fn();
    document.body.append(form);
    extras.push(form);
    render(<Harness signedIn />);
    const { input } = await openFromButton();
    await type(input, "sign out");
    await act(async () => fireEvent.click(screen.getByRole("option", { name: "Sign out" })));
    await settled(() => expect(form.requestSubmit).toHaveBeenCalledOnce());
  });
});
