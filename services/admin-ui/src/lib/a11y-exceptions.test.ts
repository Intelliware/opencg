// What the accessibility exceptions may hold (design D10, the "Shell and help
// have no exceptions" scenario). The gates themselves run in Playwright; this
// keeps the list honest without a browser.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import {
  ROUTE_EXCEPTIONS,
  STORY_EXCEPTIONS,
  type RedesignItem,
  type RouteException,
  type StoryException,
} from "../../e2e/a11y-exceptions";
import { GATE_ROUTES } from "../../e2e/routes";

/** The shell, the page frame and the help page: this change's own surfaces. */
const NEVER_LISTED_COMPONENTS = new Set([
  "AppShell",
  "BrandMark",
  "CommandPalette",
  "CopyValue",
  "EmptyState",
  "ErrorState",
  "Foundations",
  "Kbd",
  "ModeBanner",
  "OpenPaletteButton",
  "PageHeader",
  "PageSkeleton",
  "PermissionDenied",
  "ServiceStatus",
  "ShortcutsDialog",
  "Sidebar",
  "ThemeMenu",
  "UserBadge",
  "UserMenu",
]);

function ownerOf(route: string): RedesignItem | null {
  if (route === "/") return "redesign-admin-overview";
  if (route.startsWith("/graph") || route === "/vectors") return "redesign-admin-graph-and-vectors";
  if (["/entities", "/queries", "/ingestion"].some((page) => route.startsWith(page))) {
    return "redesign-admin-data-pages";
  }
  return null;
}

function routeProblems(entry: RouteException): string[] {
  const problems: string[] = [];
  if (!GATE_ROUTES.some((route) => route.key === entry.route)) problems.push("not a gate route");
  const owner = ownerOf(entry.route);
  if (owner === null) problems.push("no follow-up redesigns this route");
  else if (owner !== entry.roadmapItem) problems.push(`owned by ${owner}`);
  // Inside main, never the page header: the shell and header have no exceptions.
  if (!/^main\s/.test(entry.target)) problems.push("target outside main");
  if (/header|\[role="?dialog/.test(entry.target)) problems.push("target in the header or a dialog");
  if (!entry.reason.trim()) problems.push("no reason");
  return problems;
}

function storyProblems(entry: StoryException): string[] {
  const problems: string[] = [];
  if (NEVER_LISTED_COMPONENTS.has(entry.component)) problems.push("a shell or frame component");
  if (!entry.story.startsWith(`admin-${entry.component.toLowerCase()}--`)) problems.push("story of another component");
  if (!entry.reason.trim()) problems.push("no reason");
  return problems;
}

const roadmap = readFileSync(join(process.cwd(), "../../ROADMAP.md"), "utf8");

const route = (overrides: Partial<RouteException>): RouteException => ({
  route: "/entities",
  rule: "target-size",
  target: "main .grid a",
  reason: "Fixed by the data table",
  roadmapItem: "redesign-admin-data-pages",
  ...overrides,
});

const story = (overrides: Partial<StoryException>): StoryException => ({
  story: "admin-statcard--default",
  component: "StatCard",
  rule: "color-contrast",
  target: ".tremor-Card-root",
  reason: "Replaced by the overview cards",
  roadmapItem: "redesign-admin-overview",
  ...overrides,
});

describe("the route exceptions", () => {
  it("each name a page body on a route awaiting its redesign", () => {
    expect(ROUTE_EXCEPTIONS.map((entry) => [entry.route, entry.rule, routeProblems(entry)])).toEqual(
      ROUTE_EXCEPTIONS.map((entry) => [entry.route, entry.rule, []]),
    );
  });

  it("accept a page-body entry and refuse the shell, the header, /help and the wrong owner", () => {
    expect(routeProblems(route({}))).toEqual([]);
    expect(routeProblems(route({ route: "/help", target: "main pre" }))).toContain("no follow-up redesigns this route");
    expect(routeProblems(route({ target: "aside nav a" }))).toContain("target outside main");
    expect(routeProblems(route({ target: "main header h1" }))).toContain("target in the header or a dialog");
    expect(routeProblems(route({ roadmapItem: "redesign-admin-overview" }))).toContain(
      "owned by redesign-admin-data-pages",
    );
    expect(routeProblems(route({ route: "/e2e-fault" }))).toContain("not a gate route");
  });
});

describe("the story exceptions", () => {
  it("each name a component awaiting its redesign", () => {
    expect(STORY_EXCEPTIONS.map((entry) => [entry.story, entry.rule, storyProblems(entry)])).toEqual(
      STORY_EXCEPTIONS.map((entry) => [entry.story, entry.rule, []]),
    );
  });

  it("accept a page-body component and refuse the shell and frame", () => {
    expect(storyProblems(story({}))).toEqual([]);
    expect(storyProblems(story({ story: "admin-sidebar--expanded", component: "Sidebar" }))).toContain(
      "a shell or frame component",
    );
    expect(storyProblems(story({ story: "admin-usermenu--oidc" }))).toContain("story of another component");
  });

  it("are only BreakdownCard's Tremor legend, for the overview rebuild", () => {
    // Widening this list is a decision for the owner, not a quiet edit.
    expect(STORY_EXCEPTIONS.map((entry) => [entry.component, entry.rule, entry.roadmapItem])).toEqual([
      ["BreakdownCard", "list", "redesign-admin-overview"],
      ["BreakdownCard", "listitem", "redesign-admin-overview"],
    ]);
  });
});

describe("every exception", () => {
  it("names a roadmap item that exists", () => {
    const items = new Set([...ROUTE_EXCEPTIONS, ...STORY_EXCEPTIONS].map((entry) => entry.roadmapItem));
    for (const item of items) expect(roadmap).toMatch(new RegExp(`^### ${item}$`, "m"));
  });

  it("is unique", () => {
    const keys = [
      ...ROUTE_EXCEPTIONS.map((entry) => `${entry.route} ${entry.rule} ${entry.target}`),
      ...STORY_EXCEPTIONS.map((entry) => `${entry.story} ${entry.rule} ${entry.target}`),
    ];
    expect(new Set(keys).size).toBe(keys.length);
  });
});
