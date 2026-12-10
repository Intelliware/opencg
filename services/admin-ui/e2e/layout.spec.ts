// Layout shift and phone width on every route (design D10). Fails at a
// cumulative layout shift of 0.1 or more; prints every score and flags each
// one at 0.01 or more, the target. At 360 x 740 the page must not scroll
// sideways, and the drawer must open, navigate and close.
import { mkdirSync, rmSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

import type { Page } from "@playwright/test";

import { ADMIN_URL } from "./env";
import { lit, sql } from "./fixture-cli";
import { expect, test } from "./fixtures";
import {
  consoleFailures,
  DESKTOP,
  detailIds,
  GATE_ROUTES,
  PHONE,
  settle,
  themedPage,
  THEMES,
  type DetailIds,
  type Theme,
} from "./routes";

const HARD_LIMIT = 0.1;
const TARGET = 0.01;

/**
 * Waits for, then takes, a lock shared by every worker on this machine: a
 * directory, since creating one either succeeds or fails with EEXIST. The
 * caller removes it. Its path names the suite run, so a crashed run's lock
 * never blocks the next.
 */
async function takeLock(dir: string): Promise<string> {
  for (;;) {
    try {
      mkdirSync(dir);
      return dir;
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error;
      await sleep(250);
    }
  }
}

interface ShiftSource {
  node: string;
  /** In `main`, after the page header: the page body. */
  belowHeader: boolean;
}

interface LayoutShifts {
  total: number;
  sources: ShiftSource[];
}

declare global {
  interface Window {
    __layoutShifts: LayoutShifts;
  }
}

/** Installed before any page script, so the buffered entries include the first paint. */
function observeLayoutShifts() {
  const record: LayoutShifts = { total: 0, sources: [] };
  window.__layoutShifts = record;
  const describe = (node: Node) => {
    if (!(node instanceof Element)) return node.nodeName;
    const classes = typeof node.className === "string" ? node.className.split(/\s+/).filter(Boolean).slice(0, 3) : [];
    return [node.tagName.toLowerCase(), ...classes].join(".");
  };
  const belowHeader = (node: Node) => {
    const header = document.querySelector("main header");
    if (!header || header.contains(node) || !node.parentElement?.closest("main")) return false;
    return Boolean(header.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING);
  };
  type Shift = PerformanceEntry & { value: number; hadRecentInput: boolean; sources?: { node: Node | null }[] };
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries() as Shift[]) {
      // Shifts within 500 ms of input are expected; the browser marks them.
      if (entry.hadRecentInput) continue;
      record.total += entry.value;
      for (const source of entry.sources ?? []) {
        if (source.node) record.sources.push({ node: describe(source.node), belowHeader: belowHeader(source.node) });
      }
    }
  }).observe({ type: "layout-shift", buffered: true });
}

const viewportName = (viewport: typeof DESKTOP) => `${viewport.width}x${viewport.height}`;

/** Loads a path, waits for it to settle, and returns its layout shifts. */
async function measure(page: Page, path: string, theme: Theme): Promise<LayoutShifts> {
  await page.addInitScript(observeLayoutShifts);
  await page.goto(path);
  await settle(page, theme);
  // Charts and the graph canvas size themselves after mount; give them time to.
  await page.waitForTimeout(500);
  return page.evaluate(() => window.__layoutShifts);
}

/** Prints the score, flags it if it misses the target, and returns a failure if it breaks the gate. */
function report(where: string, shifts: LayoutShifts): string | null {
  const score = Math.round(shifts.total * 10_000) / 10_000;
  const causes = [...new Set(shifts.sources.map((source) => source.node))].join(", ");
  console.log(`layout shift ${score.toFixed(4)}  ${where}${causes ? `  (moved: ${causes})` : ""}`);
  if (shifts.total >= TARGET) {
    test.info().annotations.push({
      type: "layout shift over the 0.01 target",
      description: `${where}: ${score}${causes ? `, moved: ${causes}` : ""}`,
    });
  }
  return shifts.total >= HARD_LIMIT ? `${where}: ${score} (moved: ${causes || "unknown"})` : null;
}

test.describe("layout shift and phone width on every route", () => {
  let ids: DetailIds;
  test.beforeAll(async ({ pipeline, run }) => {
    ids = await detailIds(pipeline, run, "layout");
  });

  for (const route of GATE_ROUTES) {
    test(`${route.key}: both themes, 1440 and 360 px`, async ({ context }) => {
      const failures: string[] = [];
      const overflows: string[] = [];
      const errors: string[] = [];
      for (const theme of THEMES) {
        for (const viewport of [DESKTOP, PHONE]) {
          const { page, problems } = await themedPage(context, theme, viewport);
          const where = `${route.key}, ${theme}, ${viewportName(viewport)}`;
          const failure = report(where, await measure(page, route.path(ids), theme));
          if (failure) failures.push(failure);
          errors.push(...consoleFailures(where, problems));
          if (viewport === PHONE) {
            const width = await page.evaluate(() => ({
              scroll: document.documentElement.scrollWidth,
              client: document.documentElement.clientWidth,
            }));
            if (width.scroll > width.client) overflows.push(`${where}: ${width.scroll} > ${width.client}`);
          }
          await page.close();
        }
      }
      expect(failures, `cumulative layout shift of ${HARD_LIMIT} or more`).toEqual([]);
      expect(overflows, "the page scrolls sideways at 360 px").toEqual([]);
      expect(errors, "console or uncaught errors").toEqual([]);
    });
  }
});

test.describe("an entity whose title wraps to three lines at 360 px", () => {
  test.describe.configure({ mode: "serial" });

  const LONG_TITLE = "Retention schedule for regulated customer records across every region, business line and archive tier, with the exceptions agreed for legal holds and the audit evidence each one needs to keep"
    .padEnd(200, " x")
    .slice(0, 200);
  let entityId: string;
  /** The original title as hex, so a "|" or a line break in it survives the round trip; null if unset. */
  let originalHex: string | null;

  /** Held from setting the title to restoring it, so browser projects take turns (E2E_ALL_BROWSERS=1). */
  let lock: string | undefined;

  test.beforeAll(async ({ pipeline, run }) => {
    // Waits for every other browser project's turn: three runs of the test below.
    test.setTimeout(240_000);
    lock = await takeLock(path.join(os.tmpdir(), `opencg-e2e-${run.id}-long-title.lock`));
    // The smoke fixture's README is one chunk, ingested last, so that chunk is
    // the run's first entity, whose title frame.spec.ts reads. Its parent
    // document sorts first here; no other spec reads its title or tombstones it.
    const first = (await pipeline.runEntities(run.prefix))[0].entity_id;
    const [row] = sql(`
      SELECT entity_id, title IS NULL, encode(convert_to(coalesce(title, ''), 'UTF8'), 'hex')
      FROM opencg.entity
      WHERE source_uri LIKE ${lit(`${run.prefix}README.md%`)} AND entity_id <> ${lit(first)}
      ORDER BY source_uri LIMIT 1`);
    expect(row, "the run's README document").toBeTruthy();
    entityId = row[0];
    originalHex = row[1] === "t" ? null : row[2];
    sql(`UPDATE opencg.entity SET title = ${lit(LONG_TITLE)} WHERE entity_id = ${lit(entityId)}`);
  });

  test.afterAll(() => {
    try {
      if (!entityId) return;
      const title = originalHex === null ? "NULL" : `convert_from(decode(${lit(originalHex)}, 'hex'), 'UTF8')`;
      sql(`UPDATE opencg.entity SET title = ${title} WHERE entity_id = ${lit(entityId)}`);
    } finally {
      if (lock) rmSync(lock, { recursive: true, force: true });
    }
  });

  test("shows at most two lines, keeps the full title, and doesn't move the body", async ({ context }) => {
    const failures: string[] = [];
    const bodyMoves: string[] = [];
    const errors: string[] = [];
    for (const theme of THEMES) {
      for (const viewport of [PHONE, DESKTOP]) {
        const { page, problems } = await themedPage(context, theme, viewport);
        const where = `/entities/[long title], ${theme}, ${viewportName(viewport)}`;
        const shifts = await measure(page, `/entities/${entityId}`, theme);
        const failure = report(where, shifts);
        if (failure) failures.push(failure);
        errors.push(...consoleFailures(where, problems));
        const moved = shifts.sources.filter((source) => source.belowHeader).map((source) => source.node);
        if (moved.length) bodyMoves.push(`${where}: ${[...new Set(moved)].join(", ")}`);

        const title = page.locator("main h1");
        await expect(title).toHaveText(LONG_TITLE);
        const lines = await title.evaluate((h1) => {
          const style = getComputedStyle(h1);
          return h1.getBoundingClientRect().height / parseFloat(style.lineHeight);
        });
        expect(lines, `${where}: the title's rendered lines`).toBeLessThanOrEqual(2.05);
        if (viewport === PHONE) {
          // A clamped element can report its clamped height, so measure an
          // unclamped, hidden copy at the same width instead.
          const unclamped = await title.evaluate((h1) => {
            const copy = h1.cloneNode(true) as HTMLElement;
            copy.removeAttribute("id");
            Object.assign(copy.style, {
              display: "block",
              overflow: "visible",
              webkitLineClamp: "unset",
              minHeight: "0",
              position: "absolute",
              visibility: "hidden",
              width: `${h1.getBoundingClientRect().width}px`,
            });
            h1.parentElement!.append(copy);
            const result = copy.getBoundingClientRect().height / parseFloat(getComputedStyle(copy).lineHeight);
            copy.remove();
            return result;
          });
          expect(unclamped, `${where}: the title wraps to three lines or more`).toBeGreaterThanOrEqual(2.95);
          const width = await page.evaluate(() => ({
            scroll: document.documentElement.scrollWidth,
            client: document.documentElement.clientWidth,
          }));
          expect(width.scroll, `${where}: the page scrolls sideways`).toBeLessThanOrEqual(width.client);
        }
        await page.close();
      }
    }
    expect(failures, `cumulative layout shift of ${HARD_LIMIT} or more`).toEqual([]);
    expect(bodyMoves, "the page body moved below the header").toEqual([]);
    expect(errors, "console or uncaught errors").toEqual([]);
  });
});

test.describe("the phone drawer", () => {
  test.use({ viewport: PHONE });

  test("opens, closes with Esc, and navigates", async ({ page }) => {
    await page.goto("/");
    const menu = page.getByRole("button", { name: "Open navigation" });
    const drawer = page.getByRole("dialog", { name: "Navigation" });

    await menu.click();
    await expect(drawer).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(drawer).toHaveCount(0);
    await expect(menu).toBeFocused();

    await menu.click();
    await drawer.getByRole("link", { name: "Ingestion", exact: true }).click();
    await expect(page).toHaveURL(`${ADMIN_URL}/ingestion`);
    await expect(drawer).toHaveCount(0);
    await expect(page.locator("main h1")).toHaveText("Ingestion");
  });
});
