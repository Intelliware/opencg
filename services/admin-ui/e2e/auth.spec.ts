import type { Page } from "@playwright/test";

import { ADMIN_URL, BOB_STATE, OIDC_ISSUER, TEST_AUTH_MODE, USERS } from "./env";
import { lit, sql } from "./fixture-cli";
import { expect, test } from "./fixtures";
import { signInThroughIdp } from "./idp";
import { openUserMenu, userMenuTrigger } from "./shell";

const SIGNED_OUT = { cookies: [], origins: [] };
const onIdp = (url: URL) => url.href.startsWith(`${OIDC_ISSUER}/`);

async function expectIdpLoginPage(page: Page) {
  await expect(page).toHaveURL(onIdp);
  await expect(page.locator("#username")).toBeVisible();
}

async function proxiedStatus(page: Page): Promise<number> {
  const res = await page.request.post(`${ADMIN_URL}/api/proxy/search/vector`, {
    data: { query: "amber-context protocol", top_k: 1 },
  });
  return res.status();
}

test.describe("OIDC sign-in against the bundled Keycloak", () => {
  test.skip(TEST_AUTH_MODE !== "oidc", "OPENCG_TEST_AUTH_MODE=none: the stack runs without an IdP");

  test.describe("signed out", () => {
    test.use({ storageState: SIGNED_OUT });

    test("an unauthenticated visit is redirected to the IdP and back", async ({ page }) => {
      expect(await proxiedStatus(page), "proxy routes need a session").toBe(401);
      await page.goto("/graph");
      await expectIdpLoginPage(page);

      await signInThroughIdp(page, USERS.alice.username, USERS.alice.password());
      await expect(page).toHaveURL(`${ADMIN_URL}/graph`);
      await expect(page.getByRole("heading", { name: "Knowledge graph", exact: true })).toBeVisible();
      await expect(userMenuTrigger(page, "alice")).toHaveCount(1);
      await expect(userMenuTrigger(page, "alice")).toBeVisible();
      await expect(page.getByText("Unauthenticated mode")).toHaveCount(0);
      expect(await proxiedStatus(page), "proxy routes work with a session").toBe(200);
    });

    test("a wrong password is refused by the IdP", async ({ page }) => {
      await page.goto("/ingestion");
      await signInThroughIdp(page, USERS.alice.username, "not-the-password");
      await expectIdpLoginPage(page);
      await expect(page.getByText("Invalid username or password.")).toBeVisible();
      expect(await proxiedStatus(page), "no admin UI session after a refused sign-in").toBe(401);
    });

    test("sign-out ends the IdP session and the next visit asks to sign in again", async ({ page }) => {
      await page.goto("/ingestion");
      await signInThroughIdp(page, USERS.alice.username, USERS.alice.password());
      await expect(page).toHaveURL(`${ADMIN_URL}/ingestion`);

      await openUserMenu(page, "alice");
      await page.getByRole("menuitem", { name: "Sign out" }).click();
      // RP-initiated logout at the IdP, back to the admin UI root, which has no
      // session any more and so starts a new sign-in at the IdP.
      await expectIdpLoginPage(page);
      expect(await proxiedStatus(page), "the admin UI session is gone").toBe(401);

      await page.goto(`${ADMIN_URL}/ingestion`);
      await expectIdpLoginPage(page);
    });
  });

  test.describe("as bob (reader)", () => {
    test.use({ storageState: BOB_STATE });

    test("a reader is denied a tombstone; the entity is unchanged and the denial audited", async ({
      page,
      pipeline,
      run,
    }) => {
      // A document (not a chunk): no other spec tombstones those.
      const [[entityId]] = sql(`
        SELECT entity_id FROM opencg.entity
        WHERE source_uri LIKE ${lit(`${run.prefix}%`)} AND parent_entity_id IS NULL
        ORDER BY source_uri LIMIT 1`);
      expect(entityId, "a document from this run").toBeTruthy();

      await page.goto(`/entities/${entityId}`);
      await expect(userMenuTrigger(page, "bob")).toHaveCount(1);
      await page.getByRole("button", { name: "Tombstone", exact: true }).click();
      await page.getByRole("alertdialog").getByRole("button", { name: "Tombstone", exact: true }).click();
      await expect(
        page.getByRole("alert").filter({ hasText: "You don't have permission to tombstone this entity." }),
      ).toBeVisible();
      await expect(page.getByText(/^Tombstoned at /)).toHaveCount(0);

      expect((await pipeline.entity(entityId)).tombstoned_at ?? null).toBeNull();
      const denials = sql(`
        SELECT decision, reason FROM opencg.access_audit_log
        WHERE principal = 'bob' AND action = 'entity.tombstone' AND resource = ${lit(entityId)}`);
      expect(denials, "access_audit_log rows for bob's tombstone").toEqual([["deny", "insufficient_role"]]);
    });

    test("a reader rates an understanding with the keyboard only", async ({ page, run }) => {
      const [[entityId]] = sql(`
        SELECT entity_id FROM opencg.entity
        WHERE source_uri LIKE ${lit(`${run.prefix}%`)} AND parent_entity_id IS NULL
          AND tombstoned_at IS NULL AND understanding IS NOT NULL
        ORDER BY source_uri LIMIT 1`);
      expect(entityId, "a document from this run with an understanding").toBeTruthy();
      await page.goto(`/entities/${entityId}`);
      await expect(page.getByLabel("Signed in as bob").first()).toBeVisible();
      const card = page.getByTestId("understanding-card");
      // Tab into the group lands on its first star; two right arrows pick 3.
      await card.getByLabel("1, wrong").focus();
      await page.keyboard.press("ArrowRight");
      await page.keyboard.press("ArrowRight");
      await expect(card.getByLabel("3, partly right")).toBeChecked();
      await page.keyboard.press("Tab"); // the comment
      await page.keyboard.press("Tab"); // Save
      await expect(card.getByRole("button", { name: "Save", exact: true })).toBeFocused();
      await page.keyboard.press("Enter");
      await expect(card.getByTestId("my-rating")).toHaveText("Your rating: 3 of 5");
      const [[score]] = sql(`
        SELECT score FROM opencg.understanding_rating
        WHERE entity_id = ${lit(entityId)} AND principal_id = 'bob'
        ORDER BY created_at DESC LIMIT 1`);
      expect(score).toBe("3");
    });

    test("a reader sees no Edit button on an entity's description", async ({ page, run }) => {
      const [[entityId]] = sql(`
        SELECT entity_id FROM opencg.entity
        WHERE source_uri LIKE ${lit(`${run.prefix}%`)} AND parent_entity_id IS NULL
        ORDER BY source_uri LIMIT 1`);
      await page.goto(`/entities/${entityId}`);
      await expect(page.getByLabel("Signed in as bob").first()).toBeVisible();
      await expect(page.getByTestId("description-editor")).toBeVisible();
      await expect(page.getByRole("button", { name: "Edit", exact: true })).toHaveCount(0);
    });
  });

  test("an admin action is attributed to the signed-in user", async ({ page, pipeline, run }) => {
    const name = `${run.id.replace(/-/g, "_")}_auth`;
    await page.goto("/graph?tab=vocabulary");
    await expect(userMenuTrigger(page, "alice")).toHaveCount(1);
    await page.getByLabel("Relationship name").fill(name);
    await page.getByLabel("Relationship description").fill("Added by the e2e auth spec");
    await page.getByRole("button", { name: "Add type" }).click();
    const description = page.getByLabel(`${name} description`);
    await expect(description).toHaveValue("Added by the e2e auth spec");

    // Deprecate it again, so the extractor's vocabulary keeps no e2e names.
    await page.locator("div.grid").filter({ has: description }).getByRole("button", { name: "Deprecate" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Deprecate" }).click();
    await expect
      .poll(async () => (await pipeline.vocabulary()).find((item) => item.name === name)?.deprecated_at)
      .toBeTruthy();

    const actors = sql(`
      SELECT DISTINCT actor FROM opencg.graph_audit_log
      WHERE target_kind = 'vocab' AND target_id = ${lit(name)}`);
    expect(actors, "graph_audit_log actor for the vocabulary writes").toEqual([["alice"]]);
    const allowed = sql(`
      SELECT principal, decision FROM opencg.access_audit_log
      WHERE action = 'vocab.write' AND resource = ${lit(name)}`);
    expect(allowed, "access_audit_log row for the deprecation").toEqual([["alice", "allow"]]);
  });
});

test.describe("in unauthenticated mode", () => {
  test.skip(TEST_AUTH_MODE !== "none", "OPENCG_TEST_AUTH_MODE=oidc: the admin UI requires sign-in");

  test("every page shows the unauthenticated-mode banner and no sign-out", async ({ page }) => {
    for (const path of ["/", "/graph", "/ingestion"]) {
      await page.goto(path);
      const banner = page.getByRole("status").filter({ hasText: "Unauthenticated mode" });
      await expect(banner).toBeVisible();
      // One line until asked: the setting to change is behind "Why?".
      await expect(banner).not.toContainText("OPENCG__AUTH__MODE=oidc");
      await banner.getByRole("button", { name: "Why?" }).click();
      await expect(banner).toContainText("OPENCG__AUTH__MODE=oidc");
      await expect(banner.getByRole("link", { name: "Help and status" })).toHaveAttribute("href", "/help");

      // Opened, so this is a real absence rather than a menu nobody looked in.
      const menu = await openUserMenu(page);
      await expect(menu).toBeVisible();
      await expect(menu.getByRole("menuitem", { name: "Sign out" })).toHaveCount(0);
      await expect(page.getByRole("button", { name: "Sign out" })).toHaveCount(0);
      await page.keyboard.press("Escape");
    }
  });
});
