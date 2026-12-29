// The Chat page against the compose stack, whose chat stub scripts the exchange:
// call retrieve_for_context with the question, then answer citing [F1].
import type { Page } from "@playwright/test";

import { BOB_STATE, TEST_AUTH_MODE } from "./env";
import { expect, test } from "./fixtures";
import { submitWhenFree } from "./sandbox-busy";

const QUESTION = "What does the amber-context protocol do?";

async function ask(page: Page, question: string) {
  const answer = page.getByTestId("answer-text");
  await submitWhenFree(
    page,
    async () => {
      await page.getByLabel("Your question").fill(question);
      await page.getByRole("button", { name: "Ask", exact: true }).click();
    },
    answer,
  );
  await expect(answer).toContainText("amber-context protocol");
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

/** A reason under every source, labelled as openCG's own. */
async function expectReasons(page: Page) {
  await page.getByRole("tab", { name: "Sources" }).click();
  const cards = page.locator('[id^="fragment-"]');
  await expect(cards.first()).toBeVisible();
  const count = await cards.count();
  await expect(page.getByTestId("selection-reason")).toHaveCount(count);
  await expect(cards.first().getByText("Computed by openCG")).toBeVisible();
}

async function openContextFunnel(page: Page) {
  await page.getByRole("tab", { name: "Context window" }).click();
  await expect(page.getByRole("heading", { name: "How this context was built" })).toBeVisible();
  await expect(page.getByText("Computed by openCG").first()).toBeVisible();
}

async function expectGraphTab(page: Page) {
  await page.getByRole("tab", { name: "Graph" }).click();
  const legend = page.getByRole("list", { name: "Legend" });
  await expect(legend.getByText("Used by the model")).toBeVisible();
  await expect(legend.getByText("Added by retrieval")).toBeVisible();
  await expect(legend.getByText("Linked to your sources (not used to build this answer)")).toBeVisible();
  await expect(page.getByText(/Retrieval doesn't add graph context yet/)).toBeVisible();
  // Which concepts exist depends on what the run's packs extracted; each listed one must link to the graph page.
  for (const link of await page.getByRole("link", { name: /^Open on the graph page/ }).all()) {
    await expect(link).toHaveAttribute("href", /^\/graph\?concept=.+/);
  }
}

test.describe("as alice", () => {
  test("the Test section's Chat link opens the page, and a question is answered with a citation", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator("aside").getByRole("list", { name: "Test" }).getByRole("link")).toHaveText(["Chat", "Agent"]);
    await expect(page.locator("aside").getByRole("list", { name: "Explore" }).getByRole("link", { name: "Ask" })).toHaveCount(0);
    await page.locator("aside").getByRole("link", { name: "Chat", exact: true }).click();
    await expect(page).toHaveURL(/\/chat$/);
    await expect(page.getByRole("heading", { name: "Chat", level: 1 })).toBeVisible();
    await ask(page, QUESTION);
    await expectInspectable(page);
    await expectReasons(page);
    await openContextFunnel(page);
    await expectGraphTab(page);
  });

  test("/sandbox redirects to /chat", async ({ page }) => {
    await page.goto("/sandbox");
    await expect(page).toHaveURL(/\/chat$/);
  });

  test("G then T goes to the page, and New conversation brings the examples back", async ({ page }) => {
    await page.goto("/");
    await page.keyboard.press("g");
    await page.keyboard.press("t");
    await expect(page).toHaveURL(/\/chat$/);
    await ask(page, QUESTION);
    await page.getByRole("button", { name: "New conversation" }).click();
    await expect(page.getByRole("heading", { name: "Ask about your catalogue" })).toBeVisible();
  });

  test("the funnel has an entitlement step for an admin", async ({ page }) => {
    test.skip(TEST_AUTH_MODE !== "oidc", "none mode has no admin or reader distinction");
    await page.goto("/chat");
    await ask(page, QUESTION);
    await openContextFunnel(page);
    await expect(page.locator('[data-stage="entitlement"]')).toBeVisible();
  });
});

test.describe("as bob (reader)", () => {
  test.skip(TEST_AUTH_MODE !== "oidc", "bob exists only in the bundled realm");
  test.use({ storageState: BOB_STATE });

  test("a reader can ask and inspect an answer", async ({ page }) => {
    await page.goto("/chat");
    await ask(page, QUESTION);
    await expectInspectable(page);
    await expectReasons(page);
    await expectGraphTab(page);
  });

  test("a reader's funnel has no entitlement step", async ({ page }) => {
    await page.goto("/chat");
    await ask(page, QUESTION);
    await openContextFunnel(page);
    await expect(page.locator('[data-stage="entitlement"]')).toHaveCount(0);
  });

  test("a reader chooses the non-default model and sees its label on the answer", async ({ page }) => {
    await page.goto("/chat");
    // The smoke overlay configures two models; `Smoke chat` is the default.
    const picker = page.getByLabel("Model");
    await expect(picker).toHaveValue("smoke_chat");
    await picker.selectOption("smoke_alt");
    await ask(page, QUESTION);
    // The answer's model label is a <span>; the picker's <option> also reads "Smoke chat (alt)".
    await expect(page.locator("span", { hasText: /^Smoke chat \(alt\)$/ })).toBeVisible();
  });
});
