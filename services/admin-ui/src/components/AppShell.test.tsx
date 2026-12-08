import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const push = vi.fn();
vi.mock("next/navigation", () => ({ usePathname: () => "/", useRouter: () => ({ push }) }));
vi.mock("next-themes", () => ({ useTheme: () => ({ theme: "system", setTheme: vi.fn() }) }));

import { AppShell, type AppShellProps } from "./AppShell";
import { MAIN_ID, SIDEBAR_COOKIE, SIDEBAR_RAIL, SIDEBAR_WIDTH, SIGNOUT_FORM_ID } from "@/lib/shell";

const alice = { principal: "alice", roles: ["admin"] };

function show(props: Partial<AppShellProps> = {}) {
  return render(
    <AppShell {...props}>
      <h1>Overview</h1>
    </AppShell>,
  );
}

const main = () => document.getElementById(MAIN_ID) as HTMLElement;
const offset = () => main().style.getPropertyValue("--shell-offset");

let desktop = true;
beforeEach(() => {
  push.mockClear();
  desktop = true;
  window.matchMedia = ((query: string) => ({ matches: desktop, media: query })) as typeof window.matchMedia;
});

afterEach(async () => {
  cleanup();
  // Radix hands focus back in a timeout after an overlay unmounts. Let it land
  // here, not in the next test, where it would close a non-modal menu.
  await new Promise((resolve) => setTimeout(resolve, 0));
  document.cookie = `${SIDEBAR_COOKIE}=; path=/; max-age=0`;
  window.localStorage.clear();
});

const key = (init: KeyboardEventInit) => act(async () => void fireEvent.keyDown(document.body, init));

describe("the content offset", () => {
  it("starts at the width the cookie asked for, so the first paint has no gap", () => {
    show({ initialCollapsed: true });
    expect(offset()).toBe(SIDEBAR_RAIL);
    expect(main().className).toContain("md:ml-[var(--shell-offset)]");
  });

  it("defaults to the full sidebar", () => {
    show();
    expect(offset()).toBe(SIDEBAR_WIDTH);
  });

  it("moves with the sidebar and remembers the choice for the next load", () => {
    show();
    fireEvent.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    expect(offset()).toBe(SIDEBAR_RAIL);
    expect(document.cookie).toContain(`${SIDEBAR_COOKIE}=collapsed`);

    fireEvent.click(screen.getByRole("button", { name: "Expand sidebar" }));
    expect(offset()).toBe(SIDEBAR_WIDTH);
    expect(document.cookie).toContain(`${SIDEBAR_COOKIE}=expanded`);
  });
});

describe("the collapse cookie", () => {
  it("is written once per toggle, even where React checks updaters by calling them twice", () => {
    const writes: string[] = [];
    const descriptor = Object.getOwnPropertyDescriptor(Document.prototype, "cookie")!;
    vi.spyOn(Document.prototype, "cookie", "set").mockImplementation(function (this: Document, value: string) {
      if (value.startsWith(SIDEBAR_COOKIE)) writes.push(value);
      descriptor.set!.call(this, value);
    });
    render(
      <StrictMode>
        <AppShell>
          <h1>Overview</h1>
        </AppShell>
      </StrictMode>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    expect(writes).toHaveLength(1);
    expect(writes[0]).toContain(`${SIDEBAR_COOKIE}=collapsed`);
    vi.restoreAllMocks();
  });
});

describe("the skip link", () => {
  it("is the first focusable element and moves focus to the content", () => {
    show();
    const skip = screen.getByRole("link", { name: "Skip to content" });
    const focusable = document.querySelectorAll("a[href], button, [tabindex]");
    expect(focusable[0]).toBe(skip);

    main().scrollIntoView = vi.fn();
    fireEvent.click(skip);
    expect(document.activeElement).toBe(main());
  });
});

describe("the mode banner", () => {
  it("is above the page content in none mode", () => {
    show({ open: true });
    const banner = screen.getByRole("status");
    expect(banner).toHaveTextContent("Unauthenticated mode — local use only.");
    expect(main().contains(banner)).toBe(true);
    expect(banner.compareDocumentPosition(screen.getByRole("heading", { name: "Overview" }))).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
  });

  it("is absent in oidc mode", () => {
    show({ user: alice });
    expect(screen.queryByRole("status")).toBeNull();
  });
});

describe("the sign-out form", () => {
  it("is rendered once, posts to the signout route, and is absent in none mode", () => {
    const { unmount } = show({ user: alice });
    const form = document.getElementById(SIGNOUT_FORM_ID);
    expect(form).toHaveAttribute("action", "/api/auth/signout");
    expect(form).toHaveAttribute("method", "post");
    unmount();

    show({ open: true });
    expect(document.getElementById(SIGNOUT_FORM_ID)).toBeNull();
  });
});

describe("the phone bar", () => {
  it("names the drawer, so it is labelled however the sidebar was left", () => {
    show({ initialCollapsed: true });
    fireEvent.click(screen.getByRole("button", { name: "Open navigation" }));
    expect(screen.getByRole("dialog", { name: "Navigation" })).toBeInTheDocument();
    // No rail below 768 px: the drawer's links keep their labels.
    const drawer = screen.getByRole("dialog", { name: "Navigation" });
    expect(drawer.textContent).toContain("Overview");
  });
});

describe("the keyboard", () => {
  it("opens the palette from the sidebar's search control", async () => {
    show();
    await act(async () => fireEvent.click(screen.getAllByRole("button", { name: "Search or jump to…" })[0]));
    expect(screen.getByRole("dialog", { name: "Command palette" })).toBeInTheDocument();
  });

  it("opens and closes the palette with Ctrl+K", async () => {
    show();
    await key({ key: "k", ctrlKey: true });
    expect(screen.getByRole("dialog", { name: "Command palette" })).toBeInTheDocument();
    await act(async () => void fireEvent.keyDown(screen.getByRole("combobox"), { key: "k", metaKey: true }));
    expect(screen.queryByRole("dialog", { name: "Command palette" })).toBeNull();
  });

  it("opens the shortcuts dialog with ?", async () => {
    show();
    await key({ key: "?" });
    expect(screen.getByRole("dialog", { name: "Keyboard shortcuts" })).toBeInTheDocument();
  });

  it("opens the shortcuts dialog from the user menu", async () => {
    show({ user: alice });
    const trigger = screen.getByRole("button", { name: "Signed in as alice" });
    trigger.focus();
    await act(async () => void fireEvent.keyDown(trigger, { key: "Enter" }));
    const item = screen.getByRole("menuitem", { name: /Keyboard shortcuts/ });
    item.focus();
    await act(async () => void fireEvent.keyDown(item, { key: "Enter" }));
    await waitFor(() => expect(screen.getByRole("dialog", { name: "Keyboard shortcuts" })).toBeInTheDocument());
  });

  it("returns focus to the original control when the palette replaces the shortcuts dialog", async () => {
    show();
    const control = screen.getAllByRole("button", { name: "Search or jump to…" })[0];
    control.focus();
    await key({ key: "?" });
    expect(screen.getByRole("dialog", { name: "Keyboard shortcuts" })).toBeInTheDocument();

    await act(async () => void fireEvent.keyDown(document.activeElement!, { key: "k", ctrlKey: true }));
    const palette = screen.getByRole("dialog", { name: "Command palette" });
    expect(screen.queryByRole("dialog", { name: "Keyboard shortcuts" })).toBeNull();
    // The shortcuts dialog closing must not pull focus out of the palette.
    await waitFor(() => expect(palette.contains(document.activeElement)).toBe(true));

    await act(async () => void fireEvent.keyDown(document.activeElement!, { key: "Escape" }));
    await waitFor(() => expect(document.activeElement).toBe(control));
  });

  it("returns focus to the drawer's menu button when the palette opens from the drawer", async () => {
    desktop = false;
    show();
    const menuButton = screen.getByRole("button", { name: "Open navigation" });
    await act(async () => fireEvent.click(menuButton));
    const drawer = screen.getByRole("dialog", { name: "Navigation" });
    await act(async () => fireEvent.click(within(drawer).getByRole("button", { name: "Search or jump to…" })));
    expect(screen.queryByRole("dialog", { name: "Navigation" })).toBeNull();

    await waitFor(() => expect(screen.getByRole("dialog", { name: "Command palette" }).contains(document.activeElement)).toBe(true));
    await act(async () => void fireEvent.keyDown(document.activeElement!, { key: "Escape" }));
    await waitFor(() => expect(document.activeElement).toBe(menuButton));
  });

  it("goes to a page with a G sequence", async () => {
    show();
    await key({ key: "g" });
    await key({ key: "e" });
    expect(push).toHaveBeenCalledWith("/entities");
  });

  it("collapses the sidebar with [ at desktop width, and remembers it", async () => {
    show();
    await key({ key: "[" });
    expect(offset()).toBe(SIDEBAR_RAIL);
    expect(document.cookie).toContain(`${SIDEBAR_COOKIE}=collapsed`);
  });

  it("leaves [ alone on a phone, where the sidebar is a drawer", async () => {
    desktop = false;
    show();
    const unclaimed = fireEvent.keyDown(document.body, { key: "[" });
    expect(unclaimed).toBe(true);
    expect(offset()).toBe(SIDEBAR_WIDTH);
  });

  it("focuses the page's search field with /, without typing into it", async () => {
    render(
      <AppShell>
        <input aria-label="Vector query" data-page-search defaultValue="fees" />
      </AppShell>,
    );
    const field = screen.getByRole("textbox", { name: "Vector query" });
    field.getClientRects = () => [new DOMRect(0, 0, 10, 10)] as unknown as DOMRectList;
    const unclaimed = fireEvent.keyDown(document.body, { key: "/" });
    expect(document.activeElement).toBe(field);
    expect(unclaimed).toBe(false);
    expect(field).toHaveValue("fees");
  });

  it("leaves / to the browser on a page with no search field", () => {
    show();
    expect(fireEvent.keyDown(document.body, { key: "/" })).toBe(true);
  });
});
