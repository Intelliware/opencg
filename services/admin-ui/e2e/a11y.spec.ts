// Axe (WCAG 2.2 A and AA) on every route, the error and not-found states, and
// the open shell surfaces, in both themes. Fails on a serious or critical
// finding a11y-exceptions.ts doesn't list, and on a listed one that's gone.
import type { BrowserContext, Page } from "@playwright/test";

import { ROUTE_EXCEPTIONS, type RouteException } from "./a11y-exceptions";
import { checkPage, describeFinding, type Listed } from "./axe";
import { expect, test } from "./fixtures";
import {
  detailIds,
  GATE_ROUTES,
  PHONE,
  settle,
  themedPage,
  THEMES,
  type DetailIds,
  type Theme,
} from "./routes";
import { openUserMenu } from "./shell";

/**
 * Checks one view in both themes. `prepare` loads it and opens whatever it
 * needs open. With `entries` empty, nothing is accepted.
 */
async function checkBothThemes<E extends Listed>(
  context: BrowserContext,
  name: string,
  entries: readonly E[],
  prepare: (page: Page, theme: Theme) => Promise<void>,
  viewport?: { width: number; height: number },
) {
  const failures: string[] = [];
  const used = new Set<E>();
  for (const theme of THEMES) {
    const page = await themedPage(context, theme, viewport);
    await prepare(page, theme);
    const check = await checkPage(page, entries);
    for (const finding of check.unlisted) failures.push(describeFinding(`${name}, ${theme}`, finding));
    for (const finding of check.reported) {
      test.info().annotations.push({ type: "axe, reported only", description: describeFinding(`${name}, ${theme}`, finding) });
    }
    for (const entry of check.used) used.add(entry);
    await page.close();
  }
  expect(failures, `serious or critical axe findings on ${name}`).toEqual([]);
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
      await checkBothThemes(context, route.key, entries, async (page, theme) => {
        await page.goto(route.path(ids));
        await settle(page, theme);
      });
    });
  }
});

test.describe("axe on the error and not-found states", () => {
  test("the error state, from the test-only fault route", async ({ context }) => {
    // Served only with OPENCG__ADMIN_UI__TEST_ROUTES=1, which the e2e overlay sets.
    await checkBothThemes(context, "/e2e-fault", [], async (page, theme) => {
      await page.goto("/e2e-fault");
      await expect(page.getByRole("heading", { level: 1, name: "Couldn't load this page" })).toBeVisible();
      await settle(page, theme);
      await expect(page.getByText(/^Reference/)).toHaveText(/^Reference \S+$/);
    });
  });

  test("the not-found state", async ({ context }) => {
    await checkBothThemes(context, "not found", [], async (page, theme) => {
      await page.goto("/no-such-page");
      await expect(page.getByRole("heading", { level: 1, name: "We couldn't find that page" })).toBeVisible();
      await settle(page, theme);
    });
  });
});

test.describe("axe on the open shell surfaces", () => {
  test("the palette with a typed query", async ({ context }) => {
    await checkBothThemes(context, "the open palette", [], async (page, theme) => {
      await page.goto("/");
      await settle(page, theme);
      await page.keyboard.press("ControlOrMeta+k");
      const palette = page.getByRole("dialog", { name: "Command palette" });
      await palette.getByRole("combobox").fill("ent");
      await expect(palette.locator('[role="option"][aria-selected="true"]')).toBeVisible();
    });
  });

  test("the user menu", async ({ context }) => {
    await checkBothThemes(context, "the open user menu", [], async (page, theme) => {
      await page.goto("/");
      await settle(page, theme);
      await expect(await openUserMenu(page)).toBeVisible();
    });
  });

  test("the shortcuts dialog", async ({ context }) => {
    await checkBothThemes(context, "the open shortcuts dialog", [], async (page, theme) => {
      await page.goto("/");
      await settle(page, theme);
      await page.keyboard.press("?");
      await expect(page.getByRole("dialog", { name: "Keyboard shortcuts" })).toBeVisible();
    });
  });

  test("the phone drawer", async ({ context }) => {
    await checkBothThemes(
      context,
      "the open phone drawer",
      [],
      async (page, theme) => {
        await page.goto("/");
        await settle(page, theme);
        await page.getByRole("button", { name: "Open navigation" }).click();
        await expect(page.getByRole("dialog", { name: "Navigation" })).toBeVisible();
      },
      PHONE,
    );
  });
});
