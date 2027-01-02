// The Agent page against the compose stack, whose chat stub scripts an orchestrator run:
// a plan, a retrieval, a simulated action, then submit_report with a work item citing what
// it found. The stub must script the simulate_action call and the work item.
import type { Page } from "@playwright/test";

import { BOB_STATE, TEST_AUTH_MODE } from "./env";
import { expect, test } from "./fixtures";
import { submitWhenFree } from "./sandbox-busy";

const GOAL = "Find what the amber-context protocol does and report it.";
const NOT_VERIFIED = "The agent's own account; not verified";

async function runAgent(page: Page) {
  await submitWhenFree(
    page,
    async () => {
      await page.getByLabel("Goal").fill(GOAL);
      await page.getByLabel(/^Input/).fill('{"topic":"amber-context protocol"}');
      await page.getByRole("button", { name: "Run", exact: true }).click();
    },
    page.getByRole("heading", { name: "Orchestration plan" }),
  );
}

async function expectSimulationNotice(page: Page) {
  const note = page.getByRole("note");
  await expect(note).toContainText("This simulates an orchestrator agent");
  await expect(note).toContainText("openCG lookups run for real");
  await expect(note).toContainText("never executed");
}

async function expectInspectableRun(page: Page) {
  await expect(page.getByText(NOT_VERIFIED).first()).toBeVisible();
  await expect(page.getByRole("tab")).toHaveText(["Context gathered", "Plan and steps", "Navigation", "Context window"]);

  // The orchestration plan lists work items, each with its agent and context chips.
  const items = page.getByRole("list", { name: "Work items" }).getByRole("listitem");
  await expect(items.first()).toBeVisible();
  await expect(items.first()).toContainText(/payments-agent|notify-agent|case-agent|[a-z]+-agent/);

  // A resolved citation opens its context, with a reason, in Context gathered.
  await page.getByRole("button", { name: /^Show source F\d+$/ }).first().click();
  await expect(page.getByRole("tab", { name: "Context gathered" })).toHaveAttribute("aria-selected", "true");
  await expect(page.locator('[id^="fragment-"][data-highlighted="true"]')).toHaveCount(1);
  await expect(page.getByTestId("selection-reason").first()).toBeVisible();
  await expect(page.getByText("Computed by openCG").first()).toBeVisible();
  await expect(page.getByText(/Relied on by:|Not used in the plan/).first()).toBeVisible();

  await page.getByRole("tab", { name: "Plan and steps" }).click();
  await expect(page.getByRole("heading", { name: "Plan", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Steps" })).toBeVisible();
  await expect(page.locator('[id^="step-"]').first()).toBeVisible();
  await expect(page.getByText("openCG lookup").first()).toBeVisible();
  // Simulated actions are marked, and never look like an execution.
  await expect(page.locator('[data-simulated="true"]').first()).toContainText("Simulated, not executed");

  await page.getByRole("tab", { name: "Navigation" }).click();
  await expect(page.getByRole("list", { name: "Visits in order" }).getByRole("listitem").first()).toBeVisible();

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
    await expectSimulationNotice(page);
    await expect(page.getByLabel("Agent 1 name")).toHaveValue("payments-agent");
    await runAgent(page);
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
    await expectSimulationNotice(page);
    await runAgent(page);
    await expectInspectableRun(page);
    // Classification badges are plain text on each source card.
    await page.getByRole("tab", { name: "Context gathered" }).click();
    await expect(page.locator('[id^="fragment-"]').getByText("confidential", { exact: true })).toHaveCount(0);
    await page.getByRole("tab", { name: "Navigation" }).click();
    await expect(page.getByRole("complementary", { name: "Inspector" }).getByText(/confidential/i)).toHaveCount(0);
  });

  test("a reader chooses the non-default model and sees its label on the plan", async ({ page }) => {
    await page.goto("/agent");
    const picker = page.getByLabel("Model");
    await expect(picker).toHaveValue("smoke_chat");
    await picker.selectOption("smoke_alt");
    await runAgent(page);
    await expect(page.getByTestId("report-model")).toHaveText("Model: Smoke chat (alt)");
  });
});
