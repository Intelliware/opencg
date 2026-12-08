// The routes the cross-route gates (a11y, layout, motion) cover. The key names
// a route in reports and in a11y-exceptions.ts; the path is what gets loaded.
import type { BrowserContext, Page } from "@playwright/test";

import type { Pipeline, Run } from "./fixtures";

export interface DetailIds {
  entityId: string;
  auditId: number;
}

export interface GateRoute {
  key: string;
  path: (ids: DetailIds) => string;
}

/** One of the run's entities and an audit record of the run's own, for the two detail routes. */
export async function detailIds(pipeline: Pipeline, run: Run, purpose: string): Promise<DetailIds> {
  const entityId = (await pipeline.runEntities(run.prefix))[0].entity_id;
  const correlationId = `${run.id}-${purpose}`;
  await pipeline.retrieve(correlationId, "amber-context protocol");
  const audit = await pipeline.auditFor(correlationId);
  return { entityId, auditId: audit.id };
}

const fixed = (path: string): GateRoute => ({ key: path, path: () => path });

/** All eight routes, each graph tab and `/help`. */
export const GATE_ROUTES: readonly GateRoute[] = [
  fixed("/"),
  fixed("/graph"),
  fixed("/graph?tab=concepts"),
  fixed("/graph?tab=candidates"),
  fixed("/graph?tab=vocabulary"),
  fixed("/vectors"),
  fixed("/entities"),
  { key: "/entities/[id]", path: ({ entityId }) => `/entities/${entityId}` },
  fixed("/queries"),
  { key: "/queries/[id]", path: ({ auditId }) => `/queries/${auditId}` },
  fixed("/ingestion"),
  fixed("/help"),
];

export const THEMES = ["light", "dark"] as const;
export type Theme = (typeof THEMES)[number];

export const DESKTOP = { width: 1440, height: 900 };
export const PHONE = { width: 360, height: 740 };

/**
 * A new page in the test's context (so it keeps the signed-in session) with
 * the theme stored the way the theme menu stores it, before any script runs.
 */
export async function themedPage(
  context: BrowserContext,
  theme: Theme,
  viewport = DESKTOP,
): Promise<Page> {
  const page = await context.newPage();
  await page.setViewportSize(viewport);
  await page.emulateMedia({ colorScheme: theme });
  await page.addInitScript((value) => {
    try {
      localStorage.setItem("theme", value);
    } catch {
      // Storage can be off; the colour scheme above then picks the same theme.
    }
  }, theme);
  return page;
}

/** Waits for the page to settle: requests done, fonts loaded, and the theme applied. */
export async function settle(page: Page, theme: Theme): Promise<void> {
  await page.waitForLoadState("networkidle");
  await page.evaluate(async () => {
    await document.fonts.ready;
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  });
  const dark = await page.evaluate(() => document.documentElement.classList.contains("dark"));
  if (dark !== (theme === "dark")) throw new Error(`expected the ${theme} theme on ${page.url()}`);
}
