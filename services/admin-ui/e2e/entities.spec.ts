import { sql } from "./fixture-cli";
import { expect, test } from "./fixtures";

const lit = (value: string) => `'${value.replace(/'/g, "''")}'`;

const isCodeChunk = (uri: string) => uri.includes("#symbol=");

test("browse, paginate, open detail and lineage, then tombstone a run chunk", async ({
  page,
  pipeline,
  run,
}) => {
  const entities = await pipeline.runEntities(run.prefix);
  const chunk = entities.find((item) => isCodeChunk(item.source_uri) && !item.tombstoned_at);
  expect(chunk, "an untombstoned code chunk from this run").toBeTruthy();
  const parentUri = chunk!.source_uri.split("#")[0];

  await test.step("filter to git and find the run's chunk", async () => {
    await page.goto("/entities");
    // The loading state renders a disabled copy of the filters until the list streams in.
    await expect(page.getByText(/ matching · showing /)).toBeVisible();
    await page.getByPlaceholder("source (e.g. git)").and(page.locator(":enabled")).fill("git");
    await page.getByRole("button", { name: "Apply" }).click();
    await expect(page).toHaveURL(/[?&]source=git\b/);
    // Newest first, so the run's entities lead the list.
    await expect(page.locator(`a[href="/entities/${chunk!.entity_id}"]`)).toBeVisible();
  });

  await test.step("paginate", async () => {
    await page.goto("/entities?source=git&limit=2");
    await expect(page.getByText(/^1–2 of \d+$/)).toBeVisible();
    await page.getByRole("link", { name: "next →" }).click();
    await expect(page).toHaveURL(/offset=2/);
    await expect(page.getByText(/^3–\d+ of \d+$/)).toBeVisible();
    await page.getByRole("link", { name: "← prev" }).click();
    await expect(page.getByText(/^1–2 of \d+$/)).toBeVisible();
  });

  await test.step("open detail and lineage", async () => {
    await page.goto("/entities?source=git");
    await page.locator(`a[href="/entities/${chunk!.entity_id}"]`).click();
    await expect(page).toHaveURL(new RegExp(`/entities/${chunk!.entity_id}$`));
    await expect(page.getByText(chunk!.source_uri, { exact: true })).toBeVisible();
    const lineage = page.locator("section").filter({ has: page.getByRole("heading", { name: "Lineage" }) });
    await expect(lineage).toBeVisible();
    const parentLink = lineage.getByRole("link").first();
    await expect(parentLink).toContainText(parentUri.split("/").pop()!);
    await parentLink.click();
    await expect(page.getByText(parentUri, { exact: true })).toBeVisible();
    await page.locator(`section a[href="/entities/${chunk!.entity_id}"]`).click();
    await expect(page).toHaveURL(new RegExp(`/entities/${chunk!.entity_id}$`));
  });

  await test.step("tombstone it", async () => {
    await page.getByRole("button", { name: "Tombstone", exact: true }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Tombstone", exact: true }).click();
    await expect(page.getByText(/^Tombstoned at /)).toBeVisible();
    await expect(page.getByRole("button", { name: "Tombstone", exact: true })).toHaveCount(0);
    expect((await pipeline.entity(chunk!.entity_id)).tombstoned_at).toBeTruthy();

    await page.goto("/entities?source=git");
    await expect(page.locator(`a[href="/entities/${chunk!.entity_id}"]`)).toContainText("RIP");
  });
});

test("a tombstoned chunk no longer appears in vector search", async ({ page, pipeline, run }) => {
  const entities = await pipeline.runEntities(run.prefix);
  const chunks = entities.filter((item) => isCodeChunk(item.source_uri));
  const victim = chunks.find((item) => !item.tombstoned_at) ?? chunks[0];
  const parentUri = victim.source_uri.split("#")[0];
  const search = async () =>
    (await pipeline.vectorSearch("select context fragments", { source_uri: parentUri })).hits.map(
      (hit) => hit.entity_id,
    );

  if (!victim.tombstoned_at) {
    // Prove it is searchable first, then tombstone it through the UI.
    expect(await search()).toContain(victim.entity_id);
    await page.goto(`/entities/${victim.entity_id}`);
    await page.getByRole("button", { name: "Tombstone", exact: true }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Tombstone", exact: true }).click();
    await expect(page.getByText(/^Tombstoned at /)).toBeVisible();
  }

  expect(await search()).not.toContain(victim.entity_id);
});

test("an admin edits a document's description, and resets it", async ({ page, pipeline, run }) => {
  const entities = await pipeline.runEntities(run.prefix);
  const document = entities.find((item) => !item.source_uri.includes("#") && !item.tombstoned_at);
  expect(document, "an untombstoned document from this run").toBeTruthy();
  const original = (await pipeline.entity(document!.entity_id)).description ?? null;
  const text = `Edited by the e2e suite for ${run.id}.`;

  await page.goto(`/entities/${document!.entity_id}`);
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await page.getByLabel("Description").fill(text);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText(text, { exact: true })).toBeVisible();
  await expect(page.getByText(/^Edited( by .+)? on /)).toBeVisible();

  await page.reload();
  await expect(page.getByText(text, { exact: true })).toBeVisible();
  expect((await pipeline.entity(document!.entity_id)).description).toBe(text);

  await page.getByRole("button", { name: "Reset to the document's own text" }).click();
  await expect(page.getByText(text, { exact: true })).toHaveCount(0);
  await expect(page.getByText(/^Edited( by .+)? on /)).toHaveCount(0);
  expect((await pipeline.entity(document!.entity_id)).description ?? null).toBe(original);
});

test("a user rates a document's understanding; the score updates without a reload", async ({ page, run }) => {
  const [[entityId]] = sql(`
    SELECT entity_id FROM opencg.entity
    WHERE source_uri LIKE ${lit(`${run.prefix}%`)} AND parent_entity_id IS NULL
      AND tombstoned_at IS NULL AND understanding IS NOT NULL
    ORDER BY source_uri DESC LIMIT 1`);
  expect(entityId, "a document from this run with an understanding").toBeTruthy();
  const comment = `Rated by the e2e suite for ${run.id}.`;

  await page.goto(`/entities/${entityId}`);
  const card = page.getByTestId("understanding-card");
  await expect(card.getByText(/^Written by .+ on \d{1,2} \w{3} \d{4}/)).toBeVisible();
  const group = card.getByRole("group", { name: "How well does this capture the document?" });
  // The radios are visually hidden; a user clicks the star, which is their label.
  await group.locator("label").filter({ hasText: "2, mostly wrong" }).click();
  await expect(group.getByLabel("2, mostly wrong")).toBeChecked();
  await card.getByLabel("Comment (optional)").fill(comment);
  await card.getByRole("button", { name: "Save", exact: true }).click();

  await expect(card.getByTestId("my-rating")).toHaveText("Your rating: 2 of 5");
  await expect(card.getByTestId("quality-score")).not.toHaveText("Not rated yet");
  const [[score, saved, count]] = sql(`
    SELECT r.score, r.comment, e.quality_rating_count
    FROM opencg.understanding_rating r JOIN opencg.entity e ON e.entity_id = r.entity_id
    WHERE r.entity_id = ${lit(entityId)} ORDER BY r.created_at DESC LIMIT 1`);
  expect([score, saved]).toEqual(["2", comment]);
  expect(Number(count)).toBeGreaterThanOrEqual(1);
});

test("the Quality sort lists rated documents highest first", async ({ page, run }) => {
  // Rate two of this run's documents first (5 and 1), so the sort has something to order.
  const docs = sql(`
    SELECT entity_id FROM opencg.entity
    WHERE source_uri LIKE ${lit(`${run.prefix}%`)} AND parent_entity_id IS NULL
      AND tombstoned_at IS NULL AND understanding IS NOT NULL
    ORDER BY source_uri LIMIT 2`).map(([id]) => id);
  expect(docs.length, "two documents from this run with understandings").toBe(2);
  for (const [i, id] of docs.entries()) {
    await page.goto(`/entities/${id}`);
    const card = page.getByTestId("understanding-card");
    const label = i === 0 ? "5, exact" : "1, wrong";
    await card.locator("label").filter({ hasText: label }).click();
    await expect(card.getByLabel(label)).toBeChecked();
    await card.getByRole("button", { name: "Save", exact: true }).click();
    await expect(card.getByTestId("my-rating")).toBeVisible();
  }

  await page.goto("/entities");
  await expect(page.getByText(/ matching · showing /)).toBeVisible();
  await page.getByLabel("Sort").selectOption("quality");
  await page.getByRole("button", { name: "Apply" }).click();
  await expect(page).toHaveURL(/[?&]sort=quality\b/);
  const badges = page.getByTestId("quality-badge");
  await expect(badges.first()).toBeVisible();
  const values = (await badges.allTextContents()).map((text) => Number.parseFloat(text.replace("★", "")));
  expect(values, "badges in descending order").toEqual([...values].sort((a, b) => b - a));
});
