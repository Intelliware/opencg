import { afterEach, describe, expect, it, vi } from "vitest";

import { COMMANDS, type CommandContext, commandsFor, handoffCommands } from "./commands";
import { GO_TARGETS, NAV_ITEMS, RUN_NOW_INPUT_ID } from "./nav";
import { SHORTCUTS } from "./shortcuts";

/**
 * Every action the spec's "Every primary action is in the command palette"
 * requirement lists, by the command that provides it. The hand-offs are made
 * from the typed text, so they are checked against `handoffCommands`.
 */
const REQUIRED_ACTIONS: Record<string, string> = {
  "browse concepts": "browse-concepts",
  "review candidate relationships": "review-candidates",
  "manage relationship types": "manage-vocabulary",
  "start a git ingestion run": "start-ingestion",
  "switch theme to light": "theme-light",
  "switch theme to dark": "theme-dark",
  "switch theme to system": "theme-system",
  "collapse or expand the sidebar": "sidebar",
  "show keyboard shortcuts": "shortcuts",
  "sign out in oidc mode": "sign-out",
};
const REQUIRED_HANDOFFS: Record<string, string> = {
  "search vectors for the typed text": "search-vectors",
  "find a concept by the typed text": "find-concept",
};

function context(overrides: Partial<CommandContext> = {}): CommandContext {
  return {
    pathname: "/",
    push: vi.fn(),
    setTheme: vi.fn(),
    toggleSidebar: vi.fn(),
    openShortcuts: vi.fn(),
    signOut: vi.fn(),
    ...overrides,
  };
}

const command = (id: string) => {
  const found = COMMANDS.find((c) => c.id === id);
  if (!found) throw new Error(`no command ${id}`);
  return found;
};

afterEach(() => {
  document.body.innerHTML = "";
  window.history.replaceState(null, "", "/");
});

describe("the command registry", () => {
  it("goes to every sidebar page", () => {
    for (const item of NAV_ITEMS) {
      expect(COMMANDS.find((c) => c.href === item.href)?.title, item.label).toBe(`Go to ${item.label}`);
    }
  });

  it("goes to Help and status", () => {
    expect(COMMANDS.find((c) => c.href === "/help")?.title).toBe("Go to Help and status");
  });

  it.each(Object.entries(REQUIRED_ACTIONS))("has a command to %s", (action, id) => {
    expect(COMMANDS.some((c) => c.id === id), `no command for "${action}"`).toBe(true);
  });

  it.each(Object.entries(REQUIRED_HANDOFFS))("hands off the typed text to %s", (action, id) => {
    expect(handoffCommands("x").some((c) => c.id === id), `no command for "${action}"`).toBe(true);
  });

  it("gives every command its own id", () => {
    const ids = [...COMMANDS, ...handoffCommands("x")].map((c) => c.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("shows the same keys for a command as the shortcut map does", () => {
    for (const item of GO_TARGETS) {
      expect(COMMANDS.find((c) => c.href === item.href)?.shortcut).toBe(`g ${item.goKey}`);
    }
    const mapped = new Set(SHORTCUTS.map((s) => s.keys));
    for (const c of COMMANDS.filter((c) => c.shortcut)) expect(mapped.has(c.shortcut!), c.id).toBe(true);
  });

  it("either navigates or runs, never neither", () => {
    for (const c of COMMANDS) expect(Boolean(c.href) !== Boolean(c.run), c.id).toBe(true);
  });
});

describe("filtering by auth mode", () => {
  it("offers no Sign out in none mode", () => {
    expect(commandsFor(false).some((c) => c.id === "sign-out")).toBe(false);
  });

  it("offers Sign out to a signed-in user, which submits the shell's form", () => {
    const signOut = commandsFor(true).find((c) => c.id === "sign-out");
    const ctx = context();
    signOut?.run?.(ctx);
    expect(ctx.signOut).toHaveBeenCalledOnce();
  });

  it("keeps everything else in both modes", () => {
    expect(commandsFor(false)).toHaveLength(COMMANDS.length - 1);
  });
});

describe("hand-off commands", () => {
  it("are only offered once something is typed", () => {
    expect(handoffCommands("")).toEqual([]);
    expect(handoffCommands("   ")).toEqual([]);
  });

  it("carry the typed text, encoded, to the vector page", () => {
    const [search] = handoffCommands("fee schedule");
    expect(search.title).toBe("Search vectors for “fee schedule”");
    expect(search.href).toBe("/vectors?q=fee%20schedule");
  });

  it("carry it to the Concepts tab's search", () => {
    const find = handoffCommands(" catalogue ").find((c) => c.id === "find-concept");
    expect(find?.href).toBe("/graph?tab=concepts&search=catalogue");
  });

  it("encode text that would otherwise break the query string", () => {
    expect(handoffCommands("a&b=c #1")[0].href).toBe("/vectors?q=a%26b%3Dc%20%231");
  });
});

describe("the graph commands", () => {
  it.each([
    ["browse-concepts", "Browse concepts", "/graph?tab=concepts"],
    ["review-candidates", "Review candidate relationships", "/graph?tab=candidates"],
    ["manage-vocabulary", "Manage relationship types", "/graph?tab=vocabulary"],
  ])("%s opens its graph tab", (id, title, href) => {
    expect(command(id).title).toBe(title);
    expect(command(id).href).toBe(href);
  });
});

describe("Start a git ingestion run", () => {
  it("goes to the Run-now form from another page", () => {
    const ctx = context({ pathname: "/queries" });
    command("start-ingestion").run?.(ctx);
    expect(ctx.push).toHaveBeenCalledWith("/ingestion#run-now");
  });

  it("focuses the field directly when already on /ingestion", () => {
    const input = document.createElement("input");
    input.id = RUN_NOW_INPUT_ID;
    document.body.append(input);
    const ctx = context({ pathname: "/ingestion" });
    command("start-ingestion").run?.(ctx);
    expect(document.activeElement).toBe(input);
    expect(window.location.hash).toBe("#run-now");
    expect(ctx.push).not.toHaveBeenCalled();
  });
});

describe("the theme commands", () => {
  it.each([
    ["theme-light", "light"],
    ["theme-dark", "dark"],
    ["theme-system", "system"],
  ])("%s sets the theme to %s", (id, theme) => {
    const ctx = context();
    command(id).run?.(ctx);
    expect(ctx.setTheme).toHaveBeenCalledWith(theme);
  });
});
