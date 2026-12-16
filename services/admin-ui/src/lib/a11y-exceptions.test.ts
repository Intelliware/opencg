// What the accessibility exceptions may hold (design D10, the "Shell and help
// have no exceptions" scenario). The gates themselves run in Playwright; this
// keeps the list honest without a browser.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import {
  PAGE_BODY,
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
  if (["/entities", "/queries", "/ingestion"].some((page) => route.startsWith(page))) {
    return "redesign-admin-data-pages";
  }
  return null;
}

/**
 * The shell as AppShell renders it, with a page header and a page body. A
 * route entry's selector may match only inside the body: the gate enforces
 * the same boundary (PAGE_BODY) on the live page.
 */
const SHELL = `
  <a href="#main">Skip to content</a>
  <aside>
    <div><img alt="" /><span>openCG</span><button aria-label="Collapse sidebar"></button></div>
    <button>Search or jump to…</button>
    <nav aria-label="Main"><p>Explore</p><a href="/entities" aria-current="page"><span>Entities</span></a></nav>
    <button aria-label="Signed in as alice"><span class="avatar">a</span></button>
  </aside>
  <div class="sticky"><button aria-label="Open navigation"></button><span>openCG</span></div>
  <main id="main">
    <div role="status" class="mb-4"><strong>Unauthenticated mode</strong><button>Why?</button><a href="/help">Help</a></div>
    <header class="mb-6">
      <nav aria-label="Breadcrumb"><ol><li><a href="/entities">Entities</a></li><li><span aria-current="page">t</span></li></ol></nav>
      <div><h1 title="t">t</h1><p>description</p></div>
      <div><span class="badge">ok</span><button>Action</button></div>
    </header>
    <div class="body">
      <form><input aria-label="Source" /><select aria-label="Freshness"></select><button>Apply</button></form>
      <section><header><h2>Body</h2><button>Show full body</button></header><pre>text</pre></section>
      <div class="grid"><a href="/entities/1">row</a><span>git</span></div>
      <ul><li><a href="/queries/1">query</a></li></ul>
    </div>
  </main>
  <div role="dialog"><button>Close</button></div>
`;

/** Elements outside the page body that the selector matches. */
function shellMatches(selector: string): string[] {
  document.body.innerHTML = SHELL;
  return [...document.querySelectorAll(selector)]
    .filter((element) => !element.closest(PAGE_BODY.inside) || element.closest(PAGE_BODY.notInside))
    .map((element) => element.outerHTML.slice(0, 60));
}

function routeProblems(entry: RouteException): string[] {
  const problems: string[] = [];
  if (!GATE_ROUTES.some((route) => route.key === entry.route)) problems.push("not a gate route");
  const owner = ownerOf(entry.route);
  if (owner === null) problems.push("no follow-up redesigns this route");
  else if (owner !== entry.roadmapItem) problems.push(`owned by ${owner}`);
  if (!/^main\s/.test(entry.target)) problems.push("target outside main");
  // A selector list is several targets; each would need its own entry.
  if (entry.target.includes(",")) problems.push("a selector list");
  try {
    if (shellMatches(entry.target).length) problems.push("target can match the shell, banner or page header");
  } catch {
    problems.push("not a valid selector");
  }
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
    expect(routeProblems(route({ target: "main section header button" }))).toEqual([]);
    expect(routeProblems(route({ route: "/help", target: "main pre" }))).toContain("no follow-up redesigns this route");
    expect(routeProblems(route({ route: "/graph?tab=candidates", target: "main ul" }))).toContain(
      "no follow-up redesigns this route",
    );
    expect(routeProblems(route({ target: "aside nav a" }))).toContain("target outside main");
    const SHELL_HIT = "target can match the shell, banner or page header";
    // Broad selectors that start with "main " but reach the header or banner.
    for (const target of ["main a", "main h1", "main button", "main div", "main *", 'main [role="status"] a', "main > header span"]) {
      expect(routeProblems(route({ target })), target).toContain(SHELL_HIT);
    }
    expect(routeProblems(route({ target: "main .grid a, aside a" }))).toEqual(
      expect.arrayContaining(["a selector list", SHELL_HIT]),
    );
    expect(routeProblems(route({ target: "main a[" }))).toContain("not a valid selector");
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
    // The target too: "ol" or "*" would hide every list finding in the story.
    expect(
      STORY_EXCEPTIONS.map((entry) => [entry.story, entry.component, entry.rule, entry.target, entry.roadmapItem]),
    ).toEqual([
      ["admin-breakdowncard--default", "BreakdownCard", "list", "ol.tremor-Legend-root", "redesign-admin-overview"],
      ["admin-breakdowncard--default", "BreakdownCard", "listitem", ".tremor-Legend-root li", "redesign-admin-overview"],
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
