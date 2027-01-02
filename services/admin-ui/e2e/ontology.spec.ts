import type { Page } from "@playwright/test";
import type { ConceptKind, ConceptListItem } from "@opencg/shared";

import { BOB_STATE, CAROL_STATE, TEST_AUTH_MODE } from "./env";
import { lit, sql } from "./fixture-cli";
import { expect, test } from "./fixtures";

// The ontology screens. The first test is the shared concept panel on the list;
// the flows below edit the run's own ontology copy (`run.ontologyRunId`), so
// they never touch the relationships and concepts graph.spec.ts promotes and
// rejects. Every kind name carries its run's ID (the chat stub's canned
// induction), so a flow finds its kinds by that ID and nothing else.

/** A link or option name that starts with `name` and isn't a longer name (a run ID is a prefix of its `-onto` copy's). */
const named = (name: string) => new RegExp(`^${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\w-])`);

/** A kind's link or option: its name, then the badge or marker text beside it ("Candidate", "Current", "Chosen"). */
const kindLabel = (name: string) => new RegExp(`^${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?:\\s*(?:Candidate|Current|Chosen))*$`);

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


// --- the editing flows, as alice (admin), on the ontology copy ----------------

const MISSING_ID = "00000000-0000-4000-8000-000000000000";

test.describe("as alice (admin): browse and edit", () => {
  test.describe.configure({ mode: "serial" });

  let kinds: Record<"domain" | "catalogue" | "spare", ConceptKind>;
  let concepts: { catalogue: ConceptListItem; context: ConceptListItem };
  let runId: string;

  test.beforeAll(async ({ pipeline, run }) => {
    runId = run.ontologyRunId;
    kinds = await pipeline.runKinds(runId);
    concepts = await pipeline.runConcepts(runId);
  });

  const toast = (page: Page, text: RegExp) => page.locator("[data-sonner-toast]").filter({ hasText: text });

  test("browses by kind: the tree opens a kind and lists its concepts", async ({ page }) => {
    await page.goto("/ontology");
    const tree = page.getByRole("navigation", { name: "Kinds" });
    await tree.getByRole("button", { name: `Expand ${kinds.domain.name}` }).click();
    await tree.getByRole("link", { name: kindLabel(kinds.catalogue.name) }).click();
    await expect(page).toHaveURL(new RegExp(`kind=${kinds.catalogue.kind_id}`));
    await expect(tree.getByRole("link", { name: kindLabel(kinds.catalogue.name) })).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("link", { name: named(concepts.catalogue.name) })).toBeVisible();
    await expect(page.getByRole("link", { name: named(concepts.context.name) })).toBeVisible();
  });

  test("search groups its results under their kinds", async ({ page }) => {
    await page.goto(`/ontology?q=${encodeURIComponent(runId)}`);
    const group = page.getByRole("region", { name: kinds.catalogue.name, exact: true });
    await expect(group.getByRole("link", { name: named(concepts.catalogue.name) })).toBeVisible();
    await expect(group.getByRole("link", { name: named(concepts.context.name) })).toBeVisible();
  });

  test("a concept page's palette actions open their dialogs from the keyboard", async ({ page, pipeline }) => {
    await page.goto(`/ontology/concepts/${concepts.context.concept_id}`);
    await expect(page.getByRole("heading", { level: 1, name: named(concepts.context.name) })).toBeVisible();
    await page.keyboard.press("ControlOrMeta+k");
    const palette = page.getByRole("dialog", { name: "Command palette" });
    await palette.getByRole("combobox").fill("Assign kind");
    await page.keyboard.press("Enter");
    await expect(palette).toHaveCount(0);
    const dialog = page.getByRole("dialog", { name: /^Assign a kind to/ });
    await expect(dialog).toBeVisible();
    await dialog.getByRole("option", { name: kindLabel(kinds.domain.name) }).click();
    await expect(toast(page, /Kind assigned/)).toBeVisible();
    await expect.poll(async () => (await pipeline.concept(concepts.context.concept_id)).kind_id).toBe(kinds.domain.kind_id);
  });

  test("assigns a kind from the concept page and shows it in the header", async ({ page, pipeline }) => {
    await expect.poll(async () => (await pipeline.concept(concepts.context.concept_id)).kind_id).toBe(kinds.domain.kind_id);
    await page.goto(`/ontology/concepts/${concepts.context.concept_id}`);
    await expect(page.getByText(new RegExp(`^${kinds.domain.name} · `))).toBeVisible();
    await page.getByRole("button", { name: "Assign kind" }).click();
    await page.getByRole("dialog", { name: /^Assign a kind to/ }).getByRole("option", { name: kindLabel(kinds.catalogue.name) }).click();
    await expect.poll(async () => (await pipeline.concept(concepts.context.concept_id)).kind_id).toBe(kinds.catalogue.kind_id);
    await expect(page.getByText(new RegExp(`^${kinds.catalogue.name} · `))).toBeVisible();
  });

  test("confirms a candidate kind from the review list", async ({ page, pipeline }) => {
    await page.goto(`/ontology/kinds?q=${encodeURIComponent(runId)}`);
    const row = page.getByRole("article", { name: kinds.catalogue.name, exact: true });
    await row.getByRole("button", { name: `Confirm kind ${kinds.catalogue.name}` }).click();
    await expect(toast(page, /Kind confirmed/)).toBeVisible();
    await expect.poll(async () => (await pipeline.kind(kinds.catalogue.kind_id))?.state).toBe("confirmed");
    // It left the candidates tab.
    await expect(page.getByRole("article", { name: kinds.catalogue.name, exact: true })).toHaveCount(0);
  });

  const renamed = () => `Renamed kind ${runId}`;

  test("renames a kind: the notice is shown and the old name becomes an alias", async ({ page, pipeline }) => {
    await page.goto(`/ontology/kinds/${kinds.spare.kind_id}`);
    await page.getByRole("button", { name: `More actions for ${kinds.spare.name}` }).click();
    await page.getByRole("menuitem", { name: "Rename…" }).click();
    const dialog = page.getByRole("dialog", { name: /^Rename/ });
    await expect(dialog.getByRole("note")).toContainText("A name you write is shown to everyone who can read the graph");
    await expect(dialog).toContainText("The old name becomes an alias of this kind.");
    await dialog.getByLabel("Kind name").fill(renamed());
    await dialog.getByRole("button", { name: "Save" }).click();
    await expect(page.getByRole("heading", { level: 1, name: renamed() })).toBeVisible();
    await expect
      .poll(async () => {
        const kind = await pipeline.kind(kinds.spare.kind_id);
        return [...(kind?.aliases ?? []), ...(kind?.candidate_aliases ?? []).map((a) => a.value)].includes(kinds.spare.name);
      })
      .toBe(true);
    expect((await pipeline.kind(kinds.spare.kind_id))?.name).toBe(renamed());
  });

  test("merges a kind into another and opens the target", async ({ page, pipeline }) => {
    await page.goto(`/ontology/kinds/${kinds.spare.kind_id}`);
    await page.getByRole("button", { name: `More actions for ${renamed()}` }).click();
    await page.getByRole("menuitem", { name: "Merge into…" }).click();
    const dialog = page.getByRole("dialog", { name: /^Merge/ });
    // The dialog says what happens and shows no count of concepts.
    await expect(dialog).toContainText("Every concept of this kind moves to the target");
    await dialog.getByRole("option", { name: kindLabel(kinds.catalogue.name) }).click();
    await dialog.getByRole("button", { name: "Merge", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/ontology/kinds/${kinds.catalogue.kind_id}$`));
    await expect.poll(async () => {
      const gone = await pipeline.kind(kinds.spare.kind_id);
      return gone === null || gone.state === "tombstoned";
    }).toBe(true);
    await expect
      .poll(async () => (await pipeline.kind(kinds.catalogue.kind_id))?.aliases ?? [])
      .toContain(renamed());
  });

  test("promotes and rejects candidate aliases, and loads where one came from", async ({ page, pipeline }) => {
    const promoted = `Promoted alias ${runId}`;
    const rejected = `Rejected alias ${runId}`;
    // Consolidation can't be made to propose an alias deterministically, so seed two.
    for (const value of [promoted, rejected]) {
      sql(`
        INSERT INTO opencg.kind_label (label_id, tenant, kind_id, field, value, dedupe_key, state, origin)
        SELECT gen_random_uuid(), tenant, kind_id, 'alias', ${lit(value)}, ${lit(value.toLowerCase())}, 'candidate', 'manual'
        FROM opencg.concept_kind WHERE kind_id = ${lit(kinds.catalogue.kind_id)}`);
    }
    await page.goto(`/ontology/kinds/${kinds.catalogue.kind_id}`);
    const section = page.getByRole("region", { name: "Candidate aliases" });
    await expect(section).toContainText(promoted);
    await expect(section).toContainText(rejected);

    await section.getByRole("button", { name: `Where the alias ${promoted} came from` }).click();
    await expect(section.getByText(/No lineage to show|Extracted|Kinds induced|Edited/).first()).toBeVisible();

    await section.getByRole("button", { name: `Promote alias ${promoted}` }).click();
    await expect.poll(async () => (await pipeline.kind(kinds.catalogue.kind_id))?.aliases ?? []).toContain(promoted);
    await expect(page.getByRole("region", { name: "Candidate aliases" }).getByText(promoted)).toHaveCount(0);

    await page.getByRole("region", { name: "Candidate aliases" }).getByRole("button", { name: `Reject alias ${rejected}` }).click();
    // Gone after the refresh, and not an alias anywhere.
    await expect(page.getByText(rejected)).toHaveCount(0);
    const kind = await pipeline.kind(kinds.catalogue.kind_id);
    expect([...(kind?.aliases ?? []), ...(kind?.candidate_aliases ?? []).map((a) => a.value)]).not.toContain(rejected);
  });

  test("creates, edits and promotes a link", async ({ page, pipeline }) => {
    const id = concepts.catalogue.concept_id;
    await page.goto(`/ontology/concepts/${id}`);
    await page.getByRole("button", { name: "Add link" }).click();
    const dialog = page.getByRole("dialog", { name: "Add a link" });
    await dialog.getByLabel("External resource").check();
    await dialog.getByLabel("Web address (https)").fill(`https://example.com/${runId}`);
    await dialog.getByLabel("Label (optional)").fill(`Example ${runId}`);
    await dialog.getByRole("button", { name: "Save" }).click();
    const row = page.getByRole("listitem").filter({ hasText: `Example ${runId}` });
    await expect(row).toBeVisible();

    await row.getByRole("button", { name: /^Edit link / }).click();
    const edit = page.getByRole("dialog", { name: "Edit link" });
    await edit.getByLabel("Label (optional)").fill(`Edited ${runId}`);
    await edit.getByRole("button", { name: "Save" }).click();
    await expect(page.getByRole("listitem").filter({ hasText: `Edited ${runId}` })).toBeVisible();
    const created = (await pipeline.links(id)).find((link) => link.label === `Edited ${runId}`);
    expect(created, "the edited link").toBeTruthy();

    // A candidate link can only come from the API; promoting it is the UI's.
    const candidate = await pipeline.createLink(id, {
      link_type: created!.link_type,
      target_iri: `https://example.com/candidate-${runId}`,
      label: `Candidate ${runId}`,
      state: "candidate",
    });
    await page.reload();
    await page.getByRole("listitem").filter({ hasText: `Candidate ${runId}` }).getByRole("button", { name: /^Promote link / }).click();
    await expect
      .poll(async () => (await pipeline.links(id)).find((link) => link.link_id === candidate.link_id)?.state)
      .toBe("confirmed");
  });

  test("re-types a relationship as broader, and the concept appears under Broader", async ({ page, pipeline }) => {
    const id = concepts.catalogue.concept_id;
    await page.goto(`/ontology/concepts/${id}`);
    await page.getByRole("button", { name: `Actions for the relationship with ${concepts.context.name}` }).first().click();
    await page.getByRole("menuitem", { name: `Make ${concepts.context.name} broader` }).click();
    await expect
      .poll(async () => {
        const detail = await pipeline.concept(id);
        return [...detail.neighbours_confirmed, ...detail.neighbours_candidate].some(
          (n) => n.edge.type === "broader" && n.edge.from_concept_id === id && n.peer.concept_id === concepts.context.concept_id,
        );
      })
      .toBe(true);
    const hierarchy = page.getByRole("region", { name: "Broader and narrower" });
    await expect(hierarchy.getByRole("link", { name: named(concepts.context.name) })).toBeVisible();
  });

  test("a missing kind and a missing concept show the not-found state", async ({ page }) => {
    for (const path of [`/ontology/kinds/${MISSING_ID}`, `/ontology/concepts/${MISSING_ID}`]) {
      // Answers 200, not 404: the segment's loading.tsx has already started the
      // stream when the read finds nothing (see frame.spec.ts); the page is the not-found state.
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1, name: "We couldn't find that page" }), path).toBeVisible();
    }
  });
});

// --- roles: bob (reader) and carol (reader, legal) -------------------------

// Global setup ingests a confidential:legal copy (oidc mode only) and induces its
// kinds. The service account behind `pipeline` has no legal role, so the copy's
// IDs come from Postgres.
test.describe("entitlement", () => {
  test.skip(TEST_AUTH_MODE !== "oidc", "needs per-user roles; OPENCG_TEST_AUTH_MODE=none has one open user");

  function legal(): { runId: string; kindId: string; kindName: string; conceptId: string; conceptName: string } {
    const runId = process.env.E2E_LEGAL_RUN_ID;
    if (!runId) throw new Error("E2E_LEGAL_RUN_ID is unset; global setup ingests the legal copy in oidc mode");
    const [kind] = sql(`SELECT kind_id, value FROM opencg.kind_label WHERE field = 'name' AND value = ${lit(`Catalogue kind ${runId}`)}`);
    const [concept] = sql(`SELECT concept_id, name FROM opencg.concept WHERE name = ${lit(`Smoke catalogue ${runId}`)}`);
    expect(kind && concept, `the legal copy's kind and concept for ${runId}`).toBeTruthy();
    return { runId, kindId: kind[0], kindName: kind[1], conceptId: concept[0], conceptName: concept[1] };
  }

  /** What a page shows, for comparing a hidden item with a random ID: the title and the main content. */
  async function frame(page: Page, path: string): Promise<{ status: number | undefined; title: string; main: string }> {
    const response = await page.goto(path);
    // goto resolves once the loading.tsx shell has streamed; read only after the page itself
    // replaces it, or the comparison sees "Loading…". A hidden item that rendered anything but
    // the not-found state would time out here, so the check stays as strict as before.
    await expect(page.getByRole("heading", { level: 1, name: "We couldn't find that page" }), path).toBeVisible();
    return { status: response?.status(), title: await page.title(), main: await page.locator("main").innerText() };
  }

  test.describe("as bob (reader)", () => {
    test.use({ storageState: BOB_STATE });

    test("sees no legal kind or concept in the lists", async ({ page }) => {
      const copy = legal();
      await page.goto(`/ontology/kinds?state=all&q=${encodeURIComponent(copy.runId)}`);
      await expect(page.getByLabel("Signed in as bob").first()).toBeVisible();
      await expect(page.getByText("No kinds to show")).toBeVisible();
      await expect(page.getByText(copy.kindName)).toHaveCount(0);
      await page.goto(`/ontology?q=${encodeURIComponent(copy.runId)}`);
      await expect(page.getByText(copy.conceptName)).toHaveCount(0);
      await expect(page.getByRole("navigation", { name: "Kinds" }).getByText(copy.kindName)).toHaveCount(0);
    });

    test("gets the same not-found state for a legal kind and concept as for a random ID", async ({ page }) => {
      const copy = legal();
      for (const [legalPath, randomPath] of [
        [`/ontology/kinds/${copy.kindId}`, `/ontology/kinds/${MISSING_ID}`],
        [`/ontology/concepts/${copy.conceptId}`, `/ontology/concepts/${MISSING_ID}`],
      ]) {
        const hidden = await frame(page, legalPath);
        const missing = await frame(page, randomPath);
        // Not the status: loading.tsx streams a 200 first. The not-found state is the page itself
        // (frame() waits for it).
        expect(hidden.main, legalPath).toContain("We couldn't find that page");
        expect(hidden, legalPath).toEqual(missing);
        expect(hidden.main).not.toContain(copy.kindName);
        expect(hidden.main).not.toContain(copy.conceptName);
      }
    });

    test("sees no legal lineage row, and a legal kind's lineage reads like a random one's", async ({ page }) => {
      const copy = legal();
      await page.goto("/ontology");
      const read = async (target: string, id: string) => {
        const res = await page.request.get(`/api/proxy/graph/lineage/${target}/${id}`);
        return { status: res.status(), body: await res.text() };
      };
      for (const [target, hidden] of [["kind", copy.kindId], ["concept", copy.conceptId]] as const) {
        expect(await read(target, hidden), target).toEqual(await read(target, MISSING_ID));
      }
    });

    test("is refused a confirm on a legal kind, the same as on a random one", async ({ page }) => {
      const copy = legal();
      await page.goto("/ontology");
      const confirm = async (id: string) => {
        const res = await page.request.post(`/api/proxy/graph/kinds/${id}/promote`, { data: { reason: "e2e" } });
        return { status: res.status(), body: await res.text() };
      };
      const hidden = await confirm(copy.kindId);
      expect([403, 404]).toContain(hidden.status);
      expect(hidden).toEqual(await confirm(MISSING_ID));
    });
  });

  test.describe("as carol (reader, legal)", () => {
    test.use({ storageState: CAROL_STATE });

    test("sees the legal kind and its lineage", async ({ page }) => {
      const copy = legal();
      await page.goto(`/ontology/kinds/${copy.kindId}`);
      await expect(page.getByLabel("Signed in as carol").first()).toBeVisible();
      await expect(page.getByRole("heading", { level: 1, name: copy.kindName })).toBeVisible();
      const lineage = page.getByRole("region", { name: "Lineage" });
      await expect(lineage.getByRole("listitem").first()).toBeVisible();
    });

    test("sees the legal concept", async ({ page }) => {
      const copy = legal();
      await page.goto(`/ontology/concepts/${copy.conceptId}`);
      await expect(page.getByRole("heading", { level: 1, name: copy.conceptName })).toBeVisible();
    });
  });
});
