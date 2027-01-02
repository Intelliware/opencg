import type { Page } from "@playwright/test";

import { relationshipPhrase } from "../src/lib/relationship-phrases";
import { BOB_STATE, CAROL_STATE, TEST_AUTH_MODE } from "./env";
import { expect, test, type CandidateEdge, type Pipeline, type Run } from "./fixtures";
import { fixture, lit, sql } from "./fixture-cli";

// The concept panel is a dialog named for its concept (or its state).
const conceptPanel = (page: Page, name?: string | RegExp) =>
  name === undefined ? page.getByRole("dialog") : page.getByRole("dialog", { name });

// Accessible names continue after the concept name (aliases, state). Reject a
// following word character or hyphen, so "X" doesn't match the UI run's "X-ui".
const named = (name: string) => new RegExp(`^${name}(?![\\w-])`);

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;

const sentence = (edge: CandidateEdge) =>
  `${edge.from_concept_name} ${relationshipPhrase(edge.type)} ${edge.to_concept_name}`;

/** A candidate row, named by its sentence; exact, so the UI run's "X-ui" rows don't match. */
const rowOf = (page: Page, edge: CandidateEdge) => page.getByRole("article", { name: sentence(edge), exact: true });

/**
 * The chat stub's two run candidates, and the queue filtered to the run's
 * README, which both cite. Other runs' candidates fill the unfiltered queue,
 * so every candidate test works in this filtered view.
 */
async function runReview(pipeline: Pipeline, run: Run) {
  const candidates = await pipeline.runCandidates(run.id);
  const related = candidates.find((edge) => edge.type === "related_to");
  const derived = candidates.find((edge) => edge.type === "derived_from");
  expect(related && derived, "the chat stub's two run candidates").toBeTruthy();
  const cited = (edge: CandidateEdge) => new Set(edge.evidence.map((ref) => ref.document_id));
  const shared = related!.evidence.filter((ref) => cited(derived!).has(ref.document_id));
  // By source too: layout.spec.ts briefly retitles the README document.
  const readme = shared.find((ref) => /\/README\.md/.test(ref.source_uri ?? "") || /readme/i.test(ref.document_title ?? "")) ?? shared[0];
  expect(readme, "a document both run candidates cite").toBeTruthy();
  return {
    related: related!,
    derived: derived!,
    documentId: readme.document_id,
    href: `/graph?tab=candidates&document=${readme.document_id}`,
  };
}

test("the graph views are tabs the keyboard moves between", async ({ page }) => {
  await page.goto("/graph?tab=concepts");
  const tabs = page.getByRole("tablist", { name: "Graph views" });
  await expect(tabs.getByRole("tab")).toHaveText(["Map", "Concepts", "Candidates", "Vocabulary"]);
  const tab = (name: string) => tabs.getByRole("tab", { name, exact: true });
  await expect(tab("Concepts")).toHaveAttribute("aria-selected", "true");

  await tab("Concepts").focus();
  await page.keyboard.press("ArrowRight");
  await expect(tab("Candidates")).toBeFocused();
  await page.keyboard.press("End");
  await expect(tab("Vocabulary")).toBeFocused();
  await page.keyboard.press("Home");
  await expect(tab("Map")).toBeFocused();
  // Manual activation: moving focus doesn't open a view, Enter does.
  await expect(page).toHaveURL(/tab=concepts/);
  await page.keyboard.press("ArrowLeft");
  await expect(tab("Vocabulary")).toBeFocused();
  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/graph\?tab=candidates$/);
  await expect(page.getByRole("heading", { name: "Candidate relationships" })).toBeVisible();
  await expect(tab("Candidates")).toHaveAttribute("aria-selected", "true");
});

test("the map starts on a concept, lists what it shows, and opens the panel from the list", async ({ page }) => {
  await page.goto("/graph");
  const map = page.getByRole("img", { name: /^Map of \d+ concepts? and \d+ relationships? around \S/ });
  await expect(map).toBeVisible();
  const list = page.getByRole("region", { name: /^Concepts on this map \(\d+\)$/ });
  await expect(list.locator('button[aria-current="true"]')).toHaveCount(1);

  const row = list.locator("button:not([aria-current])").first();
  const name = (await row.locator("span").first().innerText()).trim();
  await row.click();
  const panel = conceptPanel(page, name);
  await expect(panel).toBeVisible();
  await expect(page).toHaveURL(/[?&]concept=/);
  await expect(map).toHaveAccessibleName(new RegExp(` around ${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`));

  // Esc closes it and returns focus to the row; Back after reopening closes it without a reload.
  await page.keyboard.press("Escape");
  await expect(conceptPanel(page)).toHaveCount(0);
  const again = list.getByRole("button", { name: named(name) });
  await expect(again).toBeFocused();
  await page.evaluate(() => Object.assign(window, { __noReload: true }));
  await again.click();
  await expect(conceptPanel(page, name)).toBeVisible();
  await page.goBack();
  await expect(conceptPanel(page)).toHaveCount(0);
  expect(await page.evaluate(() => "__noReload" in window)).toBe(true);
});

/**
 * Points (in page coordinates) where the map canvas has painted a solid 3×3
 * block, which the 1 px links and 10 px labels don't: node fills and arrowheads,
 * both inside a node's pointer area. At most one point per 20 px.
 */
async function paintedPoints(page: Page): Promise<{ x: number; y: number }[]> {
  return page.locator('[role="img"] canvas').evaluate((canvas: HTMLCanvasElement) => {
    const ratio = canvas.width / canvas.clientWidth;
    const { data, width, height } = canvas.getContext("2d")!.getImageData(0, 0, canvas.width, canvas.height);
    const opaque = (x: number, y: number) => data[(y * width + x) * 4 + 3] > 200;
    const rect = canvas.getBoundingClientRect();
    const found: { x: number; y: number }[] = [];
    const step = Math.max(1, Math.round(ratio));
    for (let y = step; y < height - step; y += step) {
      for (let x = step; x < width - step; x += step) {
        if (![-step, 0, step].every((dy) => [-step, 0, step].every((dx) => opaque(x + dx, y + dy)))) continue;
        const point = { x: rect.left + x / ratio, y: rect.top + y / ratio };
        if (found.every((p) => Math.hypot(p.x - point.x, p.y - point.y) > 20)) found.push(point);
      }
    }
    return found;
  });
}

test("a node on the map opens the concept panel, and Esc returns focus to the map", async ({ page, pipeline, run }) => {
  const { catalogue } = await pipeline.runConcepts(run.id);
  // Reduced motion makes the camera's settle instant, so nodes stop where they're drawn.
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(`/graph?tab=map&focus=${catalogue.concept_id}`);
  const map = page.getByRole("img", { name: /^Map of \d+ concepts? and \d+ relationships? around / });
  await expect(map).toBeVisible();
  const canvas = map.locator("canvas");

  // force-graph marks its canvas "clickable" on the frame the pointer is over a node.
  await expect(async () => {
    let hit = false;
    for (const point of await paintedPoints(page)) {
      await page.mouse.move(point.x, point.y);
      hit = await canvas
        .evaluate((element) => new Promise<boolean>((resolve) => requestAnimationFrame(() =>
          requestAnimationFrame(() => resolve(element.classList.contains("clickable"))))))
        .catch(() => false);
      if (hit) {
        await page.mouse.click(point.x, point.y);
        break;
      }
    }
    expect(hit, "a node under the pointer").toBe(true);
    await expect(conceptPanel(page)).toBeVisible({ timeout: 2_000 });
  }).toPass({ timeout: 30_000 });

  await expect(page).toHaveURL(/[?&]concept=/);
  await page.keyboard.press("Escape");
  await expect(conceptPanel(page)).toHaveCount(0);
  await expect(map).toBeFocused();
});

test("a Concepts row opens the concept panel over the list", async ({ page, pipeline, run }) => {
  const { catalogue } = await pipeline.runConcepts(run.id);
  await page.goto("/graph?tab=concepts");
  await page.getByPlaceholder("Search concepts", { exact: true }).fill(run.id);
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`search=${run.id}`));

  await expect(page.getByRole("link", { name: named(`Context windows ${run.id}`) })).toBeVisible();
  const row = page.getByRole("link", { name: named(`Smoke catalogue ${run.id}`) });
  await row.click();
  await expect(page).toHaveURL(new RegExp(`search=${run.id}.*concept=${catalogue.concept_id}`));
  const panel = conceptPanel(page, catalogue.name);
  await expect(panel).toBeVisible();
  await expect(panel.getByRole("tab", { name: /^Candidate \d+$/ })).toBeVisible();

  // Esc closes it and returns focus to the row; the list was never reloaded.
  await page.keyboard.press("Escape");
  await expect(panel).toHaveCount(0);
  await expect(row).toBeFocused();
  await expect(page).not.toHaveURL(/concept=/);

  // Browser Back closes it too, back to the same list.
  await row.click();
  await expect(conceptPanel(page, catalogue.name)).toBeVisible();
  await page.goBack();
  await expect(conceptPanel(page)).toHaveCount(0);
  await expect(page).toHaveURL(new RegExp(`tab=concepts&search=${run.id}$`));
});

test("the concept panel's Open full page goes to the ontology's concept page", async ({ page, pipeline, run }) => {
  const { catalogue } = await pipeline.runConcepts(run.id);
  await page.goto(`/graph?tab=concepts&concept=${catalogue.concept_id}`);
  const panel = conceptPanel(page, catalogue.name);
  await expect(panel).toBeVisible();
  await panel.getByRole("button", { name: "More actions" }).click();
  await page.getByRole("menuitem", { name: "Open full page" }).click();
  await expect(page).toHaveURL((url) => url.pathname === `/ontology/concepts/${catalogue.concept_id}`);
  await expect(page.getByRole("heading", { level: 1, name: catalogue.name })).toBeVisible();
});

test("the concept panel follows map search and walks the graph", async ({ page, pipeline, run }) => {
  const { catalogue, context } = await pipeline.runConcepts(run.id);
  await page.goto(`/graph?tab=map&focus=${catalogue.concept_id}&candidates=1`);
  await expect(page.getByRole("switch", { name: "Show candidate relationships" })).toBeChecked();
  await expect(conceptPanel(page)).toHaveCount(0);

  await page.getByLabel("Search concepts").fill(context.name);
  await page.getByRole("list", { name: "Matching concepts" }).getByRole("button", { name: named(context.name) }).click();
  const panel = conceptPanel(page, context.name);
  await expect(panel).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`focus=${context.concept_id}`));
  await expect(page).toHaveURL(new RegExp(`concept=${context.concept_id}`));

  // A relationship's concept name swaps the panel and moves the map; Back returns.
  const detail = await pipeline.concept(context.concept_id);
  const confirmed = detail.neighbours_confirmed.length > 0;
  const [neighbour] = confirmed ? detail.neighbours_confirmed : detail.neighbours_candidate;
  expect(neighbour, "the run's context concept has a relationship").toBeTruthy();
  await panel.getByRole("tab", { name: new RegExp(`^${confirmed ? "Confirmed" : "Candidate"} \\d+$`) }).click();
  // Two relationships can join the same pair of concepts; either names the peer.
  await panel.getByRole("button", { name: neighbour.peer.name, exact: true }).first().click();
  await expect(conceptPanel(page, neighbour.peer.name)).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`focus=${neighbour.peer.concept_id}`));
  await page.getByRole("button", { name: "Back to the previous concept" }).click();
  await expect(conceptPanel(page, context.name)).toBeVisible();
});

test("the merge picker finds a concept to merge, and cancelling merges nothing", async ({ page, pipeline, run }) => {
  const { catalogue, context } = await pipeline.runConcepts(run.id);
  await page.goto(`/graph?tab=concepts&concept=${catalogue.concept_id}`);
  const panel = conceptPanel(page, catalogue.name);
  await panel.getByRole("button", { name: "More actions" }).click();
  await page.getByRole("menuitem", { name: "Merge into…" }).click();

  const picker = page.getByRole("dialog", { name: `Merge concepts into ${catalogue.name}` });
  await expect(picker).toBeVisible();
  await picker.getByLabel("Find a concept to merge").fill(context.name);
  await picker.getByRole("list", { name: "Matching concepts" }).getByRole("button", { name: named(context.name) }).click();
  await expect(picker.getByRole("list", { name: "Concepts to merge" })).toContainText(context.name);
  await expect(picker.getByRole("button", { name: `Merge 1 concept into ${catalogue.name}` })).toBeEnabled();
  await picker.getByRole("button", { name: "Cancel" }).click();
  await expect(picker).toHaveCount(0);
  expect((await pipeline.concept(context.concept_id)).state).not.toBe("tombstoned");
});

test("the concept panel shows its source documents, and edits and rates the first one", async ({
  page,
  pipeline,
  run,
}) => {
  // Its own fixture copy, outside the run's source prefix: entities.spec.ts edits,
  // resets and tombstones documents under that prefix.
  test.setTimeout(120_000);
  const copyId = `panel-${run.id}`;
  fixture("create", copyId);
  try {
    expect(fixture("ingest", copyId)).toMatch(/Ingested \d+ files \/ [1-9]\d* chunks/);
    const { catalogue } = await pipeline.runConcepts(copyId);
    await page.goto(`/graph?tab=concepts&concept=${catalogue.concept_id}`);
    const sources = conceptPanel(page, catalogue.name).getByRole("region", { name: "Source documents" });
    const document = sources.getByRole("link").first();
    await expect(document).toBeVisible();
    const href = await document.getAttribute("href");
    expect(href).toMatch(/^\/entities\//);

    const text = `Edited from the concept panel ${copyId}`;
    await sources.getByRole("button", { name: "Edit", exact: true }).click();
    await sources.getByRole("textbox").fill(text);
    await sources.getByRole("button", { name: "Save", exact: true }).click();
    // The editor closes only once the PATCH has resolved. Waiting for the text alone
    // would match the textarea itself (React mirrors a typed value into its
    // defaultValue, i.e. its text), and the goto below would race the save.
    await expect(sources.getByRole("textbox")).toHaveCount(0);
    await expect(sources.getByText(text)).toBeVisible();

    // The first document's understanding is rated from the panel, too.
    const card = sources.getByTestId("understanding-card");
    const stars = card.getByRole("group", { name: "How well does this capture the document?" });
    await stars.locator("label").filter({ hasText: "4, mostly right" }).click();
    await expect(stars.getByLabel("4, mostly right")).toBeChecked();
    await card.getByRole("button", { name: "Save", exact: true }).click();
    await expect(card.getByTestId("my-rating")).toHaveText("Your rating: 4 of 5");
    await expect(card.getByTestId("quality-score")).not.toHaveText("Not rated yet");
    const [[score]] = sql(`
      SELECT score FROM opencg.understanding_rating
      WHERE entity_id = ${lit(href!.slice("/entities/".length))} ORDER BY created_at DESC LIMIT 1`);
    expect(score).toBe("4");

    await page.goto(href!);
    await expect(page.getByText(text)).toBeVisible();
  } finally {
    fixture("remove", copyId);
  }
});

test("candidates read as sentences with their evidence, grouped by document and filtered in the URL", async ({
  page,
  pipeline,
  run,
}) => {
  const { related, derived, documentId, href } = await runReview(pipeline, run);
  await page.goto(href);
  await expect(page.getByRole("heading", { name: "Candidate relationships" })).toBeVisible();
  const relatedRow = rowOf(page, related);
  const derivedRow = rowOf(page, derived);
  await expect(relatedRow).toBeVisible();
  await expect(derivedRow).toBeVisible();
  expect(await page.getByRole("tabpanel").innerText(), "no UUID in the candidates tab").not.toMatch(UUID);

  await expect(relatedRow.getByText("The openCG catalogue is related to context windows.").first()).toBeVisible();
  await expect(derivedRow.getByText("retrieval supplies only the evidence needed").first()).toBeVisible();
  const group = page.getByRole("region").filter({ has: relatedRow });
  await expect(group.getByRole("heading").getByRole("link")).toHaveAttribute("href", /^\/entities\//);
  await expect(group.getByRole("checkbox", { name: /^Select all candidates from / })).toBeVisible();

  // Filters round-trip through the URL.
  const type = page.getByLabel("Relationship type");
  await expect(type.locator("option", { hasText: /^derived_from · \d+$/ })).toHaveCount(1);
  await type.selectOption("derived_from");
  await expect(page).toHaveURL(new RegExp(`document=${documentId}`));
  await expect(page).toHaveURL(/type=derived_from/);
  await expect(relatedRow).toHaveCount(0);
  await expect(derivedRow).toBeVisible();
  await page.goBack();
  await expect(page).not.toHaveURL(/type=/);
  await expect(relatedRow).toBeVisible();

  // Any other sort is a flat list; by confidence, 0.99 comes before 0.9.
  await page.getByLabel("Sort by").selectOption("confidence");
  await expect(page).toHaveURL(/sort=confidence/);
  await expect(page.getByRole("checkbox", { name: /^Select all candidates from / })).toHaveCount(0);
  const top = async (row: typeof relatedRow) => (await row.boundingBox())!.y;
  expect(await top(relatedRow)).toBeLessThan(await top(derivedRow));

  // A page past the end offers the way back, and a filter that matches nothing says so.
  await page.goto(`${href}&page=999`);
  await expect(page.getByRole("navigation", { name: "Pages of candidate relationships" })).toBeVisible();
  await page.goto(`${href}&type=e2e_no_such_type`);
  await expect(page.getByRole("heading", { name: "Nothing to review" })).toBeVisible();
  await expect(page.getByText("No candidate matches these filters.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Open the map" })).toHaveAttribute("href", "/graph?tab=map");
  await page.getByRole("link", { name: "Clear filters" }).click();
  await expect(page).toHaveURL(/\/graph\?tab=candidates$/);
});

test("both names in a candidate sentence open the concept panel", async ({ page, pipeline, run }) => {
  const { related, documentId, href } = await runReview(pipeline, run);
  await page.goto(href);
  const row = rowOf(page, related);
  const from = row.getByRole("button", { name: related.from_concept_name, exact: true });
  await from.click();
  await expect(conceptPanel(page, related.from_concept_name)).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`concept=${related.from_concept_id}`));
  await page.keyboard.press("Escape");
  await expect(conceptPanel(page)).toHaveCount(0);
  await expect(from).toBeFocused();

  await page.evaluate(() => Object.assign(window, { __noReload: true }));
  await row.getByRole("button", { name: related.to_concept_name, exact: true }).click();
  await expect(conceptPanel(page, related.to_concept_name)).toBeVisible();
  await page.goBack();
  await expect(conceptPanel(page)).toHaveCount(0);
  await expect(page).toHaveURL(new RegExp(`tab=candidates&document=${documentId}$`));
  expect(await page.evaluate(() => "__noReload" in window)).toBe(true);
  await expect(row).toBeVisible();
});

test("Edit type offers the vocabulary with the current type chosen", async ({ page, pipeline, run }) => {
  const { derived, href } = await runReview(pipeline, run);
  await page.goto(href);
  await rowOf(page, derived).getByRole("button", { name: `More actions: ${sentence(derived)}` }).click();
  await page.getByRole("menuitem", { name: "Edit type" }).click();
  const dialog = page.getByRole("dialog", { name: "Change the relationship type" });
  await expect(dialog.getByRole("radio", { checked: true })).toHaveAttribute("value", "derived_from");
  await expect(dialog.getByRole("button", { name: "Change type" })).toBeDisabled();
  await dialog.getByRole("radio", { checked: false }).first().check();
  await expect(dialog.getByRole("button", { name: "Change type" })).toBeEnabled();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  expect((await pipeline.runCandidates(run.id)).map((edge) => edge.type).sort()).toEqual(["derived_from", "related_to"]);
});

for (const viewport of [
  { width: 390, height: 844 },
  { width: 360, height: 740 },
]) {
  test(`at ${viewport.width} px the tabs and candidate rows fit, with every row action on screen`, async ({
    page,
    pipeline,
    run,
  }) => {
    const { related, href } = await runReview(pipeline, run);
    await page.setViewportSize(viewport);
    await page.goto(href);
    const row = rowOf(page, related);
    await expect(row).toBeVisible();
    const wider = await page.evaluate(() =>
      [...document.querySelectorAll('[role="tablist"], [role="tab"], main article')]
        .filter((element) => {
          const box = element.getBoundingClientRect();
          const parent = element.parentElement!.getBoundingClientRect();
          return element.scrollWidth > element.clientWidth + 1 || box.left < parent.left - 1 || box.right > parent.right + 1;
        })
        .map((element) => element.outerHTML.slice(0, 120)),
    );
    expect(wider, "wider than their container").toEqual([]);
    const width = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
    expect(width[0], "the page scrolls sideways").toBeLessThanOrEqual(width[1]);
    for (const name of ["Promote", "Reject", `More actions: ${sentence(related)}`]) {
      const button = row.getByRole("button", { name, exact: true });
      await expect(button).toBeVisible();
      const box = (await button.boundingBox())!;
      expect(box.x, `${name} starts on screen`).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width, `${name} ends on screen`).toBeLessThanOrEqual(viewport.width);
    }
  });
}

test("a failed promote shows the policy-outage message", async ({ page, pipeline, run }) => {
  // Runs before the review test below, which resolves this run's candidates.
  const { related, href } = await runReview(pipeline, run);
  const row = rowOf(page, related);
  const promote = "**/api/proxy/graph/edges/*/promote";
  await page.route(promote, (route) =>
    route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({ detail: { code: "policy_unavailable", message: "ConnectError: opa:8181" } }),
    }),
  );
  try {
    await page.goto(href);
    await row.getByRole("button", { name: "Promote" }).click();
    await expect(row.getByText(/policy service is unavailable/)).toBeVisible();
    await expect(page.getByText("opa:8181")).toHaveCount(0);
    await expect(row).toHaveCount(1);
    await expect(row.getByRole("button", { name: "Promote" })).toBeEnabled();
    expect((await pipeline.edges("candidate")).map((item) => item.edge_id)).toContain(related.edge_id);
  } finally {
    await page.unroute(promote);
  }
});

test("review by selection and keyboard: bulk reject asks once, a bulk promote reports its failure", async ({
  page,
  pipeline,
  run,
}) => {
  const { related, derived, href } = await runReview(pipeline, run);
  const runEdgeIds = new Set([related.edge_id, derived.edge_id]);
  const othersBefore = (await pipeline.edges("candidate"))
    .filter((edge) => !runEdgeIds.has(edge.edge_id))
    .map((edge) => edge.edge_id);

  await page.goto(href);
  const promoted = rowOf(page, related);
  const rejected = rowOf(page, derived);
  await expect(promoted).toBeVisible();

  // J lands on the first row, then moves; K moves back.
  const rows = page.getByRole("tabpanel").getByRole("article");
  await page.keyboard.press("j");
  await expect(rows.first()).toBeFocused();
  await page.keyboard.press("j");
  await expect(rows.nth(1)).toBeFocused();
  await page.keyboard.press("k");
  await expect(rows.first()).toBeFocused();

  // Bulk Reject asks once for the whole selection; cancelling keeps both.
  await promoted.getByRole("checkbox").click();
  await rejected.getByRole("checkbox").click();
  const bar = page.getByRole("toolbar", { name: "Selected candidates" });
  await expect(bar).toContainText("2 selected");
  await bar.getByRole("button", { name: "Reject selected" }).click();
  const confirmBulk = page.getByRole("alertdialog", { name: "Reject 2 candidates?" });
  await expect(confirmBulk.getByRole("button", { name: "Reject 2" })).toBeVisible();
  await confirmBulk.getByRole("button", { name: "Cancel" }).click();
  await expect(confirmBulk).toHaveCount(0);
  await expect(rejected).toBeVisible();

  // A bulk promote with one stubbed failure: one summary, the failure stays selected and says why.
  const failing = `**/api/proxy/graph/edges/${derived.edge_id}/promote`;
  await page.route(failing, (route) =>
    route.fulfill({
      status: 500,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Stubbed failure from the e2e suite" }),
    }),
  );
  try {
    await bar.getByRole("button", { name: "Promote selected" }).click();
    await expect(page.getByText("1 promoted, 1 failed")).toBeVisible();
    await expect(promoted).toHaveCount(0);
    await expect(rejected.getByRole("checkbox")).toBeChecked();
    await expect(rejected.getByText("Stubbed failure from the e2e suite")).toBeVisible();
  } finally {
    await page.unroute(failing);
  }
  await bar.getByRole("button", { name: "Clear" }).click();

  // X selects and clears the focused row; R asks before rejecting it.
  await rejected.focus();
  await page.keyboard.press("x");
  await expect(rejected.getByRole("checkbox")).toBeChecked();
  await page.keyboard.press("x");
  await expect(rejected.getByRole("checkbox")).not.toBeChecked();
  await page.keyboard.press("r");
  const confirmOne = page.getByRole("alertdialog", { name: "Reject this candidate?" });
  await confirmOne.getByRole("button", { name: "Reject", exact: true }).click();
  await expect(rejected).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Nothing to review" })).toBeVisible();

  await page.reload();
  await expect(page.getByRole("heading", { name: "Candidate relationships" })).toBeVisible();
  await expect(promoted).toHaveCount(0);
  await expect(rejected).toHaveCount(0);

  // The edge list API omits tombstoned edges, so check through the concept.
  const { catalogue } = await pipeline.runConcepts(run.id);
  const detail = await pipeline.concept(catalogue.concept_id);
  const ids = (items: readonly { edge: { edge_id: string } }[]) => items.map((item) => item.edge.edge_id);
  expect(ids(detail.neighbours_confirmed)).toEqual([related.edge_id]);
  expect(ids(detail.neighbours_candidate)).toEqual([]);

  // An old detail link opens the Concepts list with the panel open.
  await page.goto(`/graph?concept_id=${catalogue.concept_id}`);
  await expect(page).toHaveURL(new RegExp(`tab=concepts&concept=${catalogue.concept_id}`));
  const panel = conceptPanel(page, catalogue.name);
  await expect(panel.getByRole("tab", { name: "Confirmed 1" })).toBeVisible();
  await expect(panel.getByRole("tab", { name: "Candidate 0" })).toBeVisible();

  const stillCandidates = new Set((await pipeline.edges("candidate")).map((edge) => edge.edge_id));
  expect(othersBefore.filter((id) => !stillCandidates.has(id)), "other runs' candidates untouched").toEqual(
    [],
  );
});

test("add and edit a vocabulary entry", async ({ page, pipeline, run }) => {
  const name = run.id.replace(/-/g, "_");
  const othersBefore = (await pipeline.vocabulary()).filter((item) => item.name !== name);

  await page.goto("/graph?tab=vocabulary");
  await page.getByLabel("Relationship name").fill(name);
  await page.getByLabel("Relationship description").fill("Added by the e2e suite");
  await page.getByRole("button", { name: "Add type" }).click();

  const description = page.getByLabel(`${name} description`);
  await expect(description).toHaveValue("Added by the e2e suite");
  const row = page.locator("div.grid").filter({ has: description });
  await description.fill("Edited by the e2e suite");
  await row.getByRole("button", { name: "Save" }).click();
  await expect
    .poll(async () => (await pipeline.vocabulary()).find((item) => item.name === name)?.description)
    .toBe("Edited by the e2e suite");

  await page.reload();
  await expect(page.getByLabel(`${name} description`)).toHaveValue("Edited by the e2e suite");

  // Vocabulary entries can't be deleted; deprecate this run's one so the
  // extractor's vocabulary isn't left with e2e names.
  await page.locator("div.grid").filter({ has: page.getByLabel(`${name} description`) })
    .getByRole("button", { name: "Deprecate" })
    .click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Deprecate" }).click();
  await expect
    .poll(async () => (await pipeline.vocabulary()).find((item) => item.name === name)?.deprecated_at)
    .toBeTruthy();

  const othersAfter = (await pipeline.vocabulary()).filter((item) => item.name !== name);
  expect(othersAfter, "other vocabulary entries untouched").toEqual(othersBefore);
});

// Graph entitlement: global setup ingests a confidential:legal copy of the
// fixture (oidc mode). bob (reader) must see nothing from it; carol (reader,
// legal) sees it. The service account behind `pipeline` has no legal role, so
// the copy's concept IDs come from Postgres.
test.describe("graph entitlement", () => {
  test.skip(TEST_AUTH_MODE !== "oidc", "needs per-user roles; OPENCG_TEST_AUTH_MODE=none has one open user");

  const MISSING_ID = "00000000-0000-4000-8000-000000000000";

  function legalConcepts(): { runId: string; catalogue: { id: string; name: string }; context: { id: string; name: string } } {
    const runId = process.env.E2E_LEGAL_RUN_ID;
    if (!runId) throw new Error("E2E_LEGAL_RUN_ID is unset; global setup ingests the legal copy in oidc mode");
    const rows = sql(`
      SELECT concept_id, name FROM opencg.concept
      WHERE name IN ('Smoke catalogue ${runId}', 'Context windows ${runId}')`);
    const find = (prefix: string) => {
      const row = rows.find(([, name]) => name.startsWith(prefix));
      expect(row, `${prefix} ${runId} concept`).toBeTruthy();
      return { id: row![0], name: row![1] };
    };
    return { runId, catalogue: find("Smoke catalogue"), context: find("Context windows") };
  }

  test.describe("as bob (reader)", () => {
    test.use({ storageState: BOB_STATE });

    test("concept search lists no legal-run concepts", async ({ page }) => {
      const legal = legalConcepts();
      await page.goto(`/graph?tab=concepts&search=${legal.runId}`);
      await expect(page.getByLabel("Signed in as bob").first()).toBeVisible();
      await expect(page.getByText("No concepts.")).toBeVisible();
      await expect(page.getByText(legal.catalogue.name)).toHaveCount(0);
      await expect(page.getByText(legal.context.name)).toHaveCount(0);
    });

    test("a legal concept's panel link renders as a missing concept", async ({ page }) => {
      const legal = legalConcepts();
      await page.goto(`/graph?tab=concepts&concept=${MISSING_ID}`);
      await expect(conceptPanel(page, "Concept not available")).toBeVisible();
      const missingAlerts = await page.getByRole("alert").count();

      await page.goto(`/graph?tab=concepts&concept=${legal.catalogue.id}`);
      await expect(conceptPanel(page, "Concept not available")).toBeVisible();
      await expect(page.getByText(legal.catalogue.name)).toHaveCount(0);
      await expect(page.getByText(legal.context.name)).toHaveCount(0);
      await expect(page.getByRole("alert")).toHaveCount(missingAlerts);
    });

    test("a legal concept as map focus shows the missing-concept state", async ({ page }) => {
      const legal = legalConcepts();
      const mapState = async (focus: string) => {
        await page.goto(`/graph?tab=map&focus=${focus}`);
        await expect(page.getByText("Could not load the graph.")).toBeVisible();
        return {
          toolbar: await page.locator(".text-destructive").allInnerTexts(),
          panels: await page.getByRole("dialog").count(),
        };
      };
      const missing = await mapState(MISSING_ID);
      const hidden = await mapState(legal.catalogue.id);
      expect(hidden).toEqual(missing);
      await expect(page.getByText(legal.catalogue.name)).toHaveCount(0);
      await expect(page.getByText(legal.context.name)).toHaveCount(0);
    });
  });

  test.describe("as carol (reader, legal)", () => {
    test.use({ storageState: CAROL_STATE });

    test("concept search lists the legal run's concepts and opens one", async ({ page }) => {
      const legal = legalConcepts();
      await page.goto(`/graph?tab=concepts&search=${legal.runId}`);
      await expect(page.getByLabel("Signed in as carol").first()).toBeVisible();
      await expect(page.getByRole("link", { name: named(legal.context.name) })).toBeVisible();
      await page.getByRole("link", { name: named(legal.catalogue.name) }).click();
      await expect(page).toHaveURL(new RegExp(`concept=${legal.catalogue.id}`));
      await expect(conceptPanel(page, legal.catalogue.name)).toBeVisible();
    });
  });
});

test("the map shows a policy outage instead of an empty graph", async ({ page, pipeline, run }) => {
  const { catalogue } = await pipeline.runConcepts(run.id);
  const outage = { code: "policy_unavailable", message: "access policy unavailable" };
  await page.route("**/api/proxy/graph/**", (route) =>
    route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: outage }) }),
  );
  await page.goto(`/graph?tab=map&focus=${catalogue.concept_id}`);
  await expect(page.getByRole("alert").filter({ hasText: "Access policy unavailable." })).toBeVisible();
  await expect(page.locator("canvas")).toHaveCount(0);
  await expect(conceptPanel(page)).toHaveCount(0);
  await expect(page.getByText(catalogue.name)).toHaveCount(0);

  await page.getByLabel("Search concepts").fill(run.id);
  await expect(page.getByRole("listitem").filter({ hasText: "Access policy unavailable" })).toBeVisible();
});

test("the map shows a community legend after a run, and a shared ?community= link renders", async ({ page, pipeline, run }) => {
  const { catalogue } = await pipeline.runConcepts(run.id);
  // Communities come from the detect-communities job; the route answers with
  // whatever the current run holds, so stub it to keep this about the UI.
  await page.route("**/api/proxy/graph/concepts/*/community", (route) =>
    route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        community: {
          id: "e2e-community",
          label: "E2E community",
          size: 1,
          member_ids: [catalogue.concept_id],
          summary: null,
          nodes: [{ concept_id: catalogue.concept_id, tenant: "e2e", name: catalogue.name, state: "confirmed", aliases: [], updated_at: "2026-12-01T00:00:00Z" }],
          edges: [],
        },
      }),
    }),
  );
  await page.goto(`/graph?tab=map&community=${catalogue.concept_id}`);
  await expect(page.getByRole("list", { name: "Communities in view" })).toBeVisible();
  await expect(page.getByRole("button", { name: /E2E community/ })).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`community=${catalogue.concept_id}`));
});
