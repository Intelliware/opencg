// The Ask page against the compose stack, whose chat stub scripts the exchange:
// call retrieve_for_context with the question, then answer citing [F1].
import type { Page } from "@playwright/test";

import { BOB_STATE, TEST_AUTH_MODE } from "./env";
import { expect, test } from "./fixtures";

const QUESTION = "What does the amber-context protocol do?";

async function ask(page: Page, question: string) {
  await page.getByLabel("Your question").fill(question);
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByTestId("answer-text")).toContainText("amber-context protocol");
}

async function expectInspectable(page: Page) {
  await page.getByRole("button", { name: "Show source F1" }).click();
  await expect(page.getByRole("tab", { name: "Sources" })).toHaveAttribute("aria-selected", "true");
  const card = page.locator("#fragment-F1");
  await expect(card).toHaveAttribute("data-highlighted", "true");
  await expect(card.getByText("cited", { exact: true })).toBeVisible();
  await expect(card.getByRole("link", { name: "Open entity" })).toHaveAttribute("href", /^\/entities\/.+/);
  await expect(card.getByRole("link", { name: "Open audit record" })).toHaveAttribute("href", /^\/queries\/\d+$/);

  await page.getByRole("tab", { name: "Reasoning" }).click();
  await expect(page.getByText("Tool call: retrieve_for_context")).toBeVisible();
  await page.getByRole("tab", { name: "Context window" }).click();
  await expect(page.getByText(/tokens in call/)).toBeVisible();
}

test.describe("as alice", () => {
  test("the sidebar's Ask link opens the page, and a question is answered with a citation", async ({ page }) => {
    await page.goto("/");
    await page.locator("aside").getByRole("link", { name: "Ask", exact: true }).click();
    await expect(page).toHaveURL(/\/sandbox$/);
    await expect(page.getByRole("heading", { name: "Ask", level: 1 })).toBeVisible();
    await ask(page, QUESTION);
    await expectInspectable(page);
  });

  test("G then A goes to the page, and New conversation brings the examples back", async ({ page }) => {
    await page.goto("/");
    await page.keyboard.press("g");
    await page.keyboard.press("a");
    await expect(page).toHaveURL(/\/sandbox$/);
    await ask(page, QUESTION);
    await page.getByRole("button", { name: "New conversation" }).click();
    await expect(page.getByRole("heading", { name: "Ask about your catalogue" })).toBeVisible();
  });
});

test.describe("as bob (reader)", () => {
  test.skip(TEST_AUTH_MODE !== "oidc", "bob exists only in the bundled realm");
  test.use({ storageState: BOB_STATE });

  test("a reader can ask and inspect an answer", async ({ page }) => {
    await page.goto("/sandbox");
    await ask(page, QUESTION);
    await expectInspectable(page);
  });
});
