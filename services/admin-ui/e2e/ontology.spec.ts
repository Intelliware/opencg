import { expect, test } from "./fixtures";

// The ontology screens' own flows (browse by kind, editing, roles) are added with
// the editing flows; this holds the shared concept panel's behaviour on them.

test("a concept name opens the shared panel over the list, and Esc returns focus to it", async ({ page, pipeline, run }) => {
  const { catalogue } = await pipeline.runConcepts(run.id);
  await page.goto(`/ontology?q=${encodeURIComponent(run.id)}`);
  const row = page.getByRole("link", { name: new RegExp(`^${catalogue.name}(?![\\w-])`) });
  await expect(row).toBeVisible();

  const scrollBefore = await page.evaluate(() => window.scrollY);
  await row.click();
  const panel = page.getByRole("dialog", { name: catalogue.name });
  await expect(panel).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`concept=${catalogue.concept_id}`));
  // The panel shows the concept's kind, and the list underneath kept its place.
  await expect(panel.getByText("Kind", { exact: true })).toBeVisible();
  expect(await page.evaluate(() => window.scrollY)).toBe(scrollBefore);

  // "Open full page" is the concept page; Esc instead closes the panel and returns focus.
  await expect(panel.getByRole("button", { name: "More actions" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(panel).toHaveCount(0);
  await expect(row).toBeFocused();
  await expect(page).not.toHaveURL(/concept=/);
});
