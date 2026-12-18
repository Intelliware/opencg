import type { Page } from "@playwright/test";

import { BOB_STATE, CAROL_STATE, TEST_AUTH_MODE } from "./env";
import { expect, test } from "./fixtures";
import { fixture, sql } from "./fixture-cli";

// The concept panel is a dialog named for its concept (or its state).
const conceptPanel = (page: Page, name?: string | RegExp) =>
  name === undefined ? page.getByRole("dialog") : page.getByRole("dialog", { name });

// Accessible names continue after the concept name (aliases, state). Reject a
// following word character or hyphen, so "X" doesn't match the UI run's "X-ui".
const named = (name: string) => new RegExp(`^${name}(?![\\w-])`);

test("graph tabs are in the expected order", async ({ page }) => {
  await page.goto("/graph");
  await expect(page.locator('a[href^="/graph?tab="]')).toHaveText([
    "Map",
    "Concepts",
    "Candidate review",
    "Vocabulary",
  ]);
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
  await expect(page.getByRole("button", { name: "Candidates: on" })).toBeVisible();
  await expect(conceptPanel(page)).toHaveCount(0);

  await page.getByLabel("Search concepts").fill(context.name);
  await page.getByRole("list").getByRole("button", { name: named(context.name) }).click();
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

test("the concept panel shows its source documents and edits the first one's description", async ({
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

    await page.goto(href!);
    await expect(page.getByText(text)).toBeVisible();
  } finally {
    fixture("remove", copyId);
  }
});

test("a failed promote shows the policy-outage message", async ({ page, pipeline, run }) => {
  const candidates = await pipeline.runCandidates(run.id);
  // Runs before the promote/reject test below, which consumes this run's candidates.
  const [edge] = candidates;
  expect(edge, "a candidate from this run").toBeTruthy();
  const row = page
    .locator("div.grid")
    .filter({ hasText: `${edge.from_concept_id} → ${edge.to_concept_id}` })
    .filter({ hasText: edge.type });
  const promote = "**/api/proxy/graph/edges/*/promote";
  await page.route(promote, (route) =>
    route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({ detail: { code: "policy_unavailable", message: "ConnectError: opa:8181" } }),
    }),
  );
  try {
    await page.goto("/graph?tab=candidates");
    await row.getByRole("button", { name: "Promote" }).click();
    await expect(page.getByText(/policy service is unavailable/)).toBeVisible();
    await expect(page.getByText("opa:8181")).toHaveCount(0);
    await expect(row).toHaveCount(1);
    await expect(row.getByRole("button", { name: "Promote" })).toBeEnabled();
    expect((await pipeline.edges("candidate")).map((item) => item.edge_id)).toContain(edge.edge_id);
  } finally {
    await page.unroute(promote);
  }
});

test("promote one run candidate and reject the other", async ({ page, pipeline, run }) => {
  const candidates = await pipeline.runCandidates(run.id);
  const promote = candidates.find((edge) => edge.type === "related_to");
  const reject = candidates.find((edge) => edge.type === "derived_from");
  expect(promote && reject, "the chat stub's two run candidates").toBeTruthy();
  const runEdgeIds = new Set(candidates.map((edge) => edge.edge_id));
  const othersBefore = (await pipeline.edges("candidate"))
    .filter((edge) => !runEdgeIds.has(edge.edge_id))
    .map((edge) => edge.edge_id);

  const rowFor = (edge: typeof promote) =>
    page.locator("div.grid").filter({ hasText: `${edge!.from_concept_id} → ${edge!.to_concept_id}` });

  await page.goto("/graph?tab=candidates");
  await rowFor(promote).getByRole("button", { name: "Promote" }).click();
  await expect(rowFor(promote)).toHaveCount(0);
  await rowFor(reject).getByRole("button", { name: "Delete" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete" }).click();
  await expect(rowFor(reject)).toHaveCount(0);

  await page.reload();
  await expect(page.getByRole("heading", { name: "Candidate review" })).toBeVisible();
  await expect(rowFor(promote)).toHaveCount(0);
  await expect(rowFor(reject)).toHaveCount(0);

  // The edge list API omits tombstoned edges, so check through the concept.
  const { catalogue } = await pipeline.runConcepts(run.id);
  const detail = await pipeline.concept(catalogue.concept_id);
  const ids = (items: readonly { edge: { edge_id: string } }[]) => items.map((item) => item.edge.edge_id);
  expect(ids(detail.neighbours_confirmed)).toEqual([promote!.edge_id]);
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
