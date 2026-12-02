import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
vi.mock("next-themes", () => ({ useTheme: () => ({ theme: "system", setTheme: vi.fn() }) }));

import { AppShell, MAIN_ID, type AppShellProps } from "./AppShell";
import { SIDEBAR_COOKIE, SIDEBAR_RAIL, SIDEBAR_WIDTH, SIGNOUT_FORM_ID } from "@/lib/shell";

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

afterEach(() => {
  document.cookie = `${SIDEBAR_COOKIE}=; path=/; max-age=0`;
});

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
