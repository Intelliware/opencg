import type { Page } from "@playwright/test";

import { expect, test } from "./fixtures";

// The overview (redesign-admin-overview) and entitled paging
// (fix-entitled-list-paging): every card and link, and the overview and the
// Entities page count the signed-in user's visible rows, every one of which can
// be paged to. Failure states are checked in vitest and Storybook, since
// Playwright can't fault the admin UI's server-to-server reads.

const digits = (text: string | null) => Number((text ?? "").replace(/[^\d]/g, ""));

/** The overview card whose `h2` title is `title`. */
function card(page: Page, title: string) {
  return page
    .locator("main section")
    .filter({ has: page.getByRole("heading", { level: 2, name: title, exact: true }) });
}

const STAT_CARDS = [
  { title: "Entities", href: "/entities", url: /\/entities$/ },
  { title: "Queries, last 7 days", href: "/queries", url: /\/queries$/ },
  { title: "Relationships to review", href: "/graph?tab=candidates", url: /\/graph\?tab=candidates$/ },
  { title: "Connectors", href: "/ingestion", url: /\/ingestion$/ },
];
const PANELS = [
  { title: "Query activity, last 14 days", href: "/queries", url: /\/queries$/ },
  { title: "Entities by source", href: "/entities", url: /\/entities$/ },
  { title: "Recent queries", href: "/queries", url: /\/queries$/ },
  { title: "Recent ingestion runs", href: "/ingestion", url: /\/ingestion$/ },
];

/** The overview with every card resolved: no skeleton left. */
async function loaded(page: Page) {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "Overview", exact: true })).toBeVisible();
  await expect(page.getByText("Loading…")).toHaveCount(0);
}

test("every card is there, titled and linked to its page", async ({ page, pipeline, run }) => {
  // A question of this run's own, so Recent queries has a row to link to.
  await pipeline.retrieve(`${run.id}-overview`, "amber-context protocol");
  await loaded(page);
  for (const { title, href } of [...STAT_CARDS, ...PANELS]) {
    await expect(card(page, title), title).toBeVisible();
    await expect(card(page, title).getByRole("link", { name: title, exact: true }), title).toHaveAttribute("href", href);
  }
  // No card is an error on a healthy stack.
  await expect(page.getByRole("heading", { level: 3, name: "Couldn't load" })).toHaveCount(0);
  await expect(page.locator("main")).not.toContainText("make ");
});

test("each card's link reaches its page", async ({ page }) => {
  for (const { title, url } of [...STAT_CARDS, ...PANELS]) {
    await loaded(page);
    await card(page, title).getByRole("link", { name: title, exact: true }).click();
    await expect(page, title).toHaveURL(url);
  }
});

test("the Entities card equals the entity list's total for the signed-in user", async ({ page }) => {
  await loaded(page);
  const entities = digits(await card(page, "Entities").locator(".text-2xl").textContent());
  expect(entities).toBeGreaterThan(0);
  await page.goto("/entities");
  const line = page.getByText(/ matching · showing /);
  await expect(line).toBeVisible();
  expect(Number((await line.textContent())!.match(/^(\d+) matching/)![1])).toBe(entities);
});

test("the overview's top sources add up to the Entities card", async ({ page }) => {
  await loaded(page);
  const entities = digits(await card(page, "Entities").locator(".text-2xl").textContent());
  const ranked = card(page, "Entities by source");
  const counts = (await ranked.locator("li span.tabular-nums").allTextContents()).map(digits);

  expect(entities).toBeGreaterThan(0);
  expect(counts.length).toBeGreaterThan(0);
  const shown = counts.reduce((a, b) => a + b, 0);
  // The card shows the top five sources; with five or fewer it says nothing is left out.
  if (await ranked.getByText(/^and \d+ more sources?$/).count()) expect(shown).toBeLessThanOrEqual(entities);
  else expect(shown).toBe(entities);
});

test("a recent query opens its audit record", async ({ page, pipeline, run }) => {
  const correlationId = `${run.id}-overview-open`;
  await pipeline.retrieve(correlationId, "amber-context protocol");
  const audit = await pipeline.auditFor(correlationId);
  await loaded(page);
  const link = card(page, "Recent queries").locator(`a[href="/queries/${audit.id}"]`);
  await expect(link).toBeVisible();
  await link.click();
  await expect(page).toHaveURL(new RegExp(`/queries/${audit.id}$`));
  await expect(page.getByRole("heading", { level: 1, name: `Audit #${audit.id}`, exact: true })).toBeVisible();
});

test("the getting-started links reach Run an ingestion and Connect", async ({ page }) => {
  // The checklist shows only while a step is open, so a seeded stack hides it:
  // check its links when it is there, and the destinations either way.
  await loaded(page);
  const checklist = page.getByRole("region", { name: "Get started" });
  if (await checklist.count()) {
    for (const link of await checklist.getByRole("link").all()) {
      expect(["/ingestion#run-now", "/help#connect"]).toContain(await link.getAttribute("href"));
    }
  }

  await page.goto("/ingestion#run-now");
  await expect(page.getByLabel("Repository URL")).toBeFocused();

  await page.goto("/help#connect");
  await expect(page.locator("#connect")).toBeVisible();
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
