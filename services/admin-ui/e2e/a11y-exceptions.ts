/**
 * The accessibility gates' rules and the findings they accept for now.
 *
 * Two gates read this file: `a11y.spec.ts` (every route, in the e2e suite) and
 * `stories-a11y.spec.ts` (every Storybook story). Both fail on a `serious` or
 * `critical` axe finding that isn't listed here, and on a listed entry that no
 * longer occurs, so the lists only shrink.
 *
 * An entry is allowed only for a page body or component that a follow-up
 * redesign replaces, and names that roadmap item. The shell (sidebar, top bar,
 * drawer, user menu, palette, shortcuts dialog, banner), the page header,
 * `/help`, the error and not-found states and their components never get one:
 * `src/lib/a11y-exceptions.test.ts` enforces that.
 */

/** WCAG 2.2 A and AA, as axe tags them. Storybook's a11y panel runs the same set. */
export const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] as const;

/** The follow-up items that redesign the page bodies this change leaves alone. */
export type RedesignItem =
  | "redesign-admin-overview"
  | "redesign-admin-data-pages"
  | "redesign-admin-graph-and-vectors";

export interface RouteException {
  /** A route key from `e2e/routes.ts`, such as `/graph?tab=concepts` or `/entities/[id]`. */
  route: string;
  /** The axe rule ID. */
  rule: string;
  /** A CSS selector the failing element matches. It must sit in `main`, outside the page header. */
  target: string;
  reason: string;
  roadmapItem: RedesignItem;
}

export interface StoryException {
  /** The Storybook story ID, such as `admin-breakdowncard--default`. */
  story: string;
  /** The component under `src/components/` that the story renders. */
  component: string;
  rule: string;
  /** A CSS selector the failing element matches. */
  target: string;
  reason: string;
  roadmapItem: RedesignItem;
}

export const ROUTE_EXCEPTIONS: readonly RouteException[] = [];

const TREMOR_LEGEND =
  "Tremor 3.18's chart legend renders its <ol> around <div>-wrapped <li> items, so the list's " +
  "children aren't list items. No page shows it: the overview's chart turns the legend off. " +
  "The overview rebuild replaces this card and its legend.";

export const STORY_EXCEPTIONS: readonly StoryException[] = [
  {
    story: "admin-breakdowncard--default",
    component: "BreakdownCard",
    rule: "list",
    target: "ol.tremor-Legend-root",
    reason: TREMOR_LEGEND,
    roadmapItem: "redesign-admin-overview",
  },
  {
    story: "admin-breakdowncard--default",
    component: "BreakdownCard",
    rule: "listitem",
    target: ".tremor-Legend-root li",
    reason: TREMOR_LEGEND,
    roadmapItem: "redesign-admin-overview",
  },
];
