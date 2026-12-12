import { ADMIN_URL } from "./env";
import { expect, test } from "./fixtures";

test.describe("the page frame", () => {
  test("every route names itself in the document title", async ({ page, pipeline, run }) => {
    const entity = (await pipeline.runEntities(run.prefix))[0];
    const correlationId = `${run.id}-frame-title`;
    await pipeline.retrieve(correlationId, "amber-context protocol");
    const audit = await pipeline.auditFor(correlationId);
    const routes = [
      { path: "/", title: "Overview" },
      { path: "/graph", title: "Knowledge graph" },
      { path: "/vectors", title: "Vector search" },
      { path: "/entities", title: "Entities" },
      { path: "/queries", title: "Queries" },
      { path: "/ingestion", title: "Ingestion" },
      { path: "/help", title: "Help and status" },
      { path: `/entities/${entity.entity_id}`, title: entity.title ?? entity.source_uri },
      { path: `/queries/${audit.id}`, title: `Audit #${audit.id}` },
    ];
    for (const route of routes) {
      await page.goto(route.path);
      await expect(page, route.path).toHaveTitle(`${route.title} · openCG`);
    }
  });

  test("an entity's detail page shows where it sits, and its title is a heading once", async ({
    page,
    pipeline,
    run,
  }) => {
    const entity = (await pipeline.runEntities(run.prefix))[0];
    const title = entity.title ?? entity.source_uri;
    await page.goto(`/entities/${entity.entity_id}`);
    const trail = page.getByRole("navigation", { name: "Breadcrumb" });
    await expect(trail.getByRole("link", { name: "Entities" })).toHaveAttribute("href", "/entities");
    await expect(trail.locator('[aria-current="page"]')).toHaveText(title);
    await expect(page.getByRole("heading", { name: title, exact: true })).toHaveCount(1);
    await expect(page.locator("main h1")).toHaveText(title);
  });
});

test.describe("the help page", () => {
  test("shows both services answering and the MCP endpoint", async ({ page }) => {
    await page.goto("/help");
    const status = page.locator("#status");
    await expect(status.getByRole("listitem").filter({ hasText: "Pipeline" })).toContainText("Answering");
    await expect(status.getByRole("listitem").filter({ hasText: "Ingestion" })).toContainText("Answering");
    // Compose passes the MCP server's own defaulted base URL; the page adds /mcp.
    const connect = page.locator("#connect");
    await expect(connect.locator("code").first()).toHaveText(/^https?:\/\/[^/]+\/mcp$/);
    await expect(connect.getByRole("button", { name: /Copy MCP endpoint/ })).toBeVisible();
  });

  test("is where G H and the user menu lead", async ({ page }) => {
    await page.goto("/queries");
    await page.locator("main#main").focus();
    await page.keyboard.press("g");
    await page.keyboard.press("h");
    await expect(page).toHaveURL(`${ADMIN_URL}/help`);
    await expect(page.locator("main h1")).toHaveText("Help and status");
  });
});

test.describe("error and not-found states", () => {
  test("a render error shows the error state inside the shell", async ({ page }) => {
    // Served only with OPENCG__ADMIN_UI__TEST_ROUTES=1, which the e2e overlay sets.
    await page.goto("/e2e-fault");
    await expect(page.getByRole("heading", { level: 1, name: "Couldn't load this page" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Retry" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Check service status" })).toHaveAttribute("href", "/help");
    // "Reference" alone would still end in a non-space: require the ID after it.
    await expect(page.getByText(/^Reference/)).toHaveText(/^Reference \S+$/);
    // The shell stays: the sidebar still navigates.
    await page.locator("aside").getByRole("link", { name: "Queries", exact: true }).click();
    await expect(page.locator("main h1")).toHaveText("Queries");
  });

  test("a missing entity shows the not-found state, with ways back", async ({ page }) => {
    // Answers 200, not 404: the segment's loading.tsx has already started the
    // stream when the read finds nothing. The page is the not-found state.
    await page.goto("/entities/does-not-exist");
    await expect(page.getByRole("heading", { level: 1, name: "We couldn't find that page" })).toBeVisible();
    const main = page.locator("main");
    await expect(main.getByRole("link", { name: "Overview" })).toHaveAttribute("href", "/");
    await expect(main.getByRole("link", { name: "Help and status" })).toHaveAttribute("href", "/help");
    await main.getByRole("button", { name: "Search or jump to…" }).click();
    await expect(page.getByRole("dialog", { name: "Command palette" })).toBeVisible();
  });

  test("an unknown path shows the not-found state in the dark theme too", async ({ page }) => {
    await page.emulateMedia({ colorScheme: "dark" });
    await page.goto("/no-such-page");
    await expect(page.getByRole("heading", { level: 1, name: "We couldn't find that page" })).toBeVisible();
    // Next's built-in page forced a white body; ours uses the tokens.
    const background = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    expect(background).not.toBe("rgb(255, 255, 255)");
  });
});
