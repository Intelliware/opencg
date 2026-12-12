import type { Page } from "@playwright/test";

import { expect, test } from "./fixtures";

// Entitled paging (fix-entitled-list-paging): the overview and the Entities
// page count the signed-in user's visible rows, and every counted row can be
// paged to.

const digits = (text: string | null) => Number((text ?? "").replace(/[^\d]/g, ""));

/** The Card whose title is `title`, inside the page's main content. */
function card(page: Page, title: string) {
  return page
    .locator("main")
    .getByText(title, { exact: true })
    .locator("xpath=ancestor::*[contains(@class, 'rounded-xl')][1]");
}

test("the overview's top sources add up to the Entities card", async ({ page }) => {
  await page.goto("/");
  const entities = digits(await card(page, "Entities").locator(".text-2xl").textContent());
  const ranked = card(page, "Top sources by entities");
  await expect(ranked).toBeVisible();
  const counts = (await ranked.locator("span.tabular-nums").allTextContents()).map(digits);

  expect(entities).toBeGreaterThan(0);
  expect(counts.length).toBeGreaterThan(0);
  const shown = counts.reduce((a, b) => a + b, 0);
  // The card shows the top five sources; with five or fewer they cover every entity.
  if (counts.length < 5) expect(shown).toBe(entities);
  else expect(shown).toBeLessThanOrEqual(entities);
});

/** `total` from the Entities page's "N matching · showing M" line. */
async function matching(page: Page, query: string): Promise<number> {
  await page.goto(`/entities?${query}`);
  const line = page.getByText(/ matching · showing /);
  await expect(line).toBeVisible();
  return Number((await line.textContent())!.match(/^(\d+) matching/)![1]);
}

test("the Entities page's matching count equals the rows it pages through", async ({ page }) => {
  // The first small filter on this stack: paging through it stays quick.
  const filters = [
    "classification=public",
    "freshness_state=stale",
    "freshness_state=unknown",
    "source=git&classification=internal",
    "source=git",
  ];
  let filter: string | undefined;
  let total = 0;
  for (const candidate of filters) {
    total = await matching(page, candidate);
    if (total > 0 && total <= 600) {
      filter = candidate;
      break;
    }
  }
  test.skip(!filter, "no filter on this stack matches between 1 and 600 entities");

  const limit = 200;
  const seen = new Set<string>();
  for (let offset = 0; offset < total; offset += limit) {
    await page.goto(`/entities?${filter}&limit=${limit}&offset=${offset}`);
    await expect(page.getByText(/ matching · showing /)).toContainText(`${total} matching`);
    const rows = page.locator('main a[href^="/entities/"]');
    // Wait for the streamed rows before checking for duplicates.
    await expect(rows, `page at offset ${offset}`).toHaveCount(Math.min(limit, total - offset));
    const hrefs = await rows.evaluateAll((links) => links.map((a) => a.getAttribute("href")!));
    for (const href of hrefs) {
      expect(seen.has(href), `${href} on two pages`).toBe(false);
      seen.add(href);
    }
  }
  expect(seen.size).toBe(total);
});
