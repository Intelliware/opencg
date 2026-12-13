// Two tenants in one deployment (add-multi-tenancy): dave is in tenant acme and
// sees the acme copy global setup ingested; alice is in tenant default and sees
// none of it. Both copies hold the same fixture text, so a leak would show.
import { DAVE_STATE, TEST_AUTH_MODE } from "./env";
import { lit, sql } from "./fixture-cli";
import { expect, test } from "./fixtures";

test.describe("tenant isolation in the admin UI", () => {
  test.skip(TEST_AUTH_MODE !== "oidc", "OPENCG_TEST_AUTH_MODE=none: one deployment tenant, no per-caller tenant");

  const acmeRun = () => {
    const runId = process.env.E2E_ACME_RUN_ID;
    if (!runId) throw new Error("E2E_ACME_RUN_ID is unset; global setup ingests the acme copy in oidc mode");
    const prefix = `git://opencg-smoke-${runId}/`;
    const rows = sql(`
      SELECT entity_id, source_uri FROM opencg.entity
      WHERE tenant = 'acme' AND source_uri LIKE ${lit(`${prefix}%`)} AND tombstoned_at IS NULL
      ORDER BY source_uri`);
    expect(rows.length, `acme entities under ${prefix}`).toBeGreaterThan(0);
    return { runId, prefix, entityId: rows[0][0], sourceUri: rows[0][1] };
  };

  test.describe("as dave (admin, tenant acme)", () => {
    test.use({ storageState: DAVE_STATE });

    test("the sidebar and the vectors page name tenant acme", async ({ page }) => {
      await page.goto("/vectors");
      await expect(page.getByLabel("Signed in as dave").first()).toBeVisible();
      await expect(page.getByText("admin, reader · acme").first()).toBeVisible();
      await expect(page.getByText("tenant: acme")).toBeVisible();
    });

    test("entities lists the acme copy and opens its detail", async ({ page }) => {
      const acme = acmeRun();
      await page.goto("/entities?source=git&limit=100");
      await expect(page.locator(`a[href="/entities/${acme.entityId}"]`)).toBeVisible();
      await page.goto(`/entities/${acme.entityId}`);
      await expect(page.getByText(acme.sourceUri, { exact: true })).toBeVisible();
    });

    test("vector search returns acme hits only", async ({ page, run }) => {
      const acme = acmeRun();
      await page.goto("/vectors");
      await page.getByPlaceholder("Search the catalogue…").fill("amber-context protocol");
      await page.locator('input[name="top_k"]').fill("100");
      await page.getByRole("button", { name: "Search", exact: true }).click();
      await expect(page.getByText(/^\d+ hits?$/)).toBeVisible();
      await expect(page.locator("article").filter({ hasText: acme.prefix }).first()).toBeVisible();
      await expect(page.locator("article").filter({ hasText: run.prefix })).toHaveCount(0);
    });

    test("graph concept search finds the acme copy's concepts, not the default copy's", async ({ page, run }) => {
      const acme = acmeRun();
      await page.goto(`/graph?tab=concepts&search=${acme.runId}`);
      await expect(page.getByRole("link", { name: new RegExp(acme.runId) }).first()).toBeVisible();
      await page.goto(`/graph?tab=concepts&search=${run.id}`);
      await expect(page.getByText("No concepts.")).toBeVisible();
    });

    test("a default entity's detail URL renders as missing", async ({ page, pipeline, run }) => {
      const [chunk] = await pipeline.runEntities(run.prefix);
      await page.goto(`/entities/${chunk.entity_id}`);
      await expect(page.getByText(chunk.source_uri, { exact: true })).toHaveCount(0);
    });
  });

  test.describe("as alice (admin, tenant default)", () => {
    test("the sidebar shows tenant default and the acme copy is invisible", async ({ page }) => {
      const acme = acmeRun();
      await page.goto("/entities?source=git&limit=100");
      await expect(page.getByText("admin, reader · default").first()).toBeVisible();
      await expect(page.locator(`a[href="/entities/${acme.entityId}"]`)).toHaveCount(0);
    });
  });
});
