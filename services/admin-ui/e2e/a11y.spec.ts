// Axe (WCAG 2.2 A and AA) on every route, the error and not-found states, and
// the open shell surfaces, in both themes. Fails on a serious or critical
// finding a11y-exceptions.ts doesn't list, on a listed one that's gone, and on
// any console or uncaught error, hydration errors above all.
import type { BrowserContext, Page } from "@playwright/test";

import { PAGE_BODY, ROUTE_EXCEPTIONS, type RouteException } from "./a11y-exceptions";
import { checkPage, describeFinding, type Listed, type Scope } from "./axe";
import { expect, test } from "./fixtures";
import {
  consoleFailures,
  DESKTOP,
  detailIds,
  GATE_ROUTES,
  PHONE,
  PHONE_390,
  settle,
  themedPage,
  THEMES,
  type DetailIds,
  type Theme,
} from "./routes";
import { openUserMenu } from "./shell";

interface ViewOptions<E extends Listed> {
  /** Accepted findings. Empty for the shell, frame and help, which get none. */
  entries?: readonly E[];
  /** Where the entries may apply. */
  scope?: Scope;
  viewport?: { width: number; height: number };
  /** Console errors the view logs on purpose. Hydration errors never pass. */
  allowConsole?: RegExp;
}

/**
 * Checks one view in both themes. `prepare` loads it and opens whatever it
 * needs open. Fails on unlisted axe findings, unused entries, and console or
 * uncaught errors.
 */
async function checkBothThemes<E extends Listed>(
  context: BrowserContext,
  name: string,
  prepare: (page: Page, theme: Theme) => Promise<void>,
  { entries = [], scope, viewport, allowConsole }: ViewOptions<E> = {},
) {
  const failures: string[] = [];
  const errors: string[] = [];
  const used = new Set<E>();
  for (const theme of THEMES) {
    const { page, problems } = await themedPage(context, theme, viewport);
    await prepare(page, theme);
    const check = await checkPage(page, entries, scope);
    errors.push(...consoleFailures(`${name}, ${theme}`, problems, allowConsole));
    for (const finding of check.unlisted) failures.push(describeFinding(`${name}, ${theme}`, finding));
    for (const finding of check.reported) {
      test.info().annotations.push({ type: "axe, reported only", description: describeFinding(`${name}, ${theme}`, finding) });
    }
    for (const entry of check.used) used.add(entry);
    await page.close();
  }
  expect(failures, `serious or critical axe findings on ${name}`).toEqual([]);
  expect(errors, `console or uncaught errors on ${name}`).toEqual([]);
  const stale = entries.filter((entry) => !used.has(entry));
  expect(
    stale.map((entry) => `${entry.rule} on ${entry.target}`),
    `listed in e2e/a11y-exceptions.ts for ${name} but no longer found: remove them`,
  ).toEqual([]);
}

test.describe("axe on every route", () => {
  let ids: DetailIds;
  test.beforeAll(async ({ pipeline, run }) => {
    ids = await detailIds(pipeline, run, "a11y");
  });

  for (const route of GATE_ROUTES) {
    test(`${route.key}, light and dark`, async ({ context }) => {
      const entries = ROUTE_EXCEPTIONS.filter((entry: RouteException) => entry.route === route.key);
      await checkBothThemes(
        context,
        route.key,
        async (page, theme) => {
          await page.goto(route.path(ids));
          await settle(page, theme);
        },
        { entries, scope: PAGE_BODY },
      );
    });
  }
});

test.describe("axe with the concept panel open", () => {
  const TABS = [
    { tab: "map", path: (id: string) => `/graph?tab=map&focus=${id}&concept=${id}` },
    { tab: "concepts", path: (id: string) => `/graph?tab=concepts&concept=${id}` },
    { tab: "candidates", path: (id: string) => `/graph?tab=candidates&concept=${id}` },
  ];

  for (const { tab, path } of TABS) {
    for (const viewport of [DESKTOP, PHONE_390]) {
      test(`on the ${tab} tab at ${viewport.width} px, light and dark`, async ({ context, pipeline, run }) => {
        const { catalogue } = await pipeline.runConcepts(run.id);
        await checkBothThemes(
          context,
          `the concept panel on the ${tab} tab at ${viewport.width} px`,
          async (page, theme) => {
            await page.goto(path(catalogue.concept_id));
            await expect(page.getByRole("dialog", { name: catalogue.name })).toBeVisible();
            await settle(page, theme);
          },
          { viewport },
        );
      });
    }
  }
});

/**
 * What the fault route logs on purpose: the boundary's own report, and React's
 * production stand-in for the server error it shows (#441, "An error occurred
 * in the Server Components render").
 */
const FAULT_LOGS = /^\[opencg\/admin-ui\] error |Minified React error #441;/;
/** The browser's note on the not-found page's own 404 status. */
const NOT_FOUND_LOGS = /^Failed to load resource: the server responded with a status of 404/;

test.describe("axe on the error and not-found states", () => {
  test("the error state, from the test-only fault route", async ({ context }) => {
    // Served only with OPENCG__ADMIN_UI__TEST_ROUTES=1, which the e2e overlay sets.
    await checkBothThemes(
      context,
      "/e2e-fault",
      async (page, theme) => {
        await page.goto("/e2e-fault");
        await expect(page.getByRole("heading", { level: 1, name: "Couldn't load this page" })).toBeVisible();
        await settle(page, theme);
        await expect(page.getByText(/^Reference/)).toHaveText(/^Reference \S+$/);
      },
      { allowConsole: FAULT_LOGS },
    );
  });

  test("the not-found state", async ({ context }) => {
    await checkBothThemes(context, "not found", async (page, theme) => {
      await page.goto("/no-such-page");
      await expect(page.getByRole("heading", { level: 1, name: "We couldn't find that page" })).toBeVisible();
      await settle(page, theme);
    }, { allowConsole: NOT_FOUND_LOGS });
  });
});

// The surfaces open on /help, which can never have exceptions: the user menu
// isn't modal, so axe also reads the page behind it.
test.describe("axe on the open shell surfaces", () => {
  test("the palette with a typed query", async ({ context }) => {
    await checkBothThemes(context, "the open palette", async (page, theme) => {
      await page.goto("/help");
      await settle(page, theme);
      await page.keyboard.press("ControlOrMeta+k");
      const palette = page.getByRole("dialog", { name: "Command palette" });
      await palette.getByRole("combobox").fill("ent");
      await expect(palette.locator('[role="option"][aria-selected="true"]')).toBeVisible();
    });
  });

  test("the user menu", async ({ context }) => {
    await checkBothThemes(context, "the open user menu", async (page, theme) => {
      await page.goto("/help");
      await settle(page, theme);
      await expect(await openUserMenu(page)).toBeVisible();
    });
  });

  test("the shortcuts dialog", async ({ context }) => {
    await checkBothThemes(context, "the open shortcuts dialog", async (page, theme) => {
      await page.goto("/help");
      await settle(page, theme);
      await page.keyboard.press("?");
      await expect(page.getByRole("dialog", { name: "Keyboard shortcuts" })).toBeVisible();
    });
  });

  test("the phone drawer", async ({ context }) => {
    await checkBothThemes(
      context,
      "the open phone drawer",
      async (page, theme) => {
        await page.goto("/help");
        await settle(page, theme);
        await page.getByRole("button", { name: "Open navigation" }).click();
        await expect(page.getByRole("dialog", { name: "Navigation" })).toBeVisible();
      },
      { viewport: PHONE },
    );
  });
});
