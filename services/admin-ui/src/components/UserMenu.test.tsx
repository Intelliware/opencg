import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { LOCAL_MODE_LABEL, UserMenu } from "./UserMenu";
import { SIGNOUT_FORM_ID } from "@/lib/shell";
import { TooltipProvider } from "@/components/ui/tooltip";

const setTheme = vi.fn();
vi.mock("next-themes", () => ({ useTheme: () => ({ theme: "system", setTheme }) }));

const alice = { principal: "alice", roles: ["admin", "reader"] };

/** Closed: the trigger's name is what the page shows before anyone opens it. */
function show(props: Parameters<typeof UserMenu>[0] = {}) {
  return render(
    <TooltipProvider>
      <UserMenu {...props} />
    </TooltipProvider>,
  );
}

const showOpen = (props: Parameters<typeof UserMenu>[0] = {}) => show({ ...props, defaultOpen: true });

/** Radix menu items answer to the keyboard; jsdom has no PointerEvent. */
function choose(name: string) {
  const item = screen.getByRole("menuitem", { name });
  item.focus();
  fireEvent.keyDown(item, { key: "Enter" });
}

describe("UserMenu in oidc mode", () => {
  it("names the trigger for the signed-in principal", () => {
    show({ user: alice });
    expect(screen.getByRole("button", { name: "Signed in as alice" })).toBeInTheDocument();
  });

  it("shows the principal, the roles and every item the spec lists", () => {
    showOpen({ user: alice });
    const menu = screen.getByRole("menu");
    expect(menu).toHaveTextContent("alice");
    expect(menu).toHaveTextContent("admin, reader");
    expect(screen.getAllByRole("menuitemradio").map((item) => item.textContent)).toEqual([
      "Light",
      "Dark",
      "System",
    ]);
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent?.trim())).toEqual([
      "Keyboard shortcuts?",
      "Help and status",
      "Sign out",
    ]);
  });

  it("links Help and status at /help", () => {
    showOpen({ user: alice });
    expect(screen.getByRole("menuitem", { name: "Help and status" })).toHaveAttribute("href", "/help");
  });

  it("submits the shell's sign-out form rather than fetching the route", () => {
    const form = document.createElement("form");
    form.id = SIGNOUT_FORM_ID;
    form.method = "post";
    form.action = "/api/auth/signout";
    const requestSubmit = vi.fn();
    form.requestSubmit = requestSubmit;
    document.body.append(form);

    showOpen({ user: alice });
    choose("Sign out");

    expect(requestSubmit).toHaveBeenCalledOnce();
    expect(form.getAttribute("action")).toBe("/api/auth/signout");
    expect(form.getAttribute("method")).toBe("post");
    form.remove();
  });

  it("opens the shortcuts dialog", () => {
    const onOpenShortcuts = vi.fn();
    showOpen({ user: alice, onOpenShortcuts });
    choose("Keyboard shortcuts ?");
    expect(onOpenShortcuts).toHaveBeenCalledOnce();
  });
});

describe("UserMenu in none mode", () => {
  it("says so on the trigger", () => {
    show();
    expect(screen.getByRole("button", { name: LOCAL_MODE_LABEL })).toBeInTheDocument();
  });

  it("says so in the menu, and offers no sign-out", () => {
    showOpen();
    expect(screen.getByRole("menu")).toHaveTextContent(LOCAL_MODE_LABEL);
    expect(screen.queryByRole("menuitem", { name: "Sign out" })).toBeNull();
  });

  it("still offers the theme, shortcuts and help", () => {
    showOpen();
    expect(screen.getAllByRole("menuitemradio")).toHaveLength(3);
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent?.trim())).toEqual([
      "Keyboard shortcuts?",
      "Help and status",
    ]);
  });
});

describe("UserMenu in the rail", () => {
  it("keeps its accessible name when the badge is just an avatar", () => {
    const { container } = show({ user: alice, compact: true });
    const trigger = screen.getByRole("button", { name: "Signed in as alice" });
    expect(trigger).toBeInTheDocument();
    expect(container.textContent).not.toContain("admin, reader");
  });
});

describe("UserMenu and the rest of the page", () => {
  it("names its trigger with nothing but the label, so the name contains all of its text (WCAG 2.5.3)", () => {
    show({ user: alice });
    const trigger = screen.getByRole("button", { name: "Signed in as alice" });
    expect(trigger.textContent).toBe("");
    // The badge is still shown, beside the trigger.
    expect(trigger.parentElement).toHaveTextContent("aliceadmin, reader");
  });

  it("leaves the page in the accessibility tree while open, since the menu is not modal", () => {
    const { container } = showOpen({ user: alice });
    expect(container.closest("[aria-hidden=true]")).toBeNull();
    expect(container.querySelector("[aria-hidden=true] button")).toBeNull();
  });
});
