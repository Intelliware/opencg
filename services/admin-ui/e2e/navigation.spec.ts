import { ADMIN_URL } from "./env";
import { expect, test, watchPage } from "./fixtures";
import { openUserMenu, userMenuTrigger } from "./shell";

const SIDEBAR = [
  { name: "Overview", path: "/", heading: "Overview" },
  { name: "Graph", path: "/graph", heading: "Knowledge graph" },
  { name: "Ontology", path: "/ontology", heading: "Ontology" },
  { name: "Vectors", path: "/vectors", heading: "Vector search" },
  { name: "Entities", path: "/entities", heading: "Entities" },
  { name: "Queries", path: "/queries", heading: "Queries" },
  { name: "Ingestion", path: "/ingestion", heading: "Ingestion" },
];

test.describe("every route renders against live services", () => {
  let auditId: number;
  let entityId: string;

  test.beforeAll(async ({ pipeline, run }) => {
    const correlationId = `${run.id}-navigation`;
    await pipeline.retrieve(correlationId, "amber-context protocol");
    auditId = (await pipeline.auditFor(correlationId)).id;
    entityId = (await pipeline.runEntities(run.prefix))[0].entity_id;
  });

  const routes = () => [
    { path: "/", heading: "Overview" },
    { path: "/queries", heading: "Queries" },
    { path: `/queries/${auditId}`, heading: `Audit #${auditId}` },
    { path: "/vectors", heading: "Vector search" },
    { path: "/entities", heading: "Entities" },
    { path: `/entities/${entityId}`, heading: null },
    { path: "/ingestion", heading: "Ingestion" },
    { path: "/graph", heading: "Knowledge graph" },
    { path: "/ontology", heading: "Ontology" },
    { path: "/ontology/kinds", heading: "Kinds" },
    { path: "/help", heading: "Help and status" },
  ];

  test("each page loads with no error boundary, console error or failed request", async ({ page }) => {
    for (const route of routes()) {
      await test.step(route.path, async () => {
        const problems = watchPage(page, ADMIN_URL);
        const res = await page.goto(route.path);
        expect(res?.status(), route.path).toBe(200);
        await page.waitForLoadState("networkidle");
        // Every route has exactly one h1, its page header's title.
        const h1 = page.locator("main h1");
        await expect(h1).toHaveCount(1);
        if (route.heading) await expect(h1).toHaveText(route.heading);
        await expect(
          page.getByText(
            /Application error|Internal Server Error|This page could not be found|Couldn't load this page|We couldn't find that page/,
          ),
        ).toHaveCount(0);
        expect(problems.console, `console errors on ${route.path}`).toEqual([]);
        expect(problems.requests, `failed requests on ${route.path}`).toEqual([]);
        page.removeAllListeners();
      });
    }
  });
});

test("sidebar navigation reaches each page", async ({ page }) => {
  await page.goto("/entities");
  for (const item of SIDEBAR) {
    await page.getByRole("link", { name: item.name, exact: true }).filter({ visible: true }).click();
    // /graph rewrites its query string to the map's focus, so match the path only.
    await expect(page).toHaveURL((url) => url.pathname === item.path);
    await expect(page.getByRole("heading", { name: item.heading, exact: true })).toBeVisible();
  }
});

test("the theme choice persists across reloads and can be handed back to the system", async ({ page }) => {
  await page.goto("/");
  const html = page.locator("html");
  const choose = async (name: string) => {
    await openUserMenu(page);
    await page.getByRole("menuitemradio", { name }).click();
  };

  await choose("Dark");
  await expect(html).toHaveClass(/\bdark\b/);
  await page.reload();
  await expect(html).toHaveClass(/\bdark\b/);

  await choose("Light");
  await expect(html).not.toHaveClass(/\bdark\b/);
  await page.reload();
  await expect(html).not.toHaveClass(/\bdark\b/);

  // System is a choice, not the absence of one: it must survive a reload too.
  await choose("System");
  await page.reload();
  await expect(userMenuTrigger(page)).toBeEnabled();
  await openUserMenu(page);
  await expect(page.getByRole("menuitemradio", { name: "System" })).toHaveAttribute("aria-checked", "true");
  await page.keyboard.press("Escape");
});
