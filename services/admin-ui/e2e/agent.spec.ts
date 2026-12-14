// The Agent page against the compose stack, whose chat stub scripts a run: a plan,
// a retrieval, a graph visit, then submit_report citing what it found.
import type { Page } from "@playwright/test";

import { BOB_STATE, TEST_AUTH_MODE } from "./env";
import { expect, test } from "./fixtures";

const GOAL = "Find what the amber-context protocol does and report it.";
const NOT_VERIFIED = "The agent's own account; not verified";

async function runAgent(page: Page) {
  await page.getByLabel("Goal").fill(GOAL);
  await page.getByLabel(/^Input/).fill('{"topic":"amber-context protocol"}');
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Report" })).toBeVisible();
}

async function expectInspectableRun(page: Page) {
  await expect(page.getByText(NOT_VERIFIED).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Plan", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Steps" })).toBeVisible();
  await expect(page.locator('[id^="step-"]').first()).toBeVisible();

  await page.getByRole("tab", { name: "Navigation" }).click();
  await expect(page.getByRole("list", { name: "Visits in order" }).getByRole("listitem").first()).toBeVisible();
  await expect(page.getByText("Computed by openCG").first()).toBeVisible();

  // A resolved citation opens its source.
  await page.getByRole("button", { name: /^Show source F\d+$/ }).first().click();
  await expect(page.getByRole("tab", { name: "Sources" })).toHaveAttribute("aria-selected", "true");
  await expect(page.locator('[id^="fragment-"][data-highlighted="true"]')).toHaveCount(1);
  await expect(page.getByTestId("selection-reason").first()).toBeVisible();

  await page.getByRole("tab", { name: "Context window" }).click();
  await expect(page.getByText(/tokens in call/)).toBeVisible();
  await expect(page.getByTestId("agent-footer")).toContainText("steps");
}

test.describe("as alice", () => {
  test("the Test section lists Chat then Agent, and a goal is run and inspected", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator("aside").getByRole("list", { name: "Test" }).getByRole("link")).toHaveText(["Chat", "Agent"]);
    await page.locator("aside").getByRole("link", { name: "Agent", exact: true }).click();
    await expect(page).toHaveURL(/\/agent$/);
    await expect(page.getByRole("heading", { name: "Agent", level: 1 })).toBeVisible();
    await runAgent(page);
    await expect(page.getByText(NOT_VERIFIED).first()).toBeVisible();
    await expectInspectableRun(page);
  });

  test("G then A goes to the page", async ({ page }) => {
    await page.goto("/");
    await page.keyboard.press("g");
    await page.keyboard.press("a");
    await expect(page).toHaveURL(/\/agent$/);
  });
});

test.describe("as bob (reader)", () => {
  test.skip(TEST_AUTH_MODE !== "oidc", "bob exists only in the bundled realm");
  test.use({ storageState: BOB_STATE });

  test("a reader can run a goal, and nothing confidential-only appears", async ({ page }) => {
    await page.goto("/agent");
    await runAgent(page);
    await expectInspectableRun(page);
    // Classification badges are plain text on each source card.
    await page.getByRole("tab", { name: "Sources" }).click();
    await expect(page.locator('[id^="fragment-"]').getByText("confidential", { exact: true })).toHaveCount(0);
    await page.getByRole("tab", { name: "Navigation" }).click();
    await expect(page.getByRole("complementary", { name: "Inspector" }).getByText(/confidential/i)).toHaveCount(0);
  });
});
