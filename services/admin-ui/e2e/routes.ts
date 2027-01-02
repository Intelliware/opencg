// The routes the cross-route gates (a11y, layout, motion) cover. The key names
// a route in reports and in a11y-exceptions.ts; the path is what gets loaded.
import type { BrowserContext, Page } from "@playwright/test";

import { ADMIN_URL } from "./env";
import { watchPage, type PageProblems, type Pipeline, type Run } from "./fixtures";
import { waitForStill, type Theme } from "./settle";

export { THEMES, type Theme } from "./settle";

export interface DetailIds {
  entityId: string;
  auditId: number;
  /** A concept of the run, for the ontology's concept page. */
  conceptId: string;
  /** The run's "Catalogue kind", for the ontology's kind pages. */
  kindId: string;
}

export interface GateRoute {
  key: string;
  path: (ids: DetailIds) => string;
}

/** One of the run's entities, an audit record and a concept of the run's own, for the detail routes. */
export async function detailIds(pipeline: Pipeline, run: Run, purpose: string): Promise<DetailIds> {
  const entityId = (await pipeline.runEntities(run.prefix))[0].entity_id;
  const correlationId = `${run.id}-${purpose}`;
  await pipeline.retrieve(correlationId, "amber-context protocol");
  const audit = await pipeline.auditFor(correlationId);
  const { catalogue } = await pipeline.runConcepts(run.id);
  const kinds = await pipeline.runKinds(run.id);
  return { entityId, auditId: audit.id, conceptId: catalogue.concept_id, kindId: kinds.catalogue.kind_id };
}

const fixed = (path: string): GateRoute => ({ key: path, path: () => path });

/** A phrase every fixture copy's README holds, so the vector page has results to check. */
export const VECTOR_FIXTURE_QUERY = "amber-context protocol";

/** All the routes, each graph tab, the five ontology views, `/help`, and the connect page's longest snippets. */
export const GATE_ROUTES: readonly GateRoute[] = [
  fixed("/"),
  fixed("/graph"),
  fixed("/graph?tab=concepts"),
  { key: "/graph?tab=concepts&concept=[id]", path: ({ conceptId }) => `/graph?tab=concepts&concept=${conceptId}` },
  fixed("/graph?tab=candidates"),
  fixed("/graph?tab=candidates&page=2"),
  fixed("/graph?tab=vocabulary"),
  fixed("/ontology"),
  { key: "/ontology?kind=[id]", path: ({ kindId }) => `/ontology?kind=${kindId}` },
  fixed("/ontology/kinds"),
  { key: "/ontology/kinds/[id]", path: ({ kindId }) => `/ontology/kinds/${kindId}` },
  { key: "/ontology/concepts/[id]", path: ({ conceptId }) => `/ontology/concepts/${conceptId}` },
  fixed("/vectors"),
  { key: "/vectors?q=[fixture query]", path: () => `/vectors?q=${encodeURIComponent(VECTOR_FIXTURE_QUERY)}` },
  fixed("/entities"),
  { key: "/entities/[id]", path: ({ entityId }) => `/entities/${entityId}` },
  fixed("/queries"),
  { key: "/queries/[id]", path: ({ auditId }) => `/queries/${auditId}` },
  fixed("/ingestion"),
  fixed("/chat"),
  fixed("/agent"),
  fixed("/connect"),
  fixed("/connect?client=claude-desktop"),
  fixed("/help"),
];

export const DESKTOP = { width: 1440, height: 900 };
export const PHONE = { width: 360, height: 740 };
export const PHONE_390 = { width: 390, height: 844 };

export interface ThemedPage {
  page: Page;
  /** Console errors, uncaught errors and failed requests, from the first load on. */
  problems: PageProblems;
}

/**
 * A new page in the test's context (so it keeps the signed-in session) with
 * the theme stored the way the theme menu stores it, before any script runs.
 */
export async function themedPage(
  context: BrowserContext,
  theme: Theme,
  viewport = DESKTOP,
): Promise<ThemedPage> {
  const page = await context.newPage();
  const problems = watchPage(page, new URL(ADMIN_URL).origin);
  await page.setViewportSize(viewport);
  await page.emulateMedia({ colorScheme: theme });
  await page.addInitScript((value) => {
    try {
      localStorage.setItem("theme", value);
    } catch {
      // Storage can be off; the colour scheme above then picks the same theme.
    }
  }, theme);
  return { page, problems };
}

/** Hydration errors are never acceptable, whatever `allow` says (the e2e suite's rule). */
const HYDRATION = /hydrat|Minified React error #(418|423|425)/i;

/**
 * The console errors and uncaught errors a page logged, as failure lines.
 * `allow` lets through what a page logs on purpose, such as the error state's
 * own report of the error it shows.
 */
export function consoleFailures(where: string, problems: PageProblems, allow?: RegExp): string[] {
  return problems.console
    .filter((message) => HYDRATION.test(message) || !allow?.test(message))
    .map((message) => `${where}: ${message.slice(0, 300)}`);
}

/** Waits for the page to settle: requests done, fonts loaded, nothing moving, and the theme applied. */
export async function settle(page: Page, theme: Theme): Promise<void> {
  await page.waitForLoadState("networkidle");
  await waitForStill(page);
  const dark = await page.evaluate(() => document.documentElement.classList.contains("dark"));
  if (dark !== (theme === "dark")) throw new Error(`expected the ${theme} theme on ${page.url()}`);
}
