import type { Page } from "@playwright/test";

import { formatUsd } from "../src/lib/cost";
import { ADMIN_URL } from "./env";
import { expect, test } from "./fixtures";
import { VECTOR_FIXTURE_QUERY } from "./routes";

const field = (page: Page) => page.getByPlaceholder("Search the catalogue…");
const countLine = (page: Page) => page.getByTestId("vector-count");
const results = (page: Page) => page.locator("main article");

/** The value beside a label in the search's usage line. */
const usage = (page: Page, label: string) =>
  page
    .getByTestId("search-usage")
    .locator("dl > div")
    .filter({ has: page.locator("dt", { hasText: new RegExp(`^${label}$`) }) })
    .locator("dd");

async function search(page: Page, text: string, k?: number) {
  await field(page).fill(text);
  if (k !== undefined) await page.locator('input[name="top_k"]').fill(String(k));
  await page.getByRole("button", { name: "Search", exact: true }).click();
}

/** Requests that would render the vector page with a `q` on the server, and so run a search. */
function watchPageRenders(page: Page): string[] {
  const urls: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.origin === new URL(ADMIN_URL).origin && url.pathname === "/vectors" && url.searchParams.has("q")) urls.push(url.href);
  });
  return urls;
}

test("the run's unique phrase returns a current-run hit with score and snippet, in the URL", async ({ page, run }) => {
  const text = `Smoke run: ${run.id} amber-context protocol`;
  await page.goto("/vectors");
  // The README chunk carries the run ID, so it ranks first among the
  // otherwise identical fixture copies left by earlier runs.
  await search(page, text, 100);

  await expect(page).toHaveURL(`${ADMIN_URL}/vectors?q=${encodeURIComponent(text)}&k=100`);
  await expect(countLine(page)).toHaveText(/^\d+ passages? from \d+ documents?$/);
  const hit = results(page).filter({ hasText: `${run.prefix}README.md` }).first();
  await expect(hit).toBeVisible();
  const best = hit.getByTestId("vector-passage").first();
  await expect(best.getByText(/^\d\.\d{4}$/)).toBeVisible();
  await expect(best.locator("p")).toContainText("amber-context protocol");
});

test("a search's URL opened from the address bar shows the same search", async ({ page, run }) => {
  const text = `Smoke run: ${run.id} amber-context protocol`;
  await page.goto(`/vectors?q=${encodeURIComponent(text)}&k=20`);
  await expect(field(page)).toHaveValue(text);
  await expect(page.locator('input[name="top_k"]')).toHaveValue("20");
  await expect(countLine(page)).toHaveText(/^\d+ passages? from \d+ documents?$/);
  await expect(results(page).filter({ hasText: `${run.prefix}README.md` }).first()).toBeVisible();
});

test("an empty query navigates nowhere and shows no results", async ({ page }) => {
  await page.goto("/vectors");
  await page.waitForLoadState("networkidle");
  const renders = watchPageRenders(page);
  const proxied: string[] = [];
  page.on("request", (req) => {
    if (req.url().includes("/api/proxy/search/vector")) proxied.push(req.url());
  });
  await search(page, "   ");

  await expect(page.getByRole("button", { name: "Search", exact: true })).toBeEnabled();
  await expect(page).toHaveURL(`${ADMIN_URL}/vectors`);
  await expect(countLine(page)).toHaveCount(0);
  await expect(results(page)).toHaveCount(0);
  expect(renders).toEqual([]);
  expect(proxied).toEqual([]);
});

test("a search shows its embedding model, provider, query tokens and estimated cost in plain labels", async ({
  page,
  pipeline,
  run,
}) => {
  const text = `cost check ${run.id} amber-context protocol`;
  await page.goto("/vectors");
  await search(page, text);
  await expect(countLine(page)).toBeVisible();

  // The same query costs the same embedding call whoever runs it.
  const body = await pipeline.vectorSearch(text);
  expect(body, "the search response carries cost_usd").toHaveProperty("cost_usd");
  const cost = body.cost_usd === null || body.cost_usd === undefined ? "unpriced" : formatUsd(body.cost_usd);

  await expect(usage(page, "Embedding model")).toHaveText(body.model);
  await expect(usage(page, "Provider")).toHaveText(body.provider);
  await expect(usage(page, "Query tokens")).toHaveText(String(body.tokens_in));
  await expect(usage(page, "Estimated cost").getByTestId("cost-value")).toContainText(cost);
  await expect(page.locator("main")).not.toContainText("tokens_in");

  const row = page
    .getByTestId("cost-breakdown")
    .getByRole("row")
    .filter({ has: page.getByRole("cell", { name: body.provider, exact: true }) })
    .filter({ has: page.getByRole("cell", { name: body.model, exact: true }) });
  await expect(row).toHaveCount(1);
  await expect(row).toContainText(String(body.tokens_in));
  await expect(row).toContainText(cost);
});

test("Back and Forward between two searches restore their results without running them again", async ({
  page,
  run,
}) => {
  // Lengths far apart, so the query embeddings' token counts differ.
  const first = `Smoke run: ${run.id} amber-context protocol, fee schedule and card limits`;
  const second = run.id;
  await page.goto("/vectors");
  await search(page, first);
  await expect(page).toHaveURL(`${ADMIN_URL}/vectors?q=${encodeURIComponent(first)}&k=10`);
  const firstTokens = await usage(page, "Query tokens").textContent();
  await search(page, second);
  await expect(page).toHaveURL(`${ADMIN_URL}/vectors?q=${encodeURIComponent(second)}&k=10`);
  await expect(usage(page, "Query tokens")).not.toHaveText(firstTokens ?? "");
  const secondTokens = await usage(page, "Query tokens").textContent();
  await page.waitForLoadState("networkidle");

  // Each server render of the page runs its search (and its embedding call),
  // so no request for the page means no search ran.
  const renders = watchPageRenders(page);
  await page.goBack();
  await expect(page).toHaveURL(`${ADMIN_URL}/vectors?q=${encodeURIComponent(first)}&k=10`);
  await expect(field(page)).toHaveValue(first);
  await expect(usage(page, "Query tokens")).toHaveText(firstTokens ?? "");
  await expect(countLine(page)).toBeVisible();

  await page.goForward();
  await expect(page).toHaveURL(`${ADMIN_URL}/vectors?q=${encodeURIComponent(second)}&k=10`);
  await expect(field(page)).toHaveValue(second);
  await expect(usage(page, "Query tokens")).toHaveText(secondTokens ?? "");
  await page.waitForLoadState("networkidle");
  expect(renders, "Back and Forward re-ran a search").toEqual([]);
});

test("results group passages by document, with the title linking to the document and each passage to its chunk", async ({
  page,
}) => {
  await page.goto(`/vectors?q=${encodeURIComponent(VECTOR_FIXTURE_QUERY)}&k=100`);
  const line = await countLine(page).textContent();
  const [, passages, documents] = /^(\d+) passages? from (\d+) documents?$/.exec(line ?? "") ?? [];
  expect(Number(documents)).toBeGreaterThan(0);

  await expect(results(page)).toHaveCount(Number(documents));
  await expect(page.getByTestId("vector-passage")).toHaveCount(Number(passages));
  const titles = await results(page).locator("h2 a").evaluateAll((links) => links.map((a) => a.getAttribute("href")));
  expect(titles.every((href) => /^\/entities\/[^/]+$/.test(href ?? ""))).toBe(true);
  expect(new Set(titles).size, "a document appears more than once").toBe(titles.length);

  // Every further passage is behind its document's disclosure, which names how many there are.
  for (const article of await results(page).all()) {
    const extra = (await article.getByTestId("vector-passage").count()) - 1;
    const disclosure = article.locator("details > summary");
    if (extra === 0) {
      await expect(disclosure).toHaveCount(0);
    } else {
      await expect(disclosure).toHaveText(`${extra} more passage${extra === 1 ? "" : "s"} from this document`);
    }
  }

  const passageLink = page.getByRole("link", { name: /^Passage \d+$/ }).first();
  const chunkHref = await passageLink.getAttribute("href");
  expect(chunkHref).toMatch(/^\/entities\/[^/]+$/);
  expect(titles).not.toContain(chunkHref);

  const title = results(page).first().locator("h2 a");
  const documentHref = await title.getAttribute("href");
  await title.click();
  await expect(page).toHaveURL(`${ADMIN_URL}${documentHref}`);
});

test("More like this searches for the passage's text, as a new URL", async ({ page, run }) => {
  await page.goto(`/vectors?q=${encodeURIComponent(`Smoke run: ${run.id} amber-context protocol`)}&k=20`);
  const passage = page.getByTestId("vector-passage").first();
  const snippet = (await passage.locator("p").textContent()) ?? "";
  expect(snippet.length).toBeGreaterThan(0);

  await passage.getByRole("link", { name: "More like this" }).click();
  await expect(page).toHaveURL(
    (url) => url.pathname === "/vectors" && url.searchParams.get("q") === snippet && url.searchParams.get("k") === "20",
  );
  await expect(field(page)).toHaveValue(snippet.trim());
  await expect(countLine(page)).toHaveText(/^\d+ passages? from \d+ documents?$/);
  await expect(page.getByText(/show neighbours/i)).toHaveCount(0);
});

for (const width of [390, 360]) {
  test(`at ${width} px no result is wider than its container and every passage's actions are visible`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(`/vectors?q=${encodeURIComponent(VECTOR_FIXTURE_QUERY)}&k=20`);
    await expect(countLine(page)).toBeVisible();

    const overflows = await results(page).evaluateAll((articles) =>
      articles.flatMap((article, i) => {
        const container = article.parentElement!.getBoundingClientRect();
        const box = article.getBoundingClientRect();
        const wide = article.scrollWidth > article.clientWidth || box.right > container.right + 0.5;
        return wide ? [`result ${i + 1}: ${article.scrollWidth} > ${article.clientWidth}`] : [];
      }),
    );
    expect(overflows).toEqual([]);

    for (const link of await page.getByRole("link", { name: "More like this" }).all()) {
      const box = await link.boundingBox();
      expect(box, "More like this is laid out").not.toBeNull();
      expect(box!.x).toBeGreaterThanOrEqual(0);
      expect(box!.x + box!.width).toBeLessThanOrEqual(width);
    }
  });
}
